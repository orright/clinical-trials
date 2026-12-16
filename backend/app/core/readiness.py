import asyncio
import copy
import logging
import time
from pathlib import Path
from typing import Any
from weakref import WeakKeyDictionary

from redis.asyncio import Redis

from app.core.config import get_settings
from app.core.database import check_db_connection, engine
from app.core.redis_client import check_redis_connection
from app.ingestion.storage import check_storage_connection

logger = logging.getLogger(__name__)

WORKER_HEARTBEAT_KEY = "cra:worker:heartbeats"
ARQ_QUEUE_KEY = "arq:queue"

_readiness_locks: WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Lock] = WeakKeyDictionary()
_readiness_cache_expires_at: float = 0.0
_readiness_cache_value: tuple[bool, dict[str, Any]] | None = None


def _get_readiness_lock() -> asyncio.Lock:
    loop = asyncio.get_running_loop()
    lock = _readiness_locks.get(loop)
    if lock is None:
        lock = asyncio.Lock()
        _readiness_locks[loop] = lock
    return lock


def reset_readiness_cache() -> None:
    """Clear the cached readiness snapshot (primarily for tests)."""
    global _readiness_cache_expires_at, _readiness_cache_value
    _readiness_cache_expires_at = 0.0
    _readiness_cache_value = None


def _create_redis_client(*, timeout_seconds: float | None = None) -> Any:
    settings = get_settings()
    eff_timeout = (
        timeout_seconds if timeout_seconds is not None else settings.readiness_check_timeout_seconds
    )
    return Redis.from_url(
        settings.redis_url,
        decode_responses=True,
        socket_connect_timeout=eff_timeout,
        socket_timeout=eff_timeout,
    )


async def record_worker_heartbeat(
    worker_id: str,
    *,
    redis_client: Any = None,
    now: float | None = None,
    ttl_seconds: float | None = None,
) -> None:
    """Record or refresh an ARQ worker's heartbeat timestamp in Redis."""
    settings = get_settings()
    ttl = ttl_seconds if ttl_seconds is not None else settings.worker_heartbeat_ttl_seconds
    ts = now if now is not None else time.time()
    own_client = redis_client is None
    client = redis_client if redis_client is not None else _create_redis_client()
    try:
        await client.zadd(WORKER_HEARTBEAT_KEY, {worker_id: ts})
        await client.zremrangebyscore(WORKER_HEARTBEAT_KEY, "-inf", ts - ttl)
        await client.expire(WORKER_HEARTBEAT_KEY, max(int(ttl * 2), 60))
    finally:
        if own_client:
            await client.aclose()


async def remove_worker_heartbeat(
    worker_id: str,
    *,
    redis_client: Any = None,
) -> None:
    """Remove an ARQ worker's heartbeat member on graceful shutdown."""
    own_client = redis_client is None
    client = redis_client if redis_client is not None else _create_redis_client()
    try:
        await client.zrem(WORKER_HEARTBEAT_KEY, worker_id)
    finally:
        if own_client:
            await client.aclose()


async def check_worker_heartbeat(
    *,
    redis_client: Any = None,
    now: float | None = None,
    ttl_seconds: float | None = None,
    timeout_seconds: float | None = None,
    expected_worker_id: str | None = None,
) -> dict[str, Any]:
    """Read live worker heartbeats from Redis and report freshness."""
    settings = get_settings()
    ttl = ttl_seconds if ttl_seconds is not None else settings.worker_heartbeat_ttl_seconds
    eff_timeout = (
        timeout_seconds if timeout_seconds is not None else settings.readiness_check_timeout_seconds
    )
    ts = now if now is not None else time.time()
    own_client = redis_client is None
    client = (
        redis_client
        if redis_client is not None
        else _create_redis_client(timeout_seconds=eff_timeout)
    )
    try:
        entries = await asyncio.wait_for(
            client.zrangebyscore(WORKER_HEARTBEAT_KEY, ts - ttl, "+inf", withscores=True),
            timeout=eff_timeout,
        )
        if expected_worker_id:
            entries = [(m, s) for m, s in entries if str(m) == expected_worker_id]
        if not entries:
            return {
                "ok": False,
                "alive_workers": 0,
                "last_heartbeat_age_seconds": None,
                "error": "WorkerHeartbeatMissing",
            }
        newest_ts = max(float(score) for _, score in entries)
        age = round(max(0.0, ts - newest_ts), 2)
        return {
            "ok": True,
            "alive_workers": len(entries),
            "last_heartbeat_age_seconds": age,
            "error": None,
        }
    except Exception as exc:
        err_name = type(exc).__name__
        logger.warning("Worker heartbeat readiness check failed", extra={"error_type": err_name})
        return {
            "ok": False,
            "alive_workers": 0,
            "last_heartbeat_age_seconds": None,
            "error": err_name,
        }
    finally:
        if own_client:
            await client.aclose()


