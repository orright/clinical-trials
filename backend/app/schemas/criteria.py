import re
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field


class CriterionType(StrEnum):
    INCLUSION = "inclusion"
    EXCLUSION = "exclusion"


class EvidencePolicy(StrEnum):
    MUST_HAVE_OBJECTIVE_RECORD = "must_have_objective_record"
    NEGATIVE_IF_UNMENTIONED_PENDING_PI = "negative_if_unmentioned_pending_pi"


class ConditionMatch(StrEnum):
    MATCHED = "matched"
    NOT_MATCHED = "not_matched"
    INSUFFICIENT = "insufficient"
    UNCERTAIN = "uncertain"
    NOT_APPLICABLE = "not_applicable"
    NO_POSITIVE_EVIDENCE_FOUND = "no_positive_evidence_found"


class EligibilityImpact(StrEnum):
    ELIGIBLE_PASS = "eligible_pass"
    INELIGIBLE_FAIL = "ineligible_fail"
    EXCLUSION_CLEARED = "exclusion_cleared"
    EXCLUDED_FAIL = "excluded_fail"
    PENDING_PI_CONFIRMATION = "pending_pi_confirmation"
    INSUFFICIENT = "insufficient"
    UNCERTAIN = "uncertain"
    NOT_APPLICABLE = "not_applicable"


IMPACT_LABELS_ZH: dict[EligibilityImpact, str] = {
    EligibilityImpact.ELIGIBLE_PASS: "符合入选",
    EligibilityImpact.INELIGIBLE_FAIL: "不符合入选",
    EligibilityImpact.EXCLUSION_CLEARED: "未触发排除",
    EligibilityImpact.EXCLUDED_FAIL: "触发排除",
    EligibilityImpact.PENDING_PI_CONFIRMATION: "未见阳性记录（待PI问诊确认）",
    EligibilityImpact.INSUFFICIENT: "信息不足",
    EligibilityImpact.UNCERTAIN: "待人工确认",
    EligibilityImpact.NOT_APPLICABLE: "不适用",
}

_TRAILING_JUNK_RE = re.compile(r"[\s\\]+$")
_PENDING_PI_HINTS = ("过敏", "临床试验", "饮食", "哮喘", "研究者认为")


def clean_criterion_text(raw: str) -> str:
    """Trim whitespace and stray trailing backslashes observed in source assessment JSON."""
    return _TRAILING_JUNK_RE.sub("", raw.strip())


def infer_evidence_policy(criterion_type: CriterionType | str, text: str) -> EvidencePolicy:
    """Infer default evidence policy for a criterion based on type and clinical history hints."""
    ctype = (
        criterion_type.value if isinstance(criterion_type, CriterionType) else str(criterion_type)
    )
    if ctype == CriterionType.EXCLUSION.value and any(hint in text for hint in _PENDING_PI_HINTS):
        return EvidencePolicy.NEGATIVE_IF_UNMENTIONED_PENDING_PI
    return EvidencePolicy.MUST_HAVE_OBJECTIVE_RECORD


class CriterionDefinition(BaseModel):
    code: str = Field(..., min_length=1, max_length=32)
    criterion_type: CriterionType
    sort_order: int = Field(..., ge=1)
    text: str = Field(..., min_length=1)
    evidence_policy: EvidencePolicy = EvidencePolicy.MUST_HAVE_OBJECTIVE_RECORD
    metadata: dict[str, Any] = Field(default_factory=dict)


class ImportedCriteriaBundle(BaseModel):
    inclusion_criteria: list[CriterionDefinition]
    exclusion_criteria: list[CriterionDefinition]
    protocol_version: str | None = None

    @property
    def all_criteria(self) -> list[CriterionDefinition]:
        return [*self.inclusion_criteria, *self.exclusion_criteria]


def _extract_optional_protocol_version(payload: dict[str, Any]) -> str | None:
    for key in ("方案版本号", "protocol_version", "方案版本"):
        raw = payload.get(key)
        if isinstance(raw, str) and raw.strip():
            return raw.strip()[:64]
    return None


