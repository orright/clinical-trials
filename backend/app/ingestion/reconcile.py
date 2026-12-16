"""Read-only storage reconciliation scanner (DB vs S3/COS under quarantine/ & cases/)."""

import json
import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Literal

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.service import record_audit_event
from app.auth.models import Tenant
from app.cases.models import (
    CaseDocument,
    CaseWorkflowStatus,
    DocumentParseStatus,
    ScreeningCase,
)
from app.core.config import get_settings
from app.core.database import AsyncSessionLocal
from app.core.redis_client import get_redis
from app.ingestion.storage import S3StorageService, StorageObjectInfo, get_storage_service

logger = logging.getLogger(__name__)

_RECONCILE_CACHE_TTL_SEC = 48 * 3600


class DbMissingObjectItem(BaseModel):
    document_id: uuid.UUID
    case_id: uuid.UUID
    tenant_id: uuid.UUID
    study_id: uuid.UUID
    site_id: uuid.UUID
    expected_key: str
    parse_status: str
    created_at: datetime


class OrphanStorageObjectItem(BaseModel):
    storage_key: str
    prefix: Literal["quarantine", "cases"]
    size_bytes: int
    last_modified: datetime | None = None


class StaleUploadingDocumentItem(BaseModel):
    document_id: uuid.UUID
    case_id: uuid.UUID
    tenant_id: uuid.UUID
    study_id: uuid.UUID
    site_id: uuid.UUID
    quarantine_key: str
    quarantine_object_exists: bool
    created_at: datetime
    age_hours: float


class ReconciliationSummary(BaseModel):
    db_missing_count: int
    orphan_object_count: int
    stale_uploading_count: int
    total_issues: int


class StorageReconciliationReport(BaseModel):
    generated_at: datetime
    tenant_id: uuid.UUID | None = None
    source: Literal["live", "cached"] = "live"
    read_only: bool = True
    stale_uploading_hours: int
    scanned_prefixes: list[str]
    summary: ReconciliationSummary
    db_missing_objects: list[DbMissingObjectItem]
    orphan_storage_objects: list[OrphanStorageObjectItem]
    stale_uploading_documents: list[StaleUploadingDocumentItem]


def reconciliation_cache_key(tenant_id: uuid.UUID) -> str:
    return f"storage:reconcile:latest:{tenant_id}"


