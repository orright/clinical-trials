import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.projects.models import StudyRole
from app.schemas.criteria import CriterionType, EvidencePolicy

_STRIP_CONFIG = ConfigDict(str_strip_whitespace=True)


class SiteCreate(BaseModel):
    model_config = _STRIP_CONFIG

    code: str = Field(..., min_length=1, max_length=32)
    name: str = Field(..., min_length=1, max_length=200)
    coordinator_name: str = Field(default="", max_length=120)
    principal_investigator: str = Field(default="", max_length=120)


class SiteUpdate(BaseModel):
    model_config = _STRIP_CONFIG

    name: str | None = Field(default=None, min_length=1, max_length=200)
    coordinator_name: str | None = Field(default=None, max_length=120)
    principal_investigator: str | None = Field(default=None, max_length=120)


class SiteOut(BaseModel):
    id: uuid.UUID
    code: str
    name: str
    coordinator_name: str
    principal_investigator: str = ""


class StudyCreate(BaseModel):
    model_config = _STRIP_CONFIG

    code: str = Field(..., min_length=1, max_length=64)
    name: str = Field(..., min_length=1, max_length=300)
    sponsor_name: str = Field(default="", max_length=200)
    principal_investigator: str = Field(default="", max_length=120)
    strict_pii_redaction: bool = True


class StudyUpdate(BaseModel):
    model_config = _STRIP_CONFIG

    name: str | None = Field(default=None, min_length=1, max_length=300)
    sponsor_name: str | None = Field(default=None, max_length=200)
    principal_investigator: str | None = Field(default=None, max_length=120)
    strict_pii_redaction: bool | None = None


class StudyCaseStatsOut(BaseModel):
    total_cases: int = 0
    pending_cases: int = 0
    in_review_cases: int = 0
    reviewed_cases: int = 0
    report_ready_cases: int = 0
    latest_report_at: datetime | None = None
    latest_activity_at: datetime | None = None


class StudyOut(BaseModel):
    id: uuid.UUID
    code: str
    name: str
    tenant_name: str = ""
    tenant_code: str = ""
    sponsor_name: str = ""
    principal_investigator: str = ""
    display_pi: str = ""
    strict_pii_redaction: bool
    sites: list[SiteOut]
    active_version_label: str | None = None
    active_protocol_version: str | None = None
    active_version_published_at: datetime | None = None
    case_stats: StudyCaseStatsOut = Field(default_factory=StudyCaseStatsOut)
    user_roles: list[str] = Field(default_factory=list)
    is_study_wide_scope: bool = False
    has_unredacted_pii_access: bool = False


class StudyDeleteReceiptOut(BaseModel):
    study_id: uuid.UUID
    code: str
    deleted_cases: int
    purged_storage_objects: int


class MembershipCreate(BaseModel):
    user_id: uuid.UUID
    site_id: uuid.UUID | None = None
    role: StudyRole
    unredacted_pii_view: bool = False


class MembershipGrantOut(BaseModel):
    id: uuid.UUID
    user_id: uuid.UUID
    study_id: uuid.UUID
    site_id: uuid.UUID | None
    role: str
    unredacted_pii_view: bool


class MembershipDetailOut(MembershipGrantOut):
    user_email: str
    user_full_name: str
    user_is_active: bool
    site_code: str | None = None
    site_name: str | None = None


class CriterionItemIn(BaseModel):
    model_config = _STRIP_CONFIG

    code: str = Field(..., min_length=1, max_length=32)
    criterion_type: CriterionType
    sort_order: int = Field(..., ge=1)
    text: str = Field(..., min_length=1)
    evidence_policy: EvidencePolicy = EvidencePolicy.MUST_HAVE_OBJECTIVE_RECORD
    metadata: dict[str, Any] = Field(default_factory=dict)


class CriterionItemOut(BaseModel):
    id: uuid.UUID
    code: str
    criterion_type: str
    sort_order: int
    text: str
    evidence_policy: str
    metadata: dict[str, Any]


class CriteriaVersionCreate(BaseModel):
    model_config = _STRIP_CONFIG

    version_label: str = Field(..., min_length=1, max_length=64)
    protocol_version: str | None = Field(default=None, max_length=64)
    clone_from_version_id: uuid.UUID | None = None


class CriteriaVersionUpdate(BaseModel):
    model_config = _STRIP_CONFIG

    protocol_version: str | None = Field(default=None, max_length=64)


class CriteriaImportJsonRequest(BaseModel):
    model_config = _STRIP_CONFIG

    version_label: str = Field(..., min_length=1, max_length=64)
    protocol_version: str | None = Field(default=None, max_length=64)
    payload: dict[str, Any]
    auto_publish: bool = False


class CriteriaVersionOut(BaseModel):
    id: uuid.UUID
    study_id: uuid.UUID
    version_label: str
    protocol_version: str | None = None
    status: str
    published_at: datetime | None
    created_at: datetime
    criteria: list[CriterionItemOut]


class CriteriaBulkReplaceRequest(BaseModel):
    criteria: list[CriterionItemIn] = Field(..., min_length=1)


class DocxParseSummaryOut(BaseModel):
    inclusion_count: int
    exclusion_count: int
    total_count: int
    table_count: int
    skipped_rows: int
    warning_count: int


class ParsedCriterionPreviewOut(BaseModel):
    code: str
    criterion_type: str
    sort_order: int
    text: str
    evidence_policy: str
    note: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class CriteriaDocxParseOut(BaseModel):
    filename: str
    detected_version_label: str | None = None
    version_source: str | None = None
    form_title: str | None = None
    document_meta: dict[str, str] = Field(default_factory=dict)
    summary: DocxParseSummaryOut
    warnings: list[str] = Field(default_factory=list)
    criteria: list[ParsedCriterionPreviewOut]
    payload: dict[str, Any]
