import asyncio
import json
import uuid
from typing import Literal
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.service import record_audit_event
from app.auth.deps import (
    AuthContext,
    ensure_site_access,
    ensure_study_access,
    get_auth_context,
)
from app.cases.models import CaseDocument, CaseWorkflowStatus, ScreeningCase
from app.cases.review_status import derive_review_date, derive_review_status
from app.core.database import get_db
from app.projects.models import CriteriaVersion, Site, Study
from app.reports.builder import (
    CONCLUSION_LABELS_ZH,
    WORKFLOW_LABELS_ZH,
    build_report_payload,
    render_report_html,
    render_report_json,
    render_report_markdown,
)
from app.reports.pdf_renderer import render_report_pdf
from app.reports.schemas import CaseReportArchiveItem, ReportPayload
from app.workflow_engine.models import (
    AssessmentRun,
    AssessmentRunStatus,
    CaseQuery,
    CriterionAssessment,
)

router = APIRouter(tags=["reports"])


async def _load_authorized_report(
    db: AsyncSession,
    auth: AuthContext,
    case_id: uuid.UUID,
    run_id: uuid.UUID | None,
) -> tuple[ScreeningCase, AssessmentRun, ReportPayload]:
    """Load strictly PHI-redacted report for any authorized Org/Study/Site role (incl. Auditor)."""
    case = await db.get(ScreeningCase, case_id)
    if (
        case is None
        or case.tenant_id != auth.tenant.id
        or case.deleted_at is not None
        or case.workflow_status == CaseWorkflowStatus.DELETING.value
    ):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="受试者案例不存在")
    await ensure_site_access(db, auth, case.study_id, case.site_id)

    run: AssessmentRun | None = None
    if run_id is not None:
        run = await db.get(AssessmentRun, run_id)
        if run is None or run.case_id != case.id:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="指定审核轮次不存在")
    elif case.active_run_id is not None:
        run = await db.get(AssessmentRun, case.active_run_id)
    if run is None:
        run = (
            await db.execute(
                select(AssessmentRun)
                .where(
                    AssessmentRun.case_id == case.id,
                    AssessmentRun.status == AssessmentRunStatus.COMPLETED.value,
                )
                .order_by(AssessmentRun.run_number.desc())
                .limit(1)
            )
        ).scalar_one_or_none()

    if run is None or run.status != AssessmentRunStatus.COMPLETED.value:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="该受试者尚无已完成的入排审核轮次，请先发起并完成 AI 入排审核",
        )

    study = await db.get(Study, case.study_id)
    site = await db.get(Site, case.site_id)
    if study is None or site is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="关联试验或中心不存在")

    criteria_rows = list(
        (await db.execute(select(CriterionAssessment).where(CriterionAssessment.run_id == run.id)))
        .scalars()
        .all()
    )
    documents = list(
        (
            await db.execute(
                select(CaseDocument)
                .where(CaseDocument.case_id == case.id)
                .order_by(CaseDocument.created_at.asc())
            )
        )
        .scalars()
        .all()
    )
    queries = list(
        (
            await db.execute(
                select(CaseQuery)
                .where(CaseQuery.case_id == case.id)
                .order_by(CaseQuery.created_at.desc())
            )
        )
        .scalars()
        .all()
    )
    protocol_version = run.protocol_version
    if not protocol_version:
        cv = await db.get(CriteriaVersion, run.criteria_version_id)
        if cv is not None:
            protocol_version = cv.protocol_version

    payload = build_report_payload(
        study=study,
        site=site,
        case=case,
        run=run,
        criteria_rows=criteria_rows,
        documents=documents,
        queries=queries,
        protocol_version=protocol_version,
    )
    return case, run, payload


