import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.service import record_audit_event
from app.auth.deps import AuthContext, get_auth_context
from app.auth.models import RefreshToken, Tenant, User
from app.auth.security import hash_password
from app.cases.models import CaseWorkflowStatus, ScreeningCase
from app.core.database import get_db
from app.projects.models import Site, Study, StudyMembership, StudyRole

router = APIRouter(prefix="/tenant", tags=["tenant"])

_STRIP_CFG = ConfigDict(str_strip_whitespace=True)


class TenantOverviewOut(BaseModel):
    id: uuid.UUID
    code: str
    name: str
    created_at: datetime
    user_count: int
    study_count: int
    site_count: int
    case_count: int
    can_manage_tenant: bool


class TenantUpdateRequest(BaseModel):
    model_config = _STRIP_CFG

    name: str = Field(..., min_length=2, max_length=200)


class TenantUserOut(BaseModel):
    id: uuid.UUID
    email: str
    full_name: str
    is_tenant_admin: bool
    is_active: bool
    locked_until: datetime | None
    membership_count: int
    created_at: datetime


class TenantUserCreateRequest(BaseModel):
    model_config = _STRIP_CFG

    email: str = Field(..., min_length=3, max_length=255)
    full_name: str = Field(..., min_length=1, max_length=120)
    password: str = Field(..., min_length=8, max_length=128)
    is_tenant_admin: bool = False


class TenantUserUpdateRequest(BaseModel):
    model_config = _STRIP_CFG

    full_name: str | None = Field(default=None, min_length=1, max_length=120)
    is_active: bool | None = None
    is_tenant_admin: bool | None = None
    unlock_account: bool = False
    new_password: str | None = Field(default=None, min_length=8, max_length=128)


def _require_tenant_admin(auth: AuthContext) -> None:
    if not auth.user.is_tenant_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="仅租户管理员可执行此操作",
        )


def _can_read_tenant_directory(auth: AuthContext) -> bool:
    if auth.user.is_tenant_admin:
        return True
    return any(
        m.site_id is None and m.role in {StudyRole.ADMIN.value, StudyRole.PM.value}
        for m in auth.memberships
    )


@router.get("", response_model=TenantOverviewOut)
async def get_tenant_overview(
    auth: AuthContext = Depends(get_auth_context),
    db: AsyncSession = Depends(get_db),
) -> TenantOverviewOut:
    tenant = await db.get(Tenant, auth.tenant.id)
    if tenant is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="所属租户不存在")

    user_count = int(
        (
            await db.execute(select(func.count(User.id)).where(User.tenant_id == tenant.id))
        ).scalar_one()
    )
    study_count = int(
        (
            await db.execute(select(func.count(Study.id)).where(Study.tenant_id == tenant.id))
        ).scalar_one()
    )
    site_count = int(
        (
            await db.execute(select(func.count(Site.id)).where(Site.tenant_id == tenant.id))
        ).scalar_one()
    )
    case_count = int(
        (
            await db.execute(
                select(func.count(ScreeningCase.id)).where(
                    ScreeningCase.tenant_id == tenant.id,
                    ScreeningCase.workflow_status != CaseWorkflowStatus.DELETING.value,
                )
            )
        ).scalar_one()
    )
    return TenantOverviewOut(
        id=tenant.id,
        code=tenant.code,
        name=tenant.name,
        created_at=tenant.created_at,
        user_count=user_count,
        study_count=study_count,
        site_count=site_count,
        case_count=case_count,
        can_manage_tenant=auth.user.is_tenant_admin,
    )


@router.patch("", response_model=TenantOverviewOut)
async def update_tenant_profile(
    payload: TenantUpdateRequest,
    auth: AuthContext = Depends(get_auth_context),
    db: AsyncSession = Depends(get_db),
) -> TenantOverviewOut:
    _require_tenant_admin(auth)
    tenant = await db.get(Tenant, auth.tenant.id)
    if tenant is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="所属租户不存在")

    old_name = tenant.name
    tenant.name = payload.name.strip()
    await record_audit_event(
        db,
        tenant_id=tenant.id,
        actor_user_id=auth.user.id,
        actor_name=auth.user.full_name,
        actor_role=auth.primary_role_label(),
        action_code="TENANT_UPDATED",
        action_label="更新租户名称",
        target_label=tenant.code,
        detail=f"租户名称由「{old_name}」变更为「{tenant.name}」",
    )
    await db.commit()
    return await get_tenant_overview(auth=auth, db=db)


