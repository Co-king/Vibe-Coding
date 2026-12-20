import re

from loguru import logger
from pipecat.frames.frames import (
    BotStartedSpeakingFrame, BotStoppedSpeakingFrame, InterimTranscriptionFrame,
    TranscriptionFrame,
)
from pipecat.turns.types import ProcessFrameResult
from pipecat.turns.user_start.base_user_turn_start_strategy import BaseUserTurnStartStrategy


class MandarinTurnStart(BaseUserTurnStartStrategy):
    def __init__(self, min_chars: int = 4):
        super().__init__()
        # Playback interruption gate: how many effective characters the user must
        # say before the bot's speech may be interrupted.
        self.min_chars = min_chars
        self.bot_speaking = False

    async def process_frame(self, frame):
        if isinstance(frame, (BotStartedSpeakingFrame, BotStoppedSpeakingFrame)):
            self.bot_speaking = isinstance(frame, BotStartedSpeakingFrame)
        elif isinstance(frame, (InterimTranscriptionFrame, TranscriptionFrame)):
            final = isinstance(frame, TranscriptionFrame)
            text = re.sub(r"[\W_]+", "", frame.text).lstrip("嗯呃额啊唔哦噢")
            if not self.bot_speaking:
                start = final
            else:
                # While the bot is speaking, a short "嗯"/"对" or leaked echo must
                # not barge in; require min_chars effective characters, except for
                # explicit stop words that must always cut the playback.
                urgent = text in {
                    "停", "停停", "停停停", "等等", "等一下", "别念了", "别挂", "先别挂",
                }
                start = urgent or len(text) >= self.min_chars
                logger.debug(
                    f"{self}: playback gate {text!r} {len(text)}/{self.min_chars} "
                    f"urgent={urgent} -> {start}"
                )
                if final and not start:
                    # The user aggregator buffers final text before calling this strategy.
                    await self.trigger_reset_aggregation()
            if start:
                await self.trigger_user_turn_started()
                return ProcessFrameResult.STOP
        return ProcessFrameResult.CONTINUE
