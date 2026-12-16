import asyncio
import time
from pathlib import Path
from typing import Any

import pytest
from botocore.exceptions import ClientError
from httpx import ASGITransport, AsyncClient

from app.core import readiness
from app.ingestion.storage import S3StorageService
from app.main import create_app
from app.worker import worker_shutdown, worker_startup


@pytest.fixture(autouse=True)
def clear_readiness_cache_per_test() -> None:
    readiness.reset_readiness_cache()


class _FakeSortedSetRedis:
    """In-memory minimal async Redis double for worker heartbeat & ARQ queue depth tests."""

    def __init__(self) -> None:
        self.zsets: dict[str, dict[str, float]] = {}
        self.ttls: dict[str, int] = {}
        self.closed = False

    async def ping(self) -> bool:
        return True

    async def zadd(self, key: str, mapping: dict[str, float]) -> int:
        bucket = self.zsets.setdefault(key, {})
        bucket.update(mapping)
        return len(mapping)

    async def zrem(self, key: str, *members: str) -> int:
        bucket = self.zsets.get(key, {})
        removed = 0
        for member in members:
            if member in bucket:
                del bucket[member]
                removed += 1
        return removed

    async def zremrangebyscore(self, key: str, min_score: Any, max_score: float) -> int:
        bucket = self.zsets.get(key, {})
        lo = float("-inf") if min_score == "-inf" else float(min_score)
        to_delete = [m for m, s in bucket.items() if lo <= s <= float(max_score)]
        for m in to_delete:
            del bucket[m]
        return len(to_delete)

    async def zrangebyscore(
        self,
        key: str,
        min_score: float,
        max_score: Any,
        *,
        withscores: bool = False,
    ) -> list[Any]:
        bucket = self.zsets.get(key, {})
        hi = float("inf") if max_score == "+inf" else float(max_score)
        items = sorted(
            ((m, s) for m, s in bucket.items() if float(min_score) <= s <= hi),
            key=lambda kv: kv[1],
        )
        if withscores:
            return items
        return [m for m, _ in items]

    async def zcard(self, key: str) -> int:
        return len(self.zsets.get(key, {}))

    async def expire(self, key: str, ttl: int) -> bool:
        self.ttls[key] = ttl
        return True

    async def aclose(self) -> None:
        self.closed = True


