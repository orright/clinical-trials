import asyncio
import errno
import logging
import random
import socket
import ssl
from collections.abc import AsyncGenerator, Awaitable, Callable
from typing import Any

import asyncpg
from sqlalchemy import text
from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import (
    DataError,
    DBAPIError,
    DisconnectionError,
    IntegrityError,
    ProgrammingError,
)
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase

from app.core.config import Settings, get_settings

logger = logging.getLogger(__name__)

# libpq query parameters accepted by Neon / psycopg URLs but rejected by asyncpg.connect()
_LIBPQ_UNSUPPORTED_ASYNCPG_PARAMS = frozenset(
    {
        "channel_binding",
        "gssencmode",
        "options",
        "sslcert",
        "sslcrl",
        "sslkey",
        "sslmode",
        "sslrootcert",
    }
)

_POSTGRES_DRIVER_SCHEMES = frozenset(
    {
        "postgres",
        "postgresql",
        "postgresql+asyncpg",
        "postgresql+psycopg",
        "postgresql+psycopg2",
    }
)

_TRANSIENT_SQLSTATES = frozenset({"57P01", "57P02", "57P03", "53300"})

_NON_TRANSIENT_DB_ERRORS = (
    IntegrityError,
    ProgrammingError,
    DataError,
    asyncpg.QueryCanceledError,
)

_TRANSIENT_ASYNCPG_ERRORS = (
    asyncpg.PostgresConnectionError,
    asyncpg.ConnectionDoesNotExistError,
    asyncpg.CannotConnectNowError,
    asyncpg.TooManyConnectionsError,
)

_TRANSIENT_NETWORK_ERRNOS = frozenset(
    {
        errno.ECONNREFUSED,
        errno.ECONNRESET,
        errno.ECONNABORTED,
        errno.EPIPE,
        errno.ETIMEDOUT,
        errno.EHOSTUNREACH,
        errno.ENETUNREACH,
        errno.ENETDOWN,
        errno.ENOTCONN,
    }
)


class DatabaseUnavailableError(DisconnectionError):
    """Raised when DB connection establishment exhausts transient retries (maps to HTTP 503)."""


def _pop_query_value(query: dict[str, str | tuple[str, ...]], key: str) -> str | None:
    raw = query.pop(key, None)
    if raw is None:
        return None
    if isinstance(raw, tuple):
        return raw[-1] if raw else None
    return raw


def _is_neon_host(host: str | None) -> bool:
    if not host:
        return False
    lowered = host.lower()
    return lowered.endswith(".neon.tech") or lowered == "neon.tech"


def _is_neon_pooler_host(host: str | None) -> bool:
    if not host:
        return False
    return "-pooler." in host.lower()


def _build_ssl_arg(
    sslmode: str | None,
    *,
    sslrootcert: str | None,
    host: str | None,
) -> bool | str | ssl.SSLContext | None:
    if sslmode is None:
        return ssl.create_default_context() if _is_neon_host(host) else None

    mode = sslmode.strip().lower()
    if mode in {"disable", "false", "0", "no"}:
        return False
    if mode in {"allow", "prefer"}:
        return mode
    if mode in {"verify-full", "true", "1", "yes"}:
        return ssl.create_default_context(cafile=sslrootcert)
    if mode == "verify-ca":
        ctx = ssl.create_default_context(cafile=sslrootcert)
        ctx.check_hostname = False
        return ctx
    if mode == "require":
        if sslrootcert:
            ctx = ssl.create_default_context(cafile=sslrootcert)
            ctx.check_hostname = False
            return ctx
        if _is_neon_host(host):
            # Neon endpoints present publicly trusted TLS certificates; verify CA + hostname.
            return ssl.create_default_context()
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        return ctx
    raise ValueError(f"Unsupported PostgreSQL sslmode value: {sslmode!r}")


def prepare_asyncpg_connection(raw_url: str) -> tuple[URL, dict[str, Any]]:
    """Normalize Postgres/Neon URLs and translate libpq SSL params into asyncpg connect_args.

    Handles standard Neon Postgres connection strings such as:
    ``postgresql://user:pass@ep-xxx-pooler.region.aws.neon.tech/neondb?sslmode=require&channel_binding=require``
    """
    url = make_url(raw_url)
    if url.drivername in _POSTGRES_DRIVER_SCHEMES:
        url = url.set(drivername="postgresql+asyncpg")

    query: dict[str, str | tuple[str, ...]] = dict(url.query)
    lowered_keys = {k.lower(): k for k in list(query)}

    sslmode_key = lowered_keys.get("sslmode")
    ssl_key = lowered_keys.get("ssl")
    sslrootcert_key = lowered_keys.get("sslrootcert")

    sslmode = _pop_query_value(query, sslmode_key) if sslmode_key else None
    ssl_param = _pop_query_value(query, ssl_key) if ssl_key else None
    sslrootcert = _pop_query_value(query, sslrootcert_key) if sslrootcert_key else None

    for key in list(query):
        if key.lower() in _LIBPQ_UNSUPPORTED_ASYNCPG_PARAMS:
            query.pop(key, None)

    connect_args: dict[str, Any] = {}
    effective_sslmode = sslmode if sslmode is not None else ssl_param
    ssl_arg = _build_ssl_arg(effective_sslmode, sslrootcert=sslrootcert, host=url.host)
    if ssl_arg is not None:
        connect_args["ssl"] = ssl_arg

    # Neon pooled endpoints run PgBouncer in transaction mode; disable prepared statement caches.
    if _is_neon_pooler_host(url.host):
        connect_args.setdefault("statement_cache_size", 0)
        connect_args.setdefault("prepared_statement_cache_size", 0)

    cleaned_url = url.set(query=query)
    return cleaned_url, connect_args


