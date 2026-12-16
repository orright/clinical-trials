import uuid
from datetime import datetime
from typing import Any

from arq import cron
from arq.connections import RedisSettings

from app.core.config import get_settings
from app.core.database import engine
from app.core.models_registry import register_all_models
from app.ingestion.pipeline import process_document_ingestion
from app.worker_recovery import reap_stale_tasks
from app.workflow_engine.orchestrator import execute_assessment_run

# Ensure all ORM models (including tenants/users) are loaded in standalone ARQ worker
register_all_models()


async def ping_task(ctx: dict[str, Any]) -> str:
    """Minimal worker smoke task verifying ARQ execution."""
    _ = ctx
    return "pong"


async def parse_document_task(
    ctx: dict[str, Any],
    document_id: str,
    expected_updated_at: str | None = None,
) -> str:
    """ARQ background task running streaming quality filter, OCR/VLM, dedup, and PII redaction."""
    _ = ctx
    parsed_expected = datetime.fromisoformat(expected_updated_at) if expected_updated_at else None
    return await process_document_ingestion(
        uuid.UUID(document_id),
        expected_updated_at=parsed_expected,
    )


async def run_assessment_task(ctx: dict[str, Any], run_id: str) -> str:
    """ARQ background task running native Python two-stage clinical screening engine."""
    _ = ctx
    return await execute_assessment_run(uuid.UUID(run_id))


async def reap_stale_tasks_task(ctx: dict[str, Any]) -> dict[str, int]:
    """ARQ cron task reclaiming stuck document parse jobs and timed-out assessment runs."""
    _ = ctx
    return await reap_stale_tasks()


async def on_worker_shutdown(ctx: dict[str, Any]) -> None:
    """Release database connection pool cleanly after in-flight jobs drain on stop signal."""
    _ = ctx
    await engine.dispose()


class WorkerSettings:
    functions = [ping_task, parse_document_task, run_assessment_task]
    cron_jobs = [
        cron(
            reap_stale_tasks_task,
            minute=set(range(0, 60, 2)),
            second=0,
            unique=True,
            timeout=120,
        ),
    ]
    on_shutdown = on_worker_shutdown
    redis_settings = RedisSettings.from_dsn(get_settings().redis_url)
    handle_signals = True
    max_jobs = 8
    job_timeout = 600
    job_completion_wait = 620
