import uuid
from datetime import UTC, datetime

from arq import create_pool
from arq.connections import ArqRedis, RedisSettings
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.service import record_audit_event
from app.auth.deps import AuthContext, ensure_site_access, get_auth_context
from app.cases.models import (
    CaseDocument,
    CaseWorkflowStatus,
    DocumentParseStatus,
    ScreeningCase,
)
from app.core.config import get_settings
from app.core.database import get_db
from app.projects.models import CriteriaVersion, CriteriaVersionStatus, StudyRole
from app.schemas.criteria import IMPACT_LABELS_ZH, EligibilityImpact
from app.worker_recovery import close_arq_pool, mark_run_enqueue_failed
from app.workflow_engine.models import (
    AssessmentRun,
    AssessmentRunStatus,
    CriterionAssessment,
)
from app.workflow_engine.orchestrator import _compute_overall_conclusion, execute_assessment_run
from app.workflow_engine.schemas import (
    AssessmentRunDetailOut,
    AssessmentRunSummaryOut,
    CaseWorkflowTransitionRequest,
    CreateRunRequest,
    CriterionAssessmentOut,
    HumanOverrideRequest,
)
from app.workflow_engine.stage3_synthesizer import enforce_final_conclusion_consistency

router = APIRouter(prefix="/cases/{case_id}", tags=["workflow-engine"])

_RUN_TRIGGER_ROLES = {StudyRole.ADMIN, StudyRole.PM, StudyRole.CRA, StudyRole.CRC}
_REVIEW_DECISION_ROLES = {StudyRole.ADMIN, StudyRole.PM, StudyRole.CRA}


def _to_criterion_out(row: CriterionAssessment) -> CriterionAssessmentOut:
    eff = row.human_verdict or row.eligibility_impact
    try:
        eff_label = IMPACT_LABELS_ZH[EligibilityImpact(eff)]
    except ValueError:
        eff_label = row.impact_label_zh
    return CriterionAssessmentOut(
        id=row.id,
        criterion_id=row.criterion_id,
        criterion_code=row.criterion_code,
        criterion_type=row.criterion_type,
        sort_order=row.sort_order,
        criterion_text=row.criterion_text,
        evidence_policy=row.evidence_policy,
        condition_match=row.condition_match,
        eligibility_impact=row.eligibility_impact,
        impact_label_zh=row.impact_label_zh,
        effective_impact=eff,
        effective_label_zh=eff_label,
        deterministic_check=row.deterministic_check_jsonb,
        evidences=list(row.evidences_jsonb or []),
        evidence_hash=row.evidence_hash,
        reasoning=row.reasoning,
        human_verdict=row.human_verdict,
        human_note=row.human_note,
        human_reviewer_name=row.human_reviewer_name,
        human_reviewed_at=row.human_reviewed_at,
        inherited_from_run_id=row.inherited_from_run_id,
        needs_re_review=row.needs_re_review,
    )


def _to_run_summary(run: AssessmentRun) -> AssessmentRunSummaryOut:
    return AssessmentRunSummaryOut(
        id=run.id,
        case_id=run.case_id,
        run_number=run.run_number,
        criteria_version_id=run.criteria_version_id,
        criteria_version_label=run.criteria_version_label,
        protocol_version=run.protocol_version,
        frozen_document_ids=list(run.frozen_document_ids_jsonb or []),
        status=run.status,
        llm_provider=run.llm_provider,
        llm_model=run.llm_model,
        overall_conclusion=run.overall_conclusion,
        error_message=run.error_message,
        started_at=run.started_at,
        completed_at=run.completed_at,
        created_at=run.created_at,
    )


async def _load_case(
    db: AsyncSession,
    auth: AuthContext,
    case_id: uuid.UUID,
    *,
    allowed_roles: set[StudyRole] | None = None,
    for_update: bool = False,
) -> ScreeningCase:
    stmt = select(ScreeningCase).where(
        ScreeningCase.id == case_id,
        ScreeningCase.tenant_id == auth.tenant.id,
    )
    if for_update:
        stmt = stmt.with_for_update()
    case = (await db.execute(stmt)).scalar_one_or_none()
    if (
        case is None
        or case.deleted_at is not None
        or case.workflow_status == CaseWorkflowStatus.DELETING.value
    ):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="受试者案例不存在")
    await ensure_site_access(db, auth, case.study_id, case.site_id, allowed_roles=allowed_roles)
    return case


