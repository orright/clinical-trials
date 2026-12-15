import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.service import record_audit_event
from app.auth.deps import AuthContext, ensure_study_access, get_auth_context, require_tenant_admin
from app.core.database import get_db
from app.projects.models import (
    CriteriaVersion,
    CriteriaVersionStatus,
    Criterion,
    Study,
)
from app.projects.schemas import (
    CriteriaBulkReplaceRequest,
    CriteriaImportJsonRequest,
    CriteriaVersionCreate,
    CriteriaVersionOut,
    CriteriaVersionUpdate,
    CriterionItemOut,
)
from app.schemas.criteria import ImportedCriteriaBundle, parse_assessment_table_json
from app.schemas.criteria import infer_evidence_policy as _infer_policy_enum
from app.workflow_engine.models import AssessmentRun

router = APIRouter(prefix="/studies", tags=["criteria"])


def infer_evidence_policy(criterion_type: str, text: str) -> str:
    return _infer_policy_enum(criterion_type, text).value


async def persist_imported_criteria_version(
    db: AsyncSession,
    *,
    auth: AuthContext,
    study: Study,
    version_label: str,
    bundle: ImportedCriteriaBundle,
    auto_publish: bool,
    action_code: str,
    action_label: str,
    detail: str,
    protocol_version: str | None = None,
) -> CriteriaVersionOut:
    _assert_unique_criterion_codes([item.code for item in bundle.all_criteria])
    now = datetime.now(UTC)
    resolved_proto_ver = (protocol_version or "").strip() or bundle.protocol_version
    version = CriteriaVersion(
        tenant_id=auth.tenant.id,
        study_id=study.id,
        version_label=version_label.strip(),
        protocol_version=resolved_proto_ver,
        status=(
            CriteriaVersionStatus.PUBLISHED.value
            if auto_publish
            else CriteriaVersionStatus.DRAFT.value
        ),
        created_by=auth.user.id,
        published_at=now if auto_publish else None,
    )
    db.add(version)
    try:
        await db.flush()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="该标准版本号已存在",
        ) from exc

    for item in bundle.all_criteria:
        db.add(
            Criterion(
                version_id=version.id,
                code=item.code,
                criterion_type=item.criterion_type.value,
                sort_order=item.sort_order,
                text=item.text,
                evidence_policy=infer_evidence_policy(item.criterion_type.value, item.text),
                metadata_jsonb=dict(item.metadata),
            )
        )
    await db.flush()

    await record_audit_event(
        db,
        tenant_id=auth.tenant.id,
        study_id=study.id,
        actor_user_id=auth.user.id,
        actor_name=auth.user.full_name,
        actor_role=auth.primary_role_label(),
        action_code=action_code,
        action_label=action_label,
        target_label=f"{study.code} · {version.version_label}",
        detail=detail,
    )
    await db.commit()
    return await load_version_out(db, version)


def _assert_unique_criterion_codes(codes: list[str]) -> None:
    seen: set[str] = set()
    dups: set[str] = set()
    for code in codes:
        if code in seen:
            dups.add(code)
        seen.add(code)
    if dups:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"入排标准编号重复：{', '.join(sorted(dups))}",
        )


async def load_version_out(db: AsyncSession, version: CriteriaVersion) -> CriteriaVersionOut:
    criteria_rows = list(
        (await db.execute(select(Criterion).where(Criterion.version_id == version.id)))
        .scalars()
        .all()
    )
    criteria_rows.sort(key=lambda c: (0 if c.criterion_type == "inclusion" else 1, c.sort_order))
    return CriteriaVersionOut(
        id=version.id,
        study_id=version.study_id,
        version_label=version.version_label,
        protocol_version=version.protocol_version,
        status=version.status,
        published_at=version.published_at,
        created_at=version.created_at,
        criteria=[
            CriterionItemOut(
                id=c.id,
                code=c.code,
                criterion_type=c.criterion_type,
                sort_order=c.sort_order,
                text=c.text,
                evidence_policy=c.evidence_policy,
                metadata=dict(c.metadata_jsonb),
            )
            for c in criteria_rows
        ],
    )


