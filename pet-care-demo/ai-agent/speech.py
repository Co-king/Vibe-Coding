import asyncio
import base64
import json
from time import monotonic
from urllib.parse import urlencode
from uuid import uuid4

import httpx
from loguru import logger
from pipecat.frames.frames import (
    ErrorFrame,
    InterimTranscriptionFrame,
    TranscriptionFrame,
    TTSAudioRawFrame,
)
from pipecat.services.settings import STTSettings, TTSSettings
from pipecat.services.stt_service import STTService
from pipecat.services.tts_service import TTSService
from pipecat.transcriptions.language import Language
from pipecat.utils.time import time_now_iso8601
from websockets.asyncio.client import connect
from websockets.exceptions import WebSocketException
from websockets.protocol import State

from captions import ChineseTextAggregator
from spoken_text import for_speech

ASR_URL = "wss://dashscope.aliyuncs.com/api-ws/v1/inference"
TTS_URL = "https://dashscope.aliyuncs.com/api/v1/services/aigc/multimodal-generation/generation"
REALTIME_TTS_URL = "wss://dashscope.aliyuncs.com/api-ws/v1/realtime"
REALTIME_TTS_MODEL = "qwen3-tts-flash-realtime"
ASR_FAILURES = (OSError, WebSocketException, ValueError, KeyError)


class RecognitionError(ValueError):
    def __init__(self, header):
        self.code = str(header.get("error_code") or "unknown")
        super().__init__(self.code)


class FunASRSTTService(STTService):
    def __init__(self, api_key: str, model: str = "fun-asr-realtime"):
        super().__init__(
            sample_rate=16000,
            settings=STTSettings(model=model, language=Language.ZH),
        )
        self._api_key = api_key
        self._ws = None
        self._reader = None
        self._task_id = uuid4().hex
        self._last_retry = float("-inf")
        self._last_final_text = ""
        self._last_final_at = float("-inf")
        self._finish_requested = False
        self._stopped = False

    def command(self, action, payload):
        return json.dumps(
            {
                "header": {
                    "action": action,
                    "task_id": self._task_id,
                    "streaming": "duplex",
                },
                "payload": payload,
            }
        )

    async def start(self, frame):
        await super().start(frame)
        try:
            await self._connect()
        except ASR_FAILURES as exc:
            await self._fail(exc)

    async def _connect(self):
        self._task_id = uuid4().hex
        try:
            self._ws = await connect(
                ASR_URL,
                additional_headers={"Authorization": f"Bearer {self._api_key}"},
                open_timeout=10,
                close_timeout=2,
            )
            await self._ws.send(
                self.command(
                    "run-task",
                    {
                        "task_group": "audio",
                        "task": "asr",
                        "function": "recognition",
                        "model": self._settings.model,
                        "parameters": {"format": "pcm", "sample_rate": 16000},
                        "input": {},
                    },
                )
            )
            reply = json.loads(await asyncio.wait_for(self._ws.recv(), 10))
            if reply["header"]["event"] != "task-started":
                raise RecognitionError(reply["header"])
            self._reader = asyncio.create_task(self._receive())
        except ASR_FAILURES:
            await self._close()
            raise

    async def _fail(self, exc):
        self._stopped = True
        code = exc.code if isinstance(exc, RecognitionError) else type(exc).__name__
        await self.push_error(f"Fun-ASR unavailable ({code})", fatal=True)

    async def _receive(self):
        try:
            async for message in self._ws:
                reply = json.loads(message)
                event = reply["header"]["event"]
                if event == "task-finished":
                    return
                if event == "task-failed":
                    raise RecognitionError(reply["header"])
                if event == "result-generated":
                    sentence = reply["payload"]["output"]["sentence"]
                    if sentence.get("text"):
                        text = sentence["text"].strip()
                        # FunASR streams may mark a committed utterance with either
                        # sentence_end or end_time, depending on the result event.
                        is_final = bool(
                            sentence.get("sentence_end") or sentence.get("end_time") is not None
                        )
                        now = monotonic()
                        if (
                            is_final
                            and text == self._last_final_text
                            and now - self._last_final_at < 1.5
                        ):
                            continue
                        if is_final:
                            self._last_final_text = text
                            self._last_final_at = now
                        args = (
                            text,
                            self._user_id,
                            time_now_iso8601(),
                            Language.ZH,
                        )
                        frame = (
                            TranscriptionFrame(*args, finalized=True)
                            if is_final
                            else InterimTranscriptionFrame(*args)
                        )
                        # Fun-ASR may revise a phrase in successive result events.
                        # Only commit the user turn at the sentence boundary.
                        await self.push_frame(frame)
            raise ConnectionError("Stream closed")
        except ASR_FAILURES as exc:
            code = exc.code if isinstance(exc, RecognitionError) else type(exc).__name__
            if not self._finish_requested:
                logger.warning("Fun-ASR stream interrupted ({})", code)

    async def run_stt(self, audio):
        if self._stopped or self._finish_requested:
            return
        try:
            if self._reader is None or self._reader.done():
                await self._reconnect()
            await self._ws.send(audio)
        except ASR_FAILURES as exc:
            # A send can race a socket close. Let the next audio frame reconnect.
            if (
                not isinstance(exc, (OSError, WebSocketException))
                or monotonic() - self._last_retry < 30
            ):
                await self._fail(exc)
            else:
                await self._close()
        yield None

    async def _reconnect(self):
        if monotonic() - self._last_retry < 30:
            raise ConnectionError("Recognition stream interrupted again")
        self._last_retry = monotonic()
        await self._close()
        await self._connect()

    async def _close(self):
        reader, self._reader = self._reader, None
        ws, self._ws = self._ws, None
        if reader and not reader.done():
            reader.cancel()
            await asyncio.gather(reader, return_exceptions=True)
        if ws:
            await ws.close()

    async def stop(self, frame):
        self._finish_requested = True
        try:
            if self._reader and not self._reader.done():
                await self._ws.send(self.command("finish-task", {"input": {}}))
                await asyncio.wait_for(self._reader, 3)
        except (OSError, WebSocketException):
            pass
        finally:
            await self._close()
            await super().stop(frame)

    async def cancel(self, frame):
        self._finish_requested = True
        await self._close()
        await super().cancel(frame)


