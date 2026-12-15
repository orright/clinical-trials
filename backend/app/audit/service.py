import secrets
import uuid
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.models import AuditLog


async def record_audit_event(
    db: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    actor_name: str,
    actor_role: str,
    action_code: str,
    action_label: str,
    target_label: str,
    detail: str,
    actor_user_id: uuid.UUID | None = None,
    study_id: uuid.UUID | None = None,
    site_id: uuid.UUID | None = None,
    extra: dict[str, Any] | None = None,
) -> AuditLog:
    """Append an immutable audit log entry. Never include raw patient PII in detail/extra."""
    event_code = f"AUD-{secrets.token_hex(8).upper()}"
    entry = AuditLog(
        event_code=event_code,
        tenant_id=tenant_id,
        study_id=study_id,
        site_id=site_id,
        actor_user_id=actor_user_id,
        actor_name=actor_name,
        actor_role=actor_role,
        action_code=action_code,
        action_label=action_label,
        target_label=target_label,
        detail=detail,
        extra_jsonb=extra or {},
    )
    db.add(entry)
    await db.flush()
    return entry