@router.get("/{study_id}/criteria-versions", response_model=list[CriteriaVersionOut])
async def list_criteria_versions(
    study_id: uuid.UUID,
    auth: AuthContext = Depends(get_auth_context),
    db: AsyncSession = Depends(get_db),
) -> list[CriteriaVersionOut]:
    study = await ensure_study_access(db, auth, study_id)
    versions = list(
        (
            await db.execute(
                select(CriteriaVersion)
                .where(CriteriaVersion.study_id == study.id)
                .order_by(CriteriaVersion.created_at.desc())
            )
        )
        .scalars()
        .all()
    )
    return [await load_version_out(db, v) for v in versions]


@router.post(
    "/{study_id}/criteria-versions",
    response_model=CriteriaVersionOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_criteria_version(
    study_id: uuid.UUID,
    payload: CriteriaVersionCreate,
    auth: AuthContext = Depends(get_auth_context),
    db: AsyncSession = Depends(get_db),
) -> CriteriaVersionOut:
    require_tenant_admin(auth, "仅租户管理员可管理入排标准版本")
    study = await ensure_study_access(db, auth, study_id)

    src_items: list[Criterion] = []
    inherited_protocol_version: str | None = None
    if payload.clone_from_version_id is not None:
        source_version = await db.get(CriteriaVersion, payload.clone_from_version_id)
        if source_version is None or source_version.study_id != study.id:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="源标准版本不存在")
        inherited_protocol_version = source_version.protocol_version
        src_items = list(
            (await db.execute(select(Criterion).where(Criterion.version_id == source_version.id)))
            .scalars()
            .all()
        )

    proto_ver = (payload.protocol_version or "").strip() or inherited_protocol_version
    version = CriteriaVersion(
        tenant_id=auth.tenant.id,
        study_id=study.id,
        version_label=payload.version_label.strip(),
        protocol_version=proto_ver,
        status=CriteriaVersionStatus.DRAFT.value,
        created_by=auth.user.id,
    )
    db.add(version)
    try:
        await db.flush()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="该标准版本号已存在",
        ) from exc

    if src_items:
        for item in src_items:
            db.add(
                Criterion(
                    version_id=version.id,
                    code=item.code,
                    criterion_type=item.criterion_type,
                    sort_order=item.sort_order,
                    text=item.text,
                    evidence_policy=item.evidence_policy,
                    metadata_jsonb=dict(item.metadata_jsonb),
                )
            )
        await db.flush()

    await record_audit_event(
        db,
        tenant_id=auth.tenant.id,
        study_id=study.id,
        actor_user_id=auth.user.id,
        actor_name=auth.user.full_name,
        actor_role=auth.primary_role_label(),
        action_code="CRITERIA_DRAFT_CREATED",
        action_label="新建入排标准草稿",
        target_label=f"{study.code} · {version.version_label}",
        detail="创建新修订草稿（未发布前不影响现有受试者案例）",
    )
    await db.commit()
    return await load_version_out(db, version)


@router.post(
    "/{study_id}/criteria-versions/import-json",
    response_model=CriteriaVersionOut,
    status_code=status.HTTP_201_CREATED,
)
async def import_criteria_json(
    study_id: uuid.UUID,
    request: CriteriaImportJsonRequest,
    auth: AuthContext = Depends(get_auth_context),
    db: AsyncSession = Depends(get_db),
) -> CriteriaVersionOut:
    require_tenant_admin(auth, "仅租户管理员可管理入排标准版本")
    study = await ensure_study_access(db, auth, study_id)
    try:
        bundle = parse_assessment_table_json(request.payload)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc

    return await persist_imported_criteria_version(
        db,
        auth=auth,
        study=study,
        version_label=request.version_label,
        protocol_version=request.protocol_version,
        bundle=bundle,
        auto_publish=request.auto_publish,
        action_code=(
            "CRITERIA_VERSION_PUBLISHED" if request.auto_publish else "CRITERIA_JSON_IMPORTED"
        ),
        action_label="导入并发布入排标准" if request.auto_publish else "导入入排评估表 JSON",
        detail=(
            f"成功导入 {len(bundle.inclusion_criteria)} 条入选标准与 "
            f"{len(bundle.exclusion_criteria)} 条排除标准"
        ),
    )


