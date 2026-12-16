"""Add soft-delete retention columns and indexes on screening_cases

Revision ID: 0007_case_soft_delete
Revises: 0006_rename_org_to_tenant
Create Date: 2026-12-16 15:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0007_case_soft_delete"
down_revision: str | Sequence[str] | None = "0006_rename_org_to_tenant"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "screening_cases",
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "screening_cases",
        sa.Column("deleted_by", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.add_column(
        "screening_cases",
        sa.Column("delete_reason", sa.Text(), nullable=False, server_default=""),
    )
    op.add_column(
        "screening_cases",
        sa.Column("purge_after", sa.DateTime(timezone=True), nullable=True),
    )

    op.create_index(
        "ix_screening_cases_deleted_purge",
        "screening_cases",
        ["purge_after"],
        postgresql_where=sa.text("deleted_at IS NOT NULL"),
    )

    # Allow screening_id reuse while an older case is soft-deleted; restore checks conflict via this index
    op.drop_index("uq_case_site_screening_active", table_name="screening_cases")
    op.create_index(
        "uq_case_site_screening_active",
        "screening_cases",
        ["study_id", "site_id", "screening_id"],
        unique=True,
        postgresql_where=sa.text("workflow_status != 'deleting' AND deleted_at IS NULL"),
    )


def downgrade() -> None:
    # Keep soft-deleted rows invisible and prevent unique-index conflicts when screening_id
    # was reused during retention; updates workflow_status without deleting rows or audit logs.
    op.execute(
        sa.text(
            "UPDATE screening_cases SET workflow_status = 'deleting' "
            "WHERE deleted_at IS NOT NULL AND workflow_status != 'deleting'"
        )
    )
    op.drop_index("uq_case_site_screening_active", table_name="screening_cases")
    op.create_index(
        "uq_case_site_screening_active",
        "screening_cases",
        ["study_id", "site_id", "screening_id"],
        unique=True,
        postgresql_where=sa.text("workflow_status != 'deleting'"),
    )
    op.drop_index("ix_screening_cases_deleted_purge", table_name="screening_cases")
    op.drop_column("screening_cases", "purge_after")
    op.drop_column("screening_cases", "delete_reason")
    op.drop_column("screening_cases", "deleted_by")
    op.drop_column("screening_cases", "deleted_at")
