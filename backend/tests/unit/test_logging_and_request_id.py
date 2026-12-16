import asyncio
import json
import logging
import sys
import uuid
from collections.abc import AsyncIterator
from typing import Any

import asyncpg
import pytest
from fastapi import FastAPI
from fastapi.responses import StreamingResponse
from httpx import ASGITransport, AsyncClient
from starlette.types import Message

from app.core.logging import (
    JsonLogFormatter,
    RequestIdMiddleware,
    configure_logging,
    get_request_id,
    reset_request_id,
    sanitize_log_text,
    sanitize_log_value,
    set_request_id,
)
from app.ingestion import events
from app.main import create_app


def test_json_log_formatter_includes_request_id_and_redacts_secrets_and_phi() -> None:
    formatter = JsonLogFormatter(service="CRA-ssistant", env="production")
    token = set_request_id("req-abc-123")
    try:
        record = logging.LogRecord(
            name="app.test",
            level=logging.WARNING,
            pathname=__file__,
            lineno=42,
            msg=(
                "Connection failed for postgresql://neondb_owner:mySecretPw@ep-x.neon.tech/db "
                "Bearer eyJhbGciOiJIUzI1NiJ9.payload.sig phone 13800138000 id 31010120240723123X"
            ),
            args=(),
            exc_info=None,
        )
        record.database_url = "postgresql://u:topsecret@host/db"
        record.pii_encryption_key = "raw-master-secret"
        record.safe_field = "ok-value"

        rendered = formatter.format(record)
        payload = json.loads(rendered)

        assert payload["level"] == "WARNING"
        assert payload["logger"] == "app.test"
        assert payload["request_id"] == "req-abc-123"
        assert payload["service"] == "CRA-ssistant"
        assert payload["env"] == "production"
        assert payload["safe_field"] == "ok-value"
        assert payload["database_url"] == "[REDACTED]"
        assert payload["pii_encryption_key"] == "[REDACTED]"

        assert "mySecretPw" not in rendered
        assert "topsecret" not in rendered
        assert "raw-master-secret" not in rendered
        assert "eyJhbGciOiJIUzI1NiJ9" not in rendered
        assert "13800138000" not in rendered
        assert "31010120240723123X" not in rendered
    finally:
        reset_request_id(token)


def test_sanitize_helpers_mask_nested_sensitive_keys_and_urls() -> None:
    sanitized = sanitize_log_value(
        {
            "redis_url": "redis://:redispass@127.0.0.1:6379/0",
            "nested": {"cos_secret_key": "COS_SECRET", "patient_name": "张合成", "count": 3},
            "note": "dsn=postgres://admin:pw123@db.local:5432/app",
        }
    )
    assert sanitized["redis_url"] == "[REDACTED]"
    assert sanitized["nested"]["cos_secret_key"] == "[REDACTED]"
    assert sanitized["nested"]["patient_name"] == "[REDACTED]"
    assert sanitized["nested"]["count"] == 3
    assert "pw123" not in sanitized["note"]
    assert "pw123" not in sanitize_log_text("postgres://admin:pw123@db.local:5432/app")

    # Base64 '=' padding on Bearer, Authorization: Basic, signed URL params, and key=value secrets
    bearer_b64 = sanitize_log_text("Authorization: Bearer dGVzdHRva2Vu==")
    assert "dGVzdHRva2Vu" not in bearer_b64
    assert "==" not in bearer_b64

    basic_auth = sanitize_log_text("Authorization: Basic dXNlcjpwYXNz==")
    assert "dXNlcjpwYXNz" not in basic_auth
    assert "==" not in basic_auth

    signed_url = sanitize_log_text(
        "GET https://bucket.cos.ap-nanjing.myqcloud.com/file.pdf"
        "?X-Amz-Credential=AKID123/2026&X-Amz-Signature=deadbeef99&q-signature=cafebabe88"
    )
    assert "AKID123" not in signed_url
    assert "deadbeef99" not in signed_url
    assert "cafebabe88" not in signed_url

    libpq_kv = sanitize_log_text(
        "host=db.local port=5432 user=app password=supersecret api_key=k99"
    )
    assert "supersecret" not in libpq_kv
    assert "k99" not in libpq_kv


def test_json_log_formatter_redacts_exc_info_secrets_and_unifies_uvicorn_loggers() -> None:
    formatter = JsonLogFormatter(service="CRA-ssistant", env="production")
    try:
        raise RuntimeError("connect failed: postgresql://admin:excSecret99@db.local/app")
    except RuntimeError:
        exc_info = sys.exc_info()

    record = logging.LogRecord(
        name="app.test",
        level=logging.ERROR,
        pathname=__file__,
        lineno=10,
        msg="Unhandled error",
        args=(),
        exc_info=exc_info,
    )
    rendered = formatter.format(record)
    payload = json.loads(rendered)
    assert payload["exception_type"] == "RuntimeError"
    assert "excSecret99" not in rendered

    # Uvicorn loggers must propagate cleanly to root JSON handler without duplicate handlers
    uv_err = logging.getLogger("uvicorn.error")
    uv_err.handlers = [logging.NullHandler()]
    uv_err.propagate = False
    configure_logging(level="INFO", log_format="json", service="CRA-ssistant", env="test")
    assert uv_err.handlers == []
    assert uv_err.propagate is True


