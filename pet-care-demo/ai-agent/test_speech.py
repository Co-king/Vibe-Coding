import asyncio
import json
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest
from pipecat.frames.frames import (
    ErrorFrame,
    InterimTranscriptionFrame,
    TranscriptionFrame,
)
from websockets.protocol import State

from captions import ChineseTextAggregator
from spoken_text import for_speech
from speech import REALTIME_TTS_MODEL, FunASRSTTService, QwenRealtimeTTSService, QwenTTSService


@pytest.mark.parametrize(("raw", "spoken"), [
    ("- **洗护**：￥128.50元。", "洗护：128.50元。"),
    ("预约日期是2027-01-03，10:00–11:30。", "预约日期是2027年1月3日，10点整到11点30分。"),
    ("优惠5%，编号0017。", "优惠百分之5，编号0017。"),
    ("---✨", ""),
])
def test_spoken_booking_notation(raw, spoken):
    assert for_speech(raw) == spoken


@pytest.mark.parametrize("final_marker", ["sentence_end", "end_time"])
async def test_recognition_frames(final_marker):
    stt = FunASRSTTService("test")
    ws = MagicMock()
    messages = [
        {
            "header": {"event": "result-generated"},
            "payload": {"output": {"sentence": {"text": "预约", final_marker: end}}},
        }
        for end in ((False, True) if final_marker == "sentence_end" else (None, 800))
    ]
    messages.append({"header": {"event": "task-finished"}})
    messages.insert(-1, messages[-2])
    ws.__aiter__.return_value = [json.dumps(msg) for msg in messages]
    stt._ws = ws
    stt.push_frame = AsyncMock()
    await stt._receive()
    interim, final = [call.args[0] for call in stt.push_frame.await_args_list]
    assert isinstance(interim, InterimTranscriptionFrame)
    assert isinstance(final, TranscriptionFrame) and final.finalized
    assert len(stt.push_frame.await_args_list) == 2


async def test_mandarin_reply_streams_complete_sentences_before_flush():
    aggregator = ChineseTextAggregator()
    assert [part.text async for part in aggregator.aggregate("价格是128.")] == []
    assert [
        part.text async for part in aggregator.aggregate("50元。请问您想预约哪天")
    ] == ["价格是128.50元。"]
    assert (await aggregator.flush()).text == "请问您想预约哪天"
    await aggregator.handle_interruption()
    assert await aggregator.flush() is None


async def test_recognition_reopens_once_after_stream_ends():
    stt = FunASRSTTService("test")
    stt.push_error = AsyncMock()
    old_socket = AsyncMock()
    stt._ws = old_socket
    stt._reader = asyncio.get_running_loop().create_future()
    stt._reader.set_result(None)
    new_socket = AsyncMock()
    running_reader = asyncio.get_running_loop().create_future()

    async def open_stream():
        stt._ws = new_socket
        stt._reader = running_reader

    stt._connect = AsyncMock(side_effect=open_stream)
    assert [frame async for frame in stt.run_stt(b"pcm")] == [None]
    old_socket.close.assert_awaited_once()
    new_socket.send.assert_awaited_once_with(b"pcm")
    stt.push_error.assert_not_awaited()

    running_reader.set_result(None)
    assert [frame async for frame in stt.run_stt(b"pcm")] == [None]
    stt._connect.assert_awaited_once()
    assert stt.push_error.await_args.kwargs["fatal"] is True
    await stt._close()


@pytest.mark.parametrize("complete", [True, False])
async def test_qwen_audio_stream(complete):
    service = QwenTTSService("test-key", "qwen3-tts-flash", "Cherry")
    headers = service._http.headers
    await service._http.aclose()

    def mock(request):
        assert request.headers["Authorization"] == "Bearer test-key"
        assert request.headers["X-DashScope-SSE"] == "enable"
        assert json.loads(request.content)["input"]["voice"] == "Cherry"
        outputs = [{"audio": {"data": "AQ=="}}, {"audio": {"data": "Ag=="}}]
        if complete:
            outputs.append({"finish_reason": "stop"})
        body = "".join(
            "data: " + json.dumps({"output": item}) + "\n\n" for item in outputs
        )
        return httpx.Response(200, text=body)

    async with httpx.AsyncClient(
        headers=headers, transport=httpx.MockTransport(mock)
    ) as client:
        service._http = client
        frames = [frame async for frame in service.run_tts("你好", "turn")]
    assert frames[0].audio == bytes([1, 2])
    assert frames[0].context_id == "turn"
    assert len(frames) == (1 if complete else 2)
    if not complete:
        assert isinstance(frames[-1], ErrorFrame)


async def test_qwen_realtime_reuses_session_until_interrupted(monkeypatch):
    first_frames = [
        {"type": "session.created"},
        {"type": "session.updated"},
        {"type": "response.audio.delta", "delta": "AQ=="},
        {"type": "response.audio.delta", "delta": "Ag=="},
        {"type": "response.done", "response": {"status": "completed"}},
    ]
    next_frames = first_frames[2:]
    ws = AsyncMock(state=State.OPEN)
    ws.recv.side_effect = [json.dumps(event) for event in first_frames + next_frames]
    fresh_ws = AsyncMock(state=State.OPEN)
    fresh_ws.recv.side_effect = [json.dumps(event) for event in first_frames]
    connect = AsyncMock(side_effect=[ws, fresh_ws])
    monkeypatch.setattr("speech.connect", connect)
    service = QwenRealtimeTTSService("test-key", REALTIME_TTS_MODEL, "Maia")

    service.prewarm()
    await asyncio.sleep(0)
    connect.assert_awaited_once()
    for context in ("first", "second"):
        frames = [frame async for frame in service.run_tts("你好", context)]
        assert [(frame.audio, frame.context_id) for frame in frames] == [(b"\x01\x02", context)]

    connect.assert_awaited_once()
    assert connect.await_args.args[0].endswith(f"?model={REALTIME_TTS_MODEL}")
    assert connect.await_args.kwargs["additional_headers"]["Authorization"] == "Bearer test-key"
    events = [json.loads(call.args[0]) for call in ws.send.await_args_list]
    assert [event["type"] for event in events] == [
        "session.update",
        "input_text_buffer.append",
        "input_text_buffer.commit",
        "input_text_buffer.append",
        "input_text_buffer.commit",
    ]
    assert events[0]["session"]["voice"] == "Maia"
    assert events[1]["text"] == "你好"

    await service.on_audio_context_interrupted(context_id="second")
    ws.close.assert_awaited_once()
    assert [frame.audio async for frame in service.run_tts("你好", "third")] == [b"\x01\x02"]
    assert connect.await_count == 2
    await service.cleanup()
    fresh_ws.close.assert_awaited_once()


async def test_qwen_realtime_closes_inflight_session_on_cancellation(monkeypatch):
    receiving = asyncio.Event()
    ws = AsyncMock(state=State.OPEN)
    replies = iter(["session.created", "session.updated"])

    async def receive():
        event_type = next(replies, None)
        if event_type is None:
            receiving.set()
            await asyncio.Future()
        return json.dumps({"type": event_type})

    ws.recv.side_effect = receive
    monkeypatch.setattr("speech.connect", AsyncMock(return_value=ws))
    service = QwenRealtimeTTSService("test-key", REALTIME_TTS_MODEL, "Cherry")
    stream = service.run_tts("你好", "turn")
    task = asyncio.create_task(anext(stream))
    await asyncio.wait_for(receiving.wait(), timeout=1)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    ws.close.assert_awaited_once()