async def run_storage_reconciliation(
    db: AsyncSession,
    storage: S3StorageService,
    *,
    tenant_id: uuid.UUID | None = None,
    stale_uploading_hours: int | None = None,
    now: datetime | None = None,
) -> StorageReconciliationReport:
    """Scan DB documents vs S3/COS objects under quarantine/ and cases/ (strictly read-only)."""
    settings = get_settings()
    threshold_hours = stale_uploading_hours or settings.reconcile_uploading_stale_hours
    current_time = now or datetime.now(UTC)
    stale_cutoff = current_time - timedelta(hours=threshold_hours)

    quarantine_prefix = f"quarantine/{tenant_id}/" if tenant_id is not None else "quarantine/"
    cases_prefix = f"cases/{tenant_id}/" if tenant_id is not None else "cases/"

    quarantine_objects: list[StorageObjectInfo] = await storage.list_objects(quarantine_prefix)
    case_objects: list[StorageObjectInfo] = await storage.list_objects(cases_prefix)

    quarantine_key_set = {obj.key for obj in quarantine_objects}
    case_key_set = {obj.key for obj in case_objects}

    # Project only lightweight metadata columns (avoid loading large markdown TEXT columns).
    # Keep workflow_status == 'deleting' rows so objects awaiting purge retry aren't flagged orphan.
    stmt = select(
        CaseDocument.id,
        CaseDocument.case_id,
        CaseDocument.tenant_id,
        CaseDocument.study_id,
        CaseDocument.site_id,
        CaseDocument.storage_key,
        CaseDocument.quarantine_key,
        CaseDocument.parse_status,
        CaseDocument.created_at,
        ScreeningCase.workflow_status,
    ).join(ScreeningCase, CaseDocument.case_id == ScreeningCase.id)
    if tenant_id is not None:
        stmt = stmt.where(CaseDocument.tenant_id == tenant_id)
    rows = (await db.execute(stmt)).all()

    referenced_case_keys: set[str] = set()
    referenced_quarantine_keys: set[str] = set()

    db_missing: list[DbMissingObjectItem] = []
    stale_uploading: list[StaleUploadingDocumentItem] = []

    for (
        doc_id,
        doc_case_id,
        doc_tenant_id,
        doc_study_id,
        doc_site_id,
        storage_key,
        quarantine_key,
        parse_status,
        created_at,
        wf_status,
    ) in rows:
        if wf_status == CaseWorkflowStatus.DELETING.value:
            if storage_key:
                referenced_case_keys.add(storage_key)
            if quarantine_key:
                referenced_quarantine_keys.add(quarantine_key)
            continue

        if storage_key:
            referenced_case_keys.add(storage_key)
            if storage_key not in case_key_set:
                db_missing.append(
                    DbMissingObjectItem(
                        document_id=doc_id,
                        case_id=doc_case_id,
                        tenant_id=doc_tenant_id,
                        study_id=doc_study_id,
                        site_id=doc_site_id,
                        expected_key=storage_key,
                        parse_status=parse_status,
                        created_at=created_at,
                    )
                )
        elif parse_status in {
            DocumentParseStatus.UPLOADING.value,
            DocumentParseStatus.VERIFYING.value,
        }:
            if quarantine_key:
                referenced_quarantine_keys.add(quarantine_key)
            if parse_status == DocumentParseStatus.VERIFYING.value and (
                not quarantine_key or quarantine_key not in quarantine_key_set
            ):
                db_missing.append(
                    DbMissingObjectItem(
                        document_id=doc_id,
                        case_id=doc_case_id,
                        tenant_id=doc_tenant_id,
                        study_id=doc_study_id,
                        site_id=doc_site_id,
                        expected_key=quarantine_key,
                        parse_status=parse_status,
                        created_at=created_at,
                    )
                )

        if parse_status == DocumentParseStatus.UPLOADING.value:
            created = created_at
            if created.tzinfo is None:
                created = created.replace(tzinfo=UTC)
            if created <= stale_cutoff:
                age_hours = round((current_time - created).total_seconds() / 3600.0, 2)
                stale_uploading.append(
                    StaleUploadingDocumentItem(
                        document_id=doc_id,
                        case_id=doc_case_id,
                        tenant_id=doc_tenant_id,
                        study_id=doc_study_id,
                        site_id=doc_site_id,
                        quarantine_key=quarantine_key,
                        quarantine_object_exists=quarantine_key in quarantine_key_set,
                        created_at=created_at,
                        age_hours=age_hours,
                    )
                )

    orphan_objects: list[OrphanStorageObjectItem] = []
    for obj in case_objects:
        if obj.key not in referenced_case_keys:
            orphan_objects.append(
                OrphanStorageObjectItem(
                    storage_key=obj.key,
                    prefix="cases",
                    size_bytes=obj.size_bytes,
                    last_modified=obj.last_modified,
                )
            )
    for obj in quarantine_objects:
        if obj.key not in referenced_quarantine_keys:
            orphan_objects.append(
                OrphanStorageObjectItem(
                    storage_key=obj.key,
                    prefix="quarantine",
                    size_bytes=obj.size_bytes,
                    last_modified=obj.last_modified,
                )
            )

    orphan_objects.sort(key=lambda item: item.storage_key)
    db_missing.sort(key=lambda item: item.created_at)
    stale_uploading.sort(key=lambda item: item.created_at)

    summary = ReconciliationSummary(
        db_missing_count=len(db_missing),
        orphan_object_count=len(orphan_objects),
        stale_uploading_count=len(stale_uploading),
        total_issues=len(db_missing) + len(orphan_objects) + len(stale_uploading),
    )

    return StorageReconciliationReport(
        generated_at=current_time,
        tenant_id=tenant_id,
        source="live",
        read_only=True,
        stale_uploading_hours=threshold_hours,
        scanned_prefixes=[quarantine_prefix, cases_prefix],
        summary=summary,
        db_missing_objects=db_missing,
        orphan_storage_objects=orphan_objects,
        stale_uploading_documents=stale_uploading,
    )


