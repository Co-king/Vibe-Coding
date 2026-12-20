import asyncio
import json
import random
import re
from datetime import datetime

import httpx
from loguru import logger
from pipecat.adapters.schemas.function_schema import FunctionSchema
from pipecat.adapters.schemas.tools_schema import ToolsSchema
from pipecat.audio.vad.silero import SileroVADAnalyzer
from pipecat.audio.vad.vad_analyzer import VADParams
from pipecat.frames.frames import (
    BotStartedSpeakingFrame, EndFrame, FunctionCallResultProperties,
    FunctionCallsStartedFrame, TTSSpeakFrame, UserSpeakingFrame,
    VADUserStartedSpeakingFrame, VADUserStoppedSpeakingFrame,
)
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.runner import PipelineRunner
from pipecat.pipeline.task import PipelineTask
from pipecat.processors.aggregators.llm_context import LLMContext
from pipecat.processors.audio.audio_buffer_processor import AudioBufferProcessor
from pipecat.processors.aggregators.llm_response_universal import (
    LLMContextAggregatorPair,
    LLMUserAggregatorParams,
)
from hangup import CallVAD
from pipecat.processors.frameworks.rtvi import RTVIObserverParams
from pipecat.services.llm_service import FunctionCallParams
from call_qwen import CallQwenService
from pipecat.transports.base_transport import TransportParams
from pipecat.transports.smallwebrtc.connection import SmallWebRTCConnection
from pipecat.transports.smallwebrtc.transport import SmallWebRTCTransport
from turn_start import MandarinTurnStart
from pipecat.turns.user_stop.speech_timeout_user_turn_stop_strategy import (
    SpeechTimeoutUserTurnStopStrategy,
)
from pipecat.turns.user_turn_strategies import UserTurnStrategies

from appointment_flow import LOCAL, AppointmentFlow
from captions import CaptionRTVIProcessor
from recording import CallRecording, REVIEW_AFTER_SECONDS, SAMPLE_RATE
from settings import ROOT, Settings
from speech import REALTIME_TTS_MODEL, FunASRSTTService, QwenRealtimeTTSService, QwenTTSService

IDLE_SECONDS = 15

TOOLS = ToolsSchema(
    standard_tools=[
        FunctionSchema(
            name="prepare_pet_deletion", description="核对要删除的宠物登记。pet_id 必须来自当前用户的宠物列表。",
            properties={"pet_id": {"type": "integer"}}, required=["pet_id"],
        ),
        FunctionSchema(
            name="confirm_pet_deletion", description="用户在核对后明确说确认删除，提交刚核对的宠物登记删除。",
            properties={}, required=[],
        ),
        FunctionSchema(
            name="list_appointments", description="查看当前用户的预约编号、宠物、项目、时间和状态",
            properties={}, required=[],
        ),
        FunctionSchema(
            name="prepare_appointment_change", description="核对要改期或取消的已有预约，准备口头确认。",
            properties={
                "appointment_id": {"type": "integer", "description": "用户选中的预约编号"},
                "action": {"type": "string", "enum": ["reschedule", "cancel"]},
                "time": {"type": "string", "description": "仅改期时传新时间，ISO 8601 带时区"},
            },
            required=["appointment_id", "action"],
        ),
        FunctionSchema(
            name="confirm_appointment_change", description="用户确认改期或确认取消后提交刚核对的操作",
            properties={}, required=[],
        ),
        FunctionSchema(
            name="end_call",
            description="结合完整对话判断用户明确想结束本次通话时调用。工具负责播报告别并挂断。",
            properties={},
            required=[],
        ),
        FunctionSchema(
            name="list_pets",
            description="查看当前登录用户的宠物登记",
            properties={},
            required=[],
        ),
        FunctionSchema(
            name="register_pet",
            description="用户明确同意登记后保存宠物资料",
            properties={
                "name": {"type": "string"},
                "species": {"type": "string"},
                "breed": {"type": ["string", "null"]},
                "age_years": {"type": ["number", "null"]},
            },
            required=["name", "species"],
        ),
        FunctionSchema(
            name="check_availability",
            description="查询香港日期内该宠物可预约的连续时间段，pet_id来自当前用户的宠物列表",
            properties={
                "date": {"type": "string", "description": "YYYY-MM-DD"},
                "pet_id": {"type": "integer"},
            },
            required=["date"],
        ),
        FunctionSchema(
            name="update_pet",
            description="首次调用仅准备并复述修改，用户确认后再次调用才保存。pet_id必须来自list_pets，只传用户明确要修改的字段",
            properties={
                "pet_id": {"type": "integer"},
                "name": {"type": "string"},
                "species": {"type": "string"},
                "breed": {"type": ["string", "null"]},
                "age_years": {"type": ["number", "null"]},
            },
            required=["pet_id"],
        ),
        FunctionSchema(
            name="prepare_appointment",
            description="核对宠物、项目和完整时段，返回用于口头确认的预约详情",
            properties={
                "pet_id": {"type": "integer"},
                "service_id": {"type": "integer"},
                "time": {"type": "string", "description": "ISO 8601，带时区"},
            },
            required=["pet_id", "service_id", "time"],
        ),
        FunctionSchema(
            name="book_appointment",
            description="用户在复述后明确同意才提交已核对的预约",
            properties={},
            required=[],
        ),
        FunctionSchema(
            name="confirm_repeat_booking",
            description="用户在听到同一宠物已有相同项目预约的温馨提醒后明确同意继续预约时，提交该确认并继续预约核对",
            properties={}, required=[],
        ),
    ]
)


