import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.service import record_audit_event
from app.auth.deps import (
    AuthContext,
    ensure_site_access,
    ensure_study_access,
    get_auth_context,
)
from app.core.database import get_db
from app.projects.models import (
    CriteriaVersion,
    CriteriaVersionStatus,
    Site,
    Study,
    StudyRole,
)
from app.projects.schemas import (
    SiteCreate,
    SiteOut,
    SiteUpdate,
    StudyCreate,
    StudyOut,
    StudyUpdate,
)

router = APIRouter(prefix="/studies", tags=["studies"])

_MANAGE_ROLES = {StudyRole.ADMIN, StudyRole.PM}


async def _load_study_out(db: AsyncSession, auth: AuthContext, study: Study) -> StudyOut:
    sites_q = select(Site).where(Site.study_id == study.id).order_by(Site.code)
    authorized_sites = auth.authorized_site_ids(study.id)
    if authorized_sites is not None:
        sites_q = sites_q.where(Site.id.in_(authorized_sites))
    sites = list((await db.execute(sites_q)).scalars().all())

    latest_pub = (
        await db.execute(
            select(CriteriaVersion)
            .where(
                CriteriaVersion.study_id == study.id,
                CriteriaVersion.status == CriteriaVersionStatus.PUBLISHED.value,
            )
            .order_by(CriteriaVersion.published_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()

    return StudyOut(
        id=study.id,
        code=study.code,
        name=study.name,
        strict_pii_redaction=study.strict_pii_redaction,
        sites=[
            SiteOut(
                id=s.id,
                code=s.code,
                name=s.name,
                coordinator_name=s.coordinator_name,
            )
            for s in sites
        ],
        active_version_label=latest_pub.version_label if latest_pub else None,
        active_version_published_at=latest_pub.published_at if latest_pub else None,
    )


@router.get("", response_model=list[StudyOut])
async def list_studies(
    auth: AuthContext = Depends(get_auth_context),
    db: AsyncSession = Depends(get_db),
) -> list[StudyOut]:
    query = select(Study).where(Study.org_id == auth.org.id).order_by(Study.created_at.desc())
    if not auth.user.is_org_admin:
        allowed_study_ids = {m.study_id for m in auth.memberships}
        if not allowed_study_ids:
            return []
        query = query.where(Study.id.in_(allowed_study_ids))

    studies = list((await db.execute(query)).scalars().all())
    return [await _load_study_out(db, auth, s) for s in studies]


@router.post("", response_model=StudyOut, status_code=status.HTTP_201_CREATED)
async def create_study(
    payload: StudyCreate,
    auth: AuthContext = Depends(get_auth_context),
    db: AsyncSession = Depends(get_db),
) -> StudyOut:
    if not auth.user.is_org_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="仅机构管理员可创建试验项目",
        )

    study = Study(
        org_id=auth.org.id,
        code=payload.code.strip(),
        name=payload.name.strip(),
        strict_pii_redaction=payload.strict_pii_redaction,
    )
    db.add(study)
    try:
        await db.flush()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="试验项目编号在当前机构下已存在",
        ) from exc

    await record_audit_event(
        db,
        org_id=auth.org.id,
        study_id=study.id,
        actor_user_id=auth.user.id,
        actor_name=auth.user.full_name,
        actor_role=auth.primary_role_label(),
        action_code="STUDY_CREATED",
        action_label="创建试验项目",
        target_label=study.code,
        detail=f"新建试验项目「{study.name}」",
    )
    await db.commit()
    return await _load_study_out(db, auth, study)


@router.get("/{study_id}", response_model=StudyOut)
async def get_study(
    study_id: uuid.UUID,
    auth: AuthContext = Depends(get_auth_context),
    db: AsyncSession = Depends(get_db),
) -> StudyOut:
    study = await ensure_study_access(db, auth, study_id)
    return await _load_study_out(db, auth, study)


@router.patch("/{study_id}", response_model=StudyOut)
async def update_study(
    study_id: uuid.UUID,
    payload: StudyUpdate,
    auth: AuthContext = Depends(get_auth_context),
    db: AsyncSession = Depends(get_db),
) -> StudyOut:
    study = await ensure_study_access(
        db, auth, study_id, allowed_roles=_MANAGE_ROLES, require_study_wide=True
    )
    changes: list[str] = []
    if payload.name is not None and payload.name.strip() != study.name:
        study.name = payload.name.strip()
        changes.append(f"名称={study.name}")
    if (
        payload.strict_pii_redaction is not None
        and payload.strict_pii_redaction != study.strict_pii_redaction
    ):
        study.strict_pii_redaction = payload.strict_pii_redaction
        changes.append(f"严格PII脱敏={'开启' if study.strict_pii_redaction else '关闭'}")

    if changes:
        await record_audit_event(
            db,
            org_id=auth.org.id,
            study_id=study.id,
            actor_user_id=auth.user.id,
            actor_name=auth.user.full_name,
            actor_role=auth.primary_role_label(),
            action_code="STUDY_UPDATED",
            action_label="更新试验项目配置",
            target_label=study.code,
            detail="，".join(changes),
        )
        await db.commit()
    return await _load_study_out(db, auth, study)


@router.post("/{study_id}/sites", response_model=SiteOut, status_code=status.HTTP_201_CREATED)
async def create_site(
    study_id: uuid.UUID,
    payload: SiteCreate,
    auth: AuthContext = Depends(get_auth_context),
    db: AsyncSession = Depends(get_db),
) -> SiteOut:
    study = await ensure_study_access(
        db, auth, study_id, allowed_roles=_MANAGE_ROLES, require_study_wide=True
    )
    site = Site(
        org_id=auth.org.id,
        study_id=study.id,
        code=payload.code.strip(),
        name=payload.name.strip(),
        coordinator_name=payload.coordinator_name.strip(),
    )
    db.add(site)
    try:
        await db.flush()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="研究中心编号在该试验项目下已存在",
        ) from exc

    await record_audit_event(
        db,
        org_id=auth.org.id,
        study_id=study.id,
        site_id=site.id,
        actor_user_id=auth.user.id,
        actor_name=auth.user.full_name,
        actor_role=auth.primary_role_label(),
        action_code="SITE_CREATED",
        action_label="新增研究中心",
        target_label=f"{study.code} · {site.code}",
        detail=f"新增参研中心「{site.name}」",
    )
    await db.commit()
    return SiteOut(
        id=site.id,
        code=site.code,
        name=site.name,
        coordinator_name=site.coordinator_name,
    )