@pytest.mark.asyncio
async def test_request_id_middleware_streams_sse_without_buffering_and_quietens_ready_200(
    caplog: pytest.LogCaptureFixture,
) -> None:
    app = FastAPI()
    app.add_middleware(RequestIdMiddleware)
    proceed = asyncio.Event()

    @app.get("/events")
    async def sse_events() -> StreamingResponse:
        async def gen() -> AsyncIterator[str]:
            yield "event: connected\ndata: first\n\n"
            await proceed.wait()
            yield "event: done\ndata: second\n\n"

        return StreamingResponse(gen(), media_type="text/event-stream")

    @app.get("/api/v1/ready")
    async def ready_probe(fail: bool = False) -> Any:
        from fastapi.responses import JSONResponse

        return JSONResponse(status_code=503 if fail else 200, content={"ok": not fail})

    # Verify real ASGI non-buffering directly via send callback before generator completes
    first_chunk_received = asyncio.Event()
    disconnect_event = asyncio.Event()
    received_messages: list[Message] = []

    async def fake_receive() -> Message:
        await disconnect_event.wait()
        return {"type": "http.disconnect"}

    async def fake_send(message: Message) -> None:
        received_messages.append(message)
        if message["type"] == "http.response.body" and b"first" in message.get("body", b""):
            first_chunk_received.set()

    scope: dict[str, Any] = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": "/events",
        "raw_path": b"/events",
        "query_string": b"",
        "headers": [(b"x-request-id", b"req-sse-01")],
        "client": ("127.0.0.1", 12345),
        "server": ("test", 80),
    }

    asgi_task = asyncio.create_task(app(scope, fake_receive, fake_send))
    try:
        # First chunk MUST arrive immediately while generator is blocked on proceed.wait()
        await asyncio.wait_for(first_chunk_received.wait(), timeout=1.0)
        assert not asgi_task.done()
        proceed.set()
        await asyncio.wait_for(asgi_task, timeout=1.0)
    finally:
        proceed.set()
        if not asgi_task.done():
            asgi_task.cancel()

    start_msg = next(m for m in received_messages if m["type"] == "http.response.start")
    resp_headers = {k.lower(): v for k, v in start_msg["headers"]}
    assert resp_headers[b"x-request-id"] == b"req-sse-01"
    all_body = b"".join(
        m.get("body", b"") for m in received_messages if m["type"] == "http.response.body"
    )
    assert b"first" in all_body and b"second" in all_body

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # /api/v1/ready 200 logs at DEBUG; /api/v1/ready 503 logs at INFO
        with caplog.at_level(logging.DEBUG, logger="app.http"):
            r_ok = await client.get("/api/v1/ready")
            r_fail = await client.get("/api/v1/ready?fail=true")

        assert r_ok.status_code == 200
        assert r_fail.status_code == 503
        ready_records = [r for r in caplog.records if getattr(r, "path", "") == "/api/v1/ready"]
        assert any(
            getattr(r, "status_code", None) == 200 and r.levelno == logging.DEBUG
            for r in ready_records
        )
        assert any(
            getattr(r, "status_code", None) == 503 and r.levelno == logging.INFO
            for r in ready_records
        )


@pytest.mark.asyncio
async def test_request_id_middleware_propagates_and_sanitizes_header() -> None:
    app = FastAPI()
    app.add_middleware(RequestIdMiddleware)
    seen_ids: list[str | None] = []

    @app.get("/ping")
    async def ping() -> dict[str, str | None]:
        rid = get_request_id()
        seen_ids.append(rid)
        return {"request_id": rid}

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # 1. Generates request ID when absent
        r1 = await client.get("/ping")
        assert r1.status_code == 200
        gen_id = r1.headers.get("X-Request-ID")
        assert gen_id is not None and len(gen_id) >= 16
        assert r1.json()["request_id"] == gen_id

        # 2. Propagates valid caller-supplied X-Request-ID
        r2 = await client.get("/ping", headers={"X-Request-ID": "trace-client-42.a"})
        assert r2.status_code == 200
        assert r2.headers.get("X-Request-ID") == "trace-client-42.a"
        assert r2.json()["request_id"] == "trace-client-42.a"

        # 3. Replaces unsafe/malformed X-Request-ID (prevents log injection)
        r3 = await client.get("/ping", headers={"X-Request-ID": "bad id with spaces;drop"})
        assert r3.status_code == 200
        safe_id = r3.headers.get("X-Request-ID")
        assert safe_id is not None and safe_id != "bad id with spaces;drop"
        assert r3.json()["request_id"] == safe_id

    # ContextVar reset after requests
    assert get_request_id() is None


@pytest.mark.asyncio
async def test_transient_db_error_returns_503_with_request_id_instead_of_500() -> None:
    test_app = create_app()

    @test_app.get("/api/v1/_test_db_blip")
    async def db_blip() -> dict[str, str]:
        raise asyncpg.CannotConnectNowError("neon compute cold start")

    transport = ASGITransport(app=test_app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.get(
            "/api/v1/_test_db_blip",
            headers={"X-Request-ID": "req-db-blip-01"},
        )

    assert resp.status_code == 503
    assert resp.headers.get("X-Request-ID") == "req-db-blip-01"
    assert resp.headers.get("Retry-After") is not None
    body = resp.json()
    assert body["request_id"] == "req-db-blip-01"
    assert "cold start" not in body["detail"]


@pytest.mark.asyncio
async def test_publish_case_event_logs_warning_on_redis_failure_without_raising(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    class FailingRedis:
        async def rpush(self, *args: Any, **kwargs: Any) -> Any:
            raise ConnectionError("redis://:secret@127.0.0.1:6379/0 refused")

    monkeypatch.setattr(events, "get_redis", lambda: FailingRedis())

    with caplog.at_level(logging.WARNING, logger="app.ingestion.events"):
        await events.publish_case_event(uuid.uuid4(), "document.parsed", {"doc_id": "abc"})

    assert any("Failed to publish case SSE event" in r.getMessage() for r in caplog.records)
    assert all("secret" not in r.getMessage() for r in caplog.records)
