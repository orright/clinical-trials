"""Add protocol_version on criteria_versions/assessment_runs and report_synthesis_jsonb on runs

Revision ID: 0008_review_report
Revises: 0007_case_soft_delete
Create Date: 2026-12-15 17:20:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0008_review_report"
down_revision: str | Sequence[str] | None = "0007_case_soft_delete"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "criteria_versions",
        sa.Column("protocol_version", sa.String(length=64), nullable=True),
    )
    op.add_column(
        "assessment_runs",
        sa.Column("protocol_version", sa.String(length=64), nullable=True),
    )
    op.add_column(
        "assessment_runs",
        sa.Column(
            "report_synthesis_jsonb",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
    )


def downgrade() -> None:
    op.drop_column("assessment_runs", "report_synthesis_jsonb")
    op.drop_column("assessment_runs", "protocol_version")
    op.drop_column("criteria_versions", "protocol_version")