async def save_cached_reconciliation_report(
    tenant_id: uuid.UUID, report: StorageReconciliationReport
) -> None:
    redis = get_redis()
    payload = report.model_copy(update={"source": "cached"}).model_dump_json()
    await redis.set(reconciliation_cache_key(tenant_id), payload, ex=_RECONCILE_CACHE_TTL_SEC)


async def load_cached_reconciliation_report(
    tenant_id: uuid.UUID,
) -> StorageReconciliationReport | None:
    try:
        redis = get_redis()
        raw = await redis.get(reconciliation_cache_key(tenant_id))
    except Exception:
        logger.warning(
            "Redis unavailable when loading cached reconciliation report for tenant %s", tenant_id
        )
        return None
    if not raw:
        return None
    try:
        parsed = json.loads(raw)
        return StorageReconciliationReport.model_validate(parsed)
    except Exception:
        logger.warning(
            "Failed to deserialize cached reconciliation report for tenant %s", tenant_id
        )
        return None


async def run_daily_storage_reconciliation_all_tenants() -> dict[str, int]:
    """Worker cron job: generate read-only reconciliation reports per tenant and cache in Redis."""
    storage = get_storage_service()
    totals = {
        "tenants_scanned": 0,
        "failed_tenants": 0,
        "db_missing_count": 0,
        "orphan_object_count": 0,
        "stale_uploading_count": 0,
    }

    async with AsyncSessionLocal() as db:
        tenant_ids = list((await db.execute(select(Tenant.id))).scalars().all())

    for tid in tenant_ids:
        try:
            async with AsyncSessionLocal() as db:
                report = await run_storage_reconciliation(db, storage, tenant_id=tid)
                try:
                    await save_cached_reconciliation_report(tid, report)
                except Exception:
                    logger.warning(
                        "Failed to cache reconciliation report in Redis for tenant %s", tid
                    )

                totals["tenants_scanned"] += 1
                totals["db_missing_count"] += report.summary.db_missing_count
                totals["orphan_object_count"] += report.summary.orphan_object_count
                totals["stale_uploading_count"] += report.summary.stale_uploading_count

                if report.summary.total_issues > 0:
                    await record_audit_event(
                        db,
                        tenant_id=tid,
                        actor_name="系统每日对账任务",
                        actor_role="后台任务",
                        action_code="STORAGE_RECONCILIATION_ANOMALIES",
                        action_label="存储对账发现异常（只读报表）",
                        target_label=f"tenant:{str(tid)[:8]}",
                        detail=(
                            f"缺失对象={report.summary.db_missing_count}，"
                            f"孤儿对象={report.summary.orphan_object_count}，"
                            f"滞留uploading={report.summary.stale_uploading_count}（未执行自动删除）"
                        ),
                        extra=report.summary.model_dump(),
                    )
                    await db.commit()
        except Exception:
            totals["failed_tenants"] += 1
            logger.exception("Daily storage reconciliation failed for tenant %s; continuing", tid)

    logger.info(
        "Daily storage reconciliation completed (read-only): "
        "tenants=%d failed=%d missing=%d orphans=%d stale=%d",
        totals["tenants_scanned"],
        totals["failed_tenants"],
        totals["db_missing_count"],
        totals["orphan_object_count"],
        totals["stale_uploading_count"],
    )
    return totals