@router.get("/studies/{study_id}/reports", response_model=list[CaseReportArchiveItem])
async def list_study_report_archives(
    study_id: uuid.UUID,
    auth: AuthContext = Depends(get_auth_context),
    db: AsyncSession = Depends(get_db),
) -> list[CaseReportArchiveItem]:
    """List authorized cases in a study along with their latest completed run summary."""
    study = await ensure_study_access(db, auth, study_id)
    authorized_sites = auth.authorized_site_ids(study.id)

    stmt = (
        select(ScreeningCase)
        .where(
            ScreeningCase.study_id == study.id,
            ScreeningCase.tenant_id == auth.tenant.id,
            ScreeningCase.deleted_at.is_(None),
            ScreeningCase.workflow_status != CaseWorkflowStatus.DELETING.value,
        )
        .order_by(ScreeningCase.updated_at.desc())
    )
    if authorized_sites is not None:
        if not authorized_sites:
            return []
        stmt = stmt.where(ScreeningCase.site_id.in_(authorized_sites))

    cases = list((await db.execute(stmt)).scalars().all())
    if not cases:
        return []

    site_map = {
        s.id: s
        for s in (await db.execute(select(Site).where(Site.id.in_({c.site_id for c in cases}))))
        .scalars()
        .all()
    }
    case_ids = [c.id for c in cases]
    docs = list(
        (await db.execute(select(CaseDocument).where(CaseDocument.case_id.in_(case_ids))))
        .scalars()
        .all()
    )
    all_runs = list(
        (
            await db.execute(
                select(AssessmentRun)
                .where(AssessmentRun.case_id.in_(case_ids))
                .order_by(AssessmentRun.run_number.desc())
            )
        )
        .scalars()
        .all()
    )
    versions = list(
        (await db.execute(select(CriteriaVersion).where(CriteriaVersion.study_id == study.id)))
        .scalars()
        .all()
    )
    version_map = {v.id: v for v in versions}

    docs_by_case: dict[uuid.UUID, list[CaseDocument]] = {}
    for d in docs:
        docs_by_case.setdefault(d.case_id, []).append(d)

    latest_any_run_by_case: dict[uuid.UUID, AssessmentRun] = {}
    latest_run_by_case: dict[uuid.UUID, AssessmentRun] = {}
    for r in all_runs:
        latest_any_run_by_case.setdefault(r.case_id, r)
        if r.status == AssessmentRunStatus.COMPLETED.value:
            latest_run_by_case.setdefault(r.case_id, r)

    items: list[CaseReportArchiveItem] = []
    for c in cases:
        site = site_map.get(c.site_id)
        cdocs = docs_by_case.get(c.id, [])
        latest_run = latest_run_by_case.get(c.id)
        latest_any = latest_any_run_by_case.get(c.id)
        review_status, review_status_zh = derive_review_status(
            workflow_status=c.workflow_status,
            latest_run_status=latest_any.status if latest_any else None,
            has_completed_run=latest_run is not None,
        )
        proto_ver: str | None = None
        if latest_run is not None:
            proto_ver = latest_run.protocol_version or (
                version_map[latest_run.criteria_version_id].protocol_version
                if latest_run.criteria_version_id in version_map
                else None
            )
        items.append(
            CaseReportArchiveItem(
                case_id=c.id,
                screening_id=c.screening_id,
                site_code=site.code if site else "",
                site_name=site.name if site else "",
                workflow_status=c.workflow_status,
                workflow_status_zh=WORKFLOW_LABELS_ZH.get(c.workflow_status, c.workflow_status),
                review_status=review_status.value,
                review_status_zh=review_status_zh,
                review_date=derive_review_date(latest_run.completed_at if latest_run else None),
                protocol_version=proto_ver,
                derived_sex=c.derived_sex or "未提取",
                derived_age_label=c.derived_age_label or "未提取",
                document_count=len(cdocs),
                valid_pages=sum(d.valid_page_count for d in cdocs),
                total_pages=sum(d.page_count for d in cdocs),
                latest_run_id=latest_run.id if latest_run else None,
                latest_run_number=latest_run.run_number if latest_run else None,
                criteria_version_label=latest_run.criteria_version_label if latest_run else None,
                overall_conclusion=latest_run.overall_conclusion if latest_run else None,
                overall_conclusion_zh=(
                    CONCLUSION_LABELS_ZH.get(
                        latest_run.overall_conclusion, latest_run.overall_conclusion
                    )
                    if latest_run
                    else None
                ),
                updated_at=c.updated_at,
            )
        )
    return items


@router.get("/cases/{case_id}/report", response_model=ReportPayload)
async def get_case_report_preview(
    case_id: uuid.UUID,
    run_id: uuid.UUID | None = Query(default=None),
    auth: AuthContext = Depends(get_auth_context),
    db: AsyncSession = Depends(get_db),
) -> ReportPayload:
    """Return structured, strictly PHI-free report payload for online preview."""
    _, _, payload = await _load_authorized_report(db, auth, case_id, run_id)
    return payload


@router.get("/cases/{case_id}/report/export")
async def export_case_report(
    case_id: uuid.UUID,
    format: Literal["pdf", "markdown", "json"] = Query(default="pdf"),
    run_id: uuid.UUID | None = Query(default=None),
    auth: AuthContext = Depends(get_auth_context),
    db: AsyncSession = Depends(get_db),
) -> Response:
    """Export formal PDF (WeasyPrint/CJK), Markdown, or JSON report and record audit log."""
    case, run, payload = await _load_authorized_report(db, auth, case_id, run_id)
    tenant_id = auth.tenant.id
    actor_user_id = auth.user.id
    actor_name = auth.user.full_name
    actor_role = auth.primary_role_label()
    screening_id = case.screening_id
    study_id = case.study_id
    site_id = case.site_id
    run_number = run.run_number
    criteria_version_label = run.criteria_version_label
    # Release read-only DB transaction before CPU-bound PDF rendering so
    # idle_in_transaction_session_timeout is never tripped on large reports.
    await db.rollback()

    engine_used = format
    if format == "pdf":
        html_str = render_report_html(payload)
        content_bytes, engine_used = await asyncio.to_thread(render_report_pdf, payload, html_str)
        media_type = "application/pdf"
        ext = "pdf"
    elif format == "markdown":
        content_bytes = render_report_markdown(payload).encode("utf-8")
        media_type = "text/markdown; charset=utf-8"
        ext = "md"
    else:
        content_bytes = json.dumps(
            render_report_json(payload), ensure_ascii=False, indent=2
        ).encode("utf-8")
        media_type = "application/json; charset=utf-8"
        ext = "json"

    filename_utf8 = f"{screening_id}-Run-v{run_number}-筛选期入选评估.{ext}"
    ascii_fallback = f"{screening_id}-Run-v{run_number}-screening-assessment.{ext}"

    await record_audit_event(
        db,
        tenant_id=tenant_id,
        study_id=study_id,
        site_id=site_id,
        actor_user_id=actor_user_id,
        actor_name=actor_name,
        actor_role=actor_role,
        action_code="REPORT_EXPORTED",
        action_label=f"导出正式评估报告 ({format.upper()})",
        target_label=f"{screening_id} · Run v{run_number}",
        detail=f"格式={format}，渲染引擎={engine_used}，版本={criteria_version_label}，脱敏输出",
    )
    await db.commit()

    return Response(
        content=content_bytes,
        media_type=media_type,
        headers={
            "Content-Disposition": (
                f'attachment; filename="{ascii_fallback}"; '
                f"filename*=UTF-8''{quote(filename_utf8)}"
            ),
            "X-Report-Engine": engine_used,
            "Cache-Control": "no-store",
        },
    )