def is_transient_db_error(
    exc: BaseException,
    *,
    include_timeout: bool = False,
) -> bool:
    """Return True only for connection-class transient DB errors safe to retry.

    Set ``include_timeout=True`` ONLY for connection establishment (e.g., Neon cold start),
    never for mid-query execution where ``TimeoutError`` indicates a slow query ``command_timeout``.
    """
    queue: list[BaseException] = [exc]
    seen: set[int] = set()

    while queue:
        current = queue.pop(0)
        obj_id = id(current)
        if obj_id in seen:
            continue
        seen.add(obj_id)

        if isinstance(current, _NON_TRANSIENT_DB_ERRORS):
            return False
        if isinstance(current, (FileNotFoundError, PermissionError, IsADirectoryError)):
            return False
        if isinstance(current, DisconnectionError):
            return True
        if isinstance(current, DBAPIError) and getattr(current, "connection_invalidated", False):
            return True
        if isinstance(current, _TRANSIENT_ASYNCPG_ERRORS):
            return True
        if isinstance(current, (ConnectionError, socket.gaierror, socket.herror)):
            return True
        if isinstance(current, TimeoutError):
            if include_timeout:
                return True
            continue
        if isinstance(current, OSError) and current.errno in _TRANSIENT_NETWORK_ERRNOS:
            return True
        if isinstance(current, asyncpg.InterfaceError):
            msg = str(current).lower()
            if any(
                marker in msg
                for marker in ("connection is closed", "connection was closed", "terminated")
            ):
                return True

        sqlstate = getattr(current, "sqlstate", None) or getattr(current, "pgcode", None)
        if isinstance(sqlstate, str) and (
            sqlstate.startswith("08") or sqlstate in _TRANSIENT_SQLSTATES
        ):
            return True

        orig = getattr(current, "orig", None)
        if isinstance(orig, BaseException):
            queue.append(orig)
        if current.__cause__ is not None:
            queue.append(current.__cause__)
        if current.__context__ is not None:
            queue.append(current.__context__)

    return False


def compute_retry_delay(
    attempt: int,
    *,
    base_delay: float = 0.2,
    max_delay: float = 2.0,
) -> float:
    """Compute bounded exponential backoff with equal jitter (in seconds)."""
    effective_base = max(base_delay, 0.0)
    effective_max = max(max_delay, effective_base)
    cap = min(effective_max, effective_base * (2 ** max(attempt - 1, 0)))
    if cap <= 0:
        return 0.0
    return random.uniform(cap * 0.5, cap)


async def retry_db_operation[T](
    operation: Callable[[], Awaitable[T]],
    *,
    max_attempts: int | None = None,
    base_delay: float | None = None,
    max_delay: float | None = None,
    sleep: Callable[[float], Awaitable[Any]] = asyncio.sleep,
    operation_name: str = "db_operation",
    retry_on_timeout: bool = False,
) -> T:
    """Execute read-only/connect ops with bounded jittered retries on transient errors."""
    cfg = get_settings()
    attempts_limit = max(1, max_attempts if max_attempts is not None else cfg.db_retry_max_attempts)
    eff_base = base_delay if base_delay is not None else cfg.db_retry_base_delay_seconds
    eff_max = max_delay if max_delay is not None else cfg.db_retry_max_delay_seconds

    for attempt in range(1, attempts_limit + 1):
        try:
            return await operation()
        except Exception as exc:
            if (
                not is_transient_db_error(exc, include_timeout=retry_on_timeout)
                or attempt >= attempts_limit
            ):
                raise
            delay = compute_retry_delay(attempt, base_delay=eff_base, max_delay=eff_max)
            logger.warning(
                "Transient database error; retrying operation",
                extra={
                    "operation": operation_name,
                    "attempt": attempt,
                    "max_attempts": attempts_limit,
                    "delay_seconds": round(delay, 4),
                    "error_type": type(exc).__name__,
                },
            )
            await sleep(delay)

    raise AssertionError("unreachable")  # pragma: no cover


