import wave
from pathlib import Path
from tempfile import NamedTemporaryFile
from time import monotonic
from typing import Any
from uuid import uuid4

REVIEW_AFTER_SECONDS = 120
SAMPLE_RATE = 16000


class CallRecording:
    def __init__(
        self, directory: Path, user_id: int, s3_client: Any | None = None, bucket: str | None = None
    ):
        self.id = uuid4()
        self.user_id = user_id
        self.path = directory / str(user_id) / f"{self.id}.wav"
        self.s3_client = s3_client
        self.bucket = bucket
        self.booked = False
        self.started: float | None = None
        self.ended: float | None = None
        self._file = None
        self._wav = None

    def start(self):
        if self.started is None:
            self.started = monotonic()

    def end(self):
        if self.ended is None:
            self.ended = monotonic()

    @property
    def eligible(self) -> bool:
        end = self.ended if self.ended is not None else monotonic()
        return self.booked or (self.started is not None and end - self.started > REVIEW_AFTER_SECONDS)

    def write(self, data: bytes):
        if not data:
            return
        if self._wav is None:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self._file = NamedTemporaryFile(dir=self.path.parent, suffix=".part", delete=False)
            self._wav = wave.open(self._file, "wb")
            self._wav.setparams((1, 2, SAMPLE_RATE, 0, "NONE", ""))
        self._wav.writeframesraw(data)

    def finish(self):
        self.end()
        if self._file is None:
            return
        pending = Path(self._file.name)
        try:
            try:
                self._wav.close()
            finally:
                self._file.close()
            if self.eligible:
                pending.replace(self.path)
                if self.s3_client is not None and self.bucket:
                    self.s3_client.upload_file(str(self.path), self.bucket, self.object_key)
        finally:
            pending.unlink(missing_ok=True)

    @property
    def object_key(self) -> str:
        return f"recordings/{self.user_id}/{self.id}.wav"
