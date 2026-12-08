import uuid
from datetime import date, datetime

import pytest

from app.projects.models import Criterion
from app.schemas.criteria import ConditionMatch, CriterionType, EligibilityImpact, EvidencePolicy
from app.workflow_engine.clinical_calculators import (
    LabObservation,
    calculate_bedside_schwartz_egfr,
    calculate_exact_age,
    detect_nephrotoxic_drugs,
    evaluate_lab_uln_window,
    evaluate_time_window,
    normalize_drug_aliases,
    normalize_lab_value,
)
from app.workflow_engine.stage2_evaluator import post_validate_assessment


def test_exact_age_and_stratified_thresholds() -> None:
    young = calculate_exact_age(date(2024, 4, 10), date(2026, 7, 15))
    assert young.label_zh == "2岁3月"
    assert young.is_1_to_18_exclusive is True
    assert young.requires_child_cosign is False
    assert young.uric_acid_threshold_umol_l == 387.0

    teen = calculate_exact_age(date(2012, 7, 1), date(2026, 7, 15))
    assert teen.years == 14
    assert teen.is_1_to_18_exclusive is True
    assert teen.requires_child_cosign is True
    assert teen.uric_acid_threshold_umol_l == 446.0

    adult_18 = calculate_exact_age(date(2008, 7, 15), date(2026, 7, 15))
    assert adult_18.is_1_to_18_exclusive is False


def test_time_window_and_unit_normalizations() -> None:
    w_in = evaluate_time_window(
        datetime(2026, 7, 13, 10, 0),
        datetime(2026, 7, 15, 10, 0),
        window_hours=72,
    )
    assert w_in["within_window"] is True
    assert w_in["delta_hours"] == 48.0

    w_out = evaluate_time_window(
        datetime(2026, 7, 10, 10, 0),
        datetime(2026, 7, 15, 10, 0),
        window_hours=72,
    )
    assert w_out["within_window"] is False

    ua_val, ua_unit = normalize_lab_value("血尿酸", 7.6, "mg/dL")
    assert ua_unit == "μmol/L"
    assert 450.0 <= ua_val <= 454.0

    cr_val, cr_unit = normalize_lab_value("血清肌酐", 1.0, "mg/dL")
    assert cr_unit == "μmol/L"
    assert cr_val == 88.4

    hb_val, hb_unit = normalize_lab_value("血红蛋白", 11.5, "g/dL")
    assert hb_unit == "g/L"
    assert hb_val == 115.0


def test_lab_uln_window_missing_ref_and_latest_vs_worst_conflict() -> None:
    missing_res = evaluate_lab_uln_window(
        "ALT",
        [LabObservation("ALT", 88.0, "U/L", None, date(2026, 7, 14))],
        anchor_date=date(2026, 7, 15),
    )
    assert missing_res["status"] == "missing_reference_range"

    conflict_res = evaluate_lab_uln_window(
        "ALT",
        [
            LabObservation("ALT", 135.0, "U/L", 40.0, date(2026, 7, 8)),
            LabObservation("ALT", 98.0, "U/L", 40.0, date(2026, 7, 14)),
        ],
        anchor_date=date(2026, 7, 15),
        window_days=14,
        threshold_uln_ratio=2.5,
    )
    assert conflict_res["status"] == "evaluated"
    assert conflict_res["observed_worst"]["uln_ratio"] == 3.38
    assert conflict_res["observed_latest"]["uln_ratio"] == 2.45
    assert conflict_res["worst_exceeds_threshold"] is True
    assert conflict_res["latest_exceeds_threshold"] is False
    assert conflict_res["has_conflict_within_window"] is True


def test_bedside_schwartz_egfr_and_drug_aliases() -> None:
    ok_egfr = calculate_bedside_schwartz_egfr(100.0, 44.2, "μmol/L")
    assert ok_egfr["egfr_ml_min_173m2"] == 82.6
    assert ok_egfr["below_60_threshold"] is False

    low_egfr = calculate_bedside_schwartz_egfr(90.0, 88.4, "μmol/L")
    assert low_egfr["egfr_ml_min_173m2"] == 37.2
    assert low_egfr["below_60_threshold"] is True

    assert "拉布立酶" in normalize_drug_aliases("既往曾使用拉布立海治疗")
    hits = detect_nephrotoxic_drugs(["2026-07-14 万古霉素 0.5g ivgtt", "阿昔洛韦 0.25g iv"])
    classes = {h["drug_class"] for h in hits}
    assert "糖肽类" in classes
    assert "阿昔洛韦" in classes


