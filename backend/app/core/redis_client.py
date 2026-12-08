from redis.asyncio import Redis

from app.core.config import get_settings


def get_redis() -> Redis:
    settings = get_settings()
    return Redis.from_url(
        settings.redis_url,
        decode_responses=True,
        socket_connect_timeout=3,
        socket_timeout=25,
    )


async def check_redis_connection() -> tuple[bool, str | None]:
    settings = get_settings()
    client = Redis.from_url(settings.redis_url, socket_connect_timeout=2, socket_timeout=2)
    try:
        pong = await client.ping()
        return bool(pong), None
    except Exception as exc:  # pragma: no cover - integration failure path
        return False, type(exc).__name__
    finally:
        await client.aclose()