def create_retrying_asyncpg_connector(
    *,
    connect_fn: Callable[..., Awaitable[Any]] = asyncpg.connect,
    max_attempts: int = 3,
    base_delay: float = 0.2,
    max_delay: float = 2.0,
    sleep: Callable[[float], Awaitable[Any]] = asyncio.sleep,
) -> Callable[..., Awaitable[Any]]:
    """Wrap asyncpg.connect with bounded jittered retries for transient connection failures."""

    async def _connect(*args: Any, **kwargs: Any) -> Any:
        try:
            return await retry_db_operation(
                lambda: connect_fn(*args, **kwargs),
                max_attempts=max_attempts,
                base_delay=base_delay,
                max_delay=max_delay,
                sleep=sleep,
                operation_name="asyncpg_connect",
                retry_on_timeout=True,
            )
        except Exception as exc:
            if isinstance(exc, DatabaseUnavailableError):
                raise
            if is_transient_db_error(exc, include_timeout=True):
                raise DatabaseUnavailableError(
                    f"Database connection unavailable ({type(exc).__name__})"
                ) from exc
            raise

    return _connect


def build_async_engine_kwargs(cfg: Settings) -> tuple[URL, dict[str, Any]]:
    """Build normalized SQLAlchemy async engine URL + pool/timeout/server_settings kwargs."""
    url, connect_args = prepare_asyncpg_connection(cfg.database_url)

    server_settings: dict[str, str] = {"application_name": cfg.db_application_name}
    # Neon -pooler uses PgBouncer transaction pooling, which rejects statement_timeout and
    # idle_in_transaction_session_timeout as startup parameters. Enforce timeouts via
    # command_timeout or DB/role defaults on pooled hosts, and pass server_settings on direct hosts.
    if not _is_neon_pooler_host(url.host):
        if cfg.db_statement_timeout_ms > 0:
            server_settings["statement_timeout"] = str(cfg.db_statement_timeout_ms)
        if cfg.db_idle_in_transaction_timeout_ms > 0:
            server_settings["idle_in_transaction_session_timeout"] = str(
                cfg.db_idle_in_transaction_timeout_ms
            )

    connect_args["timeout"] = cfg.db_connect_timeout
    connect_args["command_timeout"] = cfg.db_command_timeout
    connect_args["server_settings"] = server_settings
    connect_args["async_creator_fn"] = create_retrying_asyncpg_connector(
        max_attempts=cfg.db_retry_max_attempts,
        base_delay=cfg.db_retry_base_delay_seconds,
        max_delay=cfg.db_retry_max_delay_seconds,
    )

    engine_kwargs: dict[str, Any] = {
        "connect_args": connect_args,
        "pool_pre_ping": True,
        "pool_size": cfg.db_pool_size,
        "max_overflow": cfg.db_max_overflow,
        "pool_timeout": cfg.db_pool_timeout,
        "pool_recycle": cfg.db_pool_recycle,
    }
    return url, engine_kwargs


class Base(DeclarativeBase):
    pass


settings = get_settings()
_engine_url, _engine_kwargs = build_async_engine_kwargs(settings)
engine = create_async_engine(_engine_url, **_engine_kwargs)
AsyncSessionLocal = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    async with AsyncSessionLocal() as session:
        yield session


async def run_readonly_query[T](
    query_fn: Callable[[AsyncSession], Awaitable[T]],
    *,
    session_factory: Callable[[], Any] | None = None,
    max_attempts: int | None = None,
    base_delay: float | None = None,
    max_delay: float | None = None,
    sleep: Callable[[float], Awaitable[Any]] = asyncio.sleep,
) -> T:
    """Run a read-only database query with fresh-session retries on transient connection errors.

    Must only be used for idempotent read-only queries (never blind-retry write transactions).
    """
    factory = session_factory or AsyncSessionLocal

    async def _attempt() -> T:
        async with factory() as session:
            return await query_fn(session)

    return await retry_db_operation(
        _attempt,
        max_attempts=max_attempts,
        base_delay=base_delay,
        max_delay=max_delay,
        sleep=sleep,
        operation_name="readonly_query",
    )


async def check_db_connection(
    *,
    timeout_seconds: float | None = None,
    max_attempts: int = 2,
) -> tuple[bool, str | None]:
    cfg = get_settings()
    eff_timeout = (
        timeout_seconds if timeout_seconds is not None else cfg.readiness_check_timeout_seconds
    )

    async def _probe() -> None:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))

    try:
        await asyncio.wait_for(
            retry_db_operation(
                _probe,
                max_attempts=max_attempts,
                base_delay=0.1,
                max_delay=0.5,
                operation_name="db_readiness_probe",
            ),
            timeout=eff_timeout,
        )
        return True, None
    except Exception as exc:  # pragma: no cover - integration failure path
        err_name = type(exc).__name__
        logger.warning(
            "Database readiness check failed",
            extra={"error_type": err_name},
        )
        return False, err_name