@router.patch(
    "/{study_id}/criteria-versions/{version_id}",
    response_model=CriteriaVersionOut,
)
async def update_criteria_version_metadata(
    study_id: uuid.UUID,
    version_id: uuid.UUID,
    payload: CriteriaVersionUpdate,
    auth: AuthContext = Depends(get_auth_context),
    db: AsyncSession = Depends(get_db),
) -> CriteriaVersionOut:
    """Update optional protocol_version metadata on a criteria version (audited)."""
    require_tenant_admin(auth, "仅租户管理员可管理入排标准版本")
    study = await ensure_study_access(db, auth, study_id)
    version = (
        await db.execute(
            select(CriteriaVersion)
            .where(CriteriaVersion.id == version_id, CriteriaVersion.study_id == study.id)
            .with_for_update()
        )
    ).scalar_one_or_none()
    if version is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="入排标准版本不存在")

    new_proto = (payload.protocol_version or "").strip() or None
    if new_proto != version.protocol_version:
        old_display = version.protocol_version or "—"
        version.protocol_version = new_proto
        await record_audit_event(
            db,
            tenant_id=auth.tenant.id,
            study_id=study.id,
            actor_user_id=auth.user.id,
            actor_name=auth.user.full_name,
            actor_role=auth.primary_role_label(),
            action_code="CRITERIA_PROTOCOL_VERSION_UPDATED",
            action_label="更新方案版本号",
            target_label=f"{study.code} · {version.version_label}",
            detail=f"方案版本号：{old_display} -> {new_proto or '—'}",
        )
        await db.commit()
    return await load_version_out(db, version)


@router.put(
    "/{study_id}/criteria-versions/{version_id}/criteria",
    response_model=CriteriaVersionOut,
)
async def replace_draft_criteria(
    study_id: uuid.UUID,
    version_id: uuid.UUID,
    payload: CriteriaBulkReplaceRequest,
    auth: AuthContext = Depends(get_auth_context),
    db: AsyncSession = Depends(get_db),
) -> CriteriaVersionOut:
    require_tenant_admin(auth, "仅租户管理员可管理入排标准版本")
    study = await ensure_study_access(db, auth, study_id)
    _assert_unique_criterion_codes([item.code.strip() for item in payload.criteria])

    version = (
        await db.execute(
            select(CriteriaVersion)
            .where(CriteriaVersion.id == version_id, CriteriaVersion.study_id == study.id)
            .with_for_update()
        )
    ).scalar_one_or_none()
    if version is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="入排标准版本不存在")

    if version.status == CriteriaVersionStatus.PUBLISHED.value:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="已发布的入排标准版本为只读不可篡改，请新建修订草稿",
        )

    await db.execute(delete(Criterion).where(Criterion.version_id == version.id))
    for item in payload.criteria:
        db.add(
            Criterion(
                version_id=version.id,
                code=item.code.strip(),
                criterion_type=item.criterion_type.value,
                sort_order=item.sort_order,
                text=item.text.strip(),
                evidence_policy=item.evidence_policy.value,
                metadata_jsonb=dict(item.metadata),
            )
        )
    await db.flush()

    await record_audit_event(
        db,
        tenant_id=auth.tenant.id,
        study_id=study.id,
        actor_user_id=auth.user.id,
        actor_name=auth.user.full_name,
        actor_role=auth.primary_role_label(),
        action_code="CRITERIA_DRAFT_UPDATED",
        action_label="修订入排标准草稿",
        target_label=f"{study.code} · {version.version_label}",
        detail=f"更新草稿标准共 {len(payload.criteria)} 条",
    )
    await db.commit()
    return await load_version_out(db, version)


