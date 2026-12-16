import asyncio
import logging
from typing import Any

from redis.asyncio import Redis

from app.core.config import get_settings

logger = logging.getLogger(__name__)


def get_redis() -> Redis:
    settings = get_settings()
    return Redis.from_url(
        settings.redis_url,
        decode_responses=True,
        socket_connect_timeout=3,
        socket_timeout=25,
    )


async def check_redis_connection(
    *,
    timeout_seconds: float | None = None,
    redis_client: Any = None,
) -> tuple[bool, str | None]:
    settings = get_settings()
    eff_timeout = (
        timeout_seconds if timeout_seconds is not None else settings.readiness_check_timeout_seconds
    )
    own_client = redis_client is None
    client = (
        redis_client
        if redis_client is not None
        else Redis.from_url(
            settings.redis_url,
            socket_connect_timeout=eff_timeout,
            socket_timeout=eff_timeout,
        )
    )
    try:
        pong = await asyncio.wait_for(client.ping(), timeout=eff_timeout)
        return bool(pong), None
    except Exception as exc:  # pragma: no cover - integration failure path
        err_name = type(exc).__name__
        logger.warning("Redis readiness check failed", extra={"error_type": err_name})
        return False, err_name
    finally:
        if own_client:
            await client.aclose()
