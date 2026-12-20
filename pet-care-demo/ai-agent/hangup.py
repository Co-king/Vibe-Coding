from pipecat.frames.frames import InputAudioRawFrame
from pipecat.processors.audio.vad_processor import VADProcessor


class CallVAD(VADProcessor):
    closing = False

    async def process_frame(self, frame, direction):
        if self.closing and isinstance(frame, InputAudioRawFrame):
            return
        await super().process_frame(frame, direction)
