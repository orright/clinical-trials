import asyncio
import contextlib
import logging
import os
import socket
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

from arq import cron
from arq.connections import RedisSettings

from app.cases.retention import purge_expired_soft_deleted_cases
from app.core.config import get_settings
from app.core.database import engine
from app.core.logging import configure_logging
from app.core.models_registry import register_all_models
from app.core.readiness import record_worker_heartbeat, remove_worker_heartbeat
from app.ingestion.pipeline import process_document_ingestion
from app.ingestion.reconcile import run_daily_storage_reconciliation_all_tenants
from app.privacy.vault import verify_pii_keyring_on_startup
from app.worker_recovery import reap_stale_tasks
from app.workflow_engine.orchestrator import execute_assessment_run

# Ensure all ORM models (including tenants/users) are loaded in standalone ARQ worker
register_all_models()

logger = logging.getLogger(__name__)


async def _heartbeat_loop(worker_id: str, interval_seconds: float) -> None:
    while True:
        await asyncio.sleep(interval_seconds)
        try:
            await record_worker_heartbeat(worker_id)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.warning(
                "Worker periodic heartbeat write failed",
                extra={"worker_id": worker_id, "error_type": type(exc).__name__},
            )


async def worker_startup(ctx: dict[str, Any]) -> None:
    """Configure structured logs and launch periodic Redis worker heartbeat."""
    settings = get_settings()
    configure_logging(
        level=settings.log_level,
        log_format=settings.log_format,
        service=f"{settings.app_name}-worker",
        env=settings.app_env,
    )
    await verify_pii_keyring_on_startup()
    worker_id = f"{socket.gethostname()}:{os.getpid()}:{uuid.uuid4().hex[:6]}"
    ctx["worker_id"] = worker_id
    id_path = Path(settings.worker_id_file)
    try:
        id_path.write_text(worker_id, encoding="utf-8")
        ctx["worker_id_file"] = str(id_path)
    except OSError as exc:
        logger.warning(
            "Failed to persist worker_id file for local healthcheck",
            extra={"worker_id": worker_id, "error_type": type(exc).__name__},
        )

    try:
        await record_worker_heartbeat(worker_id)
    except Exception as exc:
        logger.warning(
            "Initial worker heartbeat write failed",
            extra={"worker_id": worker_id, "error_type": type(exc).__name__},
        )

    interval = max(1.0, float(settings.worker_heartbeat_interval_seconds))
    ctx["heartbeat_task"] = asyncio.create_task(
        _heartbeat_loop(worker_id, interval),
        name=f"worker-heartbeat-{worker_id}",
    )
    logger.info("ARQ worker started", extra={"worker_id": worker_id})


async def worker_shutdown(ctx: dict[str, Any]) -> None:
    """Cancel heartbeat task and remove worker entry cleanly on shutdown."""
    task = ctx.get("heartbeat_task")
    if isinstance(task, asyncio.Task):
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task

    worker_id = ctx.get("worker_id")
    if isinstance(worker_id, str) and worker_id:
        try:
            await remove_worker_heartbeat(worker_id)
        except Exception as exc:
            logger.warning(
                "Failed to remove worker heartbeat on shutdown",
                extra={"worker_id": worker_id, "error_type": type(exc).__name__},
            )
    id_file = ctx.get("worker_id_file")
    if isinstance(id_file, str) and id_file:
        with contextlib.suppress(OSError):
            Path(id_file).unlink(missing_ok=True)
    await engine.dispose()
    logger.info("ARQ worker stopped", extra={"worker_id": worker_id})


# Preserve P1-a alias for callers/tests referencing on_worker_shutdown
on_worker_shutdown = worker_shutdown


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


async def purge_expired_cases_cron(ctx: dict[str, Any]) -> dict[str, int]:
    """Daily ARQ cron physically purging soft-deleted cases past retention deadline."""
    _ = ctx
    res = await purge_expired_soft_deleted_cases()
    return {
        "scanned_cases": res.scanned_cases,
        "purged_cases": res.purged_cases,
        "failed_cases": res.failed_cases,
        "purged_storage_objects": res.purged_storage_objects,
    }


async def reconcile_storage_cron(ctx: dict[str, Any]) -> dict[str, int]:
    """Daily ARQ cron generating read-only DB vs S3/COS storage reconciliation reports."""
    _ = ctx
    return await run_daily_storage_reconciliation_all_tenants()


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
        cron(purge_expired_cases_cron, hour={2}, minute={0}),
        cron(reconcile_storage_cron, hour={3}, minute={0}),
    ]
    on_startup = worker_startup
    on_shutdown = worker_shutdown
    redis_settings = RedisSettings.from_dsn(get_settings().redis_url)
    handle_signals = True
    max_jobs = 8
    job_timeout = 600
    job_completion_wait = 620