def test_post_validate_strips_hallucinated_page_and_downgrades_to_uncertain() -> None:
    crit = Criterion(
        id=uuid.uuid4(),
        version_id=uuid.uuid4(),
        code="EXC-5",
        criterion_type=CriterionType.EXCLUSION.value,
        sort_order=5,
        text="肝功能不全（ALT > 2.5×ULN）",
        evidence_policy=EvidencePolicy.MUST_HAVE_OBJECTIVE_RECORD.value,
        metadata_jsonb={},
    )
    doc_id = str(uuid.uuid4())

    # Out-of-bounds page 99 on a 10-page document -> stripped -> downgraded to uncertain
    hallucinated = post_validate_assessment(
        criterion=crit,
        raw_match=ConditionMatch.NOT_MATCHED,
        raw_evidences=[
            {"document_id": doc_id, "file_name": "化验单.pdf", "page": 99, "quote": "ALT 20 U/L"}
        ],
        reasoning="肝酶正常",
        deterministic_check=None,
        doc_bounds={doc_id: ("化验单.pdf", 10)},
    )
    assert hallucinated.evidences == []
    assert hallucinated.eligibility_impact == EligibilityImpact.UNCERTAIN.value
    assert "自动降级" in hallucinated.reasoning

    # Valid page citation on exclusion matched -> deterministically maps to excluded_fail
    valid_hit = post_validate_assessment(
        criterion=crit,
        raw_match=ConditionMatch.MATCHED,
        raw_evidences=[
            {"document_id": doc_id, "file_name": "化验单.pdf", "page": 3, "quote": "ALT 135 U/L"}
        ],
        reasoning="超过 2.5 倍上限",
        deterministic_check=None,
        doc_bounds={doc_id: ("化验单.pdf", 10)},
    )
    assert len(valid_hit.evidences) == 1
    assert valid_hit.eligibility_impact == EligibilityImpact.EXCLUDED_FAIL.value
    assert valid_hit.impact_label_zh == "触发排除"


@pytest.mark.asyncio
async def test_evaluate_criteria_batches_preserves_order_and_emits_batch_progress() -> None:
    from app.workflow_engine.stage1_extractor import RedactedDocInput
    from app.workflow_engine.stage2_evaluator import evaluate_criteria_batches

    ver_id = uuid.uuid4()
    criteria = [
        Criterion(
            id=uuid.uuid4(),
            version_id=ver_id,
            code=f"EXC-{i}",
            criterion_type=CriterionType.EXCLUSION.value,
            sort_order=i,
            text=f"排除标准条目 {i}",
            evidence_policy=EvidencePolicy.NEGATIVE_IF_UNMENTIONED_PENDING_PI.value,
            metadata_jsonb={},
        )
        for i in range(1, 14)  # 13 criteria -> 3 parallel batches (6 + 6 + 1)
    ]
    progress_calls: list[tuple[int, int]] = []

    async def _on_done(done: int, total: int) -> None:
        progress_calls.append((done, total))

    docs = [
        RedactedDocInput(
            document_id=str(uuid.uuid4()),
            file_name="病历.pdf",
            category="medical_record",
            page_count=2,
            pages=[(1, "患儿诊断急性淋巴细胞白血病")],
        )
    ]
    evaluated = await evaluate_criteria_batches(
        criteria,
        {"demographics": {}, "labs": {}, "medication_orders": {}, "diagnoses": []},
        docs,
        on_batch_done=_on_done,
    )
    assert [e.criterion_code for e in evaluated] == [f"EXC-{i}" for i in range(1, 14)]
    assert progress_calls == [(1, 3), (2, 3), (3, 3)]
