import ssl

import pytest
from sqlalchemy.ext.asyncio import create_async_engine

from app.core.config import Settings
from app.core.database import prepare_asyncpg_connection


def test_neon_pooled_url_normalizes_driver_strips_libpq_params_and_enables_ssl() -> None:
    raw = (
        "postgresql://neondb_owner:synthetic-pass@ep-cool-forest-a1b2c3-pooler."
        "ap-southeast-1.aws.neon.tech/neondb?sslmode=require&channel_binding=require"
    )
    url, connect_args = prepare_asyncpg_connection(raw)

    assert url.drivername == "postgresql+asyncpg"
    assert "sslmode" not in url.query
    assert "channel_binding" not in url.query
    assert isinstance(connect_args["ssl"], ssl.SSLContext)
    assert connect_args["ssl"].verify_mode == ssl.CERT_REQUIRED
    assert connect_args["ssl"].check_hostname is True
    assert connect_args["statement_cache_size"] == 0
    assert connect_args["prepared_statement_cache_size"] == 0

    # Ensure SQLAlchemy async engine accepts the normalized URL & connect_args cleanly
    engine = create_async_engine(url, connect_args=connect_args)
    assert engine.url.drivername == "postgresql+asyncpg"


def test_neon_direct_url_with_postgres_scheme_keeps_statement_cache_and_enables_ssl() -> None:
    raw = (
        "postgres://neondb_owner:synthetic-pass@ep-cool-forest-a1b2c3."
        "ap-southeast-1.aws.neon.tech/neondb?sslmode=require&channel_binding=require"
    )
    url, connect_args = prepare_asyncpg_connection(raw)

    assert url.drivername == "postgresql+asyncpg"
    assert dict(url.query) == {}
    assert isinstance(connect_args["ssl"], ssl.SSLContext)
    assert connect_args["ssl"].verify_mode == ssl.CERT_REQUIRED
    assert "statement_cache_size" not in connect_args


def test_neon_host_without_sslmode_auto_enables_tls() -> None:
    raw = (
        "postgresql+asyncpg://neondb_owner:synthetic-pass@ep-cool-forest-a1b2c3."
        "us-east-2.aws.neon.tech/neondb"
    )
    url, connect_args = prepare_asyncpg_connection(raw)

    assert url.drivername == "postgresql+asyncpg"
    assert isinstance(connect_args["ssl"], ssl.SSLContext)
    assert connect_args["ssl"].verify_mode == ssl.CERT_REQUIRED


def test_local_postgres_url_leaves_connect_args_empty() -> None:
    raw = "postgresql+asyncpg://crassistant:crassistant_dev_pw@localhost:5432/crassistant"
    url, connect_args = prepare_asyncpg_connection(raw)

    assert url.drivername == "postgresql+asyncpg"
    assert dict(url.query) == {}
    assert connect_args == {}


def test_sslmode_variants_for_non_neon_hosts() -> None:
    _, args_disable = prepare_asyncpg_connection(
        "postgresql://user:pw@db.internal:5432/app?sslmode=disable"
    )
    assert args_disable == {"ssl": False}

    _, args_prefer = prepare_asyncpg_connection(
        "postgresql://user:pw@db.internal:5432/app?sslmode=prefer"
    )
    assert args_prefer == {"ssl": "prefer"}

    _, args_require = prepare_asyncpg_connection(
        "postgresql://user:pw@db.internal:5432/app?sslmode=require&gssencmode=disable"
    )
    assert isinstance(args_require["ssl"], ssl.SSLContext)
    assert args_require["ssl"].verify_mode == ssl.CERT_NONE
    assert args_require["ssl"].check_hostname is False

    _, args_verify_ca = prepare_asyncpg_connection(
        "postgresql://user:pw@db.internal:5432/app?sslmode=verify-ca"
    )
    assert isinstance(args_verify_ca["ssl"], ssl.SSLContext)
    assert args_verify_ca["ssl"].verify_mode == ssl.CERT_REQUIRED
    assert args_verify_ca["ssl"].check_hostname is False

    _, args_verify_full = prepare_asyncpg_connection(
        "postgresql://user:pw@db.internal:5432/app?sslmode=verify-full"
    )
    assert isinstance(args_verify_full["ssl"], ssl.SSLContext)
    assert args_verify_full["ssl"].verify_mode == ssl.CERT_REQUIRED
    assert args_verify_full["ssl"].check_hostname is True


def test_invalid_sslmode_raises_value_error() -> None:
    with pytest.raises(ValueError, match="Unsupported PostgreSQL sslmode"):
        prepare_asyncpg_connection("postgresql://user:pw@db.internal:5432/app?sslmode=invalid")


def test_migration_database_url_prefers_unpooled_setting() -> None:
    pooled = "postgresql://u:p@ep-abc-pooler.aws.neon.tech/neondb?sslmode=require"
    direct = "postgresql://u:p@ep-abc.aws.neon.tech/neondb?sslmode=require"

    s_default = Settings(database_url=pooled, database_url_unpooled="")
    assert s_default.migration_database_url == pooled

    s_unpooled = Settings(database_url=pooled, database_url_unpooled=direct)
    assert s_unpooled.migration_database_url == direct
