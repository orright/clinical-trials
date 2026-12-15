import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.models import Tenant, User
from app.auth.security import decode_access_token
from app.core.database import get_db
from app.projects.models import Site, Study, StudyMembership, StudyRole

_bearer = HTTPBearer(auto_error=False)


@dataclass(slots=True)
class AuthContext:
    user: User
    tenant: Tenant
    memberships: list[StudyMembership]

    def memberships_for_study(self, study_id: uuid.UUID) -> list[StudyMembership]:
        return [m for m in self.memberships if m.study_id == study_id]

    def primary_role_label(self) -> str:
        if self.user.is_tenant_admin:
            return "租户管理员"
        role_map = {
            StudyRole.ADMIN.value: "项目管理员",
            StudyRole.PM.value: "项目经理",
            StudyRole.CRA.value: "CRA",
            StudyRole.CRC.value: "CRC",
            StudyRole.AUDITOR.value: "审计员",
        }
        for membership in self.memberships:
            if membership.role in role_map:
                return role_map[membership.role]
        return "成员"

    def authorized_site_ids(self, study_id: uuid.UUID) -> set[uuid.UUID] | None:
        """Return None if caller has tenant/study-wide visibility; otherwise site UUIDs."""
        if self.user.is_tenant_admin:
            return None
        scoped = self.memberships_for_study(study_id)
        if any(m.site_id is None for m in scoped):
            return None
        return {m.site_id for m in scoped if m.site_id is not None}


async def get_auth_context(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
    db: AsyncSession = Depends(get_db),
) -> AuthContext:
    if credentials is None or not credentials.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="缺少有效的身份认证令牌",
        )
    try:
        payload = decode_access_token(credentials.credentials)
        user_id = uuid.UUID(str(payload["sub"]))
        tenant_id = uuid.UUID(str(payload["tenant_id"]))
    except (jwt.PyJWTError, KeyError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="访问令牌无效或已过期",
        ) from exc

    user = await db.get(User, user_id)
    now = datetime.now(UTC)
    if (
        user is None
        or not user.is_active
        or user.tenant_id != tenant_id
        or (user.locked_until is not None and user.locked_until > now)
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="账号不可用或会话已失效",
        )

    tenant = await db.get(Tenant, tenant_id)
    if tenant is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="所属租户不存在",
        )

    result = await db.execute(
        select(StudyMembership).where(
            StudyMembership.user_id == user.id,
            StudyMembership.tenant_id == tenant.id,
        )
    )
    memberships = list(result.scalars().all())
    return AuthContext(user=user, tenant=tenant, memberships=memberships)


def require_tenant_admin(
    auth: AuthContext,
    detail: str = "仅租户管理员可执行此操作",
) -> None:
    """Enforce tenant-admin-only access for governance, audit, and study configuration APIs."""
    if not auth.user.is_tenant_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=detail,
        )


async def ensure_study_access(
    db: AsyncSession,
    auth: AuthContext,
    study_id: uuid.UUID,
    *,
    allowed_roles: set[StudyRole] | None = None,
    require_study_wide: bool = False,
) -> Study:
    """Enforce Tenant -> Study isolation, optional study-wide scope, and optional role check."""
    study = await db.get(Study, study_id)
    if study is None or study.tenant_id != auth.tenant.id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="试验项目不存在或无权访问"
        )

    if auth.user.is_tenant_admin:
        return study

    matching = auth.memberships_for_study(study.id)
    if not matching:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="无权访问该试验项目")

    if require_study_wide:
        matching = [m for m in matching if m.site_id is None]
        if not matching:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="仅全项目作用域角色可执行该管理操作",
            )

    if allowed_roles is not None:
        allowed_values = {r.value for r in allowed_roles}
        if not any(m.role in allowed_values for m in matching):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN, detail="当前角色无此操作权限"
            )

    return study


async def ensure_site_access(
    db: AsyncSession,
    auth: AuthContext,
    study_id: uuid.UUID,
    site_id: uuid.UUID,
    *,
    allowed_roles: set[StudyRole] | None = None,
    require_unredacted_pii: bool = False,
) -> tuple[Study, Site]:
    """Enforce four-level Tenant -> Study -> Site isolation + unredacted_pii_view guard."""
    study = await ensure_study_access(db, auth, study_id, allowed_roles=allowed_roles)
    site = await db.get(Site, site_id)
    if site is None or site.study_id != study.id or site.tenant_id != auth.tenant.id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="研究中心不存在或无权访问"
        )

    study_memberships = auth.memberships_for_study(study.id)
    matching = [m for m in study_memberships if m.site_id is None or m.site_id == site.id]

    if not auth.user.is_tenant_admin and not matching:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="无权跨中心访问受试者数据"
        )

    if allowed_roles is not None and not auth.user.is_tenant_admin:
        allowed_values = {r.value for r in allowed_roles}
        matching = [m for m in matching if m.role in allowed_values]
        if not matching:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN, detail="当前中心角色无此操作权限"
            )

    if require_unredacted_pii:
        # Hard GCP rule: Auditors can NEVER view unredacted PII, even if tenant_admin flag were set
        if any(m.role == StudyRole.AUDITOR.value for m in study_memberships):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="审计员角色永久禁止查看未脱敏患者原件",
            )
        has_pii_grant = any(
            m.unredacted_pii_view and m.role != StudyRole.AUDITOR.value for m in matching
        )
        if not has_pii_grant:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="缺少该中心的未脱敏原件查看授权",
            )

    return study, site
