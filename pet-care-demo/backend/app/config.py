from pathlib import Path

from pydantic import SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=Path(__file__).resolve().parents[1] / ".env",
        env_file_encoding="utf-8",
        env_ignore_empty=True,
        hide_input_in_errors=True,
        extra="ignore",
    )
    admin_username: str = "admin"
    call_recordings_dir: Path = Path(__file__).resolve().parents[2] / ".call-recordings"
    admin_password: SecretStr | None = None
    database_url: SecretStr
    jwt_secret_key: SecretStr | None = None
    redis_url: str = "redis://127.0.0.1:6379/0"
    s3_endpoint_url: str = "http://127.0.0.1:9000"
    s3_access_key_id: SecretStr | None = None
    s3_secret_access_key: SecretStr | None = None
    s3_bucket: str = "pet-care-recordings"

    @field_validator("database_url")
    @classmethod
    def require_aiomysql(cls, value: SecretStr) -> SecretStr:
        if make_url(value.get_secret_value()).drivername != "mysql+aiomysql":
            raise ValueError("DATABASE_URL must use mysql+aiomysql")
        return value
