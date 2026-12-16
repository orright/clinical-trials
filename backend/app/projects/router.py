import logging
import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.service import record_audit_event
from app.auth.deps import (
    AuthContext,
    ensure_site_access,
    ensure_study_access,
    get_auth_context,
    require_tenant_admin,
)
from app.cases.document_helpers import evict_preview_cache_prefix
from app.cases.models import CaseWorkflowStatus, ScreeningCase
from app.core.database import get_db
from app.core.redis_client import get_redis
from app.ingestion.events import cancel_case_key, mark_case_cancelled, sse_log_key
from app.ingestion.storage import StorageError, get_storage_service
from app.projects.models import (
    Site,
    Study,
)
from app.projects.portal_stats import build_studies_out
from app.projects.schemas import (
    SiteCreate,
    SiteOut,
    SiteUpdate,
    StudyCreate,
    StudyDeleteReceiptOut,
    StudyOut,
    StudyUpdate,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/studies", tags=["studies"])


async def _load_study_out(db: AsyncSession, auth: AuthContext, study: Study) -> StudyOut:
    items = await build_studies_out(db, auth, [study])
    return items[0]


@router.get("", response_model=list[StudyOut])
async def list_studies(
    auth: AuthContext = Depends(get_auth_context),
    db: AsyncSession = Depends(get_db),
) -> list[StudyOut]:
    query = select(Study).where(Study.tenant_id == auth.tenant.id).order_by(Study.created_at.desc())
    if not auth.user.is_tenant_admin:
        allowed_study_ids = {m.study_id for m in auth.memberships}
        if not allowed_study_ids:
            return []
        query = query.where(Study.id.in_(allowed_study_ids))

    studies = list((await db.execute(query)).scalars().all())
    return await build_studies_out(db, auth, studies)


@router.post("", response_model=StudyOut, status_code=status.HTTP_201_CREATED)
async def create_study(
    payload: StudyCreate,
    auth: AuthContext = Depends(get_auth_context),
    db: AsyncSession = Depends(get_db),
) -> StudyOut:
    require_tenant_admin(auth, "仅租户管理员可创建试验项目")

    study = Study(
        tenant_id=auth.tenant.id,
        code=payload.code.strip(),
        name=payload.name.strip(),
        sponsor_name=payload.sponsor_name.strip(),
        principal_investigator=payload.principal_investigator.strip(),
        strict_pii_redaction=payload.strict_pii_redaction,
    )
    db.add(study)
    try:
        await db.flush()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="试验项目编号在当前租户下已存在",
        ) from exc

    await record_audit_event(
        db,
        tenant_id=auth.tenant.id,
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
    require_tenant_admin(auth, "仅租户管理员可修改试验项目配置")
    study = await ensure_study_access(db, auth, study_id)
    changes: list[str] = []
    if payload.name is not None and payload.name.strip() != study.name:
        study.name = payload.name.strip()
        changes.append(f"名称={study.name}")
    if payload.sponsor_name is not None and payload.sponsor_name.strip() != study.sponsor_name:
        study.sponsor_name = payload.sponsor_name.strip()
        changes.append(f"申办方={study.sponsor_name or '未指定'}")
    if (
        payload.principal_investigator is not None
        and payload.principal_investigator.strip() != study.principal_investigator
    ):
        study.principal_investigator = payload.principal_investigator.strip()
        changes.append(f"牵头PI={study.principal_investigator or '未指定'}")
    if (
        payload.strict_pii_redaction is not None
        and payload.strict_pii_redaction != study.strict_pii_redaction
    ):
        study.strict_pii_redaction = payload.strict_pii_redaction
        changes.append(f"严格PII脱敏={'开启' if study.strict_pii_redaction else '关闭'}")

    if changes:
        await record_audit_event(
            db,
            tenant_id=auth.tenant.id,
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


@router.delete("/{study_id}", response_model=StudyDeleteReceiptOut)
async def delete_study(
    study_id: uuid.UUID,
    auth: AuthContext = Depends(get_auth_context),
    db: AsyncSession = Depends(get_db),
) -> StudyDeleteReceiptOut:
    """Permanently delete a study and purge all associated cases, storage objects, and versions."""
    require_tenant_admin(auth, "仅租户管理员可删除试验项目")

    study = (
        await db.execute(
            select(Study)
            .where(Study.id == study_id, Study.tenant_id == auth.tenant.id)
            .with_for_update()
        )
    ).scalar_one_or_none()
    if study is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="试验项目不存在")

    study_code = study.code
    study_name = study.name

    case_ids = list(
        (await db.execute(select(ScreeningCase.id).where(ScreeningCase.study_id == study.id)))
        .scalars()
        .all()
    )
    total_purged = 0
    if case_ids:
        await db.execute(
            update(ScreeningCase)
            .where(ScreeningCase.id.in_(case_ids))
            .values(workflow_status=CaseWorkflowStatus.DELETING.value)
        )
        await db.commit()

        storage = get_storage_service()
        try:
            for cid in case_ids:
                await mark_case_cancelled(cid)
                total_purged += await storage.delete_prefix(f"quarantine/{auth.tenant.id}/{cid}/")
                total_purged += await storage.delete_prefix(f"cases/{auth.tenant.id}/{cid}/")
                evict_preview_cache_prefix(f"cases/{auth.tenant.id}/{cid}/")
        except StorageError as exc:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=f"对象存储清理失败，已中止删除数据库记录：{exc}",
            ) from exc

        # Guard against cases concurrently inserted after Phase 1 commit
        concurrent_new = (
            await db.execute(
                select(ScreeningCase.id)
                .where(ScreeningCase.study_id == study.id, ScreeningCase.id.notin_(case_ids))
                .limit(1)
            )
        ).scalar_one_or_none()
        if concurrent_new is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="删除期间检测到新创建的受试者案例，请重试删除试验项目",
            )

        # Delete only purged cases so cascaded assessment_runs don't hit criteria RESTRICT FK
        await db.execute(delete(ScreeningCase).where(ScreeningCase.id.in_(case_ids)))

    await db.execute(delete(Study).where(Study.id == study.id))
    await record_audit_event(
        db,
        tenant_id=auth.tenant.id,
        study_id=study.id,
        actor_user_id=auth.user.id,
        actor_name=auth.user.full_name,
        actor_role=auth.primary_role_label(),
        action_code="STUDY_DELETED",
        action_label="删除试验项目",
        target_label=study_code,
        detail=(
            f"永久删除试验项目「{study_name}」"
            f"（同步清理受试者案例 {len(case_ids)} 例、对象存储 {total_purged} 个对象）"
        ),
    )
    await db.commit()

    if case_ids:
        try:
            redis = get_redis()
            for cid in case_ids:
                await redis.delete(sse_log_key(cid), cancel_case_key(cid))
        except Exception:
            logger.warning("Failed to clear Redis keys after deleting study %s", study_id)
    return StudyDeleteReceiptOut(
        study_id=study_id,
        code=study_code,
        deleted_cases=len(case_ids),
        purged_storage_objects=total_purged,
    )


