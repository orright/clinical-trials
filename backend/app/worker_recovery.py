import logging
import uuid
from datetime import UTC, datetime, timedelta

from arq.connections import ArqRedis
from arq.constants import (
    default_queue_name,
    in_progress_key_prefix,
    job_key_prefix,
    result_key_prefix,
    retry_key_prefix,
)
from sqlalchemy import and_, func, or_, select

from app.audit.service import record_audit_event
from app.cases.models import (
    CaseDocument,
    CaseWorkflowStatus,
    DocumentParseStatus,
    ScreeningCase,
)
from app.core.config import get_settings
from app.core.database import AsyncSessionLocal
from app.ingestion.events import publish_case_event
from app.ingestion.ocr_providers import format_exc
from app.workflow_engine.models import AssessmentRun, AssessmentRunStatus

logger = logging.getLogger(__name__)

REAPER_TIMEOUT_MESSAGE = "任务超时被系统回收，可重试"


async def close_arq_pool(pool: ArqRedis | None) -> None:
    """Close an ArqRedis pool cleanly."""
    if pool is None:
        return
    await pool.aclose()


async def clear_arq_job_keys(pool: ArqRedis, job_id: str) -> None:
    """Remove stale ARQ keys for a deterministic job_id before explicit user retry."""
    await pool.delete(
        f"{job_key_prefix}{job_id}",
        f"{result_key_prefix}{job_id}",
        f"{in_progress_key_prefix}{job_id}",
        f"{retry_key_prefix}{job_id}",
    )
    await pool.zrem(default_queue_name, job_id)


async def mark_document_enqueue_failed(doc_id: uuid.UUID, exc: Exception) -> None:
    """Compensate a committed document row back to retryable FAILED when ARQ enqueue fails."""
    now = datetime.now(UTC)
    err_detail = f"任务入队失败，可重试：{format_exc(exc)}"[:500]
    async with AsyncSessionLocal() as db:
        doc = (
            await db.execute(
                select(CaseDocument).where(CaseDocument.id == doc_id).with_for_update()
            )
        ).scalar_one_or_none()
        if doc is None or doc.parse_status not in {
            DocumentParseStatus.UPLOADING.value,
            DocumentParseStatus.VERIFYING.value,
            DocumentParseStatus.PARSING.value,
        }:
            return
        case = await db.get(ScreeningCase, doc.case_id)
        screening_id = case.screening_id if case is not None else str(doc.case_id)
        prev_status = doc.parse_status
        doc.parse_status = DocumentParseStatus.FAILED.value
        doc.error_message = err_detail
        doc.updated_at = now
        await record_audit_event(
            db,
            tenant_id=doc.tenant_id,
            study_id=doc.study_id,
            site_id=doc.site_id,
            actor_user_id=doc.uploaded_by,
            actor_name="后台任务调度器",
            actor_role="系统补偿",
            action_code="DOCUMENT_PARSE_ENQUEUE_FAILED",
            action_label="文档解析入队失败补偿",
            target_label=f"{screening_id} · {doc.original_filename}",
            detail=f"原状态={prev_status}，因队列不可用已回置为 failed（可重试）",
            extra={
                "document_id": str(doc.id),
                "case_id": str(doc.case_id),
                "previous_status": prev_status,
            },
        )
        await db.commit()


async def mark_run_enqueue_failed(run_id: uuid.UUID, exc: Exception) -> None:
    """Compensate a committed queued run back to FAILED (releasing uq_active_assessment_run)."""
    now = datetime.now(UTC)
    err_detail = f"任务入队失败，可重试：{format_exc(exc)}"[:500]
    async with AsyncSessionLocal() as db:
        run = (
            await db.execute(
                select(AssessmentRun).where(AssessmentRun.id == run_id).with_for_update()
            )
        ).scalar_one_or_none()
        if run is None or run.status != AssessmentRunStatus.QUEUED.value:
            return
        case = await db.get(ScreeningCase, run.case_id)
        screening_id = case.screening_id if case is not None else str(run.case_id)
        run.status = AssessmentRunStatus.FAILED.value
        run.error_message = err_detail
        run.completed_at = now
        if case is not None and case.active_run_id == run.id:
            case.active_run_id = None
        await record_audit_event(
            db,
            tenant_id=run.tenant_id,
            study_id=run.study_id,
            site_id=run.site_id,
            actor_user_id=run.created_by,
            actor_name="后台任务调度器",
            actor_role="系统补偿",
            action_code="ASSESSMENT_RUN_ENQUEUE_FAILED",
            action_label="审核任务入队失败补偿",
            target_label=f"{screening_id} · Run v{run.run_number}",
            detail="因队列不可用已置为 failed 并释放活动 run 占位（可重新发起审核）",
            extra={
                "run_id": str(run.id),
                "case_id": str(run.case_id),
            },
        )
        await db.commit()


