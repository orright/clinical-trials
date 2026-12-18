import asyncio
import json
import logging
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, Header, HTTPException, status
from fastapi.responses import StreamingResponse
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.service import record_audit_event
from app.auth.deps import AuthContext, ensure_site_access, ensure_study_access, get_auth_context
from app.cases.document_helpers import evict_preview_cache_prefix
from app.cases.models import (
    CaseDocument,
    CaseWorkflowStatus,
    DocumentParseStatus,
    ScreeningCase,
)
from app.cases.review_status import derive_review_date, derive_review_status
from app.cases.schemas import (
    CaseCreateRequest,
    CaseDeleteRequest,
    CaseDetailOut,
    CasePurgeReceiptOut,
    CaseSummaryOut,
    DocumentOut,
)
from app.core.config import get_settings
from app.core.database import get_db
from app.core.redis_client import get_redis
from app.ingestion.events import (
    mark_case_cancelled,
    mark_document_cancelled,
    sse_channel,
    sse_log_key,
)
from app.projects.models import CriteriaVersion, CriteriaVersionStatus, Site, StudyRole
from app.workflow_engine.models import AssessmentRun, AssessmentRunStatus

logger = logging.getLogger(__name__)

router = APIRouter(tags=["cases"])

_CASE_WRITE_ROLES = {StudyRole.ADMIN, StudyRole.PM, StudyRole.CRA, StudyRole.CRC}


def _to_doc_out(doc: CaseDocument) -> DocumentOut:
    return DocumentOut(
        id=doc.id,
        case_id=doc.case_id,
        original_filename=doc.original_filename,
        mime_type=doc.mime_type,
        detected_extension=doc.detected_extension,
        file_size_bytes=doc.file_size_bytes,
        sha256_hash=doc.sha256_hash,
        page_count=doc.page_count,
        valid_page_count=doc.valid_page_count,
        filtered_page_count=doc.filtered_page_count,
        parse_status=doc.parse_status,
        parse_provider=doc.parse_provider,
        error_message=doc.error_message,
        document_category=doc.document_category,
        created_at=doc.created_at,
        updated_at=doc.updated_at,
    )