@router.post("/runs", response_model=AssessmentRunDetailOut, status_code=status.HTTP_201_CREATED)
async def start_assessment_run(
    case_id: uuid.UUID,
    background_tasks: BackgroundTasks,
    payload: CreateRunRequest | None = None,
    sync: bool = Query(default=False),
    auth: AuthContext = Depends(get_auth_context),
    db: AsyncSession = Depends(get_db),
) -> AssessmentRunDetailOut:
    """Concurrency-safe run trigger: FOR UPDATE lock + partial unique index."""
    case = await _load_case(db, auth, case_id, allowed_roles=_RUN_TRIGGER_ROLES, for_update=True)
    if case.workflow_status == CaseWorkflowStatus.FINALIZED.value:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="案例已定稿锁定，如需重新发起审核请先执行修订重开（Amendment）",
        )

    # Check active run explicitly under parent case row lock
    active = (
        await db.execute(
            select(AssessmentRun.id).where(
                AssessmentRun.case_id == case.id,
                AssessmentRun.status.in_(
                    [AssessmentRunStatus.QUEUED.value, AssessmentRunStatus.RUNNING.value]
                ),
            )
        )
    ).scalar_one_or_none()
    if active is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="当前案例已有正在执行的审核任务，请勿重复点击",
        )

    # Resolve locked PUBLISHED criteria version
    version: CriteriaVersion | None
    if payload and payload.criteria_version_id is not None:
        version = await db.get(CriteriaVersion, payload.criteria_version_id)
        if version is None or version.study_id != case.study_id:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="入排标准版本不存在")
        if version.status != CriteriaVersionStatus.PUBLISHED.value:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="仅允许使用已发布锁定的入排标准版本发起审核",
            )
    else:
        version = (
            await db.execute(
                select(CriteriaVersion)
                .where(
                    CriteriaVersion.study_id == case.study_id,
                    CriteriaVersion.status == CriteriaVersionStatus.PUBLISHED.value,
                )
                .order_by(CriteriaVersion.published_at.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
        if version is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="当前试验项目尚未发布锁定的入排标准版本",
            )

    in_progress_count = int(
        (
            await db.execute(
                select(func.count(CaseDocument.id)).where(
                    CaseDocument.case_id == case.id,
                    CaseDocument.parse_status.in_(
                        [
                            DocumentParseStatus.UPLOADING.value,
                            DocumentParseStatus.VERIFYING.value,
                            DocumentParseStatus.PARSING.value,
                        ]
                    ),
                )
            )
        ).scalar_one()
    )
    if in_progress_count > 0:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"当前案例尚有 {in_progress_count} 份临床材料正在上传或解析中，"
                "请等待全部解析完成后再发起入排审核"
            ),
        )

    parsed_docs = list(
        (
            await db.execute(
                select(CaseDocument.id).where(
                    CaseDocument.case_id == case.id,
                    CaseDocument.parse_status == DocumentParseStatus.PARSED.value,
                )
            )
        )
        .scalars()
        .all()
    )
    if not parsed_docs:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="当前案例暂无已完成解析的临床材料，请先上传并等待解析完成",
        )

    max_num = (
        await db.execute(
            select(func.coalesce(func.max(AssessmentRun.run_number), 0)).where(
                AssessmentRun.case_id == case.id
            )
        )
    ).scalar_one()
    next_num = int(max_num) + 1

    run = AssessmentRun(
        tenant_id=case.tenant_id,
        study_id=case.study_id,
        site_id=case.site_id,
        case_id=case.id,
        run_number=next_num,
        criteria_version_id=version.id,
        criteria_version_label=version.version_label,
        protocol_version=version.protocol_version,
        frozen_document_ids_jsonb=[str(d) for d in parsed_docs],
        status=AssessmentRunStatus.QUEUED.value,
        created_by=auth.user.id,
    )
    db.add(run)
    try:
        await db.flush()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="并发创建审核任务冲突，请刷新后查看当前运行中的轮次",
        ) from exc

    await record_audit_event(
        db,
        tenant_id=auth.tenant.id,
        study_id=case.study_id,
        site_id=case.site_id,
        actor_user_id=auth.user.id,
        actor_name=auth.user.full_name,
        actor_role=auth.primary_role_label(),
        action_code="ASSESSMENT_RUN_QUEUED",
        action_label=f"发起 Run v{next_num} 入排审核",
        target_label=f"{case.screening_id} · Run v{next_num}",
        detail=f"冻结 {len(parsed_docs)} 份已解析文档与标准版本 {version.version_label}",
    )
    await db.commit()
    run_id = run.id

    if sync:
        await execute_assessment_run(run_id)
    elif get_settings().app_env == "production":
        pool: ArqRedis | None = None
        try:
            pool = await create_pool(RedisSettings.from_dsn(get_settings().redis_url))
            job_id = f"assess:{run_id}"
            job = await pool.enqueue_job(
                "run_assessment_task",
                str(run_id),
                _job_id=job_id,
            )
            if job is None:
                raise RuntimeError(f"ARQ 审核任务入队冲突（job_id={job_id}）")
        except Exception as exc:
            await mark_run_enqueue_failed(run_id, exc)
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="审核任务入队失败，请稍后重试",
            ) from exc
        finally:
            await close_arq_pool(pool)
    else:
        background_tasks.add_task(execute_assessment_run, run_id)

    return await get_assessment_run_detail(case_id, run_id, auth=auth, db=db)


