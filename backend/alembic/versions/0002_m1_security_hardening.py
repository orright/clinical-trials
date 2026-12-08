"""M1 security hardening: partial unique indexes for memberships, role check, and immutable audit snapshot columns

Revision ID: 0002_m1_security_hardening
Revises: 0001_m1_core
Create Date: 2026-12-07 15:16:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002_m1_security_hardening"
down_revision: str | Sequence[str] | None = "0001_m1_core"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # 1. Replace NULL-unsafe UNIQUE(user_id, study_id, site_id) with two partial unique indexes
    op.drop_constraint("uq_membership_user_study_site", "study_memberships", type_="unique")
    op.create_index(
        "uq_membership_study_wide",
        "study_memberships",
        ["user_id", "study_id"],
        unique=True,
        postgresql_where=sa.text("site_id IS NULL"),
    )
    op.create_index(
        "uq_membership_site_scoped",
        "study_memberships",
        ["user_id", "study_id", "site_id"],
        unique=True,
        postgresql_where=sa.text("site_id IS NOT NULL"),
    )
    op.create_check_constraint(
        "ck_membership_role_valid",
        "study_memberships",
        "role IN ('admin', 'pm', 'cra', 'crc', 'auditor')",
    )

    # 2. Remove ON DELETE SET NULL FKs on audit_logs so deleting entities never triggers
    #    trg_audit_logs_append_only or erases historical GCP traceability snapshots.
    op.drop_constraint("audit_logs_study_id_fkey", "audit_logs", type_="foreignkey")
    op.drop_constraint("audit_logs_site_id_fkey", "audit_logs", type_="foreignkey")
    op.drop_constraint("audit_logs_actor_user_id_fkey", "audit_logs", type_="foreignkey")


def downgrade() -> None:
    op.create_foreign_key(
        "audit_logs_actor_user_id_fkey",
        "audit_logs",
        "users",
        ["actor_user_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_foreign_key(
        "audit_logs_site_id_fkey",
        "audit_logs",
        "sites",
        ["site_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_foreign_key(
        "audit_logs_study_id_fkey",
        "audit_logs",
        "studies",
        ["study_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.drop_constraint("ck_membership_role_valid", "study_memberships", type_="check")
    op.drop_index("uq_membership_site_scoped", table_name="study_memberships")
    op.drop_index("uq_membership_study_wide", table_name="study_memberships")
    op.create_unique_constraint(
        "uq_membership_user_study_site",
        "study_memberships",
        ["user_id", "study_id", "site_id"],
    )