@pytest.mark.asyncio
async def test_ready_endpoint_returns_200_when_all_dependencies_healthy(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def ok_db(**_: Any) -> tuple[bool, str | None]:
        return True, None

    async def ok_redis(**_: Any) -> tuple[bool, str | None]:
        return True, None

    async def ok_storage(**_: Any) -> tuple[bool, str | None]:
        return True, None

    async def ok_worker(**_: Any) -> dict[str, Any]:
        return {
            "ok": True,
            "alive_workers": 1,
            "last_heartbeat_age_seconds": 1.5,
            "error": None,
        }

    async def ok_queue(**_: Any) -> dict[str, Any]:
        return {
            "ok": True,
            "queue_name": "arq:queue",
            "depth": 3,
            "max_depth": 500,
            "error": None,
        }

    monkeypatch.setattr(readiness, "check_db_connection", ok_db)
    monkeypatch.setattr(readiness, "check_redis_connection", ok_redis)
    monkeypatch.setattr(readiness, "check_storage_connection", ok_storage)
    monkeypatch.setattr(readiness, "check_worker_heartbeat", ok_worker)
    monkeypatch.setattr(readiness, "check_queue_depth", ok_queue)

    app = create_app()
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.get("/api/v1/ready")

    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ready"
    assert body["failed_dependencies"] == []
    assert body["dependencies"]["postgres"]["ok"] is True
    assert body["dependencies"]["redis"]["ok"] is True
    assert body["dependencies"]["storage"]["ok"] is True
    assert body["dependencies"]["worker"]["alive_workers"] == 1
    assert body["dependencies"]["queue"]["depth"] == 3


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "failing_dep",
    ["postgres", "redis", "storage", "worker", "queue"],
)
async def test_ready_endpoint_returns_503_identifying_failing_dependency_without_leaking_secrets(
    monkeypatch: pytest.MonkeyPatch,
    failing_dep: str,
) -> None:
    async def db_check(**_: Any) -> tuple[bool, str | None]:
        return (False, "OperationalError") if failing_dep == "postgres" else (True, None)

    async def redis_check(**_: Any) -> tuple[bool, str | None]:
        return (False, "ConnectionError") if failing_dep == "redis" else (True, None)

    async def storage_check(**_: Any) -> tuple[bool, str | None]:
        return (False, "ClientError:403") if failing_dep == "storage" else (True, None)

    async def worker_check(**_: Any) -> dict[str, Any]:
        if failing_dep == "worker":
            return {
                "ok": False,
                "alive_workers": 0,
                "last_heartbeat_age_seconds": None,
                "error": "WorkerHeartbeatMissing",
            }
        return {"ok": True, "alive_workers": 1, "last_heartbeat_age_seconds": 2.0, "error": None}

    async def queue_check(**_: Any) -> dict[str, Any]:
        if failing_dep == "queue":
            return {
                "ok": False,
                "queue_name": "arq:queue",
                "depth": 999,
                "max_depth": 500,
                "error": "QueueBacklogExceeded",
            }
        return {
            "ok": True,
            "queue_name": "arq:queue",
            "depth": 0,
            "max_depth": 500,
            "error": None,
        }

    monkeypatch.setattr(readiness, "check_db_connection", db_check)
    monkeypatch.setattr(readiness, "check_redis_connection", redis_check)
    monkeypatch.setattr(readiness, "check_storage_connection", storage_check)
    monkeypatch.setattr(readiness, "check_worker_heartbeat", worker_check)
    monkeypatch.setattr(readiness, "check_queue_depth", queue_check)

    app = create_app()
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # /health must still return 200 regardless of dependency failures
        health_resp = await client.get("/api/v1/health")
        assert health_resp.status_code == 200

        ready_resp = await client.get("/api/v1/ready")

    assert ready_resp.status_code == 503
    body = ready_resp.json()
    assert body["status"] == "degraded"
    assert failing_dep in body["failed_dependencies"]
    assert body["dependencies"][failing_dep]["ok"] is False
    assert body["dependencies"][failing_dep]["error"] is not None
    # Verify no secret keys/passwords appear anywhere in response
    raw_text = ready_resp.text.lower()
    assert "secret" not in raw_text
    assert "password" not in raw_text


@pytest.mark.asyncio
async def test_worker_heartbeat_and_queue_depth_lifecycle() -> None:
    fake_redis = _FakeSortedSetRedis()
    now = 1_700_000_000.0

    # Initially missing -> unhealthy
    status_missing = await readiness.check_worker_heartbeat(
        redis_client=fake_redis,
        now=now,
        ttl_seconds=30.0,
    )
    assert status_missing["ok"] is False
    assert status_missing["error"] == "WorkerHeartbeatMissing"

    # Record heartbeat -> healthy
    await readiness.record_worker_heartbeat(
        "worker-1",
        redis_client=fake_redis,
        now=now,
        ttl_seconds=30.0,
    )
    status_alive = await readiness.check_worker_heartbeat(
        redis_client=fake_redis,
        now=now + 5.0,
        ttl_seconds=30.0,
    )
    assert status_alive["ok"] is True
    assert status_alive["alive_workers"] == 1
    assert status_alive["last_heartbeat_age_seconds"] == 5.0

    # After TTL expires -> unhealthy
    status_stale = await readiness.check_worker_heartbeat(
        redis_client=fake_redis,
        now=now + 40.0,
        ttl_seconds=30.0,
    )
    assert status_stale["ok"] is False
    assert status_stale["alive_workers"] == 0

    # Remove heartbeat cleanly (recording worker-2 at now+40 also prunes stale worker-1)
    now2 = now + 40.0
    await readiness.record_worker_heartbeat(
        "worker-2",
        redis_client=fake_redis,
        now=now2,
        ttl_seconds=30.0,
    )
    await readiness.remove_worker_heartbeat("worker-2", redis_client=fake_redis)
    status_removed = await readiness.check_worker_heartbeat(
        redis_client=fake_redis,
        now=now2 + 1.0,
        ttl_seconds=30.0,
    )
    assert status_removed["ok"] is False

    # Queue depth check: under limit vs over limit
    await fake_redis.zadd(readiness.ARQ_QUEUE_KEY, {"job-1": now, "job-2": now + 1})
    q_ok = await readiness.check_queue_depth(redis_client=fake_redis, max_depth=5)
    assert q_ok["ok"] is True
    assert q_ok["depth"] == 2

    q_over = await readiness.check_queue_depth(redis_client=fake_redis, max_depth=1)
    assert q_over["ok"] is False
    assert q_over["depth"] == 2
    assert q_over["error"] == "QueueBacklogExceeded"


