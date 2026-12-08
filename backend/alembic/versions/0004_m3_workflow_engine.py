"""M3 assessment_runs, criterion_assessments, case_queries, and active_run_id

Revision ID: 0004_m3_workflow_engine
Revises: 0003_m2_ingestion_privacy
Create Date: 2026-12-07 18:40:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0004_m3_workflow_engine"
down_revision: str | Sequence[str] | None = "0003_m2_ingestion_privacy"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "screening_cases",
        sa.Column("active_run_id", postgresql.UUID(as_uuid=True), nullable=True),
    )

    op.create_table(
        "assessment_runs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("org_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("study_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("site_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "case_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("screening_cases.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("run_number", sa.Integer(), nullable=False),
        sa.Column(
            "criteria_version_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("criteria_versions.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("criteria_version_label", sa.String(length=64), nullable=False, server_default=""),
        sa.Column(
            "frozen_document_ids_jsonb",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="queued"),
        sa.Column("llm_provider", sa.String(length=64), nullable=False, server_default=""),
        sa.Column("llm_model", sa.String(length=128), nullable=False, server_default=""),
        sa.Column(
            "clinical_facts_jsonb",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "overall_conclusion",
            sa.String(length=32),
            nullable=False,
            server_default="pending_review",
        ),
        sa.Column("error_message", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.UniqueConstraint("case_id", "run_number", name="uq_assessment_run_number"),
        sa.CheckConstraint(
            "status IN ('queued', 'running', 'completed', 'failed', 'cancelled')",
            name="ck_assessment_run_status",
        ),
    )
    op.create_index("ix_assessment_runs_org_id", "assessment_runs", ["org_id"])
    op.create_index("ix_assessment_runs_study_id", "assessment_runs", ["study_id"])
    op.create_index("ix_assessment_runs_site_id", "assessment_runs", ["site_id"])
    op.create_index("ix_assessment_runs_case_id", "assessment_runs", ["case_id"])
    op.create_index(
        "uq_active_assessment_run",
        "assessment_runs",
        ["case_id"],
        unique=True,
        postgresql_where=sa.text("status IN ('queued', 'running')"),
    )

    op.create_table(
        "criterion_assessments",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "run_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("assessment_runs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "case_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("screening_cases.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("criterion_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("criterion_code", sa.String(length=32), nullable=False),
        sa.Column("criterion_type", sa.String(length=16), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False),
        sa.Column("criterion_text", sa.Text(), nullable=False),
        sa.Column("evidence_policy", sa.String(length=64), nullable=False),
        sa.Column("condition_match", sa.String(length=32), nullable=False),
        sa.Column("eligibility_impact", sa.String(length=32), nullable=False),
        sa.Column("impact_label_zh", sa.String(length=64), nullable=False),
        sa.Column(
            "deterministic_check_jsonb",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=True,
        ),
        sa.Column(
            "evidences_jsonb",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column("evidence_hash", sa.String(length=64), nullable=False, server_default=""),
        sa.Column("reasoning", sa.Text(), nullable=False, server_default=""),
        sa.Column("human_verdict", sa.String(length=32), nullable=True),
        sa.Column("human_note", sa.Text(), nullable=True),
        sa.Column("human_reviewer_name", sa.String(length=120), nullable=True),
        sa.Column("human_reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("inherited_from_run_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("needs_re_review", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.UniqueConstraint("run_id", "criterion_code", name="uq_run_criterion_code"),
    )
    op.create_index("ix_criterion_assessments_run_id", "criterion_assessments", ["run_id"])
    op.create_index("ix_criterion_assessments_case_id", "criterion_assessments", ["case_id"])

    op.create_table(
        "case_queries",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("org_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("study_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("site_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "case_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("screening_cases.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("query_code", sa.String(length=32), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="open"),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("created_by_name", sa.String(length=120), nullable=False, server_default=""),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "status IN ('open', 'resolved', 'revoked')",
            name="ck_case_query_status",
        ),
    )
    op.create_index("ix_case_queries_org_id", "case_queries", ["org_id"])
    op.create_index("ix_case_queries_study_id", "case_queries", ["study_id"])
    op.create_index("ix_case_queries_site_id", "case_queries", ["site_id"])
    op.create_index("ix_case_queries_case_id", "case_queries", ["case_id"])


def downgrade() -> None:
    op.drop_table("case_queries")
    op.drop_table("criterion_assessments")
    op.drop_table("assessment_runs")
    op.drop_column("screening_cases", "active_run_id")