@router.post(
    "/{study_id}/criteria-versions/{version_id}/publish",
    response_model=CriteriaVersionOut,
)
async def publish_criteria_version(
    study_id: uuid.UUID,
    version_id: uuid.UUID,
    auth: AuthContext = Depends(get_auth_context),
    db: AsyncSession = Depends(get_db),
) -> CriteriaVersionOut:
    require_tenant_admin(auth, "仅租户管理员可管理入排标准版本")
    study = await ensure_study_access(db, auth, study_id)
    version = (
        await db.execute(
            select(CriteriaVersion)
            .where(CriteriaVersion.id == version_id, CriteriaVersion.study_id == study.id)
            .with_for_update()
        )
    ).scalar_one_or_none()
    if version is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="入排标准版本不存在")

    if version.status == CriteriaVersionStatus.PUBLISHED.value:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="该版本已处于发布锁定状态")

    criteria_count = (
        await db.execute(select(func.count(Criterion.id)).where(Criterion.version_id == version.id))
    ).scalar_one()
    if criteria_count == 0:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="空草稿不可发布，请至少配置一条入选或排除标准",
        )

    version.status = CriteriaVersionStatus.PUBLISHED.value
    version.published_at = datetime.now(UTC)
    await record_audit_event(
        db,
        tenant_id=auth.tenant.id,
        study_id=study.id,
        actor_user_id=auth.user.id,
        actor_name=auth.user.full_name,
        actor_role=auth.primary_role_label(),
        action_code="CRITERIA_VERSION_PUBLISHED",
        action_label="发布并锁定入排标准",
        target_label=f"{study.code} · {version.version_label}",
        detail="锁定为不可变生效版本，新审核轮次将默认快照绑定本版本",
    )
    await db.commit()
    return await load_version_out(db, version)


@router.delete(
    "/{study_id}/criteria-versions/{version_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_criteria_version(
    study_id: uuid.UUID,
    version_id: uuid.UUID,
    auth: AuthContext = Depends(get_auth_context),
    db: AsyncSession = Depends(get_db),
) -> Response:
    require_tenant_admin(auth, "仅租户管理员可管理入排标准版本")
    study = await ensure_study_access(db, auth, study_id)
    version = (
        await db.execute(
            select(CriteriaVersion)
            .where(CriteriaVersion.id == version_id, CriteriaVersion.study_id == study.id)
            .with_for_update()
        )
    ).scalar_one_or_none()
    if version is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="入排标准版本不存在")

    run_count = int(
        (
            await db.execute(
                select(func.count(AssessmentRun.id)).where(
                    AssessmentRun.criteria_version_id == version.id
                )
            )
        ).scalar_one()
    )
    if run_count > 0:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"该入排标准版本已关联 {run_count} 条历史审核轮次，为保证临床审核可追溯不可删除"
                "（如需清理请先删除对应受试者案例）"
            ),
        )

    criteria_count = int(
        (
            await db.execute(
                select(func.count(Criterion.id)).where(Criterion.version_id == version.id)
            )
        ).scalar_one()
    )
    version_label = version.version_label
    version_status = version.status

    await db.execute(delete(CriteriaVersion).where(CriteriaVersion.id == version.id))
    await record_audit_event(
        db,
        tenant_id=auth.tenant.id,
        study_id=study.id,
        actor_user_id=auth.user.id,
        actor_name=auth.user.full_name,
        actor_role=auth.primary_role_label(),
        action_code="CRITERIA_VERSION_DELETED",
        action_label="删除入排标准版本",
        target_label=f"{study.code} · {version_label}",
        detail=(
            f"删除{'已发布' if version_status == CriteriaVersionStatus.PUBLISHED.value else '草稿'}"
            f"入排标准版本（含 {criteria_count} 条标准，关联审核轮次 0 条）"
        ),
    )
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