@router.get("/runs", response_model=list[AssessmentRunSummaryOut])
async def list_assessment_runs(
    case_id: uuid.UUID,
    auth: AuthContext = Depends(get_auth_context),
    db: AsyncSession = Depends(get_db),
) -> list[AssessmentRunSummaryOut]:
    case = await _load_case(db, auth, case_id)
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
    return [_to_run_summary(r) for r in runs]


@router.get("/runs/{run_id}", response_model=AssessmentRunDetailOut)
async def get_assessment_run_detail(
    case_id: uuid.UUID,
    run_id: uuid.UUID,
    auth: AuthContext = Depends(get_auth_context),
    db: AsyncSession = Depends(get_db),
) -> AssessmentRunDetailOut:
    case = await _load_case(db, auth, case_id)
    run = await db.get(AssessmentRun, run_id)
    if run is None or run.case_id != case.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="审核轮次不存在")
    await db.refresh(run)

    rows = list(
        (await db.execute(select(CriterionAssessment).where(CriterionAssessment.run_id == run.id)))
        .scalars()
        .all()
    )
    rows.sort(key=lambda r: (0 if r.criterion_type == "inclusion" else 1, r.sort_order))
    return AssessmentRunDetailOut(
        **_to_run_summary(run).model_dump(),
        clinical_facts=dict(run.clinical_facts_jsonb or {}),
        report_synthesis=dict(run.report_synthesis_jsonb or {}),
        criteria_assessments=[_to_criterion_out(r) for r in rows],
    )


