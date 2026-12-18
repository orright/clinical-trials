import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.criteria import EligibilityImpact

_STRIP = ConfigDict(str_strip_whitespace=True)


class CreateRunRequest(BaseModel):
    criteria_version_id: uuid.UUID | None = None


class CriterionAssessmentOut(BaseModel):
    id: uuid.UUID
    criterion_id: uuid.UUID
    criterion_code: str
    criterion_type: str
    sort_order: int
    criterion_text: str
    evidence_policy: str
    condition_match: str
    eligibility_impact: str
    impact_label_zh: str
    effective_impact: str
    effective_label_zh: str
    deterministic_check: dict[str, Any] | None
    evidences: list[dict[str, Any]]
    evidence_hash: str
    reasoning: str
    human_verdict: str | None
    human_note: str | None
    human_reviewer_name: str | None
    human_reviewed_at: datetime | None
    inherited_from_run_id: uuid.UUID | None
    needs_re_review: bool


class AssessmentRunSummaryOut(BaseModel):
    id: uuid.UUID
    case_id: uuid.UUID
    run_number: int
    criteria_version_id: uuid.UUID
    criteria_version_label: str
    protocol_version: str | None = None
    frozen_document_ids: list[str]
    status: str
    llm_provider: str
    llm_model: str
    overall_conclusion: str
    error_message: str
    started_at: datetime | None
    completed_at: datetime | None
    created_at: datetime


class AssessmentRunDetailOut(AssessmentRunSummaryOut):
    clinical_facts: dict[str, Any]
    report_synthesis: dict[str, Any] = Field(default_factory=dict)
    criteria_assessments: list[CriterionAssessmentOut]


class HumanOverrideRequest(BaseModel):
    model_config = _STRIP

    human_verdict: EligibilityImpact
    human_note: str = Field(..., min_length=2, max_length=1000)


class CaseWorkflowTransitionRequest(BaseModel):
    model_config = _STRIP

    target_status: Literal["open", "need_more_info", "finalized", "amended"]
    expected_version: int = Field(..., ge=1)
    comment: str = Field(default="", max_length=500)


class CaseQueryCreate(BaseModel):
    model_config = _STRIP

    text: str = Field(..., min_length=2, max_length=500)


class CaseQueryOut(BaseModel):
    id: uuid.UUID
    case_id: uuid.UUID
    query_code: str
    text: str
    status: str
    created_by_name: str
    created_at: datetime
