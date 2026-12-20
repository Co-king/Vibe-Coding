import secrets
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jose import JWTError, jwt
from passlib.context import CryptContext

from app.config import Settings

settings = Settings()
# Local demo sessions expire when a process without a configured key restarts.
secret = (
    settings.jwt_secret_key.get_secret_value()
    if settings.jwt_secret_key
    else secrets.token_urlsafe(48)
)
passwords = CryptContext(schemes=["bcrypt"])
bearer = HTTPBearer(auto_error=False)
COOKIE = "pet_care_session"
SESSION_SECONDS = 12 * 60 * 60


def issue_token(user_id: int, scope: str, seconds: int) -> str:
    return jwt.encode(
        {
            "sub": str(user_id),
            "scope": scope,
            "exp": datetime.now(UTC) + timedelta(seconds=seconds),
        },
        secret,
        algorithm="HS256",
    )


def get_identity(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> tuple[int, str]:
    token = credentials.credentials if credentials else request.cookies.get(COOKIE)
    if token:
        try:
            claims: dict[str, Any] = jwt.decode(
                token, secret, algorithms=["HS256"], options={"require_exp": True}
            )
            scope = claims["scope"]
            expected_scope = "voice" if credentials else "session"
            if scope == expected_scope:
                return int(claims["sub"]), expected_scope
        except (JWTError, ValueError, TypeError, KeyError):
            pass
    raise HTTPException(401, "Please sign in")


Identity = Annotated[tuple[int, str], Depends(get_identity)]