def parse_assessment_table_json(payload: dict[str, Any]) -> ImportedCriteriaBundle:
    """Parse the frozen Chinese assessment table JSON (`入组审核评估表.json`) into criteria."""
    raw_inclusions = payload.get("入选标准评估")
    raw_exclusions = payload.get("排除标准评估")
    if not isinstance(raw_inclusions, list) or not isinstance(raw_exclusions, list):
        raise ValueError("JSON 必须包含数组字段 '入选标准评估' 与 '排除标准评估'")

    def _build(
        items: list[Any],
        criterion_type: CriterionType,
        prefix: str,
    ) -> list[CriterionDefinition]:
        result: list[CriterionDefinition] = []
        for idx, item in enumerate(items, start=1):
            if not isinstance(item, dict):
                raise ValueError(f"{prefix}-{idx} 必须为对象")
            raw_seq = str(item.get("序号", idx)).strip()
            raw_text = item.get("评估内容")
            if not isinstance(raw_text, str) or not clean_criterion_text(raw_text):
                raise ValueError(f"{prefix}-{raw_seq} 缺少有效的 '评估内容'")
            metadata: dict[str, Any] = {
                "source_seq": raw_seq,
                "template_result_options": item.get("审核结果"),
            }
            raw_note = item.get("备注") or item.get("核查说明")
            if isinstance(raw_note, str) and clean_criterion_text(raw_note):
                metadata["note"] = clean_criterion_text(raw_note)
            result.append(
                CriterionDefinition(
                    code=f"{prefix}-{raw_seq}",
                    criterion_type=criterion_type,
                    sort_order=idx,
                    text=clean_criterion_text(raw_text),
                    metadata=metadata,
                )
            )
        return result

    return ImportedCriteriaBundle(
        inclusion_criteria=_build(raw_inclusions, CriterionType.INCLUSION, "INC"),
        exclusion_criteria=_build(raw_exclusions, CriterionType.EXCLUSION, "EXC"),
        protocol_version=_extract_optional_protocol_version(payload),
    )


def resolve_eligibility_impact(
    criterion_type: CriterionType,
    condition_match: ConditionMatch,
    *,
    evidence_policy: EvidencePolicy = EvidencePolicy.MUST_HAVE_OBJECTIVE_RECORD,
    has_valid_evidence: bool = True,
) -> tuple[EligibilityImpact, str]:
    """Deterministically map objective condition match to unambiguous clinical impact.

    Never delegates exclusion polarity inversion to the LLM.
    """
    if condition_match == ConditionMatch.NOT_APPLICABLE:
        impact = EligibilityImpact.NOT_APPLICABLE
    elif condition_match == ConditionMatch.INSUFFICIENT:
        impact = EligibilityImpact.INSUFFICIENT
    elif condition_match == ConditionMatch.UNCERTAIN:
        impact = EligibilityImpact.UNCERTAIN
    elif condition_match == ConditionMatch.NO_POSITIVE_EVIDENCE_FOUND:
        if (
            criterion_type == CriterionType.EXCLUSION
            and evidence_policy == EvidencePolicy.NEGATIVE_IF_UNMENTIONED_PENDING_PI
        ):
            impact = EligibilityImpact.PENDING_PI_CONFIRMATION
        else:
            impact = EligibilityImpact.INSUFFICIENT
    elif (
        evidence_policy == EvidencePolicy.MUST_HAVE_OBJECTIVE_RECORD
        and not has_valid_evidence
        and condition_match in {ConditionMatch.MATCHED, ConditionMatch.NOT_MATCHED}
    ):
        impact = EligibilityImpact.UNCERTAIN
    elif criterion_type == CriterionType.INCLUSION:
        impact = (
            EligibilityImpact.ELIGIBLE_PASS
            if condition_match == ConditionMatch.MATCHED
            else EligibilityImpact.INELIGIBLE_FAIL
        )
    else:
        impact = (
            EligibilityImpact.EXCLUDED_FAIL
            if condition_match == ConditionMatch.MATCHED
            else EligibilityImpact.EXCLUSION_CLEARED
        )

    return impact, IMPACT_LABELS_ZH[impact]
