import uuid
from typing import Any

from arq.connections import RedisSettings

from app.core.config import get_settings
from app.core.models_registry import register_all_models
from app.ingestion.pipeline import process_document_ingestion
from app.workflow_engine.orchestrator import execute_assessment_run

# Ensure all ORM models (including organizations/users) are loaded in standalone ARQ worker
register_all_models()


async def ping_task(ctx: dict[str, Any]) -> str:
    """Minimal worker smoke task verifying ARQ execution."""
    _ = ctx
    return "pong"


async def parse_document_task(ctx: dict[str, Any], document_id: str) -> str:
    """ARQ background task running streaming quality filter, OCR/VLM, dedup, and PII redaction."""
    _ = ctx
    return await process_document_ingestion(uuid.UUID(document_id))


async def run_assessment_task(ctx: dict[str, Any], run_id: str) -> str:
    """ARQ background task running native Python two-stage clinical screening engine."""
    _ = ctx
    return await execute_assessment_run(uuid.UUID(run_id))


class WorkerSettings:
    functions = [ping_task, parse_document_task, run_assessment_task]
    redis_settings = RedisSettings.from_dsn(get_settings().redis_url)
    max_jobs = 8
    job_timeout = 600