@router.post("/{study_id}/sites", response_model=SiteOut, status_code=status.HTTP_201_CREATED)
async def create_site(
    study_id: uuid.UUID,
    payload: SiteCreate,
    auth: AuthContext = Depends(get_auth_context),
    db: AsyncSession = Depends(get_db),
) -> SiteOut:
    require_tenant_admin(auth, "仅租户管理员可新增研究中心")
    study = await ensure_study_access(db, auth, study_id)
    site = Site(
        tenant_id=auth.tenant.id,
        study_id=study.id,
        code=payload.code.strip(),
        name=payload.name.strip(),
        coordinator_name=payload.coordinator_name.strip(),
        principal_investigator=payload.principal_investigator.strip(),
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
        tenant_id=auth.tenant.id,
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
        principal_investigator=site.principal_investigator,
    )


@router.patch("/{study_id}/sites/{site_id}", response_model=SiteOut)
async def update_site(
    study_id: uuid.UUID,
    site_id: uuid.UUID,
    payload: SiteUpdate,
    auth: AuthContext = Depends(get_auth_context),
    db: AsyncSession = Depends(get_db),
) -> SiteOut:
    require_tenant_admin(auth, "仅租户管理员可修改研究中心信息")
    study = await ensure_study_access(db, auth, study_id)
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
    if (
        payload.principal_investigator is not None
        and payload.principal_investigator.strip() != site.principal_investigator
    ):
        site.principal_investigator = payload.principal_investigator.strip()
        changes.append(f"分中心PI={site.principal_investigator or '未指定'}")

    if changes:
        await record_audit_event(
            db,
            tenant_id=auth.tenant.id,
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
        principal_investigator=site.principal_investigator,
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
