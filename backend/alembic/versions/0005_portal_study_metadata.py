"""Add sponsor_name and principal_investigator fields for project portal metadata

Revision ID: 0005_portal_study_metadata
Revises: 0004_m3_workflow_engine
Create Date: 2026-12-15 19:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005_portal_study_metadata"
down_revision: str | Sequence[str] | None = "0004_m3_workflow_engine"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "studies",
        sa.Column("sponsor_name", sa.String(length=200), nullable=False, server_default=""),
    )
    op.add_column(
        "studies",
        sa.Column(
            "principal_investigator", sa.String(length=120), nullable=False, server_default=""
        ),
    )
    op.add_column(
        "sites",
        sa.Column(
            "principal_investigator", sa.String(length=120), nullable=False, server_default=""
        ),
    )


def downgrade() -> None:
    op.drop_column("sites", "principal_investigator")
    op.drop_column("studies", "principal_investigator")
    op.drop_column("studies", "sponsor_name")
