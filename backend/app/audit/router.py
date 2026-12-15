import csv
import io
import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.models import AuditLog
from app.auth.deps import AuthContext, get_auth_context, require_tenant_admin
from app.core.database import get_db

router = APIRouter(prefix="/audit", tags=["audit"])


class AuditLogOut(BaseModel):
    id: uuid.UUID
    event_code: str
    created_at: datetime
    study_id: uuid.UUID | None = None
    actor_name: str
    actor_role: str
    action_code: str
    action_label: str
    target_label: str
    detail: str


def _safe_csv_cell(value: str) -> str:
    """Neutralize CSV formula injection (=, +, -, @, tabs, newlines, or whitespace + formula)."""
    if not value:
        return value
    stripped = value.lstrip(" \t\r\n")
    if value[0] in {"=", "+", "-", "@", "\t", "\r", "\n"} or (
        stripped and stripped[0] in {"=", "+", "-", "@"}
    ):
        return f"'{value}"
    return value


def _escape_like(term: str) -> str:
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


async def _query_scoped_logs(
    db: AsyncSession,
    auth: AuthContext,
    *,
    keyword: str | None,
    role: str | None,
    study_id: uuid.UUID | None,
    limit: int,
) -> list[AuditLog]:
    stmt = select(AuditLog).where(AuditLog.tenant_id == auth.tenant.id)

    if not auth.user.is_tenant_admin:
        study_wide_ids: set[uuid.UUID] = {m.study_id for m in auth.memberships if m.site_id is None}
        site_scoped_by_study: dict[uuid.UUID, set[uuid.UUID]] = {}
        for m in auth.memberships:
            if m.study_id not in study_wide_ids and m.site_id is not None:
                site_scoped_by_study.setdefault(m.study_id, set()).add(m.site_id)

        predicates = [AuditLog.actor_user_id == auth.user.id]
        if study_wide_ids:
            predicates.append(AuditLog.study_id.in_(study_wide_ids))
        for sid, site_ids in site_scoped_by_study.items():
            predicates.append(
                (AuditLog.study_id == sid)
                & (AuditLog.site_id.in_(site_ids) | AuditLog.site_id.is_(None))
            )
        stmt = stmt.where(or_(*predicates))

    if study_id is not None:
        stmt = stmt.where(AuditLog.study_id == study_id)

    if role and role != "all":
        stmt = stmt.where(AuditLog.actor_role == role)

    if keyword and keyword.strip():
        pattern = f"%{_escape_like(keyword.strip())}%"
        stmt = stmt.where(
            or_(
                AuditLog.event_code.ilike(pattern, escape="\\"),
                AuditLog.actor_name.ilike(pattern, escape="\\"),
                AuditLog.action_label.ilike(pattern, escape="\\"),
                AuditLog.target_label.ilike(pattern, escape="\\"),
                AuditLog.detail.ilike(pattern, escape="\\"),
            )
        )

    stmt = stmt.order_by(AuditLog.created_at.desc()).limit(limit)
    return list((await db.execute(stmt)).scalars().all())


@router.get("/logs", response_model=list[AuditLogOut])
async def list_audit_logs(
    keyword: str | None = Query(default=None, max_length=100),
    role: str | None = Query(default=None, max_length=64),
    study_id: uuid.UUID | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    auth: AuthContext = Depends(get_auth_context),
    db: AsyncSession = Depends(get_db),
) -> list[AuditLogOut]:
    require_tenant_admin(auth, "仅租户管理员可查阅合规审计日志")
    rows = await _query_scoped_logs(
        db, auth, keyword=keyword, role=role, study_id=study_id, limit=limit
    )
    return [
        AuditLogOut(
            id=row.id,
            event_code=row.event_code,
            created_at=row.created_at,
            study_id=row.study_id,
            actor_name=row.actor_name,
            actor_role=row.actor_role,
            action_code=row.action_code,
            action_label=row.action_label,
            target_label=row.target_label,
            detail=row.detail,
        )
        for row in rows
    ]


@router.get("/logs/export.csv")
async def export_audit_logs_csv(
    keyword: str | None = Query(default=None, max_length=100),
    role: str | None = Query(default=None, max_length=64),
    study_id: uuid.UUID | None = Query(default=None),
    auth: AuthContext = Depends(get_auth_context),
    db: AsyncSession = Depends(get_db),
) -> StreamingResponse:
    require_tenant_admin(auth, "仅租户管理员可导出合规审计日志")
    rows = await _query_scoped_logs(
        db, auth, keyword=keyword, role=role, study_id=study_id, limit=500
    )
    buffer = io.StringIO()
    buffer.write("\ufeff")
    writer = csv.writer(buffer)
    writer.writerow(["事件编号", "时间戳", "操作人", "角色", "业务事件", "目标对象", "合规摘要"])
    for row in rows:
        writer.writerow(
            [
                _safe_csv_cell(row.event_code),
                row.created_at.isoformat(),
                _safe_csv_cell(row.actor_name),
                _safe_csv_cell(row.actor_role),
                _safe_csv_cell(row.action_label),
                _safe_csv_cell(row.target_label),
                _safe_csv_cell(row.detail),
            ]
        )

    return StreamingResponse(
        iter([buffer.getvalue()]),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="cra-ssistant-audit-logs.csv"'},
    )
