import uuid
from datetime import UTC, date, datetime

import pytest

from app.cases.models import CaseWorkflowStatus, ScreeningCase
from app.cases.review_status import ReviewStatus, derive_review_date, derive_review_status
from app.projects.models import Site, Study
from app.reports.builder import (
    REPORT_TITLE_ZH,
    build_report_payload,
    render_report_html,
    render_report_json,
    render_report_markdown,
    resolve_report_verdict,
)
from app.reports.pdf_renderer import render_report_pdf
from app.schemas.criteria import EligibilityImpact
from app.workflow_engine.models import (
    AssessmentRun,
    AssessmentRunStatus,
    CaseQuery,
    CriterionAssessment,
)
from app.workflow_engine.stage3_synthesizer import (
    NOT_RECOMMEND_ENROLL,
    PENDING_ADDITIONAL_INFO,
    RECOMMEND_ENROLL,
    enforce_final_conclusion_consistency,
)


@pytest.mark.parametrize(
    ("workflow_status", "latest_run_status", "has_completed_run", "expected_code", "expected_zh"),
    [
        # Never started any run -> 待审核
        (CaseWorkflowStatus.OPEN.value, None, False, ReviewStatus.PENDING, "待审核"),
        # Only failed or cancelled run, never completed -> 待审核
        (
            CaseWorkflowStatus.OPEN.value,
            AssessmentRunStatus.FAILED.value,
            False,
            ReviewStatus.PENDING,
            "待审核",
        ),
        (
            CaseWorkflowStatus.OPEN.value,
            AssessmentRunStatus.CANCELLED.value,
            False,
            ReviewStatus.PENDING,
            "待审核",
        ),
        # Queued / running / completed without human finalization -> 审核中
        (
            CaseWorkflowStatus.OPEN.value,
            AssessmentRunStatus.QUEUED.value,
            False,
            ReviewStatus.IN_REVIEW,
            "审核中",
        ),
        (
            CaseWorkflowStatus.OPEN.value,
            AssessmentRunStatus.RUNNING.value,
            False,
            ReviewStatus.IN_REVIEW,
            "审核中",
        ),
        (
            CaseWorkflowStatus.OPEN.value,
            AssessmentRunStatus.COMPLETED.value,
            True,
            ReviewStatus.IN_REVIEW,
            "审核中",
        ),
        # Previous completed run exists even if latest run failed -> 审核中
        (
            CaseWorkflowStatus.OPEN.value,
            AssessmentRunStatus.FAILED.value,
            True,
            ReviewStatus.IN_REVIEW,
            "审核中",
        ),
        # Returned for more info or amended after finalization -> 审核中
        (CaseWorkflowStatus.NEED_MORE_INFO.value, None, False, ReviewStatus.IN_REVIEW, "审核中"),
        (
            CaseWorkflowStatus.AMENDED.value,
            AssessmentRunStatus.COMPLETED.value,
            True,
            ReviewStatus.IN_REVIEW,
            "审核中",
        ),
        # Finalized -> 已审核
        (
            CaseWorkflowStatus.FINALIZED.value,
            AssessmentRunStatus.COMPLETED.value,
            True,
            ReviewStatus.REVIEWED,
            "已审核",
        ),
    ],
)
def test_derive_review_status_mapping(
    workflow_status: str,
    latest_run_status: str | None,
    has_completed_run: bool,
    expected_code: ReviewStatus,
    expected_zh: str,
) -> None:
    code, label = derive_review_status(
        workflow_status=workflow_status,
        latest_run_status=latest_run_status,
        has_completed_run=has_completed_run,
    )
    assert code == expected_code
    assert label == expected_zh


def test_derive_review_date_uses_completed_at_utc_date() -> None:
    assert derive_review_date(None) is None
    ts = datetime(2026, 8, 9, 14, 30, 0, tzinfo=UTC)
    assert derive_review_date(ts) == date(2026, 8, 9)


