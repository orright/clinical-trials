"""Tenant-admin endpoints for soft-deleted case inspection and restoration."""

import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.service import record_audit_event
from app.auth.deps import AuthContext, get_auth_context, require_tenant_admin
from app.cases.document_helpers import evict_preview_cache_prefix
from app.cases.models import CaseDocument, CaseWorkflowStatus, ScreeningCase
from app.cases.retention import is_case_retention_expired
from app.cases.router import _build_case_summary, _to_doc_out
from app.cases.schemas import CaseDetailOut, DeletedCaseOut
from app.core.database import get_db
from app.ingestion.events import clear_case_cancelled
from app.projects.models import Site, Study

router = APIRouter(tags=["cases-retention"])


@router.get("/admin/cases/deleted", response_model=list[DeletedCaseOut])
async def list_deleted_cases(
    study_id: uuid.UUID | None = Query(default=None),
    auth: AuthContext = Depends(get_auth_context),
    db: AsyncSession = Depends(get_db),
) -> list[DeletedCaseOut]:
    """List soft-deleted cases within retention window (tenant admin only)."""
    require_tenant_admin(auth, "仅租户管理员可查阅已软删除案例")

    stmt = (
        select(ScreeningCase)
        .where(
            ScreeningCase.tenant_id == auth.tenant.id,
            ScreeningCase.deleted_at.is_not(None),
            ScreeningCase.workflow_status != CaseWorkflowStatus.DELETING.value,
        )
        .order_by(ScreeningCase.deleted_at.desc())
    )
    if study_id is not None:
        stmt = stmt.where(ScreeningCase.study_id == study_id)

    cases = list((await db.execute(stmt)).scalars().all())
    if not cases:
        return []

    study_ids = {c.study_id for c in cases}
    site_ids = {c.site_id for c in cases}
    case_ids = [c.id for c in cases]

    studies = {
        s.id: s
        for s in (await db.execute(select(Study).where(Study.id.in_(study_ids)))).scalars().all()
    }
    sites = {
        s.id: s
        for s in (await db.execute(select(Site).where(Site.id.in_(site_ids)))).scalars().all()
    }
    doc_counts = {
        row[0]: int(row[1])
        for row in (
            await db.execute(
                select(CaseDocument.case_id, func.count(CaseDocument.id))
                .where(CaseDocument.case_id.in_(case_ids))
                .group_by(CaseDocument.case_id)
            )
        ).all()
    }

    items: list[DeletedCaseOut] = []
    for c in cases:
        assert c.deleted_at is not None
        study = studies.get(c.study_id)
        site = sites.get(c.site_id)
        items.append(
            DeletedCaseOut(
                id=c.id,
                study_id=c.study_id,
                study_code=study.code if study else "",
                site_id=c.site_id,
                site_code=site.code if site else "",
                site_name=site.name if site else "",
                screening_id=c.screening_id,
                workflow_status=c.workflow_status,
                deleted_at=c.deleted_at,
                deleted_by=c.deleted_by,
                delete_reason=c.delete_reason,
                purge_after=c.purge_after,
                document_count=doc_counts.get(c.id, 0),
            )
        )
    return items


@router.post("/cases/{case_id}/restore", response_model=CaseDetailOut)
async def restore_deleted_case(
    case_id: uuid.UUID,
    auth: AuthContext = Depends(get_auth_context),
    db: AsyncSession = Depends(get_db),
) -> CaseDetailOut:
    """Restore a soft-deleted screening case within its retention period (tenant admin only)."""
    require_tenant_admin(auth, "仅租户管理员可恢复已删除案例")

    case = (
        await db.execute(
            select(ScreeningCase)
            .where(ScreeningCase.id == case_id, ScreeningCase.tenant_id == auth.tenant.id)
            .with_for_update()
        )
    ).scalar_one_or_none()
    if case is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="受试者案例不存在")
    if case.workflow_status == CaseWorkflowStatus.DELETING.value:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="该案例已进入物理清理流程，无法恢复",
        )
    if case.deleted_at is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="该案例处于正常状态，无需恢复",
        )
    now = datetime.now(UTC)
    if is_case_retention_expired(case, now=now):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="该案例已超过保留期并等待物理清理，无法恢复",
        )

    site = await db.get(Site, case.site_id)
    site_code = site.code if site is not None else str(case.site_id)[:8]
    screening_id = case.screening_id

    case.deleted_at = None
    case.deleted_by = None
    case.delete_reason = ""
    case.purge_after = None
    case.version += 1

    try:
        await db.flush()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"该研究中心已存在同筛选号 {screening_id} 的活跃案例，无法恢复",
        ) from exc

    await record_audit_event(
        db,
        tenant_id=auth.tenant.id,
        study_id=case.study_id,
        site_id=case.site_id,
        actor_user_id=auth.user.id,
        actor_name=auth.user.full_name,
        actor_role=auth.primary_role_label(),
        action_code="CASE_RESTORED",
        action_label="恢复已软删除案例",
        target_label=f"{site_code} · {case.screening_id}",
        detail="租户管理员在保留期内恢复案例及关联文档，原复核状态保持不变",
        extra={"case_id": str(case.id)},
    )
    await db.commit()
    await db.refresh(case)

    # Clear cancellation fence and evict any stale preview cache entries for this case
    await clear_case_cancelled(case.id)
    evict_preview_cache_prefix(f"cases/{auth.tenant.id}/{case.id}/")

    site_map = {site.id: site} if site is not None else {}
    summary, docs = await _build_case_summary(db, case, site_map)
    return CaseDetailOut(**summary.model_dump(), documents=[_to_doc_out(d) for d in docs])
