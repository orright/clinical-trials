"""M2 cases, documents, document_pages, and pii_vault_entries

Revision ID: 0003_m2_ingestion_privacy
Revises: 0002_m1_security_hardening
Create Date: 2026-12-07 16:30:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0003_m2_ingestion_privacy"
down_revision: str | Sequence[str] | None = "0002_m1_security_hardening"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "screening_cases",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "org_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "study_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("studies.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "site_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("sites.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("screening_id", sa.String(length=64), nullable=False),
        sa.Column("screening_date", sa.Date(), nullable=False),
        sa.Column("icf_date", sa.Date(), nullable=True),
        sa.Column("planned_dosing_date", sa.Date(), nullable=True),
        sa.Column(
            "workflow_status", sa.String(length=32), nullable=False, server_default="open"
        ),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("derived_sex", sa.String(length=16), nullable=False, server_default=""),
        sa.Column("derived_age_label", sa.String(length=32), nullable=False, server_default=""),
        sa.Column(
            "identity_alert_level", sa.String(length=32), nullable=False, server_default="none"
        ),
        sa.Column(
            "identity_discrepancies_jsonb",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "workflow_status IN ('open', 'need_more_info', 'finalized', 'amended', 'deleting')",
            name="ck_case_workflow_status",
        ),
        sa.CheckConstraint(
            "identity_alert_level IN ('none', 'discrepancy', 'cross_patient_mismatch')",
            name="ck_case_identity_alert_level",
        ),
    )
    op.create_index("ix_screening_cases_org_id", "screening_cases", ["org_id"])
    op.create_index("ix_screening_cases_study_id", "screening_cases", ["study_id"])
    op.create_index("ix_screening_cases_site_id", "screening_cases", ["site_id"])
    op.create_index(
        "uq_case_site_screening_active",
        "screening_cases",
        ["study_id", "site_id", "screening_id"],
        unique=True,
        postgresql_where=sa.text("workflow_status != 'deleting'"),
    )

    op.create_table(
        "case_documents",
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
        sa.Column("original_filename", sa.String(length=255), nullable=False),
        sa.Column("mime_type", sa.String(length=128), nullable=False, server_default=""),
        sa.Column("detected_extension", sa.String(length=16), nullable=False, server_default=""),
        sa.Column("file_size_bytes", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("sha256_hash", sa.String(length=64), nullable=False, server_default=""),
        sa.Column("quarantine_key", sa.String(length=512), nullable=False),
        sa.Column("storage_key", sa.String(length=512), nullable=True),
        sa.Column("page_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("valid_page_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("filtered_page_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "parse_status", sa.String(length=32), nullable=False, server_default="uploading"
        ),
        sa.Column("parse_provider", sa.String(length=64), nullable=False, server_default=""),
        sa.Column("error_message", sa.Text(), nullable=False, server_default=""),
        sa.Column(
            "document_category", sa.String(length=32), nullable=False, server_default="unknown"
        ),
        sa.Column("deduplicated_markdown", sa.Text(), nullable=False, server_default=""),
        sa.Column("redacted_markdown", sa.Text(), nullable=False, server_default=""),
        sa.Column("uploaded_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "parse_status IN ('uploading', 'verifying', 'parsing', 'parsed', 'failed', 'cancelled')",
            name="ck_document_parse_status",
        ),
    )
    op.create_index("ix_case_documents_org_id", "case_documents", ["org_id"])
    op.create_index("ix_case_documents_study_id", "case_documents", ["study_id"])
    op.create_index("ix_case_documents_site_id", "case_documents", ["site_id"])
    op.create_index("ix_case_documents_case_id", "case_documents", ["case_id"])
    op.create_index(
        "ix_case_documents_case_sha256", "case_documents", ["case_id", "sha256_hash"]
    )

    op.create_table(
        "document_pages",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "document_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("case_documents.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "case_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("screening_cases.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("page_number", sa.Integer(), nullable=False),
        sa.Column("quality_status", sa.String(length=32), nullable=False, server_default="valid"),
        sa.Column("restored_by_human", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("phash", sa.String(length=32), nullable=False, server_default=""),
        sa.Column("ocr_provider", sa.String(length=32), nullable=False, server_default=""),
        sa.Column("ocr_confidence", sa.Float(), nullable=False, server_default="1.0"),
        sa.Column("raw_text", sa.Text(), nullable=False, server_default=""),
        sa.Column("redacted_text", sa.Text(), nullable=False, server_default=""),
        sa.Column("overlap_trimmed_chars", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("exif_stripped", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.UniqueConstraint("document_id", "page_number", name="uq_doc_page_number"),
        sa.CheckConstraint(
            "quality_status IN ('valid', 'accidental_photo', 'duplicate_page', 'low_quality')",
            name="ck_document_page_quality",
        ),
    )
    op.create_index("ix_document_pages_document_id", "document_pages", ["document_id"])
    op.create_index("ix_document_pages_case_id", "document_pages", ["case_id"])

    op.create_table(
        "pii_vault_entries",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "org_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "study_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("studies.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "site_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("sites.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "case_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("screening_cases.id", ondelete="CASCADE"),
            nullable=False,
            unique=True,
        ),
        sa.Column("ciphertext_b64", sa.Text(), nullable=False),
        sa.Column("nonce_b64", sa.String(length=64), nullable=False),
        sa.Column("key_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("entity_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
    )
    op.create_index("ix_pii_vault_entries_org_id", "pii_vault_entries", ["org_id"])
    op.create_index("ix_pii_vault_entries_study_id", "pii_vault_entries", ["study_id"])
    op.create_index("ix_pii_vault_entries_site_id", "pii_vault_entries", ["site_id"])
    op.create_index("ix_pii_vault_entries_case_id", "pii_vault_entries", ["case_id"])


def downgrade() -> None:
    op.drop_table("pii_vault_entries")
    op.drop_table("document_pages")
    op.drop_table("case_documents")
    op.drop_table("screening_cases")