def test_final_conclusion_consistency_blocks_recommend_when_exclusion_triggered() -> None:
    items = [
        {
            "criterion_code": "INC-1",
            "criterion_type": "inclusion",
            "eligibility_impact": EligibilityImpact.ELIGIBLE_PASS.value,
        },
        {
            "criterion_code": "EXC-1",
            "criterion_type": "exclusion",
            "eligibility_impact": EligibilityImpact.EXCLUDED_FAIL.value,
        },
    ]
    result = enforce_final_conclusion_consistency(items, RECOMMEND_ENROLL, "模型误判建议入组")
    assert result["recommendation_code"] == NOT_RECOMMEND_ENROLL
    assert result["recommendation_label"] == "【不建议入组】"
    assert "EXC-1" in result["reason"]


def test_final_conclusion_consistency_blocks_recommend_when_inclusion_failed() -> None:
    items = [
        {
            "criterion_code": "INC-1",
            "criterion_type": "inclusion",
            "eligibility_impact": EligibilityImpact.INELIGIBLE_FAIL.value,
        },
        {
            "criterion_code": "EXC-1",
            "criterion_type": "exclusion",
            "eligibility_impact": EligibilityImpact.EXCLUSION_CLEARED.value,
        },
    ]
    result = enforce_final_conclusion_consistency(items, "【建议入组】", "模型试图建议入组")
    assert result["recommendation_code"] == NOT_RECOMMEND_ENROLL
    assert result["recommendation_label"] == "【不建议入组】"
    assert "INC-1" in result["reason"]


def test_final_conclusion_consistency_respects_human_override_priority() -> None:
    # AI originally passed EXC-2, but human CRA overrode it to excluded_fail
    items = [
        {
            "criterion_code": "INC-1",
            "criterion_type": "inclusion",
            "eligibility_impact": EligibilityImpact.ELIGIBLE_PASS.value,
        },
        {
            "criterion_code": "EXC-2",
            "criterion_type": "exclusion",
            "eligibility_impact": EligibilityImpact.EXCLUSION_CLEARED.value,
            "human_verdict": EligibilityImpact.EXCLUDED_FAIL.value,
            "human_note": "研究者确认存在活动性严重感染",
        },
    ]
    result = enforce_final_conclusion_consistency(items, RECOMMEND_ENROLL, "原模型建议入组")
    assert result["recommendation_code"] == NOT_RECOMMEND_ENROLL
    assert result["recommendation_label"] == "【不建议入组】"
    assert "EXC-2" in result["reason"]


def test_final_conclusion_consistency_downgrades_insufficient_and_preserves_rejection() -> None:
    insufficient_items = [
        {
            "criterion_code": "INC-1",
            "criterion_type": "inclusion",
            "eligibility_impact": EligibilityImpact.ELIGIBLE_PASS.value,
        },
        {
            "criterion_code": "INC-2",
            "criterion_type": "inclusion",
            "eligibility_impact": EligibilityImpact.INSUFFICIENT.value,
        },
    ]
    downgraded = enforce_final_conclusion_consistency(
        insufficient_items, RECOMMEND_ENROLL, "模型直接建议入组"
    )
    assert downgraded["recommendation_code"] == PENDING_ADDITIONAL_INFO
    assert downgraded["recommendation_label"] == "【待补充材料后再评估】"

    # Never upgrade a rejection to approval even if all criteria passed
    all_pass = [
        {
            "criterion_code": "INC-1",
            "criterion_type": "inclusion",
            "eligibility_impact": EligibilityImpact.ELIGIBLE_PASS.value,
        },
        {
            "criterion_code": "EXC-1",
            "criterion_type": "exclusion",
            "eligibility_impact": EligibilityImpact.EXCLUSION_CLEARED.value,
        },
    ]
    kept_reject = enforce_final_conclusion_consistency(
        all_pass, NOT_RECOMMEND_ENROLL, "研究者综合安全评估暂不建议入组"
    )
    assert kept_reject["recommendation_code"] == NOT_RECOMMEND_ENROLL
    approved = enforce_final_conclusion_consistency(all_pass, RECOMMEND_ENROLL, "符合所有标准")
    assert approved["recommendation_code"] == RECOMMEND_ENROLL
    assert approved["recommendation_label"] == "【建议入组】"