async def _load_study_default_version(
    db: AsyncSession,
    study_id: uuid.UUID,
) -> CriteriaVersion | None:
    return (
        await db.execute(
            select(CriteriaVersion)
            .where(
                CriteriaVersion.study_id == study_id,
                CriteriaVersion.status == CriteriaVersionStatus.PUBLISHED.value,
            )
            .order_by(CriteriaVersion.published_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()


async def _build_case_summary(
    db: AsyncSession,
    case: ScreeningCase,
    site_map: dict[uuid.UUID, Site],
    *,
    default_version: CriteriaVersion | None = None,
    version_map: dict[uuid.UUID, CriteriaVersion] | None = None,
) -> tuple[CaseSummaryOut, list[CaseDocument]]:
    docs = list(
        (
            await db.execute(
                select(CaseDocument)
                .where(CaseDocument.case_id == case.id)
                .order_by(CaseDocument.created_at.desc())
            )
        )
        .scalars()
        .all()
    )
    runs = list(
        (
            await db.execute(
                select(AssessmentRun)
                .where(AssessmentRun.case_id == case.id)
                .order_by(AssessmentRun.run_number.desc())
            )
        )
        .scalars()
        .all()
    )
    latest_run = runs[0] if runs else None
    completed_run = next(
        (r for r in runs if r.status == AssessmentRunStatus.COMPLETED.value),
        None,
    )
    bound_run = completed_run or latest_run
    protocol_version: str | None = None
    criteria_version_label: str | None = None
    if bound_run is not None:
        criteria_version_label = bound_run.criteria_version_label or None
        protocol_version = bound_run.protocol_version
        if not protocol_version:
            cv = (
                version_map.get(bound_run.criteria_version_id)
                if version_map is not None
                else await db.get(CriteriaVersion, bound_run.criteria_version_id)
            )
            if cv is not None:
                protocol_version = cv.protocol_version
    else:
        fallback_cv = (
            default_version
            if default_version is not None
            else await _load_study_default_version(db, case.study_id)
        )
        if fallback_cv is not None:
            criteria_version_label = fallback_cv.version_label
            protocol_version = fallback_cv.protocol_version

    review_status, review_status_zh = derive_review_status(
        workflow_status=case.workflow_status,
        latest_run_status=latest_run.status if latest_run else None,
        has_completed_run=completed_run is not None,
    )
    review_date = derive_review_date(completed_run.completed_at if completed_run else None)

    site = site_map.get(case.site_id) or await db.get(Site, case.site_id)
    summary = CaseSummaryOut(
        id=case.id,
        study_id=case.study_id,
        site_id=case.site_id,
        site_code=site.code if site else "",
        site_name=site.name if site else "",
        screening_id=case.screening_id,
        screening_date=case.screening_date,
        icf_date=case.icf_date,
        planned_dosing_date=case.planned_dosing_date,
        workflow_status=case.workflow_status,
        review_status=review_status.value,
        review_status_zh=review_status_zh,
        review_date=review_date,
        protocol_version=protocol_version,
        criteria_version_label=criteria_version_label,
        version=case.version,
        derived_sex=case.derived_sex,
        derived_age_label=case.derived_age_label,
        identity_alert_level=case.identity_alert_level,
        identity_discrepancies=list(case.identity_discrepancies_jsonb or []),
        active_run_id=case.active_run_id,
        document_count=len(docs),
        total_pages=sum(d.page_count for d in docs),
        valid_pages=sum(d.valid_page_count for d in docs),
        filtered_pages=sum(d.filtered_page_count for d in docs),
        parsing_documents=sum(
            1
            for d in docs
            if d.parse_status
            in {
                DocumentParseStatus.UPLOADING.value,
                DocumentParseStatus.VERIFYING.value,
                DocumentParseStatus.PARSING.value,
            }
        ),
        created_at=case.created_at,
        updated_at=case.updated_at,
    )
    return summary, docs


@router.get("/studies/{study_id}/cases", response_model=list[CaseSummaryOut])
async def list_study_cases(
    study_id: uuid.UUID,
    auth: AuthContext = Depends(get_auth_context),
    db: AsyncSession = Depends(get_db),
) -> list[CaseSummaryOut]:
    study = await ensure_study_access(db, auth, study_id)
    stmt = select(ScreeningCase).where(
        ScreeningCase.tenant_id == auth.tenant.id,
        ScreeningCase.study_id == study.id,
        ScreeningCase.deleted_at.is_(None),
        ScreeningCase.workflow_status != CaseWorkflowStatus.DELETING.value,
    )
    authorized_sites = auth.authorized_site_ids(study.id)
    if authorized_sites is not None:
        if not authorized_sites:
            return []
        stmt = stmt.where(ScreeningCase.site_id.in_(authorized_sites))

    cases = list((await db.execute(stmt.order_by(ScreeningCase.created_at.desc()))).scalars().all())
    sites = list((await db.execute(select(Site).where(Site.study_id == study.id))).scalars().all())
    site_map = {s.id: s for s in sites}
    versions = list(
        (await db.execute(select(CriteriaVersion).where(CriteriaVersion.study_id == study.id)))
        .scalars()
        .all()
    )
    version_map = {v.id: v for v in versions}
    default_version = await _load_study_default_version(db, study.id)
    return [
        (
            await _build_case_summary(
                db,
                c,
                site_map,
                default_version=default_version,
                version_map=version_map,
            )
        )[0]
        for c in cases
    ]


@router.post(
    "/studies/{study_id}/sites/{site_id}/cases",
    response_model=CaseDetailOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_screening_case(
    study_id: uuid.UUID,
    site_id: uuid.UUID,
    payload: CaseCreateRequest,
    auth: AuthContext = Depends(get_auth_context),
    db: AsyncSession = Depends(get_db),
) -> CaseDetailOut:
    study, site = await ensure_site_access(
        db, auth, study_id, site_id, allowed_roles=_CASE_WRITE_ROLES
    )
    case = ScreeningCase(
        tenant_id=auth.tenant.id,
        study_id=study.id,
        site_id=site.id,
        screening_id=payload.screening_id.upper(),
        screening_date=payload.screening_date,
        icf_date=payload.icf_date,
        planned_dosing_date=payload.planned_dosing_date,
        workflow_status=CaseWorkflowStatus.OPEN.value,
        created_by=auth.user.id,
    )
    db.add(case)
    try:
        await db.flush()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"筛选号 {case.screening_id} 在该研究中心已存在",
        ) from exc

    await record_audit_event(
        db,
        tenant_id=auth.tenant.id,
        study_id=study.id,
        site_id=site.id,
        actor_user_id=auth.user.id,
        actor_name=auth.user.full_name,
        actor_role=auth.primary_role_label(),
        action_code="CASE_CREATED",
        action_label="新建受试者筛查档案",
        target_label=f"{site.code} · {case.screening_id}",
        detail=f"按筛选号建档（审核日期 {case.screening_date.isoformat()}）",
    )
    await db.commit()
    summary, docs = await _build_case_summary(db, case, {site.id: site})
    return CaseDetailOut(**summary.model_dump(), documents=[_to_doc_out(d) for d in docs])


@router.get("/cases/by-screening/{screening_id}", response_model=CaseDetailOut)
async def resolve_case_by_screening_id(
    screening_id: str,
    auth: AuthContext = Depends(get_auth_context),
    db: AsyncSession = Depends(get_db),
) -> CaseDetailOut:
    case = (
        await db.execute(
            select(ScreeningCase)
            .where(
                ScreeningCase.tenant_id == auth.tenant.id,
                ScreeningCase.screening_id == screening_id.strip().upper(),
                ScreeningCase.deleted_at.is_(None),
                ScreeningCase.workflow_status != CaseWorkflowStatus.DELETING.value,
            )
            .order_by(ScreeningCase.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if case is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="受试者案例不存在")
    _, site = await ensure_site_access(db, auth, case.study_id, case.site_id)
    summary, docs = await _build_case_summary(db, case, {site.id: site})
    return CaseDetailOut(**summary.model_dump(), documents=[_to_doc_out(d) for d in docs])


@router.get("/cases/{case_id}", response_model=CaseDetailOut)
async def get_case_detail(
    case_id: uuid.UUID,
    auth: AuthContext = Depends(get_auth_context),
    db: AsyncSession = Depends(get_db),
) -> CaseDetailOut:
    case = await db.get(ScreeningCase, case_id)
    if (
        case is None
        or case.tenant_id != auth.tenant.id
        or case.deleted_at is not None
        or case.workflow_status == CaseWorkflowStatus.DELETING.value
    ):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="受试者案例不存在")
    _, site = await ensure_site_access(db, auth, case.study_id, case.site_id)
    summary, docs = await _build_case_summary(db, case, {site.id: site})
    return CaseDetailOut(**summary.model_dump(), documents=[_to_doc_out(d) for d in docs])


@router.delete("/cases/{case_id}", response_model=CasePurgeReceiptOut)
async def purge_screening_case(
    case_id: uuid.UUID,
    payload: CaseDeleteRequest | None = None,
    auth: AuthContext = Depends(get_auth_context),
    db: AsyncSession = Depends(get_db),
) -> CasePurgeReceiptOut:
    """Soft-delete a screening case with configurable retention; physical purge runs via cron."""
    case = (
        await db.execute(
            select(ScreeningCase)
            .where(ScreeningCase.id == case_id, ScreeningCase.tenant_id == auth.tenant.id)
            .with_for_update()
        )
    ).scalar_one_or_none()
    if (
        case is None
        or case.deleted_at is not None
        or case.workflow_status == CaseWorkflowStatus.DELETING.value
    ):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="受试者案例不存在")

    study, site = await ensure_site_access(
        db, auth, case.study_id, case.site_id, allowed_roles=_CASE_WRITE_ROLES
    )
    screening_id = case.screening_id
    reason = payload.reason.strip() if payload and payload.reason else "授权成员发起软删除"
    retention_days = get_settings().case_soft_delete_retention_days
    now = datetime.now(UTC)
    purge_after = now + timedelta(days=retention_days)

    case.deleted_at = now
    case.deleted_by = auth.user.id
    case.delete_reason = reason
    case.purge_after = purge_after
    case.version += 1

    # Synchronously cancel active child runs and in-flight parsing docs in the same transaction
    # so restoring the case later cannot be deadlocked by uq_active_assessment_run or zombie docs.
    await db.execute(
        update(AssessmentRun)
        .where(
            AssessmentRun.case_id == case.id,
            AssessmentRun.status.in_(
                [AssessmentRunStatus.QUEUED.value, AssessmentRunStatus.RUNNING.value]
            ),
        )
        .values(status=AssessmentRunStatus.CANCELLED.value, completed_at=now)
    )
    cancelled_doc_ids = list(
        (
            await db.execute(
                update(CaseDocument)
                .where(
                    CaseDocument.case_id == case.id,
                    CaseDocument.parse_status.in_(
                        [DocumentParseStatus.VERIFYING.value, DocumentParseStatus.PARSING.value]
                    ),
                )
                .values(parse_status=DocumentParseStatus.CANCELLED.value)
                .returning(CaseDocument.id)
            )
        )
        .scalars()
        .all()
    )

    await record_audit_event(
        db,
        tenant_id=auth.tenant.id,
        study_id=study.id,
        site_id=site.id,
        actor_user_id=auth.user.id,
        actor_name=auth.user.full_name,
        actor_role=auth.primary_role_label(),
        action_code="CASE_SOFT_DELETED",
        action_label="软删除受试者案例",
        target_label=f"{site.code} · {screening_id}",
        detail=(
            f"{reason}（已移入回收站，对象与数据保留 {retention_days} 天至 "
            f"{purge_after.date().isoformat()}，到期后由后台任务物理清理）"
        ),
        extra={
            "case_id": str(case_id),
            "retention_days": retention_days,
            "purge_after": purge_after.isoformat(),
        },
    )
    await db.commit()

    # Stop in-flight workers (per-doc + case-level fences) and invalidate process-local cache
    await mark_case_cancelled(case_id)
    for cancelled_doc_id in cancelled_doc_ids:
        await mark_document_cancelled(case_id, cancelled_doc_id)
    evict_preview_cache_prefix(f"cases/{auth.tenant.id}/{case_id}/")

    return CasePurgeReceiptOut(
        case_id=case_id,
        screening_id=screening_id,
        purged_storage_objects=0,
        status="soft_deleted",
        deleted_at=now,
        purge_after=purge_after,
        retention_days=retention_days,
    )


@router.get("/cases/{case_id}/events")
async def stream_case_events(
    case_id: uuid.UUID,
    last_event_id: str | None = Header(default=None, alias="Last-Event-ID"),
    auth: AuthContext = Depends(get_auth_context),
    db: AsyncSession = Depends(get_db),
) -> StreamingResponse:
    """Authenticated SSE stream (Authorization Bearer header only; zero query JWT)."""
    case = await db.get(ScreeningCase, case_id)
    if (
        case is None
        or case.tenant_id != auth.tenant.id
        or case.deleted_at is not None
        or case.workflow_status == CaseWorkflowStatus.DELETING.value
    ):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="受试者案例不存在")
    await ensure_site_access(db, auth, case.study_id, case.site_id)

    async def event_generator() -> AsyncIterator[str]:
        redis = get_redis()
        # 1. Replay buffered events after Last-Event-ID for resilient reconnect
        history = await redis.lrange(sse_log_key(case_id), 0, -1)  # type: ignore[misc]
        seen_marker = last_event_id is None
        for raw in history:
            try:
                parsed = json.loads(raw)
            except Exception as exc:
                logger.warning(
                    "Skipping malformed SSE history event",
                    extra={"case_id": str(case_id), "error_type": type(exc).__name__},
                )
                continue
            ev_id = str(parsed.get("id", ""))
            if not seen_marker:
                if ev_id == last_event_id:
                    seen_marker = True
                continue
            yield (
                f"id: {ev_id}\n"
                f"event: {parsed.get('event', 'message')}\n"
                f"data: {json.dumps(parsed.get('data', {}), ensure_ascii=False)}\n\n"
            )

        # 2. Emit initial connected frame so client confirms stream open in < 1s
        conn_payload = json.dumps({"case_id": str(case_id), "ts": datetime.now(UTC).isoformat()})
        yield f"event: connected\ndata: {conn_payload}\n\n"

        # 3. Subscribe to Redis Pub/Sub with 20s heartbeat comments
        pubsub = redis.pubsub()
        await pubsub.subscribe(sse_channel(case_id))
        try:
            while True:
                msg = await pubsub.get_message(ignore_subscribe_messages=True, timeout=20.0)
                if msg is None:
                    yield ": heartbeat\n\n"
                    await asyncio.sleep(0.05)
                    continue
                raw_data = msg.get("data")
                if not isinstance(raw_data, str):
                    continue
                try:
                    parsed = json.loads(raw_data)
                except Exception as exc:
                    logger.warning(
                        "Skipping malformed SSE live event",
                        extra={"case_id": str(case_id), "error_type": type(exc).__name__},
                    )
                    continue
                yield (
                    f"id: {parsed.get('id', '')}\n"
                    f"event: {parsed.get('event', 'message')}\n"
                    f"data: {json.dumps(parsed.get('data', {}), ensure_ascii=False)}\n\n"
                )
        finally:
            await pubsub.unsubscribe(sse_channel(case_id))
            await pubsub.close()

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
