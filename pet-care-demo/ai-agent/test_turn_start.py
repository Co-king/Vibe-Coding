from unittest.mock import AsyncMock

import pytest
from pipecat.frames.frames import (
    BotStartedSpeakingFrame, BotStoppedSpeakingFrame, InterimTranscriptionFrame,
    TranscriptionFrame, VADUserStartedSpeakingFrame,
)

from turn_start import MandarinTurnStart


def test_default_min_chars():
    # bot.py relies on the default gate; keep it in sync with the call site.
    assert MandarinTurnStart().min_chars == 4


@pytest.mark.asyncio
@pytest.mark.parametrize(("events", "starts", "min_chars"), [
    # min_chars=1 keeps the historical "any word may interrupt" behaviour.
    (["noise", "嗯……", "!呃。"], [], 1),
    (["嗯", "嗯，等等"], [1], 1),
    (["先别挂"], [0], 1),
    (["嗯", "嗯，我想", "quiet", "我想改时间"], [1], 1),
    (["洗澡"], [0], 1),
    (["!好"], [0], 1),
    (["预约", "quiet", "预约", "!嗯"], [0, 3], 1),
    # min_chars=4 is what bot.py uses: short replies must not barge in.
    (["嗯", "嗯，好", "改期"], [], 4),
    (["好的", "嗯对", "行"], [], 4),
    (["!好的"], [], 4),
    (["我想改期"], [0], 4),
    (["!嗯", "!我想改时间"], [1], 4),
    (["先别挂", "我要改期"], [0, 1], 4),
    # Explicit stop words bypass the length gate.
    (["等一下"], [0], 4),
    (["停停停"], [0], 4),
    (["嗯，别念了"], [0], 4),
    (["嗯，等一下", "!停"], [0, 1], 4),
    (["别挂"], [0], 4),
    (["嗯，先别挂"], [0], 4),
    (["先停"], [], 4),
])
async def test_playback_interruption(events, starts, min_chars):
    strategy = MandarinTurnStart(min_chars=min_chars)
    strategy.trigger_user_turn_started = AsyncMock()
    await strategy.process_frame(BotStartedSpeakingFrame())
    for index, event in enumerate(events):
        if event == "noise":
            frame = VADUserStartedSpeakingFrame()
        elif event == "quiet":
            frame = BotStoppedSpeakingFrame()
        elif event.startswith("!"):
            frame = TranscriptionFrame(event[1:], "user", "")
        else:
            frame = InterimTranscriptionFrame(event, "user", "")
        await strategy.process_frame(frame)
        assert strategy.trigger_user_turn_started.await_count == int(index in starts)
        strategy.trigger_user_turn_started.reset_mock()