def test_four_section_screening_report_rendering_md_html_pdf_json() -> None:
    study = Study(
        id=uuid.uuid4(),
        tenant_id=uuid.uuid4(),
        code="CT-TEST-01",
        name="儿科急性高尿酸血症研究",
        strict_pii_redaction=True,
    )
    site = Site(
        id=uuid.uuid4(),
        tenant_id=study.tenant_id,
        study_id=study.id,
        code="Site 01",
        name="华东儿童研究中心",
        coordinator_name="陈宁",
    )
    case = ScreeningCase(
        id=uuid.uuid4(),
        tenant_id=study.tenant_id,
        study_id=study.id,
        site_id=site.id,
        screening_id="S01-9001",
        screening_date=date(2026, 8, 9),
        icf_date=date(2026, 8, 8),
        workflow_status=CaseWorkflowStatus.OPEN.value,
        derived_sex="女",
        derived_age_label="3岁7个月",
        identity_alert_level="none",
        identity_discrepancies_jsonb=[],
    )
    run = AssessmentRun(
        id=uuid.uuid4(),
        tenant_id=study.tenant_id,
        study_id=study.id,
        site_id=site.id,
        case_id=case.id,
        run_number=1,
        criteria_version_id=uuid.uuid4(),
        criteria_version_label="V2.1",
        protocol_version="Protocol-V2.1",
        frozen_document_ids_jsonb=[],
        status=AssessmentRunStatus.COMPLETED.value,
        llm_provider="deterministic_local",
        llm_model="clinical-rules-v1",
        clinical_facts_jsonb={
            "demographics": {"sex": "女", "age_check": {"label_zh": "3岁7个月"}},
            "labs": {"uric_acid": [{"value_umol_l": 691.0}]},
        },
        report_synthesis_jsonb={
            "patient_profile": {
                "demographics": "女性，3岁7个月（约43个月）。",
                "core_diagnosis_and_status": (
                    "新诊断急性淋巴细胞白血病（B系），基线血尿酸 691.0 μmol/L。"
                ),
            },
            "key_risk_alerts": ["肿瘤溶解综合征（TLS）高风险：基线尿酸 691.0 μmol/L。"],
            "missing_materials": ["知情同意书签字页原件待核验。"],
            # Deliberately propose recommend_enroll while EXC-2 is triggered to verify guardrail
            "final_conclusion": {
                "recommendation_code": RECOMMEND_ENROLL,
                "reason": "错误尝试建议入组",
            },
        },
        overall_conclusion="excluded_alert",
        completed_at=datetime(2026, 8, 9, 10, 0, tzinfo=UTC),
    )
    rows = [
        CriterionAssessment(
            id=uuid.uuid4(),
            run_id=run.id,
            case_id=case.id,
            criterion_id=uuid.uuid4(),
            criterion_code="INC-1",
            criterion_type="inclusion",
            sort_order=1,
            criterion_text="年龄 1~18 岁（不含 18 岁）",
            evidence_policy="must_have_objective_record",
            condition_match="matched",
            eligibility_impact=EligibilityImpact.ELIGIBLE_PASS.value,
            impact_label_zh="符合入选",
            evidences_jsonb=[
                {"document_id": "d1", "file_name": "入院记录.pdf", "page": 1, "quote": "3岁7个月"}
            ],
            reasoning="患儿精确年龄 3 岁 7 个月，满足 1~18 岁要求。",
        ),
        CriterionAssessment(
            id=uuid.uuid4(),
            run_id=run.id,
            case_id=case.id,
            criterion_id=uuid.uuid4(),
            criterion_code="EXC-1",
            criterion_type="exclusion",
            sort_order=1,
            criterion_text="诊断为急性早幼粒细胞白血病患者",
            evidence_policy="must_have_objective_record",
            condition_match="not_matched",
            eligibility_impact=EligibilityImpact.EXCLUSION_CLEARED.value,
            impact_label_zh="未触发排除",
            evidences_jsonb=[],
            reasoning="骨髓分型明确为 B-ALL，非 APL。",
        ),
        CriterionAssessment(
            id=uuid.uuid4(),
            run_id=run.id,
            case_id=case.id,
            criterion_id=uuid.uuid4(),
            criterion_code="EXC-2",
            criterion_type="exclusion",
            sort_order=2,
            criterion_text="患有严重感染或活动性出血患者",
            evidence_policy="must_have_objective_record",
            condition_match="uncertain",
            eligibility_impact=EligibilityImpact.UNCERTAIN.value,
            impact_label_zh="待人工确认",
            evidences_jsonb=[],
            reasoning="PCT 升高，需临床评估。",
            human_verdict=EligibilityImpact.EXCLUDED_FAIL.value,
            human_note="研究者判定为严重感染，触发排除",
            human_reviewer_name="林清 (CRA)",
        ),
    ]
    queries = [
        CaseQuery(
            id=uuid.uuid4(),
            tenant_id=study.tenant_id,
            study_id=study.id,
            site_id=site.id,
            case_id=case.id,
            query_code="QRY-101",
            text="请补充传染病四项详细化验单",
            status="open",
            created_by_name="林清 (CRA)",
            created_at=datetime(2026, 8, 9, 11, 0, tzinfo=UTC),
        )
    ]

    payload = build_report_payload(
        study=study,
        site=site,
        case=case,
        run=run,
        criteria_rows=rows,
        documents=[],
        queries=queries,
    )
    assert payload.report_title == REPORT_TITLE_ZH
    assert payload.protocol_version == "Protocol-V2.1"
    assert payload.review_status == ReviewStatus.IN_REVIEW.value
    assert payload.review_status_zh == "审核中"
    assert payload.review_date == date(2026, 8, 9)
    # Guardrail must force 【不建议入组】 due to human override EXC-2 = excluded_fail
    assert payload.final_conclusion.recommendation_code == NOT_RECOMMEND_ENROLL
    assert payload.final_conclusion.recommendation_label == "【不建议入组】"

    assert resolve_report_verdict("inclusion", "eligible_pass") == ("✅", "pass", "满足")
    assert resolve_report_verdict("exclusion", "exclusion_cleared") == (
        "✅",
        "pass",
        "未触发（符合入组要求）",
    )
    assert resolve_report_verdict("exclusion", "excluded_fail") == ("❌", "fail", "触发")
    assert resolve_report_verdict("inclusion", "insufficient") == ("⚠️", "warn", "信息不足")

    md = render_report_markdown(payload)
    assert "# 筛选期入选评估" in md
    assert "## 一、 患者基本医学画像" in md
    assert "## 二、 纳入标准审核（Inclusion Criteria）" in md
    assert "## 三、 排除标准审核（Exclusion Criteria）" in md
    assert "## 四、 综合医学分析与最终结论" in md
    assert "[纳入标准 1]" in md
    assert "✅ 满足" in md
    assert "[排除标准 1]" in md
    assert "✅ 未触发（符合入组要求）" in md
    assert "[排除标准 2]" in md
    assert "❌ 触发" in md
    assert "研究者判定为严重感染，触发排除" in md
    assert "关键异常风险提示" in md
    assert "缺失材料清单" in md
    assert "【不建议入组】" in md

    html = render_report_html(payload)
    assert "筛选期入选评估" in html
    assert "一、患者基本医学画像" in html
    assert "二、纳入标准审核" in html
    assert "三、排除标准审核" in html
    assert "四、综合医学分析与最终结论" in html
    assert "【不建议入组】" in html

    pdf_bytes, engine = render_report_pdf(payload, html)
    assert engine in {"weasyprint", "reportlab"}
    assert pdf_bytes.startswith(b"%PDF-")
    assert len(pdf_bytes) > 2000

    exported_json = render_report_json(payload)
    assert exported_json["report_title"] == "筛选期入选评估"
    assert exported_json["final_conclusion"]["recommendation_label"] == "【不建议入组】"
    assert exported_json["评估表兼容视图"]["方案版本号"] == "Protocol-V2.1"
