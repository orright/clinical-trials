"""Tenant-admin read-only API for storage reconciliation reports."""

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import AuthContext, get_auth_context, require_tenant_admin
from app.core.config import get_settings
from app.core.database import get_db
from app.ingestion.reconcile import (
    StorageReconciliationReport,
    load_cached_reconciliation_report,
    run_storage_reconciliation,
)
from app.ingestion.storage import StorageError, get_storage_service

router = APIRouter(prefix="/admin/storage", tags=["storage-admin"])


@router.get("/reconciliation", response_model=StorageReconciliationReport)
async def get_storage_reconciliation_report(
    source: Literal["live", "cached"] = Query(default="live"),
    stale_hours: int | None = Query(default=None, ge=1, le=720),
    auth: AuthContext = Depends(get_auth_context),
    db: AsyncSession = Depends(get_db),
) -> StorageReconciliationReport:
    """Return read-only DB vs S3/COS reconciliation report for current tenant (never deletes)."""
    require_tenant_admin(auth, "仅租户管理员可查阅存储对账报表")

    if source == "cached":
        effective_stale_hours = stale_hours or get_settings().reconcile_uploading_stale_hours
        cached = await load_cached_reconciliation_report(auth.tenant.id)
        if cached is not None and cached.stale_uploading_hours == effective_stale_hours:
            return cached

    storage = get_storage_service()
    try:
        return await run_storage_reconciliation(
            db,
            storage,
            tenant_id=auth.tenant.id,
            stale_uploading_hours=stale_hours,
        )
    except StorageError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"读取对象存储清单失败，无法生成对账报表：{exc}",
        ) from exc
