import logging
import socket
import ssl
from typing import Any

import asyncpg
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.exc import IntegrityError, OperationalError, ProgrammingError, SQLAlchemyError

from app.core.config import Settings
from app.core.database import (
    DatabaseUnavailableError,
    build_async_engine_kwargs,
    check_db_connection,
    compute_retry_delay,
    create_retrying_asyncpg_connector,
    is_transient_db_error,
    retry_db_operation,
    run_readonly_query,
)
from app.main import create_app


def test_build_async_engine_kwargs_omits_pgbouncer_unsafe_settings_for_neon_pooler() -> None:
    cfg = Settings(
        database_url=(
            "postgresql://neondb_owner:synthetic-pass@ep-cool-forest-a1b2c3-pooler."
            "ap-southeast-1.aws.neon.tech/neondb?sslmode=require&channel_binding=require"
        ),
        db_pool_size=7,
        db_max_overflow=14,
        db_pool_timeout=25.0,
        db_pool_recycle=240,
        db_connect_timeout=8.0,
        db_command_timeout=35.0,
        db_statement_timeout_ms=30000,
        db_idle_in_transaction_timeout_ms=60000,
        db_application_name="cra-ssistant-api",
    )

    url, kwargs = build_async_engine_kwargs(cfg)

    assert url.drivername == "postgresql+asyncpg"
    assert kwargs["pool_pre_ping"] is True
    assert kwargs["pool_size"] == 7
    assert kwargs["max_overflow"] == 14
    assert kwargs["pool_timeout"] == 25.0
    assert kwargs["pool_recycle"] == 240

    connect_args = kwargs["connect_args"]
    assert isinstance(connect_args["ssl"], ssl.SSLContext)
    assert connect_args["statement_cache_size"] == 0
    assert connect_args["prepared_statement_cache_size"] == 0
    assert connect_args["timeout"] == 8.0
    assert connect_args["command_timeout"] == 35.0
    # PgBouncer transaction pooler rejects statement_timeout/idle_in_transaction startup params
    assert connect_args["server_settings"] == {"application_name": "cra-ssistant-api"}
    assert "statement_timeout" not in connect_args["server_settings"]
    assert "idle_in_transaction_session_timeout" not in connect_args["server_settings"]
    assert callable(connect_args["async_creator_fn"])


def test_build_async_engine_kwargs_sets_timeout_server_settings_for_direct_postgres() -> None:
    cfg = Settings(
        database_url=(
            "postgresql://neondb_owner:synthetic-pass@ep-cool-forest-a1b2c3."
            "ap-southeast-1.aws.neon.tech/neondb?sslmode=require"
        ),
        db_statement_timeout_ms=15000,
        db_idle_in_transaction_timeout_ms=45000,
        db_application_name="cra-ssistant-direct",
    )

    url, kwargs = build_async_engine_kwargs(cfg)
    connect_args = kwargs["connect_args"]
    assert url.drivername == "postgresql+asyncpg"
    assert "statement_cache_size" not in connect_args
    assert connect_args["server_settings"] == {
        "application_name": "cra-ssistant-direct",
        "statement_timeout": "15000",
        "idle_in_transaction_session_timeout": "45000",
    }


def test_default_command_timeout_exceeds_statement_timeout() -> None:
    cfg = Settings()
    assert cfg.db_command_timeout > (cfg.db_statement_timeout_ms / 1000.0)


def test_is_transient_db_error_distinguishes_connection_vs_filesystem_and_query_timeouts() -> None:
    # Transient network/connection errors
    assert is_transient_db_error(ConnectionResetError("reset by peer")) is True
    assert is_transient_db_error(ConnectionRefusedError("refused")) is True
    assert is_transient_db_error(socket.gaierror("DNS lookup failed")) is True
    assert is_transient_db_error(asyncpg.CannotConnectNowError("starting up")) is True
    assert is_transient_db_error(asyncpg.ConnectionDoesNotExistError("closed")) is True
    assert is_transient_db_error(asyncpg.TooManyConnectionsError("limit reached")) is True
    assert is_transient_db_error(asyncpg.InterfaceError("connection is closed")) is True
    assert is_transient_db_error(DatabaseUnavailableError("connect failed")) is True
    assert (
        is_transient_db_error(
            OperationalError(
                "SELECT 1",
                {},
                ConnectionResetError("lost"),
                connection_invalidated=True,
            )
        )
        is True
    )

    # TimeoutError is transient ONLY during connection establishment, NOT mid-query command_timeout
    assert is_transient_db_error(TimeoutError("command timeout")) is False
    assert is_transient_db_error(TimeoutError("connect timed out"), include_timeout=True) is True

    # Filesystem OSErrors and logic/write/query errors must NOT be treated as transient
    assert is_transient_db_error(FileNotFoundError("/missing/ca.pem")) is False
    assert is_transient_db_error(PermissionError("/restricted/ca.pem")) is False
    assert (
        is_transient_db_error(asyncpg.InterfaceError("another operation is in progress")) is False
    )
    assert is_transient_db_error(IntegrityError("INSERT", {}, Exception("unique"))) is False
    assert is_transient_db_error(ProgrammingError("SELECT", {}, Exception("syntax"))) is False
    assert is_transient_db_error(asyncpg.QueryCanceledError("statement timeout")) is False
    assert is_transient_db_error(ValueError("bad input")) is False


