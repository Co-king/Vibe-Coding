from pathlib import Path

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(ROOT / ".env", ROOT.parent / "backend" / ".env"),
        env_file_encoding="utf-8",
        env_ignore_empty=True,
        extra="ignore",
        hide_input_in_errors=True,
    )
    backend_url: str = "http://127.0.0.1:8001"
    call_recordings_dir: Path = ROOT.parent / ".call-recordings"
    dashscope_api_key: SecretStr
    qwen_base_url: str
    fun_asr_api_key: SecretStr | None = None
    s3_endpoint_url: str = "http://127.0.0.1:9000"
    s3_access_key_id: SecretStr | None = None
    s3_secret_access_key: SecretStr | None = None
    s3_bucket: str = "pet-care-recordings"
