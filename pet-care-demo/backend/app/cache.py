import json
from typing import Any

from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.config import Settings

settings = Settings()
redis = Redis.from_url(
    settings.redis_url,
    decode_responses=True,
    socket_connect_timeout=0.25,
    socket_timeout=0.5,
)


async def get_json(key: str) -> Any | None:
    try:
        value = await redis.get(key)
    except RedisError:
        return None
    if value is None:
        return None
    try:
        return json.loads(value)
    except json.JSONDecodeError:
        try:
            await redis.delete(key)
        except RedisError:
            pass
        return None


async def set_json(key: str, value: Any, ttl: int = 60) -> None:
    try:
        await redis.set(key, json.dumps(value, ensure_ascii=False), ex=ttl)
    except RedisError:
        pass


async def close() -> None:
    await redis.aclose()