@router.get("/users", response_model=list[TenantUserOut])
async def list_tenant_users(
    auth: AuthContext = Depends(get_auth_context),
    db: AsyncSession = Depends(get_db),
) -> list[TenantUserOut]:
    if not _can_read_tenant_directory(auth):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="仅租户管理员或项目管理员可查阅租户成员目录",
        )

    users = list(
        (
            await db.execute(
                select(User).where(User.tenant_id == auth.tenant.id).order_by(User.created_at.asc())
            )
        )
        .scalars()
        .all()
    )
    counts_rows = (
        await db.execute(
            select(StudyMembership.user_id, func.count(StudyMembership.id))
            .where(StudyMembership.tenant_id == auth.tenant.id)
            .group_by(StudyMembership.user_id)
        )
    ).all()
    count_map = {row[0]: int(row[1]) for row in counts_rows}

    return [
        TenantUserOut(
            id=u.id,
            email=u.email,
            full_name=u.full_name,
            is_tenant_admin=u.is_tenant_admin,
            is_active=u.is_active,
            locked_until=u.locked_until,
            membership_count=count_map.get(u.id, 0),
            created_at=u.created_at,
        )
        for u in users
    ]


@router.post("/users", response_model=TenantUserOut, status_code=status.HTTP_201_CREATED)
async def create_tenant_user(
    payload: TenantUserCreateRequest,
    auth: AuthContext = Depends(get_auth_context),
    db: AsyncSession = Depends(get_db),
) -> TenantUserOut:
    _require_tenant_admin(auth)
    normalized_email = payload.email.strip().lower()
    if "@" not in normalized_email:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="请输入有效的电子邮箱地址",
        )

    user = User(
        tenant_id=auth.tenant.id,
        email=normalized_email,
        full_name=payload.full_name.strip(),
        password_hash=hash_password(payload.password),
        is_tenant_admin=payload.is_tenant_admin,
        is_active=True,
    )
    db.add(user)
    try:
        await db.flush()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="该邮箱账号已存在",
        ) from exc

    await record_audit_event(
        db,
        tenant_id=auth.tenant.id,
        actor_user_id=auth.user.id,
        actor_name=auth.user.full_name,
        actor_role=auth.primary_role_label(),
        action_code="TENANT_USER_CREATED",
        action_label="新增租户成员账号",
        target_label=user.email,
        detail=f"新增成员「{user.full_name}」，租户管理员={'是' if user.is_tenant_admin else '否'}",
    )
    await db.commit()
    await db.refresh(user)
    return TenantUserOut(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        is_tenant_admin=user.is_tenant_admin,
        is_active=user.is_active,
        locked_until=user.locked_until,
        membership_count=0,
        created_at=user.created_at,
    )


@router.patch("/users/{user_id}", response_model=TenantUserOut)
async def update_tenant_user(
    user_id: uuid.UUID,
    payload: TenantUserUpdateRequest,
    auth: AuthContext = Depends(get_auth_context),
    db: AsyncSession = Depends(get_db),
) -> TenantUserOut:
    _require_tenant_admin(auth)
    target = await db.get(User, user_id)
    if target is None or target.tenant_id != auth.tenant.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="租户成员不存在")

    if target.id == auth.user.id:
        if payload.is_active is False:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="禁止停用当前登录的租户管理员账号",
            )
        if payload.is_tenant_admin is False:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="禁止撤销本人的租户管理员身份",
            )

    changes: list[str] = []
    revoke_tokens = False
    if payload.full_name is not None and payload.full_name.strip() != target.full_name:
        target.full_name = payload.full_name.strip()
        changes.append(f"姓名={target.full_name}")
    if payload.is_active is not None and payload.is_active != target.is_active:
        target.is_active = payload.is_active
        changes.append(f"状态={'启用' if target.is_active else '停用'}")
        if not target.is_active:
            revoke_tokens = True
    if payload.is_tenant_admin is not None and payload.is_tenant_admin != target.is_tenant_admin:
        target.is_tenant_admin = payload.is_tenant_admin
        changes.append(f"租户管理员={'是' if target.is_tenant_admin else '否'}")
    if payload.unlock_account:
        target.failed_login_attempts = 0
        target.locked_until = None
        changes.append("解除登录锁定")
    if payload.new_password is not None:
        target.password_hash = hash_password(payload.new_password)
        target.failed_login_attempts = 0
        target.locked_until = None
        revoke_tokens = True
        changes.append("管理员重置密码")

    if revoke_tokens:
        await db.execute(
            update(RefreshToken)
            .where(RefreshToken.user_id == target.id, RefreshToken.revoked_at.is_(None))
            .values(revoked_at=datetime.now(UTC))
        )

    if changes:
        await record_audit_event(
            db,
            tenant_id=auth.tenant.id,
            actor_user_id=auth.user.id,
            actor_name=auth.user.full_name,
            actor_role=auth.primary_role_label(),
            action_code="TENANT_USER_UPDATED",
            action_label="更新租户成员账号",
            target_label=target.email,
            detail="，".join(changes),
        )
        await db.commit()
        await db.refresh(target)

    m_count = int(
        (
            await db.execute(
                select(func.count(StudyMembership.id)).where(StudyMembership.user_id == target.id)
            )
        ).scalar_one()
    )
    return TenantUserOut(
        id=target.id,
        email=target.email,
        full_name=target.full_name,
        is_tenant_admin=target.is_tenant_admin,
        is_active=target.is_active,
        locked_until=target.locked_until,
        membership_count=m_count,
        created_at=target.created_at,
    )