@pytest.mark.asyncio
async def test_storage_check_connection_handles_fallback_and_timeout() -> None:
    svc = object.__new__(S3StorageService)
    svc.bucket = "synthetic-cos-bucket"
    svc.is_tencent_cos = True
    svc.addressing_style = "virtual"

    # 1. head_bucket gets 403 -> falls back to lightweight list_objects_v2(MaxKeys=1)
    class FallbackClient:
        def __init__(self) -> None:
            self.list_called = False

        def head_bucket(self, **_: Any) -> None:
            raise ClientError({"Error": {"Code": "403", "Message": "Forbidden"}}, "HeadBucket")

        def list_objects_v2(self, *, Bucket: str, MaxKeys: int) -> dict[str, Any]:
            assert Bucket == "synthetic-cos-bucket"
            assert MaxKeys == 1
            self.list_called = True
            return {"Contents": []}

    fb = FallbackClient()
    svc._probe = fb  # type: ignore[attr-defined]
    ok, err = await svc.check_connection(timeout_seconds=1.0)
    assert ok is True
    assert err is None
    assert fb.list_called is True

    # 2. Both fail with AccessDenied -> sanitized error code only
    class DeniedClient:
        def head_bucket(self, **_: Any) -> None:
            raise ClientError(
                {"Error": {"Code": "AccessDenied", "Message": "secret-key-xyz"}},
                "HeadBucket",
            )

        def list_objects_v2(self, **_: Any) -> dict[str, Any]:
            raise ClientError(
                {"Error": {"Code": "AccessDenied", "Message": "secret-key-xyz"}},
                "ListObjectsV2",
            )

    svc._probe = DeniedClient()  # type: ignore[attr-defined]
    ok2, err2 = await svc.check_connection(timeout_seconds=1.0)
    assert ok2 is False
    assert err2 == "ClientError:AccessDenied"
    assert "secret-key-xyz" not in (err2 or "")

    # 3. Slow COS endpoint -> bounded TimeoutError
    class SlowClient:
        def head_bucket(self, **_: Any) -> None:
            time.sleep(0.5)

    svc._probe = SlowClient()  # type: ignore[attr-defined]
    ok3, err3 = await svc.check_connection(timeout_seconds=0.05)
    assert ok3 is False
    assert err3 == "TimeoutError"

    # 4. Non-COS 404/NoSuchBucket MUST stay strictly read-only (never call create_bucket)
    svc_s3 = object.__new__(S3StorageService)
    svc_s3.bucket = "missing-dev-bucket"
    svc_s3.is_tencent_cos = False
    svc_s3.addressing_style = "path"

    class MissingBucketClient:
        def __init__(self) -> None:
            self.create_called = False

        def head_bucket(self, **_: Any) -> None:
            raise ClientError({"Error": {"Code": "404", "Message": "Not Found"}}, "HeadBucket")

        def create_bucket(self, **_: Any) -> None:
            self.create_called = True

    mb = MissingBucketClient()
    svc_s3._probe = mb  # type: ignore[attr-defined]
    ok4, err4 = await svc_s3.check_connection(timeout_seconds=1.0)
    assert ok4 is False
    assert err4 == "ClientError:404"
    assert mb.create_called is False


