import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.service import record_audit_event
from app.auth.deps import AuthContext, get_auth_context
from app.core.database import get_db
from app.projects.models import StudyRole
from app.workflow_engine.models import CaseQuery, CaseQueryStatus
from app.workflow_engine.router import _load_case
from app.workflow_engine.schemas import CaseQueryCreate, CaseQueryOut

router = APIRouter(prefix="/cases/{case_id}", tags=["workflow-queries"])

_QUERY_WRITE_ROLES = {StudyRole.ADMIN, StudyRole.PM, StudyRole.CRA}


@router.get("/queries", response_model=list[CaseQueryOut])
async def list_case_queries(
    case_id: uuid.UUID,
    auth: AuthContext = Depends(get_auth_context),
    db: AsyncSession = Depends(get_db),
) -> list[CaseQueryOut]:
    case = await _load_case(db, auth, case_id)
    rows = list(
        (
            await db.execute(
                select(CaseQuery)
                .where(
                    CaseQuery.case_id == case.id,
                    CaseQuery.status != CaseQueryStatus.REVOKED.value,
                )
                .order_by(CaseQuery.created_at.desc())
            )
        )
        .scalars()
        .all()
    )
    return [
        CaseQueryOut(
            id=q.id,
            case_id=q.case_id,
            query_code=q.query_code,
            text=q.text,
            status=q.status,
            created_by_name=q.created_by_name,
            created_at=q.created_at,
        )
        for q in rows
    ]


@router.post("/queries", response_model=CaseQueryOut, status_code=status.HTTP_201_CREATED)
async def create_case_query(
    case_id: uuid.UUID,
    payload: CaseQueryCreate,
    auth: AuthContext = Depends(get_auth_context),
    db: AsyncSession = Depends(get_db),
) -> CaseQueryOut:
    case = await _load_case(db, auth, case_id, allowed_roles=_QUERY_WRITE_ROLES)
    existing_count = (
        await db.execute(select(func.count(CaseQuery.id)).where(CaseQuery.case_id == case.id))
    ).scalar_one()
    code = f"QRY-{101 + int(existing_count)}"
    q = CaseQuery(
        tenant_id=case.tenant_id,
        study_id=case.study_id,
        site_id=case.site_id,
        case_id=case.id,
        query_code=code,
        text=payload.text,
        created_by=auth.user.id,
        created_by_name=f"{auth.user.full_name} ({auth.primary_role_label()})",
    )
    db.add(q)
    await db.flush()
    await record_audit_event(
        db,
        tenant_id=auth.tenant.id,
        study_id=case.study_id,
        site_id=case.site_id,
        actor_user_id=auth.user.id,
        actor_name=auth.user.full_name,
        actor_role=auth.primary_role_label(),
        action_code="QUERY_CREATED",
        action_label="创建源文档质疑",
        target_label=f"{case.screening_id} · {code}",
        detail=payload.text,
    )
    await db.commit()
    await db.refresh(q)
    return CaseQueryOut(
        id=q.id,
        case_id=q.case_id,
        query_code=q.query_code,
        text=q.text,
        status=q.status,
        created_by_name=q.created_by_name,
        created_at=q.created_at,
    )


@router.delete("/queries/{query_id}", status_code=status.HTTP_204_NO_CONTENT)
async def revoke_case_query(
    case_id: uuid.UUID,
    query_id: uuid.UUID,
    auth: AuthContext = Depends(get_auth_context),
    db: AsyncSession = Depends(get_db),
) -> None:
    case = await _load_case(db, auth, case_id, allowed_roles=_QUERY_WRITE_ROLES)
    q = await db.get(CaseQuery, query_id)
    if q is None or q.case_id != case.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="质疑记录不存在")
    q.status = CaseQueryStatus.REVOKED.value
    await record_audit_event(
        db,
        tenant_id=auth.tenant.id,
        study_id=case.study_id,
        site_id=case.site_id,
        actor_user_id=auth.user.id,
        actor_name=auth.user.full_name,
        actor_role=auth.primary_role_label(),
        action_code="QUERY_REVOKED",
        action_label="撤销源文档质疑",
        target_label=f"{case.screening_id} · {q.query_code}",
        detail=f"撤销质疑：{q.text}",
    )
    await db.commit()
