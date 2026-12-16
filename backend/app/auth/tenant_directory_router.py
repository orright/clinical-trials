import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.models import AuditLog
from app.audit.service import record_audit_event
from app.auth.deps import AuthContext, get_auth_context
from app.auth.models import Tenant, User
from app.auth.security import hash_password
from app.cases.models import CaseWorkflowStatus, ScreeningCase
from app.core.database import get_db
from app.projects.models import Site, Study

directory_router = APIRouter(prefix="/tenant", tags=["tenant"])

_STRIP_CFG = ConfigDict(str_strip_whitespace=True)


class TenantDirectoryItemOut(BaseModel):
    id: uuid.UUID
    code: str
    name: str
    created_at: datetime
    user_count: int
    study_count: int
    site_count: int
    case_count: int
    is_current: bool


class TenantCreateRequest(BaseModel):
    model_config = _STRIP_CFG

    code: str = Field(..., min_length=2, max_length=64)
    name: str = Field(..., min_length=2, max_length=200)
    admin_email: str | None = Field(default=None, max_length=255)
    admin_full_name: str | None = Field(default=None, max_length=120)
    admin_password: str | None = Field(default=None, max_length=128)


def _require_tenant_admin(auth: AuthContext) -> None:
    if not auth.user.is_tenant_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="仅租户管理员可执行此操作",
        )


@directory_router.get("/list", response_model=list[TenantDirectoryItemOut])
async def list_tenants(
    auth: AuthContext = Depends(get_auth_context),
    db: AsyncSession = Depends(get_db),
) -> list[TenantDirectoryItemOut]:
    _require_tenant_admin(auth)
    tenants = list(
        (await db.execute(select(Tenant).order_by(Tenant.created_at.asc()))).scalars().all()
    )
    user_counts = {
        row[0]: int(row[1])
        for row in (
            await db.execute(select(User.tenant_id, func.count(User.id)).group_by(User.tenant_id))
        ).all()
    }
    study_counts = {
        row[0]: int(row[1])
        for row in (
            await db.execute(
                select(Study.tenant_id, func.count(Study.id)).group_by(Study.tenant_id)
            )
        ).all()
    }
    site_counts = {
        row[0]: int(row[1])
        for row in (
            await db.execute(select(Site.tenant_id, func.count(Site.id)).group_by(Site.tenant_id))
        ).all()
    }
    case_counts = {
        row[0]: int(row[1])
        for row in (
            await db.execute(
                select(ScreeningCase.tenant_id, func.count(ScreeningCase.id))
                .where(
                    ScreeningCase.deleted_at.is_(None),
                    ScreeningCase.workflow_status != CaseWorkflowStatus.DELETING.value,
                )
                .group_by(ScreeningCase.tenant_id)
            )
        ).all()
    }
    return [
        TenantDirectoryItemOut(
            id=t.id,
            code=t.code,
            name=t.name,
            created_at=t.created_at,
            user_count=user_counts.get(t.id, 0),
            study_count=study_counts.get(t.id, 0),
            site_count=site_counts.get(t.id, 0),
            case_count=case_counts.get(t.id, 0),
            is_current=t.id == auth.tenant.id,
        )
        for t in tenants
    ]


@directory_router.post(
    "", response_model=TenantDirectoryItemOut, status_code=status.HTTP_201_CREATED
)
async def create_tenant(
    payload: TenantCreateRequest,
    auth: AuthContext = Depends(get_auth_context),
    db: AsyncSession = Depends(get_db),
) -> TenantDirectoryItemOut:
    _require_tenant_admin(auth)

    admin_fields = [payload.admin_email, payload.admin_full_name, payload.admin_password]
    has_any_admin = any(bool(v) for v in admin_fields)
    if has_any_admin:
        if not all(bool(v) for v in admin_fields):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="若同时创建初始管理员，请完整填写邮箱、姓名与不少于 8 位密码",
            )
        assert payload.admin_email and payload.admin_full_name and payload.admin_password
        if "@" not in payload.admin_email:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="请输入有效的初始管理员邮箱地址",
            )
        if len(payload.admin_password) < 8:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="初始管理员密码长度不能少于 8 位",
            )

    tenant = Tenant(code=payload.code.strip(), name=payload.name.strip())
    db.add(tenant)
    try:
        await db.flush()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="租户编号已存在，请更换后重试",
        ) from exc

    created_users = 0
    if has_any_admin:
        assert payload.admin_email and payload.admin_full_name and payload.admin_password
        admin_user = User(
            tenant_id=tenant.id,
            email=payload.admin_email.strip().lower(),
            full_name=payload.admin_full_name.strip(),
            password_hash=hash_password(payload.admin_password),
            is_tenant_admin=True,
            is_active=True,
        )
        db.add(admin_user)
        try:
            await db.flush()
        except IntegrityError as exc:
            await db.rollback()
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="初始管理员邮箱账号已存在",
            ) from exc
        created_users = 1

    await record_audit_event(
        db,
        tenant_id=auth.tenant.id,
        actor_user_id=auth.user.id,
        actor_name=auth.user.full_name,
        actor_role=auth.primary_role_label(),
        action_code="TENANT_CREATED",
        action_label="新增租户",
        target_label=tenant.code,
        detail=(
            f"新增租户「{tenant.name}」"
            + (
                f"（同步创建初始管理员 {payload.admin_email}）"
                if created_users
                else "（暂未创建成员）"
            )
        ),
    )
    await db.commit()
    await db.refresh(tenant)
    return TenantDirectoryItemOut(
        id=tenant.id,
        code=tenant.code,
        name=tenant.name,
        created_at=tenant.created_at,
        user_count=created_users,
        study_count=0,
        site_count=0,
        case_count=0,
        is_current=False,
    )


@directory_router.delete("/{tenant_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_tenant(
    tenant_id: uuid.UUID,
    auth: AuthContext = Depends(get_auth_context),
    db: AsyncSession = Depends(get_db),
) -> Response:
    _require_tenant_admin(auth)
    if tenant_id == auth.tenant.id:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="禁止删除当前登录账号所属租户",
        )

    target = (
        await db.execute(select(Tenant).where(Tenant.id == tenant_id).with_for_update())
    ).scalar_one_or_none()
    if target is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="目标租户不存在")

    study_count = int(
        (
            await db.execute(select(func.count(Study.id)).where(Study.tenant_id == target.id))
        ).scalar_one()
    )
    if study_count > 0:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"该租户下仍有 {study_count} 个试验项目，请先清理项目后再删除租户",
        )

    audit_count = int(
        (
            await db.execute(select(func.count(AuditLog.id)).where(AuditLog.tenant_id == target.id))
        ).scalar_one()
    )
    if audit_count > 0:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"该租户已产生 {audit_count} 条不可篡改的 GCP 审计留痕，为满足合规追溯不可物理删除"
            ),
        )

    removed_users = int(
        (
            await db.execute(select(func.count(User.id)).where(User.tenant_id == target.id))
        ).scalar_one()
    )
    target_code = target.code
    target_name = target.name

    if removed_users > 0:
        await db.execute(delete(User).where(User.tenant_id == target.id))
    await db.execute(delete(Tenant).where(Tenant.id == target.id))
    await record_audit_event(
        db,
        tenant_id=auth.tenant.id,
        actor_user_id=auth.user.id,
        actor_name=auth.user.full_name,
        actor_role=auth.primary_role_label(),
        action_code="TENANT_DELETED",
        action_label="删除租户",
        target_label=target_code,
        detail=f"删除空租户「{target_name}」（清理未使用成员账号 {removed_users} 个）",
    )
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