@pytest.mark.asyncio
async def test_evaluate_readiness_reuses_single_redis_connection_and_singleflight_caches(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_redis = _FakeSortedSetRedis()
    await readiness.record_worker_heartbeat("worker-1", redis_client=fake_redis)

    redis_creations = 0
    db_calls = 0
    storage_calls = 0

    def create_redis(*, timeout_seconds: float | None = None) -> Any:
        nonlocal redis_creations
        redis_creations += 1
        return fake_redis

    async def slow_ok_db(**_: Any) -> tuple[bool, str | None]:
        nonlocal db_calls
        db_calls += 1
        await asyncio.sleep(0.03)
        return True, None

    async def slow_ok_storage(**_: Any) -> tuple[bool, str | None]:
        nonlocal storage_calls
        storage_calls += 1
        await asyncio.sleep(0.03)
        return True, None

    monkeypatch.setattr(readiness, "_create_redis_client", create_redis)
    monkeypatch.setattr(readiness, "check_db_connection", slow_ok_db)
    monkeypatch.setattr(readiness, "check_storage_connection", slow_ok_storage)

    # 5 concurrent callers should coalesce via singleflight lock into a SINGLE probe run
    results = await asyncio.gather(*(readiness.evaluate_readiness() for _ in range(5)))
    assert all(ok for ok, _ in results)
    assert redis_creations == 1
    assert db_calls == 1
    assert storage_calls == 1
    assert fake_redis.closed is True

    # Subsequent call within TTL hits cache without re-probing
    ok_cached, _ = await readiness.evaluate_readiness()
    assert ok_cached is True
    assert redis_creations == 1
    assert db_calls == 1
    assert storage_calls == 1


@pytest.mark.asyncio
async def test_check_local_worker_readiness_tracks_specific_container_worker_id(
    tmp_path: Path,
) -> None:
    fake_redis = _FakeSortedSetRedis()
    now = 1_700_000_000.0
    id_file = tmp_path / "worker_id"
    id_file.write_text("worker-self", encoding="utf-8")

    # Another worker is alive, but THIS container's worker-self is missing -> unhealthy!
    await readiness.record_worker_heartbeat(
        "worker-other", redis_client=fake_redis, now=now, ttl_seconds=30.0
    )
    ok_other_only, err_other_only = await readiness.check_local_worker_readiness(
        worker_id_file=str(id_file),
        redis_client=fake_redis,
        now=now + 1.0,
        ttl_seconds=30.0,
    )
    assert ok_other_only is False
    assert err_other_only == "WorkerHeartbeatMissing"

    # Once THIS worker writes its heartbeat -> healthy!
    await readiness.record_worker_heartbeat(
        "worker-self", redis_client=fake_redis, now=now + 2.0, ttl_seconds=30.0
    )
    ok_self, err_self = await readiness.check_local_worker_readiness(
        worker_id_file=str(id_file),
        redis_client=fake_redis,
        now=now + 5.0,
        ttl_seconds=30.0,
    )
    assert ok_self is True
    assert err_self is None


@pytest.mark.asyncio
async def test_worker_startup_and_shutdown_manages_heartbeat_task_and_id_file(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    from app.core.config import get_settings

    fake_redis = _FakeSortedSetRedis()
    id_file = tmp_path / "cra_worker_id"
    monkeypatch.setattr(get_settings(), "worker_id_file", str(id_file))
    monkeypatch.setattr(readiness, "_create_redis_client", lambda timeout_seconds=None: fake_redis)

    ctx: dict[str, Any] = {}
    await worker_startup(ctx)
    try:
        assert "worker_id" in ctx
        assert id_file.exists()
        assert id_file.read_text(encoding="utf-8").strip() == ctx["worker_id"]
        assert "heartbeat_task" in ctx
        assert isinstance(ctx["heartbeat_task"], asyncio.Task)
        status = await readiness.check_worker_heartbeat(redis_client=fake_redis, ttl_seconds=60.0)
        assert status["ok"] is True
        assert status["alive_workers"] == 1
    finally:
        await worker_shutdown(ctx)

    assert ctx["heartbeat_task"].done()
    assert not id_file.exists()
    status_after = await readiness.check_worker_heartbeat(redis_client=fake_redis, ttl_seconds=60.0)
    assert status_after["ok"] is False
