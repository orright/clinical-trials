import ssl
from collections.abc import AsyncGenerator
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import URL, make_url
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase

from app.core.config import get_settings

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


class Base(DeclarativeBase):
    pass


settings = get_settings()
_engine_url, _engine_connect_args = prepare_asyncpg_connection(settings.database_url)
engine = create_async_engine(
    _engine_url,
    connect_args=_engine_connect_args,
    pool_pre_ping=True,
    pool_recycle=300,
)
AsyncSessionLocal = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    async with AsyncSessionLocal() as session:
        yield session


async def check_db_connection() -> tuple[bool, str | None]:
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        return True, None
    except Exception as exc:  # pragma: no cover - integration failure path
        return False, type(exc).__name__