async def check_queue_depth(
    *,
    redis_client: Any = None,
    queue_name: str = ARQ_QUEUE_KEY,
    max_depth: int | None = None,
    timeout_seconds: float | None = None,
) -> dict[str, Any]:
    """Inspect ARQ pending queue depth in Redis and enforce backlog ceiling."""
    settings = get_settings()
    eff_max = max_depth if max_depth is not None else settings.readiness_queue_max_depth
    eff_timeout = (
        timeout_seconds if timeout_seconds is not None else settings.readiness_check_timeout_seconds
    )
    own_client = redis_client is None
    client = (
        redis_client
        if redis_client is not None
        else _create_redis_client(timeout_seconds=eff_timeout)
    )
    try:
        depth = int(await asyncio.wait_for(client.zcard(queue_name), timeout=eff_timeout))
        if eff_max > 0 and depth > eff_max:
            logger.warning(
                "ARQ queue backlog exceeded readiness threshold",
                extra={"queue_name": queue_name, "depth": depth, "max_depth": eff_max},
            )
            return {
                "ok": False,
                "queue_name": queue_name,
                "depth": depth,
                "max_depth": eff_max,
                "error": "QueueBacklogExceeded",
            }
        return {
            "ok": True,
            "queue_name": queue_name,
            "depth": depth,
            "max_depth": eff_max,
            "error": None,
        }
    except Exception as exc:
        err_name = type(exc).__name__
        logger.warning("Queue depth readiness check failed", extra={"error_type": err_name})
        return {
            "ok": False,
            "queue_name": queue_name,
            "depth": None,
            "max_depth": eff_max,
            "error": err_name,
        }
    finally:
        if own_client:
            await client.aclose()


async def _run_readiness_probes() -> tuple[bool, dict[str, Any]]:
    settings = get_settings()
    timeout = settings.readiness_check_timeout_seconds
    shared_redis = _create_redis_client(timeout_seconds=timeout)
    try:
        (
            (db_ok, db_err),
            (redis_ok, redis_err),
            (storage_ok, storage_err),
            worker_status,
            queue_status,
        ) = await asyncio.gather(
            check_db_connection(timeout_seconds=timeout),
            check_redis_connection(timeout_seconds=timeout, redis_client=shared_redis),
            check_storage_connection(timeout_seconds=timeout),
            check_worker_heartbeat(timeout_seconds=timeout, redis_client=shared_redis),
            check_queue_depth(timeout_seconds=timeout, redis_client=shared_redis),
        )
    finally:
        await shared_redis.aclose()

    dependencies: dict[str, dict[str, Any]] = {
        "postgres": {"ok": db_ok, "error": db_err},
        "redis": {"ok": redis_ok, "error": redis_err},
        "storage": {
            "ok": storage_ok,
            "provider": "cos" if settings.use_tencent_cos else "s3",
            "error": storage_err,
        },
        "worker": worker_status,
        "queue": queue_status,
    }
    failed_dependencies = [name for name, info in dependencies.items() if not info.get("ok")]
    all_ok = len(failed_dependencies) == 0

    payload: dict[str, Any] = {
        "status": "ready" if all_ok else "degraded",
        "failed_dependencies": failed_dependencies,
        "dependencies": dependencies,
    }
    return all_ok, payload


async def evaluate_readiness(*, use_cache: bool = True) -> tuple[bool, dict[str, Any]]:
    """Concurrently probe dependencies with short-TTL cache + singleflight coalescing."""
    global _readiness_cache_expires_at, _readiness_cache_value
    settings = get_settings()
    ttl = max(0.0, float(settings.readiness_cache_ttl_seconds))

    now_mono = time.monotonic()
    if (
        use_cache
        and ttl > 0
        and _readiness_cache_value is not None
        and now_mono < _readiness_cache_expires_at
    ):
        cached_ok, cached_payload = _readiness_cache_value
        return cached_ok, copy.deepcopy(cached_payload)

    async with _get_readiness_lock():
        now_mono = time.monotonic()
        if (
            use_cache
            and ttl > 0
            and _readiness_cache_value is not None
            and now_mono < _readiness_cache_expires_at
        ):
            cached_ok, cached_payload = _readiness_cache_value
            return cached_ok, copy.deepcopy(cached_payload)

        result = await _run_readiness_probes()
        if ttl > 0:
            _readiness_cache_value = result
            _readiness_cache_expires_at = time.monotonic() + ttl
        return result[0], copy.deepcopy(result[1])


async def check_local_worker_readiness(
    *,
    worker_id_file: str | None = None,
    redis_client: Any = None,
    now: float | None = None,
    ttl_seconds: float | None = None,
    timeout_seconds: float | None = None,
) -> tuple[bool, str | None]:
    """Lightweight worker-container healthcheck verifying Redis + this worker's own heartbeat.

    Avoids cold-connecting to Neon Postgres or COS on every Docker healthcheck tick.
    """
    settings = get_settings()
    eff_timeout = (
        timeout_seconds if timeout_seconds is not None else settings.readiness_check_timeout_seconds
    )
    id_path = Path(worker_id_file if worker_id_file is not None else settings.worker_id_file)
    expected_worker_id: str | None = None
    if id_path.exists():
        raw_id = id_path.read_text(encoding="utf-8").strip()
        if raw_id:
            expected_worker_id = raw_id

    own_client = redis_client is None
    client = (
        redis_client
        if redis_client is not None
        else _create_redis_client(timeout_seconds=eff_timeout)
    )
    try:
        redis_ok, redis_err = await check_redis_connection(
            timeout_seconds=eff_timeout,
            redis_client=client,
        )
        if not redis_ok:
            return False, redis_err or "RedisUnavailable"

        hb = await check_worker_heartbeat(
            redis_client=client,
            now=now,
            ttl_seconds=ttl_seconds,
            timeout_seconds=eff_timeout,
            expected_worker_id=expected_worker_id,
        )
        if not hb["ok"]:
            return False, str(hb.get("error") or "WorkerHeartbeatMissing")
        return True, None
    finally:
        if own_client:
            await client.aclose()


async def is_system_ready(*, dispose_engine: bool = True) -> bool:
    """Boolean readiness helper; disposes SQLAlchemy engine cleanly for one-shot CLI probes."""
    try:
        all_ok, _ = await evaluate_readiness(use_cache=False)
        return all_ok
    finally:
        if dispose_engine:
            await engine.dispose()
