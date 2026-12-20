import wave
from uuid import uuid4

from fastapi.testclient import TestClient
from pydantic import SecretStr

from app import admin
from app.main import app


def test_admin_recording_playback(tmp_path, monkeypatch):
    monkeypatch.setattr(admin.settings, "admin_password", SecretStr("test-only"))
    monkeypatch.setattr(admin.settings, "call_recordings_dir", tmp_path)
    call_id = uuid4()
    path = tmp_path / "5" / f"{call_id}.wav"
    path.parent.mkdir()
    with wave.open(str(path), "wb") as audio:
        audio.setparams((1, 2, 16000, 0, "NONE", ""))
        audio.writeframes(bytes(3200))
    url = f"/admin/recordings/5/{call_id}"
    with TestClient(app) as client:
        assert client.get(url).status_code == 401
        client.auth = (admin.settings.admin_username, "test-only")
        response = client.get(url, headers={"Range": "bytes=0-43"})
        assert response.status_code == 206
        assert response.headers["content-type"] == "audio/wav"
        assert response.content == path.read_bytes()[:44]
        assert client.get(f"/admin/recordings/6/{call_id}").status_code == 404