class QwenTTSService(TTSService):
    def __init__(self, api_key: str, model: str, voice: str):
        super().__init__(
            sample_rate=24000,
            push_start_frame=True,
            push_stop_frames=True,
            text_aggregator=ChineseTextAggregator(),
            settings=TTSSettings(model=model, voice=voice, language="zh"),
        )
        self._http = httpx.AsyncClient(
            headers={
                "Authorization": f"Bearer {api_key}",
                "X-DashScope-SSE": "enable",
                "Accept": "text/event-stream",
            },
            timeout=httpx.Timeout(30, connect=10),
        )

    async def cleanup(self):
        await self._http.aclose()
        await super().cleanup()

    async def run_tts(self, text, context_id):
        text = for_speech(text)
        if not text:
            return
        payload = {
            "model": self._settings.model,
            "input": {
                "text": text,
                "voice": self._settings.voice,
                "language_type": "Chinese",
            },
        }
        try:
            async with self._http.stream("POST", TTS_URL, json=payload) as response:
                response.raise_for_status()
                tail = b""
                has_audio = False
                async for line in response.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    event = json.loads(line[5:])
                    if event.get("code"):
                        yield ErrorFrame(error=f"Qwen TTS: {event['code']}")
                        return
                    output = event["output"]
                    chunk = (output.get("audio") or {}).get("data")
                    if chunk:
                        pcm = tail + base64.b64decode(chunk, validate=True)
                        size = len(pcm) - len(pcm) % 2
                        tail = pcm[size:]
                        if size:
                            has_audio = True
                            yield TTSAudioRawFrame(
                                pcm[:size], 24000, 1, context_id=context_id
                            )
                    if output.get("finish_reason") == "stop":
                        if tail or not has_audio:
                            raise ValueError("Incomplete PCM audio")
                        return
                yield ErrorFrame(error="Qwen TTS stream ended before completion")
        except httpx.HTTPStatusError as exc:
            yield ErrorFrame(error=f"Qwen TTS HTTP {exc.response.status_code}")
        except (httpx.HTTPError, ValueError, KeyError) as exc:
            yield ErrorFrame(error=f"Qwen TTS stream failed ({type(exc).__name__})")