def test_compute_retry_delay_applies_bounded_exponential_backoff_with_jitter() -> None:
    d1 = [compute_retry_delay(1, base_delay=0.2, max_delay=2.0) for _ in range(20)]
    d3 = [compute_retry_delay(3, base_delay=0.2, max_delay=2.0) for _ in range(20)]
    d10 = [compute_retry_delay(10, base_delay=0.2, max_delay=2.0) for _ in range(20)]

    assert all(0.1 <= v <= 0.2 for v in d1)
    assert all(0.4 <= v <= 0.8 for v in d3)
    assert all(1.0 <= v <= 2.0 for v in d10)
    assert len({round(v, 6) for v in d3}) > 1


@pytest.mark.asyncio
async def test_retry_db_operation_retries_transient_then_succeeds() -> None:
    attempts = 0
    sleeps: list[float] = []

    async def fake_sleep(delay: float) -> None:
        sleeps.append(delay)

    async def flaky_op() -> str:
        nonlocal attempts
        attempts += 1
        if attempts < 3:
            raise asyncpg.CannotConnectNowError("neon compute waking up")
        return "ok"

    result = await retry_db_operation(
        flaky_op,
        max_attempts=3,
        base_delay=0.1,
        max_delay=1.0,
        sleep=fake_sleep,
        operation_name="test_flaky",
    )
    assert result == "ok"
    assert attempts == 3
    assert len(sleeps) == 2
    assert all(0.05 <= s <= 1.0 for s in sleeps)


@pytest.mark.asyncio
async def test_retry_db_operation_stops_at_max_attempts_and_never_retries_non_transient() -> None:
    transient_calls = 0

    async def always_down() -> str:
        nonlocal transient_calls
        transient_calls += 1
        raise ConnectionRefusedError("db down")

    async def noop_sleep(_: float) -> None:
        return None

    with pytest.raises(ConnectionRefusedError):
        await retry_db_operation(
            always_down,
            max_attempts=3,
            base_delay=0.05,
            max_delay=0.5,
            sleep=noop_sleep,
        )
    assert transient_calls == 3

    # IntegrityError and mid-query TimeoutError must NOT be retried by default
    non_transient_calls = 0

    async def write_conflict() -> str:
        nonlocal non_transient_calls
        non_transient_calls += 1
        raise IntegrityError("INSERT", {}, Exception("duplicate key"))

    with pytest.raises(IntegrityError):
        await retry_db_operation(
            write_conflict,
            max_attempts=3,
            base_delay=0.05,
            max_delay=0.5,
            sleep=noop_sleep,
        )
    assert non_transient_calls == 1

    timeout_calls = 0

    async def slow_query() -> str:
        nonlocal timeout_calls
        timeout_calls += 1
        raise TimeoutError("command timeout")

    with pytest.raises(TimeoutError):
        await retry_db_operation(
            slow_query,
            max_attempts=3,
            base_delay=0.05,
            max_delay=0.5,
            sleep=noop_sleep,
        )
    assert timeout_calls == 1


@pytest.mark.asyncio
async def test_retrying_asyncpg_connector_retries_and_wraps_exhausted_failures() -> None:
    calls = 0

    async def fake_connect_flaky(*args: Any, **kwargs: Any) -> str:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise TimeoutError("cold start timeout")
        return f"connected:{kwargs.get('database')}"

    async def noop_sleep(_: float) -> None:
        return None

    connector = create_retrying_asyncpg_connector(
        connect_fn=fake_connect_flaky,
        max_attempts=3,
        base_delay=0.01,
        max_delay=0.1,
        sleep=noop_sleep,
    )
    conn = await connector(database="neondb", password="super-secret-password")
    assert conn == "connected:neondb"
    assert calls == 2

    # Exhausted ConnectionRefusedError / TimeoutError / gaierror wraps in DatabaseUnavailableError
    for raw_exc in (
        ConnectionRefusedError("refused"),
        TimeoutError("connect timed out"),
        socket.gaierror("dns failed"),
    ):
        fail_calls = 0

        async def always_fail(*args: Any, exc: BaseException = raw_exc, **kwargs: Any) -> str:
            nonlocal fail_calls
            fail_calls += 1
            raise exc

        failing_connector = create_retrying_asyncpg_connector(
            connect_fn=always_fail,
            max_attempts=2,
            base_delay=0.01,
            max_delay=0.05,
            sleep=noop_sleep,
        )
        with pytest.raises(DatabaseUnavailableError) as exc_info:
            await failing_connector(password="secret_should_not_leak")
        assert isinstance(exc_info.value, SQLAlchemyError)
        assert fail_calls == 2
        assert "secret_should_not_leak" not in str(exc_info.value)

    # Non-transient FileNotFoundError (e.g. bad sslrootcert) propagates immediately without retry
    cert_calls = 0

    async def missing_cert(*args: Any, **kwargs: Any) -> str:
        nonlocal cert_calls
        cert_calls += 1
        raise FileNotFoundError("/bad/root.crt")

    cert_connector = create_retrying_asyncpg_connector(
        connect_fn=missing_cert,
        max_attempts=3,
        base_delay=0.01,
        max_delay=0.05,
        sleep=noop_sleep,
    )
    with pytest.raises(FileNotFoundError):
        await cert_connector()
    assert cert_calls == 1


