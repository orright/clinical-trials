import enum
import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class CaseWorkflowStatus(enum.StrEnum):
    OPEN = "open"
    NEED_MORE_INFO = "need_more_info"
    FINALIZED = "finalized"
    AMENDED = "amended"
    DELETING = "deleting"


class IdentityAlertLevel(enum.StrEnum):
    NONE = "none"
    DISCREPANCY = "discrepancy"
    CROSS_PATIENT_MISMATCH = "cross_patient_mismatch"


class DocumentParseStatus(enum.StrEnum):
    UPLOADING = "uploading"
    VERIFYING = "verifying"
    PARSING = "parsing"
    PARSED = "parsed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class PageQualityStatus(enum.StrEnum):
    VALID = "valid"
    ACCIDENTAL_PHOTO = "accidental_photo"
    DUPLICATE_PAGE = "duplicate_page"
    LOW_QUALITY = "low_quality"


class ScreeningCase(Base):
    __tablename__ = "screening_cases"
    __table_args__ = (
        Index(
            "uq_case_site_screening_active",
            "study_id",
            "site_id",
            "screening_id",
            unique=True,
            postgresql_where=text("workflow_status != 'deleting' AND deleted_at IS NULL"),
        ),
        Index(
            "ix_screening_cases_deleted_purge",
            "purge_after",
            postgresql_where=text("deleted_at IS NOT NULL"),
        ),
        CheckConstraint(
            "workflow_status IN ('open', 'need_more_info', 'finalized', 'amended', 'deleting')",
            name="ck_case_workflow_status",
        ),
        CheckConstraint(
            "identity_alert_level IN ('none', 'discrepancy', 'cross_patient_mismatch')",
            name="ck_case_identity_alert_level",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("tenants.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    study_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("studies.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    site_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("sites.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    screening_id: Mapped[str] = mapped_column(String(64), nullable=False)
    screening_date: Mapped[date] = mapped_column(Date, nullable=False)
    icf_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    planned_dosing_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    workflow_status: Mapped[str] = mapped_column(
        String(32), default=CaseWorkflowStatus.OPEN.value, nullable=False
    )
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    derived_sex: Mapped[str] = mapped_column(String(16), default="", nullable=False)
    derived_age_label: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    identity_alert_level: Mapped[str] = mapped_column(
        String(32), default=IdentityAlertLevel.NONE.value, nullable=False
    )
    identity_discrepancies_jsonb: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, default=list, nullable=False
    )
    active_run_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    deleted_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    delete_reason: Mapped[str] = mapped_column(Text, default="", server_default="", nullable=False)
    purge_after: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class CaseDocument(Base):
    __tablename__ = "case_documents"
    __table_args__ = (
        CheckConstraint(
            "parse_status IN "
            "('uploading', 'verifying', 'parsing', 'parsed', 'failed', 'cancelled')",
            name="ck_document_parse_status",
        ),
        Index("ix_case_documents_case_sha256", "case_id", "sha256_hash"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    study_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    site_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    case_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("screening_cases.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    original_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    mime_type: Mapped[str] = mapped_column(String(128), default="", nullable=False)
    detected_extension: Mapped[str] = mapped_column(String(16), default="", nullable=False)
    file_size_bytes: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    sha256_hash: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    quarantine_key: Mapped[str] = mapped_column(String(512), nullable=False)
    storage_key: Mapped[str | None] = mapped_column(String(512), nullable=True)
    page_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    valid_page_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    filtered_page_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    parse_status: Mapped[str] = mapped_column(
        String(32), default=DocumentParseStatus.UPLOADING.value, nullable=False
    )
    parse_provider: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    error_message: Mapped[str] = mapped_column(Text, default="", nullable=False)
    document_category: Mapped[str] = mapped_column(String(32), default="unknown", nullable=False)
    deduplicated_markdown: Mapped[str] = mapped_column(Text, default="", nullable=False)
    redacted_markdown: Mapped[str] = mapped_column(Text, default="", nullable=False)
    uploaded_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class DocumentPage(Base):
    __tablename__ = "document_pages"
    __table_args__ = (
        UniqueConstraint("document_id", "page_number", name="uq_doc_page_number"),
        CheckConstraint(
            "quality_status IN ('valid', 'accidental_photo', 'duplicate_page', 'low_quality')",
            name="ck_document_page_quality",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    document_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("case_documents.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    case_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("screening_cases.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    page_number: Mapped[int] = mapped_column(Integer, nullable=False)
    quality_status: Mapped[str] = mapped_column(
        String(32), default=PageQualityStatus.VALID.value, nullable=False
    )
    restored_by_human: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    phash: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    ocr_provider: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    ocr_confidence: Mapped[float] = mapped_column(Float, default=1.0, nullable=False)
    raw_text: Mapped[str] = mapped_column(Text, default="", nullable=False)
    redacted_text: Mapped[str] = mapped_column(Text, default="", nullable=False)
    overlap_trimmed_chars: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    exif_stripped: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