def honorific(name: str, gender: str) -> str:
    name = name.strip()
    if not re.fullmatch(r"[\u3400-\u9fff]+", name) or gender not in {"男", "女"}:
        return ""
    compounds = ("欧阳", "司马", "上官", "诸葛", "夏侯", "皇甫", "尉迟", "公孙", "慕容", "司徒", "令狐", "宇文", "长孙")
    surname = next((s for s in compounds if name.startswith(s)), name[0])
    return surname + ("先生" if gender == "男" else "女士")


async def run_conversation(
    connection: SmallWebRTCConnection,
    settings: Settings,
    authorization: str,
    name: str,
    gender: str,
    recording: CallRecording,
):
    async with httpx.AsyncClient(
        base_url=settings.backend_url,
        headers={"Authorization": authorization},
        timeout=10,
    ) as api:
        catalog, hours, model_response = await asyncio.gather(
            api.get("/services"), api.get("/working-hours"), api.get("/voice/models")
        )
        model_response.raise_for_status()
        models = model_response.json()
        catalog.raise_for_status()
        hours.raise_for_status()
        instructions = (ROOT / "system_prompt.txt").read_text(encoding="utf-8")
        instructions += "\n门店每周营业时间（未列出的星期休息）："
        instructions += json.dumps(hours.json(), ensure_ascii=False)
        title = honorific(name, gender)
        if title:
            instructions += f"\n需要称呼当前用户时请使用“{title}”，自然地使用敬语。"
        instructions += f"\n门店当前时间：{datetime.now(LOCAL).isoformat()}\n服务目录："
        instructions += json.dumps(catalog.json(), ensure_ascii=False)
        context = LLMContext([{"role": "system", "content": instructions}], tools=TOOLS)
        aggregators = LLMContextAggregatorPair(
            context,
            user_params=LLMUserAggregatorParams(
                user_idle_timeout=IDLE_SECONDS,
                user_turn_strategies=UserTurnStrategies(
                    start=[MandarinTurnStart(min_chars=4)],
                    stop=[SpeechTimeoutUserTurnStopStrategy(user_speech_timeout=0.4)],
                )
            ),
        )
        transport = SmallWebRTCTransport(
            connection,
            TransportParams(audio_in_enabled=True, audio_out_enabled=True),
        )
        llm = CallQwenService(
            api_key=settings.dashscope_api_key.get_secret_value(),
            base_url=settings.qwen_base_url,
            settings=CallQwenService.Settings(
                model=models["llm"],
                extra={"extra_body": {"enable_thinking": False}},
            ),
        )
        flow = AppointmentFlow(api)
        announced_booking_ids = set()
        handlers = {
            "list_appointments": flow.list_appointments,
            "prepare_appointment_change": flow.prepare_appointment_change,
            "confirm_appointment_change": flow.confirm_appointment_change,
            "list_pets": flow.list_pets,
            "prepare_pet_deletion": flow.prepare_pet_deletion,
            "confirm_pet_deletion": flow.confirm_pet_deletion,
            "register_pet": flow.register_pet,
            "update_pet": flow.update_pet,
            "check_availability": flow.check_availability,
            "prepare_appointment": flow.prepare_appointment,
            "confirm_repeat_booking": flow.confirm_repeat_booking,
            "book_appointment": flow.book_appointment,
        }

        async def dispatch(params: FunctionCallParams):
            try:
                user_messages = [
                    m.get("content")
                    for m in context.get_messages()
                    if isinstance(m, dict) and m.get("role") == "user"
                ]
                latest = user_messages[-1] if user_messages else ""
                turn = len(user_messages)
                arguments = dict(params.arguments)
                if params.function_name in ("book_appointment", "prepare_appointment", "update_pet",
                                            "prepare_appointment_change", "confirm_appointment_change",
                                            "prepare_pet_deletion", "confirm_pet_deletion",
                                            "confirm_repeat_booking"):
                    arguments["turn"] = turn
                if params.function_name in ("prepare_appointment", "book_appointment", "register_pet", "update_pet",
                                            "confirm_appointment_change", "confirm_pet_deletion",
                                            "confirm_repeat_booking"):
                    arguments["utterance"] = latest if isinstance(latest, str) else ""
                if params.function_name == "update_pet":
                    arguments["changed_fields"] = [
                        key
                        for key in params.arguments
                        if key in {"name", "species", "breed", "age_years"}
                    ]
                result = await handlers[params.function_name](**arguments)
            except (TypeError, ValueError, OverflowError):
                result = {"error": "invalid_arguments"}
            except httpx.HTTPStatusError as exc:
                result = {
                    "error": "sign_in_required"
                    if exc.response.status_code == 401
                    else "service_unavailable"
                }
            except httpx.HTTPError:
                result = {"error": "service_unavailable"}
            except Exception:
                logger.exception("Voice tool failed: {}", params.function_name)
                result = {"error": "tool_execution_failed"}
            if (
                params.function_name == "book_appointment"
                and result.get("status") == "pending"
                and result.get("id")
            ):
                booking_id = result["id"]
                if booking_id in announced_booking_ids:
                    await params.result_callback(result, properties=FunctionCallResultProperties(run_llm=False))
                    return
                announced_booking_ids.add(booking_id)
                recording.booked = True
                await task.rtvi.send_server_message(
                    {
                        "type": "appointment.created",
                        "id": result["id"],
                        "status": "pending",
                    }
                )
                async def speak_receipt():
                    await speak(
                        f"{title + '，' if title else ''}您的预约已提交，预约编号是{booking_id}，"
                        "目前等待门店确认。还有什么需要我帮忙的吗？"
                    )

                await params.result_callback(
                    result,
                    properties=FunctionCallResultProperties(
                        run_llm=True, on_context_updated=speak_receipt
                    ),
                )
                return
            if params.function_name == "prepare_appointment_change" and result.get("confirmation_required"):
                item = result["appointment"]
                original = datetime.fromisoformat(item["appointment_time"]).astimezone(LOCAL)
                summary = (f"预约编号{item['id']}，{item['pet_name']}的{item['service']['name']}，"
                           f"原定香港时间{original:%Y年%m月%d日 %H:%M}。")
                if result["action"] == "cancel":
                    summary += "确定要取消这笔预约吗？请说确认取消。"
                else:
                    revised = datetime.fromisoformat(result["appointment_time"])
                    summary += f"要改到香港时间{revised:%Y年%m月%d日 %H:%M}吗？请说确认改期。"

                async def speak_change():
                    await speak(summary)

                await params.result_callback(result, properties=FunctionCallResultProperties(
                    run_llm=False, on_context_updated=speak_change))
                return
            if "updated_appointment" in result:
                await task.rtvi.send_server_message({"type": "appointment.updated"})
                updated = result["updated_appointment"]
                if updated["status"] == "cancelled":
                    outcome = f"预约编号{updated['id']}已取消。"
                else:
                    start = datetime.fromisoformat(updated["appointment_time"]).astimezone(LOCAL)
                    outcome = f"预约编号{updated['id']}已改到香港时间{start:%Y年%m月%d日 %H:%M}。"

                async def speak_change_result():
                    await speak(outcome + "还有什么需要我帮您的吗？")

                await params.result_callback(result, properties=FunctionCallResultProperties(
                    run_llm=False, on_context_updated=speak_change_result))
                return
            if params.function_name == "prepare_pet_deletion" and result.get("confirmation_required"):
                pet = result["pet"]
                details = "，".join(str(pet[k]) for k in ("name", "species", "breed") if pet.get(k))
                if pet.get("age_years") is not None:
                    details += f"，{pet['age_years']}岁"
                async def speak_delete_confirmation():
                    await speak(f"请核对要删除的宠物：{details}，登记编号{pet['id']}。"
                                "已有预约会保留。如果确定，请说确认删除。")
                await params.result_callback(result, properties=FunctionCallResultProperties(
                    run_llm=False, on_context_updated=speak_delete_confirmation))
                return
            if "deleted_pet" in result:
                await task.rtvi.send_server_message({"type": "pet.updated"})
                async def speak_deleted():
                    await speak(f"已经删除{result['deleted_pet']}的宠物登记。还有什么需要我帮您的吗？")
                await params.result_callback(result, properties=FunctionCallResultProperties(
                    run_llm=False, on_context_updated=speak_deleted))
                return
            if params.function_name in ("register_pet", "update_pet") and "pet" in result:
                await task.rtvi.send_server_message({"type": "pet.updated"})
            if params.function_name == "update_pet" and "pet" in result:
                async def speak_pet_updated():
                    await speak(f"已保存{result['pet']['name']}的宠物资料。还有什么需要我帮您的吗？")

                await params.result_callback(result, properties=FunctionCallResultProperties(
                    run_llm=False, on_context_updated=speak_pet_updated))
                return
            if params.function_name == "prepare_appointment" and result.get("repeat_confirmation_required"):
                async def speak_repeat_reminder():
                    await speak(
                        f"温馨提醒，{result['pet_name']}已经预约过{result['service']['name']}"
                        f"{result['existing_count']}次。您还要继续预约这个项目吗？"
                    )

                await params.result_callback(result, properties=FunctionCallResultProperties(
                    run_llm=False, on_context_updated=speak_repeat_reminder))
                return
            if result.get("error") == "slot_unavailable" and result.get("conflicting_appointments"):
                conflicts = result["conflicting_appointments"]
                details = "；".join(
                    f"{item['service_name']}，时长{item['duration_minutes']}分钟"
                    for item in conflicts
                )
                message = (
                    f"{result['pet_name']}这个时间段已有预约，预约项目是{details}。"
                    "同一只宠物的护理时段不能重叠，请预约其它时段。"
                )

                async def speak_slot_conflict():
                    await speak(message)

                await params.result_callback(result, properties=FunctionCallResultProperties(
                    run_llm=False, on_context_updated=speak_slot_conflict))
                return
            if params.function_name in ("prepare_appointment", "confirm_repeat_booking") and result.get(
                "confirmation_required"
            ):
                service = result["service"]
                start = datetime.fromisoformat(result["appointment_time"])
                when = f"{start.year}年{start.month}月{start.day}日 {start:%H:%M}"
                summary = (
                    f"好的，请核对一下：为{result['pet_name']}预约{service['name']}，"
                    f"时间是香港时间{when}，"
                    f"价格{service['price']}元，时长{service['duration_minutes']}分钟。"
                    "如果信息都正确，请说确认预约。"
                )

                async def speak_confirmation():
                    await speak(summary)

                await params.result_callback(
                    result,
                    properties=FunctionCallResultProperties(
                        run_llm=False,
                        on_context_updated=speak_confirmation,
                    ),
                )
                return
            if params.function_name == "update_pet" and result.get("confirmation_required"):
                async def speak_pet_update():
                    age = (
                        f"{result['age_years']}岁"
                        if result.get("age_years") is not None
                        else "年龄未填写"
                    )
                    await speak(
                        f"请核对修改后的资料：{result['name']}，{result['species']}，"
                        f"品种{result.get('breed') or '未填写'}，{age}。如果正确，请说确认修改。"
                    )

                await params.result_callback(
                    result,
                    properties=FunctionCallResultProperties(
                        run_llm=False, on_context_updated=speak_pet_update
                    ),
                )
                return
            await params.result_callback(result)

        for name in handlers:
            llm.register_function(
                name,
                dispatch,
                # Once a tool starts, an interruption must not discard its result.
                # The next user turn can then be handled with the completed result
                # already present in the conversation context.
                cancel_on_interruption=False,
            )
        stt = FunASRSTTService(
            (settings.fun_asr_api_key or settings.dashscope_api_key).get_secret_value(),
            models["stt"],
        )
        tts_service = QwenRealtimeTTSService if models["tts"] == REALTIME_TTS_MODEL else QwenTTSService
        tts = tts_service(
            settings.dashscope_api_key.get_secret_value(),
            models["tts"],
            random.choice(models["voices"]),
        )
        vad = CallVAD(vad_analyzer=SileroVADAnalyzer(
            params=VADParams(confidence=0.88, min_volume=0.75, start_secs=0.45),
        ))

        async def farewell():
            await speak(f"{title}，感谢您的来电，祝您和宠物生活愉快，再见！")
            # EndFrame drains synthesized audio through the transport before teardown.
            await task.queue_frame(EndFrame())

        async def finish_call(*, idle: bool = False):
            already_closing = vad.closing
            vad.closing = True
            if not already_closing:
                await farewell()
            if idle:
                await task.rtvi.send_server_message({"type": "call.idle-ended"})

        async def end_call(params: FunctionCallParams):
            await params.result_callback(
                {"ending": True}, properties=FunctionCallResultProperties(run_llm=False)
            )
            await finish_call()

        llm.register_function("end_call", end_call, cancel_on_interruption=False)
        audio = AudioBufferProcessor(sample_rate=SAMPLE_RATE, num_channels=1, buffer_size=SAMPLE_RATE * 2)

        @audio.event_handler("on_audio_data")
        def save_audio(_, data, sample_rate, channels):
            recording.write(data)

        task = PipelineTask(
            Pipeline(
                [
                    transport.input(),
                    vad,
                    stt,

                    aggregators.user(),
                    llm,
                    tts,
                    transport.output(),
                    audio,
                    aggregators.assistant(),
                ]
            ),
            rtvi_processor=CaptionRTVIProcessor(),
            rtvi_observer_params=RTVIObserverParams(
                bot_output_enabled=False, bot_tts_enabled=False
            ),
        )

        @task.event_handler("on_pipeline_error")
        async def pipeline_error(_, frame):
            message = str(getattr(frame, "error", ""))
            if "AllocationQuota.FreeTierOnly" in message or "Free quota exhausted" in message:
                await task.rtvi.send_server_message({
                    "type": "call.error",
                    "code": "model_quota_exhausted",
                })
                await task.cancel()

        async def speak(text: str, *, append_to_context: bool = True):
            await task.rtvi.send_server_message(
                {"type": "caption.assistant", "text": text}
            )
            await task.queue_frame(TTSSpeakFrame(text, append_to_context=append_to_context))

        consecutive_prompts = 0
        idle_generation = 0
        quiet_after = 0.0
        loop = asyncio.get_running_loop()

        @aggregators.user().event_handler("on_before_process_frame")
        async def track_activity(_, frame):
            nonlocal quiet_after, idle_generation
            if isinstance(frame, (VADUserStartedSpeakingFrame, UserSpeakingFrame, VADUserStoppedSpeakingFrame)):
                quiet_after = loop.time() + IDLE_SECONDS
            elif isinstance(frame, (BotStartedSpeakingFrame, FunctionCallsStartedFrame)):
                idle_generation += 1

        @aggregators.user().event_handler("on_user_turn_started")
        async def user_replied(_, strategy):
            nonlocal consecutive_prompts, idle_generation
            idle_generation += 1
            consecutive_prompts = 0

        @aggregators.user().event_handler("on_user_turn_idle")
        async def check_in(_):
            nonlocal consecutive_prompts
            generation = idle_generation
            while generation == idle_generation and quiet_after > loop.time():
                await asyncio.sleep(quiet_after - loop.time())
            if vad.closing or generation != idle_generation:
                return
            consecutive_prompts += 1
            if consecutive_prompts >= 3:
                recording.end()
                await finish_call(idle=True)
                return
            await speak("您还在吗？需要我继续帮您吗？", append_to_context=False)

        @task.rtvi.event_handler("on_client_ready")
        async def greet(_):
            if recording.started is None:
                recording.start()
                await audio.start_recording()
                await task.rtvi.send_server_message({
                    "type": "call.started", "id": str(recording.id),
                    "reviewAfterMs": REVIEW_AFTER_SECONDS * 1000,
                })
            await speak(f"{title}您好，想为宠物预约什么项目？")

        @transport.event_handler("on_client_disconnected")
        async def disconnect(_, connection):
            recording.end()
            await task.cancel()

        if isinstance(tts, QwenRealtimeTTSService):
            tts.prewarm()

        try:
            await PipelineRunner(handle_sigint=False).run(task)
        finally:
            recording.end()
            await audio.stop_recording()
            await audio.cleanup()
        if vad.closing:
            await connection.disconnect()


if __name__ == "__main__":
    from argparse import ArgumentParser

    import uvicorn

    from server import create_app

    parser = ArgumentParser()
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=7864)
    args = parser.parse_args()
    uvicorn.run(create_app(), host=args.host, port=args.port)
