import enum
import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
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


class AssessmentRunStatus(enum.StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class OverallConclusion(enum.StrEnum):
    ELIGIBLE_PRELIMINARY = "eligible_preliminary"
    EXCLUDED_ALERT = "excluded_alert"
    MISSING_INFO = "missing_info"
    PENDING_REVIEW = "pending_review"


class CaseQueryStatus(enum.StrEnum):
    OPEN = "open"
    RESOLVED = "resolved"
    REVOKED = "revoked"


class AssessmentRun(Base):
    """Immutable snapshot of a single screening run freezing documents & criteria version."""

    __tablename__ = "assessment_runs"
    __table_args__ = (
        UniqueConstraint("case_id", "run_number", name="uq_assessment_run_number"),
        Index(
            "uq_active_assessment_run",
            "case_id",
            unique=True,
            postgresql_where=text("status IN ('queued', 'running')"),
        ),
        CheckConstraint(
            "status IN ('queued', 'running', 'completed', 'failed', 'cancelled')",
            name="ck_assessment_run_status",
        ),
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
    run_number: Mapped[int] = mapped_column(Integer, nullable=False)
    criteria_version_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("criteria_versions.id", ondelete="RESTRICT"),
        nullable=False,
    )
    criteria_version_label: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    protocol_version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    frozen_document_ids_jsonb: Mapped[list[str]] = mapped_column(
        JSONB, default=list, nullable=False
    )
    status: Mapped[str] = mapped_column(
        String(32), default=AssessmentRunStatus.QUEUED.value, nullable=False
    )
    llm_provider: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    llm_model: Mapped[str] = mapped_column(String(128), default="", nullable=False)
    clinical_facts_jsonb: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, nullable=False
    )
    report_synthesis_jsonb: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, nullable=False
    )
    overall_conclusion: Mapped[str] = mapped_column(
        String(32), default=OverallConclusion.PENDING_REVIEW.value, nullable=False
    )
    error_message: Mapped[str] = mapped_column(Text, default="", nullable=False)
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class CriterionAssessment(Base):
    """Per-criterion structured evaluation result with evidence citations & human override."""

    __tablename__ = "criterion_assessments"
    __table_args__ = (UniqueConstraint("run_id", "criterion_code", name="uq_run_criterion_code"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    run_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("assessment_runs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    case_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("screening_cases.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    criterion_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    criterion_code: Mapped[str] = mapped_column(String(32), nullable=False)
    criterion_type: Mapped[str] = mapped_column(String(16), nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False)
    criterion_text: Mapped[str] = mapped_column(Text, nullable=False)
    evidence_policy: Mapped[str] = mapped_column(String(64), nullable=False)
    condition_match: Mapped[str] = mapped_column(String(32), nullable=False)
    eligibility_impact: Mapped[str] = mapped_column(String(32), nullable=False)
    impact_label_zh: Mapped[str] = mapped_column(String(64), nullable=False)
    deterministic_check_jsonb: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    evidences_jsonb: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, default=list, nullable=False
    )
    evidence_hash: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    reasoning: Mapped[str] = mapped_column(Text, default="", nullable=False)
    human_verdict: Mapped[str | None] = mapped_column(String(32), nullable=True)
    human_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    human_reviewer_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    human_reviewed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    inherited_from_run_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )
    needs_re_review: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class CaseQuery(Base):
    """CRA/CRC source-data discrepancy or missing-information query record."""

    __tablename__ = "case_queries"
    __table_args__ = (
        CheckConstraint(
            "status IN ('open', 'resolved', 'revoked')",
            name="ck_case_query_status",
        ),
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
    query_code: Mapped[str] = mapped_column(String(32), nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(
        String(16), default=CaseQueryStatus.OPEN.value, nullable=False
    )
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    created_by_name: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
