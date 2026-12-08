import pytest

from app.schemas.criteria import (
    ConditionMatch,
    CriterionType,
    EligibilityImpact,
    EvidencePolicy,
    parse_assessment_table_json,
    resolve_eligibility_impact,
)


def test_parse_assessment_table_json_handles_trailing_backslash() -> None:
    sample = {
        "入选标准评估": [
            {
                "序号": "1",
                "评估内容": "年龄1 ~18 岁（不含18 岁）的儿童或青少年患者；",
                "审核结果": "符合入选标准/不符合入选标准/待确认",
                "备注": None,
            },
            {
                "序号": "3",
                "评估内容": "筛选期基线血尿酸＞6.5mg/dL[387μmol/L］（<13岁）；\\",
                "审核结果": "符合入选标准/不符合入选标准/待确认",
                "备注": None,
            },
        ],
        "排除标准评估": [
            {
                "序号": "5",
                "评估内容": "AST/ALT > 正常上限 2.5 倍或肌酐清除率 < 60 ml/(min·1.73m2)；",
                "审核结果": "符合入选标准/不符合入选标准/待确认",
                "备注": None,
            }
        ],
    }

    bundle = parse_assessment_table_json(sample)
    assert len(bundle.inclusion_criteria) == 2
    assert len(bundle.exclusion_criteria) == 1
    assert bundle.inclusion_criteria[0].code == "INC-1"
    assert bundle.inclusion_criteria[1].code == "INC-3"
    assert not bundle.inclusion_criteria[1].text.endswith("\\")
    assert bundle.exclusion_criteria[0].code == "EXC-5"


def test_parse_assessment_table_json_rejects_missing_sections() -> None:
    with pytest.raises(ValueError, match="入选标准评估"):
        parse_assessment_table_json({"入选标准评估": []})


@pytest.mark.parametrize(
    ("criterion_type", "condition_match", "policy", "has_evidence", "expected_impact", "label"),
    [
        (
            CriterionType.INCLUSION,
            ConditionMatch.MATCHED,
            EvidencePolicy.MUST_HAVE_OBJECTIVE_RECORD,
            True,
            EligibilityImpact.ELIGIBLE_PASS,
            "符合入选",
        ),
        (
            CriterionType.INCLUSION,
            ConditionMatch.NOT_MATCHED,
            EvidencePolicy.MUST_HAVE_OBJECTIVE_RECORD,
            True,
            EligibilityImpact.INELIGIBLE_FAIL,
            "不符合入选",
        ),
        (
            CriterionType.EXCLUSION,
            ConditionMatch.MATCHED,
            EvidencePolicy.MUST_HAVE_OBJECTIVE_RECORD,
            True,
            EligibilityImpact.EXCLUDED_FAIL,
            "触发排除",
        ),
        (
            CriterionType.EXCLUSION,
            ConditionMatch.NOT_MATCHED,
            EvidencePolicy.MUST_HAVE_OBJECTIVE_RECORD,
            True,
            EligibilityImpact.EXCLUSION_CLEARED,
            "未触发排除",
        ),
        (
            CriterionType.EXCLUSION,
            ConditionMatch.MATCHED,
            EvidencePolicy.MUST_HAVE_OBJECTIVE_RECORD,
            False,
            EligibilityImpact.UNCERTAIN,
            "待人工确认",
        ),
        (
            CriterionType.EXCLUSION,
            ConditionMatch.NO_POSITIVE_EVIDENCE_FOUND,
            EvidencePolicy.NEGATIVE_IF_UNMENTIONED_PENDING_PI,
            False,
            EligibilityImpact.PENDING_PI_CONFIRMATION,
            "未见阳性记录（待PI问诊确认）",
        ),
        (
            CriterionType.EXCLUSION,
            ConditionMatch.NOT_APPLICABLE,
            EvidencePolicy.MUST_HAVE_OBJECTIVE_RECORD,
            False,
            EligibilityImpact.NOT_APPLICABLE,
            "不适用",
        ),
    ],
)
def test_resolve_eligibility_impact_deterministic_polarity(
    criterion_type: CriterionType,
    condition_match: ConditionMatch,
    policy: EvidencePolicy,
    has_evidence: bool,
    expected_impact: EligibilityImpact,
    label: str,
) -> None:
    impact, zh_label = resolve_eligibility_impact(
        criterion_type,
        condition_match,
        evidence_policy=policy,
        has_valid_evidence=has_evidence,
    )
    assert impact == expected_impact
    assert zh_label == label
