import uuid
from datetime import date, datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

_STRIP = ConfigDict(str_strip_whitespace=True)


class CaseCreateRequest(BaseModel):
    model_config = _STRIP

    screening_id: str = Field(
        ...,
        min_length=3,
        max_length=32,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]{2,31}$",
        description="受试者筛选号（严禁输入真实姓名）",
    )
    screening_date: date
    icf_date: date | None = None
    planned_dosing_date: date | None = None


class DocumentOut(BaseModel):
    id: uuid.UUID
    case_id: uuid.UUID
    original_filename: str
    mime_type: str
    detected_extension: str
    file_size_bytes: int
    sha256_hash: str
    page_count: int
    valid_page_count: int
    filtered_page_count: int
    parse_status: str
    parse_provider: str
    error_message: str
    document_category: str
    created_at: datetime
    updated_at: datetime


class CaseSummaryOut(BaseModel):
    id: uuid.UUID
    study_id: uuid.UUID
    site_id: uuid.UUID
    site_code: str
    site_name: str
    screening_id: str
    screening_date: date
    icf_date: date | None
    planned_dosing_date: date | None
    workflow_status: str
    review_status: str
    review_status_zh: str
    review_date: date | None = None
    protocol_version: str | None = None
    criteria_version_label: str | None = None
    version: int
    derived_sex: str
    derived_age_label: str
    identity_alert_level: str
    identity_discrepancies: list[dict[str, Any]]
    active_run_id: uuid.UUID | None = None
    document_count: int
    total_pages: int
    valid_pages: int
    filtered_pages: int
    parsing_documents: int
    created_at: datetime
    updated_at: datetime


class CaseDetailOut(CaseSummaryOut):
    documents: list[DocumentOut]


class CaseDeleteRequest(BaseModel):
    model_config = _STRIP

    reason: str = Field(default="", max_length=200)


class CasePurgeReceiptOut(BaseModel):
    case_id: uuid.UUID
    screening_id: str
    purged_storage_objects: int = 0
    status: str = "soft_deleted"
    deleted_at: datetime | None = None
    purge_after: datetime | None = None
    retention_days: int | None = None


class DeletedCaseOut(BaseModel):
    id: uuid.UUID
    study_id: uuid.UUID
    study_code: str
    site_id: uuid.UUID
    site_code: str
    site_name: str
    screening_id: str
    workflow_status: str
    deleted_at: datetime
    deleted_by: uuid.UUID | None
    delete_reason: str
    purge_after: datetime | None
    document_count: int


class PresignUploadRequest(BaseModel):
    model_config = _STRIP

    filename: str = Field(..., min_length=1, max_length=255)
    content_type: str = Field(default="application/octet-stream", max_length=128)


class PresignUploadOut(BaseModel):
    document_id: uuid.UUID
    quarantine_key: str
    presigned_put_url: str
    expires_in: int


class DocumentPageOut(BaseModel):
    id: uuid.UUID
    page_number: int
    quality_status: str
    restored_by_human: bool
    ocr_provider: str
    ocr_confidence: float
    overlap_trimmed_chars: int
    exif_stripped: bool
    redacted_text: str
    raw_text: str | None = None
