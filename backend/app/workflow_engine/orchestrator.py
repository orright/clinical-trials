import uuid
from datetime import UTC, datetime

from sqlalchemy import delete, select

from app.audit.service import record_audit_event
from app.cases.models import (
    CaseDocument,
    CaseWorkflowStatus,
    DocumentPage,
    PageQualityStatus,
    ScreeningCase,
)
from app.core.database import AsyncSessionLocal
from app.ingestion.events import publish_case_event
from app.ingestion.ocr_providers import format_exc
from app.projects.models import Criterion
from app.schemas.criteria import EligibilityImpact
from app.workflow_engine.models import (
    AssessmentRun,
    AssessmentRunStatus,
    CriterionAssessment,
    OverallConclusion,
)
from app.workflow_engine.stage1_extractor import RedactedDocInput, extract_clinical_facts
from app.workflow_engine.stage2_evaluator import evaluate_criteria_batches
from app.workflow_engine.stage3_synthesizer import (
    enforce_final_conclusion_consistency,
    synthesize_report_narrative,
)


def _compute_overall_conclusion(rows: list[CriterionAssessment]) -> str:
    effective_impacts = [r.human_verdict or r.eligibility_impact for r in rows]
    if any(
        imp in {EligibilityImpact.EXCLUDED_FAIL.value, EligibilityImpact.INELIGIBLE_FAIL.value}
        for imp in effective_impacts
    ):
        return OverallConclusion.EXCLUDED_ALERT.value
    if any(imp == EligibilityImpact.INSUFFICIENT.value for imp in effective_impacts):
        return OverallConclusion.MISSING_INFO.value
    if any(imp == EligibilityImpact.UNCERTAIN.value for imp in effective_impacts) or any(
        r.needs_re_review for r in rows
    ):
        return OverallConclusion.PENDING_REVIEW.value
    return OverallConclusion.ELIGIBLE_PRELIMINARY.value


async def _is_run_still_running(case_id: uuid.UUID, run_id: uuid.UUID) -> bool:
    async with AsyncSessionLocal() as db:
        case = await db.get(ScreeningCase, case_id)
        run = await db.get(AssessmentRun, run_id)
        return (
            case is not None
            and run is not None
            and case.deleted_at is None
            and case.workflow_status != CaseWorkflowStatus.DELETING.value
            and run.status == AssessmentRunStatus.RUNNING.value
        )