@router.patch(
    "/runs/{run_id}/criteria/{criterion_code}",
    response_model=CriterionAssessmentOut,
)
async def override_criterion_assessment(
    case_id: uuid.UUID,
    run_id: uuid.UUID,
    criterion_code: str,
    payload: HumanOverrideRequest,
    auth: AuthContext = Depends(get_auth_context),
    db: AsyncSession = Depends(get_db),
) -> CriterionAssessmentOut:
    """CRA/PM/Admin manual verdict override with mandatory audit trail."""
    case = await _load_case(
        db, auth, case_id, allowed_roles=_REVIEW_DECISION_ROLES, for_update=True
    )
    if case.workflow_status == CaseWorkflowStatus.FINALIZED.value:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="案例已定稿只读，不可原地修改复核结论，请先执行修订重开",
        )

    run = await db.get(AssessmentRun, run_id)
    if run is None or run.case_id != case.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="审核轮次不存在")

    item = (
        await db.execute(
            select(CriterionAssessment)
            .where(
                CriterionAssessment.run_id == run.id,
                CriterionAssessment.criterion_code == criterion_code,
            )
            .with_for_update()
        )
    ).scalar_one_or_none()
    if item is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="标准评估项不存在")

    item.human_verdict = payload.human_verdict.value
    item.human_note = payload.human_note
    item.human_reviewer_name = f"{auth.user.full_name} ({auth.primary_role_label()})"
    item.human_reviewed_at = datetime.now(UTC)
    item.needs_re_review = False
    await db.flush()

    all_rows = list(
        (await db.execute(select(CriterionAssessment).where(CriterionAssessment.run_id == run.id)))
        .scalars()
        .all()
    )
    run.overall_conclusion = _compute_overall_conclusion(all_rows)
    if isinstance(run.report_synthesis_jsonb, dict) and run.report_synthesis_jsonb:
        updated_synthesis = dict(run.report_synthesis_jsonb)
        raw_conc = updated_synthesis.get("final_conclusion", {})
        criteria_dicts = [
            {
                "criterion_code": r.criterion_code,
                "criterion_type": r.criterion_type,
                "criterion_text": r.criterion_text,
                "eligibility_impact": r.eligibility_impact,
                "human_verdict": r.human_verdict,
                "human_note": r.human_note,
                "reasoning": r.reasoning,
                "needs_re_review": r.needs_re_review,
            }
            for r in all_rows
        ]
        updated_synthesis["final_conclusion"] = enforce_final_conclusion_consistency(
            criteria_dicts,
            raw_conc.get("recommendation_code") if isinstance(raw_conc, dict) else None,
            str(raw_conc.get("reason") or "") if isinstance(raw_conc, dict) else "",
        )
        run.report_synthesis_jsonb = updated_synthesis

    label_zh = IMPACT_LABELS_ZH[payload.human_verdict]
    await record_audit_event(
        db,
        tenant_id=auth.tenant.id,
        study_id=case.study_id,
        site_id=case.site_id,
        actor_user_id=auth.user.id,
        actor_name=auth.user.full_name,
        actor_role=auth.primary_role_label(),
        action_code="CRITERION_OVERRIDDEN",
        action_label="人工复核改判",
        target_label=f"{case.screening_id} · Run v{run.run_number} · {criterion_code}",
        detail=f"人工复核为「{label_zh}」，依据：{payload.human_note}",
    )
    await db.commit()
    await db.refresh(item)
    return _to_criterion_out(item)


@router.post("/workflow", response_model=dict[str, object])
async def transition_case_workflow(
    case_id: uuid.UUID,
    payload: CaseWorkflowTransitionRequest,
    auth: AuthContext = Depends(get_auth_context),
    db: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    """Optimistic-locked manual workflow transitions: need_more_info / finalized / amended."""
    case = await _load_case(
        db, auth, case_id, allowed_roles=_REVIEW_DECISION_ROLES, for_update=True
    )
    if case.version != payload.expected_version:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="案例状态已被他人更新，请刷新页面后重试",
        )

    current = case.workflow_status
    target = payload.target_status
    if target == CaseWorkflowStatus.FINALIZED.value:
        if case.active_run_id is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="请先完成至少一轮入排审核再执行定稿",
            )
    elif target == CaseWorkflowStatus.AMENDED.value:
        if current != CaseWorkflowStatus.FINALIZED.value:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="仅已定稿案例支持修订重开（Amendment）",
            )
        if not payload.comment:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="修订重开必须填写变更原因",
            )

    case.workflow_status = target
    case.version += 1
    await record_audit_event(
        db,
        tenant_id=auth.tenant.id,
        study_id=case.study_id,
        site_id=case.site_id,
        actor_user_id=auth.user.id,
        actor_name=auth.user.full_name,
        actor_role=auth.primary_role_label(),
        action_code="CASE_WORKFLOW_CHANGED",
        action_label="变更案例复核状态",
        target_label=f"{case.screening_id} ({current} -> {target})",
        detail=payload.comment or f"状态流转至 {target}",
    )
    await db.commit()
    return {
        "case_id": str(case.id),
        "workflow_status": case.workflow_status,
        "version": case.version,
    }