@router.patch("/{study_id}/sites/{site_id}", response_model=SiteOut)
async def update_site(
    study_id: uuid.UUID,
    site_id: uuid.UUID,
    payload: SiteUpdate,
    auth: AuthContext = Depends(get_auth_context),
    db: AsyncSession = Depends(get_db),
) -> SiteOut:
    study = await ensure_study_access(
        db, auth, study_id, allowed_roles=_MANAGE_ROLES, require_study_wide=True
    )
    site = await db.get(Site, site_id)
    if site is None or site.study_id != study.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="研究中心不存在")

    changes: list[str] = []
    if payload.name is not None and payload.name.strip() != site.name:
        site.name = payload.name.strip()
        changes.append(f"中心名称={site.name}")
    if (
        payload.coordinator_name is not None
        and payload.coordinator_name.strip() != site.coordinator_name
    ):
        site.coordinator_name = payload.coordinator_name.strip()
        changes.append(f"协调员={site.coordinator_name or '未指定'}")

    if changes:
        await record_audit_event(
            db,
            org_id=auth.org.id,
            study_id=study.id,
            site_id=site.id,
            actor_user_id=auth.user.id,
            actor_name=auth.user.full_name,
            actor_role=auth.primary_role_label(),
            action_code="SITE_UPDATED",
            action_label="更新研究中心信息",
            target_label=f"{study.code} · {site.code}",
            detail="，".join(changes),
        )
        await db.commit()
        await db.refresh(site)

    return SiteOut(
        id=site.id,
        code=site.code,
        name=site.name,
        coordinator_name=site.coordinator_name,
    )


@router.get("/{study_id}/sites/{site_id}/pii-access-check")
async def verify_site_pii_access(
    study_id: uuid.UUID,
    site_id: uuid.UUID,
    auth: AuthContext = Depends(get_auth_context),
    db: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    """Protected endpoint verifying four-level Site isolation + unredacted_pii_view guard."""
    study, site = await ensure_site_access(db, auth, study_id, site_id, require_unredacted_pii=True)
    return {
        "allowed": True,
        "study_id": str(study.id),
        "site_id": str(site.id),
        "unredacted_pii_view": True,
    }
