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
from app.auth.models import Organization, User
from app.auth.security import hash_password
from app.cases.models import CaseWorkflowStatus, ScreeningCase
from app.core.database import get_db
from app.projects.models import Site, Study

directory_router = APIRouter(prefix="/org", tags=["organization"])

_STRIP_CFG = ConfigDict(str_strip_whitespace=True)


class OrgDirectoryItemOut(BaseModel):
    id: uuid.UUID
    code: str
    name: str
    created_at: datetime
    user_count: int
    study_count: int
    site_count: int
    case_count: int
    is_current: bool


class OrgCreateRequest(BaseModel):
    model_config = _STRIP_CFG

    code: str = Field(..., min_length=2, max_length=64)
    name: str = Field(..., min_length=2, max_length=200)
    admin_email: str | None = Field(default=None, max_length=255)
    admin_full_name: str | None = Field(default=None, max_length=120)
    admin_password: str | None = Field(default=None, max_length=128)


def _require_org_admin(auth: AuthContext) -> None:
    if not auth.user.is_org_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="仅机构管理员可执行此操作",
        )


@directory_router.get("/list", response_model=list[OrgDirectoryItemOut])
async def list_organizations(
    auth: AuthContext = Depends(get_auth_context),
    db: AsyncSession = Depends(get_db),
) -> list[OrgDirectoryItemOut]:
    _require_org_admin(auth)
    orgs = list(
        (await db.execute(select(Organization).order_by(Organization.created_at.asc())))
        .scalars()
        .all()
    )
    user_counts = {
        row[0]: int(row[1])
        for row in (
            await db.execute(select(User.org_id, func.count(User.id)).group_by(User.org_id))
        ).all()
    }
    study_counts = {
        row[0]: int(row[1])
        for row in (
            await db.execute(select(Study.org_id, func.count(Study.id)).group_by(Study.org_id))
        ).all()
    }
    site_counts = {
        row[0]: int(row[1])
        for row in (
            await db.execute(select(Site.org_id, func.count(Site.id)).group_by(Site.org_id))
        ).all()
    }
    case_counts = {
        row[0]: int(row[1])
        for row in (
            await db.execute(
                select(ScreeningCase.org_id, func.count(ScreeningCase.id))
                .where(ScreeningCase.workflow_status != CaseWorkflowStatus.DELETING.value)
                .group_by(ScreeningCase.org_id)
            )
        ).all()
    }
    return [
        OrgDirectoryItemOut(
            id=o.id,
            code=o.code,
            name=o.name,
            created_at=o.created_at,
            user_count=user_counts.get(o.id, 0),
            study_count=study_counts.get(o.id, 0),
            site_count=site_counts.get(o.id, 0),
            case_count=case_counts.get(o.id, 0),
            is_current=o.id == auth.org.id,
        )
        for o in orgs
    ]


@directory_router.post("", response_model=OrgDirectoryItemOut, status_code=status.HTTP_201_CREATED)
async def create_organization(
    payload: OrgCreateRequest,
    auth: AuthContext = Depends(get_auth_context),
    db: AsyncSession = Depends(get_db),
) -> OrgDirectoryItemOut:
    _require_org_admin(auth)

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

    org = Organization(code=payload.code.strip(), name=payload.name.strip())
    db.add(org)
    try:
        await db.flush()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="机构编号已存在，请更换后重试",
        ) from exc

    created_users = 0
    if has_any_admin:
        assert payload.admin_email and payload.admin_full_name and payload.admin_password
        admin_user = User(
            org_id=org.id,
            email=payload.admin_email.strip().lower(),
            full_name=payload.admin_full_name.strip(),
            password_hash=hash_password(payload.admin_password),
            is_org_admin=True,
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
        org_id=auth.org.id,
        actor_user_id=auth.user.id,
        actor_name=auth.user.full_name,
        actor_role=auth.primary_role_label(),
        action_code="ORG_CREATED",
        action_label="新增机构",
        target_label=org.code,
        detail=(
            f"新增机构「{org.name}」"
            + (
                f"（同步创建初始管理员 {payload.admin_email}）"
                if created_users
                else "（暂未创建成员）"
            )
        ),
    )
    await db.commit()
    await db.refresh(org)
    return OrgDirectoryItemOut(
        id=org.id,
        code=org.code,
        name=org.name,
        created_at=org.created_at,
        user_count=created_users,
        study_count=0,
        site_count=0,
        case_count=0,
        is_current=False,
    )


@directory_router.delete("/{org_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_organization(
    org_id: uuid.UUID,
    auth: AuthContext = Depends(get_auth_context),
    db: AsyncSession = Depends(get_db),
) -> Response:
    _require_org_admin(auth)
    if org_id == auth.org.id:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="禁止删除当前登录账号所属机构",
        )

    target = (
        await db.execute(select(Organization).where(Organization.id == org_id).with_for_update())
    ).scalar_one_or_none()
    if target is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="目标机构不存在")

    study_count = int(
        (
            await db.execute(select(func.count(Study.id)).where(Study.org_id == target.id))
        ).scalar_one()
    )
    if study_count > 0:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"该机构下仍有 {study_count} 个试验项目，请先清理项目后再删除机构",
        )

    audit_count = int(
        (
            await db.execute(select(func.count(AuditLog.id)).where(AuditLog.org_id == target.id))
        ).scalar_one()
    )
    if audit_count > 0:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"该机构已产生 {audit_count} 条不可篡改的 GCP 审计留痕，"
                "为满足合规追溯不可物理删除"
            ),
        )

    removed_users = int(
        (
            await db.execute(select(func.count(User.id)).where(User.org_id == target.id))
        ).scalar_one()
    )
    target_code = target.code
    target_name = target.name

    if removed_users > 0:
        await db.execute(delete(User).where(User.org_id == target.id))
    await db.execute(delete(Organization).where(Organization.id == target.id))
    await record_audit_event(
        db,
        org_id=auth.org.id,
        actor_user_id=auth.user.id,
        actor_name=auth.user.full_name,
        actor_role=auth.primary_role_label(),
        action_code="ORG_DELETED",
        action_label="删除机构",
        target_label=target_code,
        detail=f"删除空机构「{target_name}」（清理未使用成员账号 {removed_users} 个）",
    )
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