class QwenRealtimeTTSService(TTSService):
    def __init__(self, api_key: str, model: str, voice: str):
        super().__init__(
            sample_rate=24000,
            push_start_frame=True,
            push_stop_frames=True,
            text_aggregator=ChineseTextAggregator(),
            settings=TTSSettings(model=model, voice=voice, language="zh"),
        )
        self._api_key = api_key
        self._ws = None
        self._warmup = None

    async def _send(self, ws, event_type, **fields):
        await ws.send(json.dumps({"event_id": uuid4().hex, "type": event_type, **fields}))

    async def _receive(self, ws, timeout):
        event = json.loads(await asyncio.wait_for(ws.recv(), timeout))
        if event["type"] == "error":
            raise ValueError("Qwen realtime TTS rejected the request")
        return event

    async def _open_session(self):
        query = urlencode({"model": self._settings.model})
        ws = await connect(
            f"{REALTIME_TTS_URL}?{query}",
            additional_headers={"Authorization": f"Bearer {self._api_key}"},
            open_timeout=10,
            close_timeout=2,
        )
        try:
            if (await self._receive(ws, 10))["type"] != "session.created":
                raise ValueError("Qwen realtime TTS session was not created")
            await self._send(
                ws,
                "session.update",
                session={
                    "voice": self._settings.voice,
                    "mode": "commit",
                    "language_type": "Chinese",
                    "response_format": "pcm",
                    "sample_rate": 24000,
                },
            )
            if (await self._receive(ws, 10))["type"] != "session.updated":
                raise ValueError("Qwen realtime TTS session was not configured")
        except BaseException:
            await ws.close()
            raise
        self._ws = ws
        return ws

    def prewarm(self):
        if self._warmup is None:
            self._warmup = asyncio.create_task(self._prewarm())

    async def _prewarm(self):
        started = monotonic()
        try:
            await self._open_session()
            logger.debug("Realtime TTS prewarm completed in {:.2f}s", monotonic() - started)
        except (OSError, WebSocketException, ValueError, KeyError) as exc:
            logger.warning("Realtime TTS prewarm failed ({}), retrying on first speech", type(exc).__name__)

    async def _close_session(self):
        warmup, self._warmup = self._warmup, None
        if warmup is not None and not warmup.done():
            warmup.cancel()
            await asyncio.gather(warmup, return_exceptions=True)
        ws, self._ws = self._ws, None
        if ws is not None:
            await ws.close()

    async def on_audio_context_interrupted(self, context_id: str):
        await self._close_session()

    async def cancel(self, frame):
        await self._close_session()
        await super().cancel(frame)

    async def cleanup(self):
        await self._close_session()
        await super().cleanup()

    async def run_tts(self, text, context_id):
        text = for_speech(text)
        if not text:
            return
        ws = None
        completed = False
        try:
            if self._warmup is not None:
                await self._warmup
            ws = self._ws
            if ws is None or ws.state is not State.OPEN:
                ws = await self._open_session()
            await self._send(ws, "input_text_buffer.append", text=text)
            await self._send(ws, "input_text_buffer.commit")
            tail = b""
            has_audio = False
            while True:
                event = await self._receive(ws, 30)
                if event["type"] == "response.audio.delta":
                    pcm = tail + base64.b64decode(event["delta"], validate=True)
                    size = len(pcm) - len(pcm) % 2
                    tail = pcm[size:]
                    if size:
                        has_audio = True
                        yield TTSAudioRawFrame(pcm[:size], 24000, 1, context_id=context_id)
                elif event["type"] == "response.done":
                    if event["response"]["status"] != "completed" or tail or not has_audio:
                        raise ValueError("Incomplete realtime TTS response")
                    completed = True
                    return
                elif event["type"] == "session.finished":
                    raise ValueError("Qwen realtime TTS session ended before completion")
        except (OSError, WebSocketException, ValueError, KeyError) as exc:
            yield ErrorFrame(error=f"Qwen realtime TTS failed ({type(exc).__name__})")
        finally:
            if not completed and self._ws is ws:
                await self._close_session()
