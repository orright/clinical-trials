"""Rename organizations/org_id/is_org_admin to tenants/tenant_id/is_tenant_admin

Revision ID: 0006_rename_org_to_tenant
Revises: 0005_portal_study_metadata
Create Date: 2026-12-15 21:15:00
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0006_rename_org_to_tenant"
down_revision: str | Sequence[str] | None = "0005_portal_study_metadata"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TENANT_ID_TABLES: tuple[str, ...] = (
    "users",
    "studies",
    "sites",
    "study_memberships",
    "criteria_versions",
    "audit_logs",
    "screening_cases",
    "case_documents",
    "pii_vault_entries",
    "assessment_runs",
    "case_queries",
)

_TENANT_ID_FK_TABLES: tuple[str, ...] = (
    "users",
    "studies",
    "sites",
    "study_memberships",
    "criteria_versions",
    "audit_logs",
    "screening_cases",
    "pii_vault_entries",
)


def upgrade() -> None:
    op.rename_table("organizations", "tenants")
    op.execute("ALTER TABLE tenants RENAME CONSTRAINT organizations_pkey TO tenants_pkey")
    op.execute("ALTER TABLE tenants RENAME CONSTRAINT organizations_code_key TO tenants_code_key")

    op.alter_column("users", "is_org_admin", new_column_name="is_tenant_admin")

    for table in _TENANT_ID_TABLES:
        op.alter_column(table, "org_id", new_column_name="tenant_id")
        op.execute(f"ALTER INDEX ix_{table}_org_id RENAME TO ix_{table}_tenant_id")

    for table in _TENANT_ID_FK_TABLES:
        op.execute(
            f"ALTER TABLE {table} RENAME CONSTRAINT {table}_org_id_fkey TO {table}_tenant_id_fkey"
        )

    op.execute(
        "ALTER TABLE studies RENAME CONSTRAINT uq_studies_org_code TO uq_studies_tenant_code"
    )


def downgrade() -> None:
    op.execute(
        "ALTER TABLE studies RENAME CONSTRAINT uq_studies_tenant_code TO uq_studies_org_code"
    )

    for table in reversed(_TENANT_ID_FK_TABLES):
        op.execute(
            f"ALTER TABLE {table} RENAME CONSTRAINT {table}_tenant_id_fkey TO {table}_org_id_fkey"
        )

    for table in reversed(_TENANT_ID_TABLES):
        op.execute(f"ALTER INDEX ix_{table}_tenant_id RENAME TO ix_{table}_org_id")
        op.alter_column(table, "tenant_id", new_column_name="org_id")

    op.alter_column("users", "is_tenant_admin", new_column_name="is_org_admin")

    op.execute("ALTER TABLE tenants RENAME CONSTRAINT tenants_code_key TO organizations_code_key")
    op.execute("ALTER TABLE tenants RENAME CONSTRAINT tenants_pkey TO organizations_pkey")
    op.rename_table("tenants", "organizations")
