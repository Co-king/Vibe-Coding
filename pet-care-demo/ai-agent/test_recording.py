import wave
from unittest.mock import patch

import pytest

from recording import SAMPLE_RATE, CallRecording


@pytest.mark.parametrize(("seconds", "booked", "keep"), [
    (1, True, True), (119, False, False), (120, False, False), (120.001, False, True),
])
def test_call_recording(tmp_path, seconds, booked, keep):
    call = CallRecording(tmp_path, 7)
    with patch("recording.monotonic", return_value=60):
        call.start()
    call.write(b"\x01\x00" * 100)
    call.booked = booked
    with patch("recording.monotonic", return_value=60 + seconds):
        call.end()
    call.write(b"\x02\x00" * 100)
    assert call.eligible is keep
    call.finish()
    assert call.path.exists() is keep
    assert not list(tmp_path.rglob("*.part"))
    if keep:
        with wave.open(str(call.path)) as audio:
            assert audio.getframerate() == SAMPLE_RATE
            assert audio.readframes(200) == b"\x01\x00" * 100 + b"\x02\x00" * 100


def test_eligible_call_uploads_recording_to_s3(tmp_path):
    class S3:
        uploaded = None

        def upload_file(self, filename, bucket, key):
            self.uploaded = (filename, bucket, key)

    s3 = S3()
    call = CallRecording(tmp_path, 7, s3, "pet-care-recordings")
    call.write(b"\x01\x00" * 100)
    call.booked = True
    call.finish()

    assert s3.uploaded == (str(call.path), "pet-care-recordings", call.object_key)