async def reap_stale_tasks(now: datetime | None = None) -> dict[str, int]:
    """Reclaim timed-out documents and assessment runs so stuck jobs become retryable."""
    ref_now = now or datetime.now(UTC)
    settings = get_settings()
    parse_cutoff = ref_now - timedelta(minutes=settings.reaper_document_parse_timeout_minutes)
    upload_cutoff = ref_now - timedelta(hours=settings.reaper_document_upload_timeout_hours)
    run_cutoff = ref_now - timedelta(minutes=settings.reaper_assessment_run_timeout_minutes)

    reaped_doc_events: list[tuple[uuid.UUID, uuid.UUID]] = []
    reaped_run_events: list[tuple[uuid.UUID, uuid.UUID]] = []

    async with AsyncSessionLocal() as db:
        stale_docs = list(
            (
                await db.execute(
                    select(CaseDocument)
                    .where(
                        or_(
                            and_(
                                CaseDocument.parse_status.in_(
                                    [
                                        DocumentParseStatus.VERIFYING.value,
                                        DocumentParseStatus.PARSING.value,
                                    ]
                                ),
                                CaseDocument.updated_at < parse_cutoff,
                            ),
                            and_(
                                CaseDocument.parse_status == DocumentParseStatus.UPLOADING.value,
                                CaseDocument.updated_at < upload_cutoff,
                            ),
                        )
                    )
                    .with_for_update(skip_locked=True)
                )
            )
            .scalars()
            .all()
        )

        for doc in stale_docs:
            case = await db.get(ScreeningCase, doc.case_id)
            if case is None or case.workflow_status == CaseWorkflowStatus.DELETING.value:
                continue
            prev_status = doc.parse_status
            doc.parse_status = DocumentParseStatus.FAILED.value
            doc.error_message = REAPER_TIMEOUT_MESSAGE
            doc.updated_at = ref_now
            await record_audit_event(
                db,
                tenant_id=doc.tenant_id,
                study_id=doc.study_id,
                site_id=doc.site_id,
                actor_user_id=None,
                actor_name="后台任务回收器",
                actor_role="系统维护",
                action_code="DOCUMENT_PARSE_REAPED",
                action_label="超时回收卡死文档任务",
                target_label=f"{case.screening_id} · {doc.original_filename}",
                detail=f"文档停留于 {prev_status} 状态超过阈值，已置为 failed（可重试）",
                extra={
                    "document_id": str(doc.id),
                    "case_id": str(doc.case_id),
                    "previous_status": prev_status,
                },
            )
            reaped_doc_events.append((doc.case_id, doc.id))

        run_last_activity = func.coalesce(AssessmentRun.started_at, AssessmentRun.created_at)
        stale_runs = list(
            (
                await db.execute(
                    select(AssessmentRun)
                    .where(
                        AssessmentRun.status.in_(
                            [
                                AssessmentRunStatus.QUEUED.value,
                                AssessmentRunStatus.RUNNING.value,
                            ]
                        ),
                        run_last_activity < run_cutoff,
                    )
                    .with_for_update(skip_locked=True)
                )
            )
            .scalars()
            .all()
        )

        for run in stale_runs:
            case = await db.get(ScreeningCase, run.case_id)
            if case is None or case.workflow_status == CaseWorkflowStatus.DELETING.value:
                continue
            prev_status = run.status
            run.status = AssessmentRunStatus.FAILED.value
            run.error_message = REAPER_TIMEOUT_MESSAGE
            run.completed_at = ref_now
            if case.active_run_id == run.id:
                case.active_run_id = None
            await record_audit_event(
                db,
                tenant_id=run.tenant_id,
                study_id=run.study_id,
                site_id=run.site_id,
                actor_user_id=None,
                actor_name="后台任务回收器",
                actor_role="系统维护",
                action_code="ASSESSMENT_RUN_REAPED",
                action_label="超时回收卡死审核任务",
                target_label=f"{case.screening_id} · Run v{run.run_number}",
                detail=(
                    f"审核任务停留于 {prev_status} 状态超过阈值，"
                    "已置为 failed 并释放活动 run 占位（可重新发起审核）"
                ),
                extra={
                    "run_id": str(run.id),
                    "case_id": str(run.case_id),
                    "previous_status": prev_status,
                },
            )
            reaped_run_events.append((run.case_id, run.id))

        if reaped_doc_events or reaped_run_events:
            await db.commit()

    for case_id, doc_id in reaped_doc_events:
        try:
            await publish_case_event(
                case_id,
                "document_failed",
                {"document_id": str(doc_id), "error": REAPER_TIMEOUT_MESSAGE},
            )
        except Exception:
            logger.warning("Failed to publish SSE for reaped document %s", doc_id, exc_info=True)

    for case_id, run_id in reaped_run_events:
        try:
            await publish_case_event(
                case_id,
                "run_failed",
                {"run_id": str(run_id), "error": REAPER_TIMEOUT_MESSAGE},
            )
        except Exception:
            logger.warning("Failed to publish SSE for reaped run %s", run_id, exc_info=True)

    return {
        "reaped_documents": len(reaped_doc_events),
        "reaped_runs": len(reaped_run_events),
    }
