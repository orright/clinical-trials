import uuid
from datetime import date, datetime
from typing import Any

from pydantic import BaseModel, Field


class ReportEvidenceItem(BaseModel):
    document_id: str
    file_name: str
    page: int
    quote: str


class ReportCriterionRow(BaseModel):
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
    reasoning: str
    evidences: list[ReportEvidenceItem] = Field(default_factory=list)
    deterministic_check: dict[str, Any] | None = None
    human_verdict: str | None = None
    human_note: str | None = None
    human_reviewer_name: str | None = None
    human_reviewed_at: datetime | None = None
    needs_re_review: bool = False
    inherited_from_run_id: uuid.UUID | None = None


class ReportDocumentSummary(BaseModel):
    document_id: uuid.UUID
    original_filename: str
    document_category: str
    page_count: int
    valid_page_count: int
    filtered_page_count: int
    parse_provider: str


class ReportQueryItem(BaseModel):
    query_code: str
    text: str
    status: str
    created_by_name: str
    created_at: datetime


class ReportMissingItem(BaseModel):
    source: str
    code: str
    title: str
    reason: str


class ReportSummaryStats(BaseModel):
    total_criteria: int
    inclusion_passed: int
    inclusion_total: int
    exclusion_cleared: int
    exclusion_triggered: int
    pending_pi_count: int
    uncertain_count: int
    insufficient_count: int
    human_overridden_count: int


class ReportPayload(BaseModel):
    """Strictly PHI/PII-redacted clinical trial enrollment screening report snapshot."""

    study_id: uuid.UUID
    study_code: str
    study_name: str
    site_id: uuid.UUID
    site_code: str
    site_name: str
    case_id: uuid.UUID
    screening_id: str
    workflow_status: str
    workflow_status_zh: str
    derived_sex: str
    derived_age_label: str
    icf_date: date | None
    icf_verified: bool
    screening_date: date
    planned_dosing_date: date | None
    run_id: uuid.UUID
    run_number: int
    criteria_version_label: str
    llm_provider: str
    llm_model: str
    overall_conclusion: str
    overall_conclusion_zh: str
    run_completed_at: datetime | None
    generated_at: datetime
    stats: ReportSummaryStats
    documents: list[ReportDocumentSummary] = Field(default_factory=list)
    identity_alert_level: str
    identity_discrepancies: list[dict[str, Any]] = Field(default_factory=list)
    queries: list[ReportQueryItem] = Field(default_factory=list)
    missing_items: list[ReportMissingItem] = Field(default_factory=list)
    inclusion_items: list[ReportCriterionRow] = Field(default_factory=list)
    exclusion_items: list[ReportCriterionRow] = Field(default_factory=list)
    gcp_disclaimer: str


class CaseReportArchiveItem(BaseModel):
    case_id: uuid.UUID
    screening_id: str
    site_code: str
    site_name: str
    workflow_status: str
    workflow_status_zh: str
    derived_sex: str
    derived_age_label: str
    document_count: int
    valid_pages: int
    total_pages: int
    latest_run_id: uuid.UUID | None
    latest_run_number: int | None
    criteria_version_label: str | None
    overall_conclusion: str | None
    overall_conclusion_zh: str | None
    updated_at: datetime