@pytest.mark.asyncio
async def test_fastapi_maps_real_connect_failures_and_interface_error_to_503() -> None:
    test_app = create_app()

    async def noop_sleep(_: float) -> None:
        return None

    async def refused_connect(*args: Any, **kwargs: Any) -> Any:
        raise ConnectionRefusedError("127.0.0.1:5432 refused")

    async def timeout_connect(*args: Any, **kwargs: Any) -> Any:
        raise TimeoutError("neon cold start timed out")

    refused_connector = create_retrying_asyncpg_connector(
        connect_fn=refused_connect, max_attempts=1, sleep=noop_sleep
    )
    timeout_connector = create_retrying_asyncpg_connector(
        connect_fn=timeout_connect, max_attempts=1, sleep=noop_sleep
    )

    @test_app.get("/api/v1/_test_refused")
    async def route_refused() -> dict[str, str]:
        await refused_connector()
        return {"ok": "never"}

    @test_app.get("/api/v1/_test_timeout")
    async def route_timeout() -> dict[str, str]:
        await timeout_connector()
        return {"ok": "never"}

    @test_app.get("/api/v1/_test_interface_closed")
    async def route_interface_closed() -> dict[str, str]:
        raise asyncpg.InterfaceError("connection is closed")

    transport = ASGITransport(app=test_app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        for path, req_id in (
            ("/api/v1/_test_refused", "req-refused-1"),
            ("/api/v1/_test_timeout", "req-timeout-2"),
            ("/api/v1/_test_interface_closed", "req-iface-3"),
        ):
            resp = await client.get(path, headers={"X-Request-ID": req_id})
            assert resp.status_code == 503, f"{path} returned {resp.status_code}: {resp.text}"
            assert resp.headers.get("X-Request-ID") == req_id
            assert resp.headers.get("Retry-After") == "2"
            assert resp.json()["request_id"] == req_id


@pytest.mark.asyncio
async def test_run_readonly_query_uses_fresh_session_per_retry() -> None:
    session_ids: list[int] = []
    counter = 0

    class FakeSession:
        def __init__(self, sid: int) -> None:
            self.sid = sid
            self.closed = False

        async def __aenter__(self) -> "FakeSession":
            return self

        async def __aexit__(self, *args: Any) -> None:
            self.closed = True

    def factory() -> FakeSession:
        nonlocal counter
        counter += 1
        return FakeSession(counter)

    async def query_fn(session: Any) -> int:
        session_ids.append(session.sid)
        if session.sid == 1:
            raise ConnectionResetError("transient drop")
        return 42

    async def noop_sleep(_: float) -> None:
        return None

    result = await run_readonly_query(
        query_fn,
        session_factory=factory,
        max_attempts=3,
        base_delay=0.01,
        max_delay=0.1,
        sleep=noop_sleep,
    )
    assert result == 42
    assert session_ids == [1, 2]


@pytest.mark.asyncio
async def test_check_db_connection_logs_warning_without_leaking_secrets(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    from app.core import database

    class BrokenEngine:
        def connect(self) -> Any:
            raise OperationalError(
                "SELECT 1",
                {},
                Exception("postgresql://user:super_secret_pw@ep-x.neon.tech/db"),
            )

    monkeypatch.setattr(database, "engine", BrokenEngine())

    with caplog.at_level(logging.WARNING, logger="app.core.database"):
        ok, err = await check_db_connection(timeout_seconds=1.0, max_attempts=1)

    assert ok is False
    assert err == "OperationalError"
    assert any("Database readiness check failed" in r.getMessage() for r in caplog.records)
    assert all("super_secret_pw" not in r.getMessage() for r in caplog.records)
