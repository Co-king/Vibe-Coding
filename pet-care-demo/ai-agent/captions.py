import re
from collections.abc import AsyncIterator

from pipecat.frames.frames import LLMTextFrame
from pipecat.processors.frameworks.rtvi import RTVIObserver, RTVIProcessor, models
from pipecat.utils.text.base_text_aggregator import Aggregation, BaseTextAggregator

SENTENCE_END = re.compile(r"[。！？!?；;\n]+|\.(?=\s)")


class ChineseTextAggregator(BaseTextAggregator):
    """Split streamed Mandarin text for TTS without runtime tokenizer data."""

    def __init__(self):
        super().__init__()
        self._text = ""

    @property
    def text(self) -> Aggregation:
        return Aggregation(self._text, self.aggregation_type)

    async def aggregate(self, text: str) -> AsyncIterator[Aggregation]:
        self._text += text
        while match := SENTENCE_END.search(self._text):
            part = self._text[: match.end()].strip()
            self._text = self._text[match.end() :]
            if part:
                yield Aggregation(part, self.aggregation_type)

    async def flush(self) -> Aggregation | None:
        text = self._text.strip()
        await self.reset()
        return Aggregation(text, self.aggregation_type) if text else None

    async def handle_interruption(self):
        await self.reset()

    async def reset(self):
        self._text = ""


class StreamingCaptionObserver(RTVIObserver):
    async def _handle_llm_text_frame(self, frame: LLMTextFrame):
        # The default observer also builds legacy sentence-level captions with NLTK.
        await self.send_rtvi_message(
            models.BotLLMTextMessage(
                data=models.TextMessageData(text=frame.text),
            )
        )


class CaptionRTVIProcessor(RTVIProcessor):
    def create_rtvi_observer(self, *, params=None, **kwargs):
        return StreamingCaptionObserver(self, params=params, **kwargs)