async def execute_assessment_run(run_id: uuid.UUID) -> str:
    """Execute Stage 1 (facts + math) -> Stage 2 (criteria) -> Run v2 override inheritance."""
    async with AsyncSessionLocal() as db:
        run_case_id = (
            await db.execute(select(AssessmentRun.case_id).where(AssessmentRun.id == run_id))
        ).scalar_one_or_none()
        if run_case_id is None:
            return "missing"
        # Lock parent ScreeningCase BEFORE child AssessmentRun (global lock order)
        case = (
            await db.execute(
                select(ScreeningCase).where(ScreeningCase.id == run_case_id).with_for_update()
            )
        ).scalar_one_or_none()
        if (
            case is None
            or case.deleted_at is not None
            or case.workflow_status == CaseWorkflowStatus.DELETING.value
        ):
            return "deleting"
        run = (
            await db.execute(
                select(AssessmentRun).where(AssessmentRun.id == run_id).with_for_update()
            )
        ).scalar_one_or_none()
        if run is None:
            return "missing"
        if run.status != AssessmentRunStatus.QUEUED.value:
            return f"skipped:{run.status}"

        run.status = AssessmentRunStatus.RUNNING.value
        run.started_at = datetime.now(UTC)
        await db.commit()

        case_id = case.id
        screening_id = case.screening_id
        screening_date = case.screening_date
        icf_date = case.icf_date
        derived_sex = case.derived_sex
        derived_age_label = case.derived_age_label
        criteria_version_id = run.criteria_version_id
        frozen_doc_ids = [uuid.UUID(d) for d in run.frozen_document_ids_jsonb]

    await publish_case_event(
        case_id,
        "run_started",
        {"run_id": str(run_id), "progress": 10},
    )

    try:
        # Load redacted pages of frozen documents + locked criteria version
        async with AsyncSessionLocal() as db:
            docs_rows = (
                list(
                    (
                        await db.execute(
                            select(CaseDocument).where(CaseDocument.id.in_(frozen_doc_ids))
                        )
                    )
                    .scalars()
                    .all()
                )
                if frozen_doc_ids
                else []
            )
            doc_inputs: list[RedactedDocInput] = []
            for d in docs_rows:
                pages = list(
                    (
                        await db.execute(
                            select(DocumentPage)
                            .where(DocumentPage.document_id == d.id)
                            .order_by(DocumentPage.page_number.asc())
                        )
                    )
                    .scalars()
                    .all()
                )
                active_pages = [
                    (p.page_number, p.redacted_text)
                    for p in pages
                    if p.quality_status == PageQualityStatus.VALID.value or p.restored_by_human
                ]
                doc_inputs.append(
                    RedactedDocInput(
                        document_id=str(d.id),
                        file_name=d.original_filename,
                        category=d.document_category,
                        page_count=max(d.page_count, len(pages), 1),
                        pages=active_pages,
                    )
                )

            criteria = list(
                (
                    await db.execute(
                        select(Criterion).where(Criterion.version_id == criteria_version_id)
                    )
                )
                .scalars()
                .all()
            )
            criteria.sort(key=lambda c: (0 if c.criterion_type == "inclusion" else 1, c.sort_order))

        # Stage 1: Redacted fact extraction + deterministic clinical calculators
        facts, provider, model_name = await extract_clinical_facts(
            doc_inputs,
            screening_id=screening_id,
            screening_date=screening_date,
            icf_date=icf_date,
        )
        if not await _is_run_still_running(case_id, run_id):
            return "cancelled"

        await publish_case_event(
            case_id,
            "run_stage1_done",
            {"run_id": str(run_id), "progress": 45, "provider": provider},
        )

        # Stage 2: Parallel batched criteria evaluation with real-time batch progress SSE
        async def _emit_batch_progress(done_batches: int, total_batches: int) -> None:
            pct = min(95, int(45 + (done_batches / max(total_batches, 1)) * 50))
            await publish_case_event(
                case_id,
                "run_stage2_progress",
                {
                    "run_id": str(run_id),
                    "completed_batches": done_batches,
                    "total_batches": total_batches,
                    "progress": pct,
                },
            )

        evaluated = await evaluate_criteria_batches(
            criteria, facts, doc_inputs, on_batch_done=_emit_batch_progress
        )

        # Stage 3: Structured report synthesis (profile, risks, missing items, final conclusion)
        stage3_criteria = [
            {
                "criterion_code": it.criterion_code,
                "criterion_type": it.criterion_type,
                "criterion_text": it.criterion_text,
                "eligibility_impact": it.eligibility_impact,
                "reasoning": it.reasoning,
            }
            for it in evaluated
        ]
        report_synthesis = await synthesize_report_narrative(
            docs=doc_inputs,
            clinical_facts=facts,
            criteria_items=stage3_criteria,
            derived_sex=derived_sex,
            derived_age_label=derived_age_label,
        )

        # Persist results + Run v2 smart human-override inheritance
        async with AsyncSessionLocal() as db:
            # Lock parent ScreeningCase BEFORE child AssessmentRun (matches DELETE /cases/{id})
            case = (
                await db.execute(
                    select(ScreeningCase).where(ScreeningCase.id == case_id).with_for_update()
                )
            ).scalar_one_or_none()
            if (
                case is None
                or case.deleted_at is not None
                or case.workflow_status == CaseWorkflowStatus.DELETING.value
            ):
                return "deleting"
            run = (
                await db.execute(
                    select(AssessmentRun).where(AssessmentRun.id == run_id).with_for_update()
                )
            ).scalar_one_or_none()
            if run is None:
                return "missing"
            if run.status != AssessmentRunStatus.RUNNING.value:
                return f"skipped:{run.status}"

            # Find latest prior completed run for smart override inheritance
            prev_run = (
                await db.execute(
                    select(AssessmentRun)
                    .where(
                        AssessmentRun.case_id == case.id,
                        AssessmentRun.id != run.id,
                        AssessmentRun.status == AssessmentRunStatus.COMPLETED.value,
                    )
                    .order_by(AssessmentRun.run_number.desc())
                    .limit(1)
                )
            ).scalar_one_or_none()

            prev_by_code: dict[str, CriterionAssessment] = {}
            if prev_run is not None:
                prev_rows = list(
                    (
                        await db.execute(
                            select(CriterionAssessment).where(
                                CriterionAssessment.run_id == prev_run.id
                            )
                        )
                    )
                    .scalars()
                    .all()
                )
                prev_by_code = {r.criterion_code: r for r in prev_rows}

            await db.execute(
                delete(CriterionAssessment).where(CriterionAssessment.run_id == run.id)
            )
            new_rows: list[CriterionAssessment] = []
            for item in evaluated:
                human_verdict: str | None = None
                human_note: str | None = None
                human_reviewer_name: str | None = None
                human_reviewed_at: datetime | None = None
                inherited_from: uuid.UUID | None = None
                needs_re_review = False

                prev = prev_by_code.get(item.criterion_code)
                if prev is not None and prev.human_verdict is not None:
                    # Inherit ONLY if both evidence_hash AND objective condition_match are identical
                    if (
                        prev.evidence_hash == item.evidence_hash
                        and prev.condition_match == item.condition_match
                    ):
                        human_verdict = prev.human_verdict
                        human_note = prev.human_note
                        human_reviewer_name = prev.human_reviewer_name
                        human_reviewed_at = prev.human_reviewed_at
                        inherited_from = prev.run_id
                    else:
                        needs_re_review = True

                row = CriterionAssessment(
                    run_id=run.id,
                    case_id=case.id,
                    criterion_id=uuid.UUID(item.criterion_id),
                    criterion_code=item.criterion_code,
                    criterion_type=item.criterion_type,
                    sort_order=item.sort_order,
                    criterion_text=item.criterion_text,
                    evidence_policy=item.evidence_policy,
                    condition_match=item.condition_match,
                    eligibility_impact=item.eligibility_impact,
                    impact_label_zh=item.impact_label_zh,
                    deterministic_check_jsonb=item.deterministic_check,
                    evidences_jsonb=item.evidences,
                    evidence_hash=item.evidence_hash,
                    reasoning=item.reasoning,
                    human_verdict=human_verdict,
                    human_note=human_note,
                    human_reviewer_name=human_reviewer_name,
                    human_reviewed_at=human_reviewed_at,
                    inherited_from_run_id=inherited_from,
                    needs_re_review=needs_re_review,
                )
                db.add(row)
                new_rows.append(row)

            final_criteria_dicts = [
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
                for r in new_rows
            ]
            raw_conc = report_synthesis.get("final_conclusion", {})
            report_synthesis["final_conclusion"] = enforce_final_conclusion_consistency(
                final_criteria_dicts,
                raw_conc.get("recommendation_code") if isinstance(raw_conc, dict) else None,
                str(raw_conc.get("reason") or "") if isinstance(raw_conc, dict) else "",
            )

            run.llm_provider = provider
            run.llm_model = model_name
            run.clinical_facts_jsonb = facts
            run.report_synthesis_jsonb = report_synthesis
            run.overall_conclusion = _compute_overall_conclusion(new_rows)
            run.status = AssessmentRunStatus.COMPLETED.value
            run.completed_at = datetime.now(UTC)
            case.active_run_id = run.id
            await record_audit_event(
                db,
                tenant_id=run.tenant_id,
                study_id=run.study_id,
                site_id=run.site_id,
                actor_user_id=run.created_by,
                actor_name="原生审核引擎",
                actor_role="自动审核",
                action_code="ASSESSMENT_RUN_COMPLETED",
                action_label=f"完成 Run v{run.run_number} 入排评估",
                target_label=f"{case.screening_id} · Run v{run.run_number}",
                detail=(
                    f"共评估 {len(new_rows)} 条标准（版本 {run.criteria_version_label}），"
                    f"总体结论={run.overall_conclusion}，模型={provider}/{model_name}"
                ),
            )
            await db.commit()

        await publish_case_event(
            case_id,
            "run_completed",
            {
                "run_id": str(run_id),
                "progress": 100,
                "overall_conclusion": run.overall_conclusion,
            },
        )
        return "completed"

    except Exception as exc:
        err_text = format_exc(exc)
        marked_failed = False
        final_status = "deleting"
        async with AsyncSessionLocal() as db:
            case = (
                await db.execute(
                    select(ScreeningCase).where(ScreeningCase.id == case_id).with_for_update()
                )
            ).scalar_one_or_none()
            if (
                case is not None
                and case.deleted_at is None
                and case.workflow_status != CaseWorkflowStatus.DELETING.value
            ):
                run = (
                    await db.execute(
                        select(AssessmentRun).where(AssessmentRun.id == run_id).with_for_update()
                    )
                ).scalar_one_or_none()
                if run is None:
                    final_status = "missing"
                else:
                    final_status = run.status
                    if run.status in {
                        AssessmentRunStatus.QUEUED.value,
                        AssessmentRunStatus.RUNNING.value,
                    }:
                        run.status = AssessmentRunStatus.FAILED.value
                        run.error_message = err_text[:500]
                        run.completed_at = datetime.now(UTC)
                        await db.commit()
                        marked_failed = True
        if marked_failed:
            await publish_case_event(
                case_id,
                "run_failed",
                {"run_id": str(run_id), "error": err_text[:200]},
            )
            return "failed"
        return final_status if final_status == "deleting" else f"skipped:{final_status}"
