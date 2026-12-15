import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.service import record_audit_event
from app.auth.deps import AuthContext, ensure_study_access, get_auth_context
from app.auth.models import User
from app.core.database import get_db
from app.projects.models import Site, StudyMembership, StudyRole
from app.projects.schemas import MembershipCreate, MembershipDetailOut, MembershipGrantOut

router = APIRouter(prefix="/studies/{study_id}/memberships", tags=["study-memberships"])

_MANAGE_ROLES = {StudyRole.ADMIN, StudyRole.PM}


@router.get("", response_model=list[MembershipDetailOut])
async def list_study_memberships(
    study_id: uuid.UUID,
    auth: AuthContext = Depends(get_auth_context),
    db: AsyncSession = Depends(get_db),
) -> list[MembershipDetailOut]:
    study = await ensure_study_access(
        db, auth, study_id, allowed_roles=_MANAGE_ROLES, require_study_wide=True
    )
    rows = list(
        (
            await db.execute(
                select(StudyMembership)
                .where(StudyMembership.study_id == study.id)
                .order_by(StudyMembership.created_at.desc())
            )
        )
        .scalars()
        .all()
    )
    if not rows:
        return []

    users = {
        u.id: u
        for u in (await db.execute(select(User).where(User.id.in_({m.user_id for m in rows}))))
        .scalars()
        .all()
    }
    site_ids = {m.site_id for m in rows if m.site_id is not None}
    sites = (
        {
            s.id: s
            for s in (await db.execute(select(Site).where(Site.id.in_(site_ids)))).scalars().all()
        }
        if site_ids
        else {}
    )
    return [
        MembershipDetailOut(
            id=m.id,
            user_id=m.user_id,
            study_id=m.study_id,
            site_id=m.site_id,
            role=m.role,
            unredacted_pii_view=m.unredacted_pii_view,
            user_email=users[m.user_id].email if m.user_id in users else "",
            user_full_name=users[m.user_id].full_name if m.user_id in users else "",
            user_is_active=users[m.user_id].is_active if m.user_id in users else False,
            site_code=sites[m.site_id].code if m.site_id and m.site_id in sites else None,
            site_name=sites[m.site_id].name if m.site_id and m.site_id in sites else None,
        )
        for m in rows
    ]


@router.post("", response_model=MembershipGrantOut, status_code=status.HTTP_201_CREATED)
async def grant_membership(
    study_id: uuid.UUID,
    payload: MembershipCreate,
    auth: AuthContext = Depends(get_auth_context),
    db: AsyncSession = Depends(get_db),
) -> MembershipGrantOut:
    study = await ensure_study_access(
        db, auth, study_id, allowed_roles=_MANAGE_ROLES, require_study_wide=True
    )

    if payload.role == StudyRole.AUDITOR and payload.unredacted_pii_view:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="审计员角色永久禁止授予未脱敏患者原件查看权限",
        )

    is_study_admin = auth.user.is_tenant_admin or any(
        m.site_id is None and m.role == StudyRole.ADMIN.value
        for m in auth.memberships_for_study(study.id)
    )
    if not auth.user.is_tenant_admin and payload.user_id == auth.user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="禁止为本人分配或提升项目权限",
        )
    if payload.role == StudyRole.ADMIN and not is_study_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="仅租户管理员或项目管理员可授予项目管理员角色",
        )
    if payload.unredacted_pii_view and not is_study_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="仅租户管理员或项目管理员可授予未脱敏原件查看权限",
        )

    target_user = await db.get(User, payload.user_id)
    if target_user is None or target_user.tenant_id != auth.tenant.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="目标用户不在当前租户")

    if payload.site_id is not None:
        site = await db.get(Site, payload.site_id)
        if site is None or site.study_id != study.id:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="研究中心不存在")

    existing_memberships = list(
        (
            await db.execute(
                select(StudyMembership).where(
                    StudyMembership.user_id == target_user.id,
                    StudyMembership.study_id == study.id,
                )
            )
        )
        .scalars()
        .all()
    )
    if payload.role == StudyRole.AUDITOR:
        if any(
            m.role != StudyRole.AUDITOR.value or m.unredacted_pii_view for m in existing_memberships
        ):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="目标用户在该项目已拥有业务角色或原件权限，不可兼任独立审计员",
            )
    elif any(m.role == StudyRole.AUDITOR.value for m in existing_memberships):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="审计员在同一项目下不可兼任其他业务角色",
        )

    membership = StudyMembership(
        tenant_id=auth.tenant.id,
        user_id=target_user.id,
        study_id=study.id,
        site_id=payload.site_id,
        role=payload.role.value,
        unredacted_pii_view=payload.unredacted_pii_view,
    )
    db.add(membership)
    try:
        await db.flush()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="该作用域授权已存在",
        ) from exc

    await record_audit_event(
        db,
        tenant_id=auth.tenant.id,
        study_id=study.id,
        site_id=payload.site_id,
        actor_user_id=auth.user.id,
        actor_name=auth.user.full_name,
        actor_role=auth.primary_role_label(),
        action_code="MEMBERSHIP_GRANTED",
        action_label="分配项目中心权限",
        target_label=f"{study.code} · {target_user.full_name}",
        detail=(
            f"授予角色 {payload.role.value}，"
            f"原件可见={'允许' if payload.unredacted_pii_view else '禁止'}"
        ),
    )
    await db.commit()
    return MembershipGrantOut(
        id=membership.id,
        user_id=membership.user_id,
        study_id=membership.study_id,
        site_id=membership.site_id,
        role=membership.role,
        unredacted_pii_view=membership.unredacted_pii_view,
    )


@router.delete("/{membership_id}", status_code=status.HTTP_204_NO_CONTENT)
async def revoke_membership(
    study_id: uuid.UUID,
    membership_id: uuid.UUID,
    auth: AuthContext = Depends(get_auth_context),
    db: AsyncSession = Depends(get_db),
) -> None:
    study = await ensure_study_access(
        db, auth, study_id, allowed_roles=_MANAGE_ROLES, require_study_wide=True
    )
    membership = await db.get(StudyMembership, membership_id)
    if membership is None or membership.study_id != study.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="成员权限记录不存在")

    is_study_admin = auth.user.is_tenant_admin or any(
        m.site_id is None and m.role == StudyRole.ADMIN.value
        for m in auth.memberships_for_study(study.id)
    )
    if not is_study_admin and (
        membership.role == StudyRole.ADMIN.value or membership.unredacted_pii_view
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="仅租户管理员或项目管理员可撤销管理员角色或未脱敏原件权限",
        )
    if not auth.user.is_tenant_admin and membership.user_id == auth.user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="禁止自行变更本人项目权限",
        )

    target_user = await db.get(User, membership.user_id)
    target_label = f"{study.code} · {target_user.full_name if target_user else membership.user_id}"
    pii_zh = "允许" if membership.unredacted_pii_view else "禁止"
    detail = f"撤销角色 {membership.role}（原件可见={pii_zh}）"
    site_id = membership.site_id
    await db.delete(membership)
    await record_audit_event(
        db,
        tenant_id=auth.tenant.id,
        study_id=study.id,
        site_id=site_id,
        actor_user_id=auth.user.id,
        actor_name=auth.user.full_name,
        actor_role=auth.primary_role_label(),
        action_code="MEMBERSHIP_REVOKED",
        action_label="撤销项目中心权限",
        target_label=target_label,
        detail=detail,
    )
    await db.commit()
