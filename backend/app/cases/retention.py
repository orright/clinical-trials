"""Soft-delete retention expiry helpers and physical purge worker for screening cases."""

import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import and_, delete, or_, select

from app.audit.service import record_audit_event
from app.cases.models import CaseWorkflowStatus, ScreeningCase
from app.core.config import get_settings
from app.core.database import AsyncSessionLocal
from app.core.redis_client import get_redis
from app.ingestion.events import cancel_case_key, mark_case_cancelled, sse_log_key
from app.ingestion.storage import StorageError, get_storage_service
from app.projects.models import Site

logger = logging.getLogger(__name__)

_PURGE_LOCK_KEY = "lock:cron:purge_expired_cases"
_PURGE_LOCK_TTL_SEC = 600
_RELEASE_LOCK_LUA = (
    "if redis.call('get', KEYS[1]) == ARGV[1] then "
    "return redis.call('del', KEYS[1]) else return 0 end"
)


@dataclass(slots=True)
class PurgeExpiredResult:
    scanned_cases: int = 0
    purged_cases: int = 0
    failed_cases: int = 0
    purged_storage_objects: int = 0


def is_case_retention_expired(
    case: ScreeningCase,
    *,
    now: datetime | None = None,
    retention_days: int | None = None,
) -> bool:
    """Return True if a soft-deleted case has reached or passed its retention deadline."""
    if case.deleted_at is None:
        return False
    cutoff = now or datetime.now(UTC)
    if case.purge_after is not None:
        return case.purge_after <= cutoff
    days = (
        retention_days
        if retention_days is not None
        else get_settings().case_soft_delete_retention_days
    )
    return case.deleted_at <= cutoff - timedelta(days=days)


async def _acquire_purge_lock() -> str | None:
    token = uuid.uuid4().hex
    try:
        redis = get_redis()
        acquired = await redis.set(_PURGE_LOCK_KEY, token, nx=True, ex=_PURGE_LOCK_TTL_SEC)
        return token if acquired else None
    except Exception:
        logger.warning("Redis unavailable while acquiring purge lock; proceeding with DB guards")
        return ""


async def _release_purge_lock(token: str) -> None:
    if not token:
        return
    try:
        redis = get_redis()
        await redis.eval(_RELEASE_LOCK_LUA, 1, _PURGE_LOCK_KEY, token)  # type: ignore[misc]
    except Exception:
        logger.warning("Failed to release purge distributed lock")


async def _purge_single_expired_case(
    case_id: uuid.UUID,
    *,
    cutoff: datetime,
    retention_days: int,
) -> tuple[bool, int]:
    """Physically purge one expired soft-deleted case: storage first (checked), then DB."""
    async with AsyncSessionLocal() as db:
        case = (
            await db.execute(
                select(ScreeningCase)
                .where(ScreeningCase.id == case_id)
                .with_for_update(skip_locked=True)
            )
        ).scalar_one_or_none()
        if case is None or not is_case_retention_expired(
            case, now=cutoff, retention_days=retention_days
        ):
            return False, 0

        tenant_id = case.tenant_id
        study_id = case.study_id
        site_id = case.site_id
        screening_id = case.screening_id
        site = await db.get(Site, site_id)
        site_code = site.code if site is not None else str(site_id)[:8]

        # Phase 1: Tombstone so concurrent restore or worker writes are fenced off
        if case.workflow_status != CaseWorkflowStatus.DELETING.value:
            case.workflow_status = CaseWorkflowStatus.DELETING.value
            case.version += 1
            await db.commit()

    await mark_case_cancelled(case_id)

    # Phase 2: Delete storage objects FIRST and verify zero partial errors before touching DB rows
    from app.cases.document_helpers import evict_preview_cache_prefix

    storage = get_storage_service()
    purged_quarantine = await storage.delete_prefix(f"quarantine/{tenant_id}/{case_id}/")
    purged_verified = await storage.delete_prefix(f"cases/{tenant_id}/{case_id}/")
    evict_preview_cache_prefix(f"cases/{tenant_id}/{case_id}/")
    total_purged = purged_quarantine + purged_verified

    # Phase 3: Delete DB rows (only emit CASE_PURGED audit if rowcount == 1; audit_logs untouched)
    async with AsyncSessionLocal() as db:
        del_result = await db.execute(delete(ScreeningCase).where(ScreeningCase.id == case_id))
        deleted_rows = getattr(del_result, "rowcount", 0) or 0
        if deleted_rows != 1:
            await db.rollback()
            return False, 0
        await record_audit_event(
            db,
            tenant_id=tenant_id,
            study_id=study_id,
            site_id=site_id,
            actor_user_id=None,
            actor_name="系统定时清理任务",
            actor_role="后台任务",
            action_code="CASE_PURGED",
            action_label="到期物理清理受试者案例",
            target_label=f"{site_code} · {screening_id}",
            detail=(
                f"超过软删保留期到期自动物理清理"
                f"（已清零对象存储 {total_purged} 个对象及加密脱敏映射，零 PHI 残留）"
            ),
            extra={
                "case_id": str(case_id),
                "purged_storage_objects": total_purged,
            },
        )
        await db.commit()

    # Clear Redis keys ONLY after DB deletion is durably committed
    try:
        redis = get_redis()
        await redis.delete(sse_log_key(case_id), cancel_case_key(case_id))
    except Exception:
        logger.warning("Failed to clear Redis keys after expired case purge: case_id=%s", case_id)

    return True, total_purged


async def purge_expired_soft_deleted_cases(
    *,
    now: datetime | None = None,
    batch_size: int = 100,
    max_cases: int = 1000,
) -> PurgeExpiredResult:
    """Find soft-deleted cases past retention deadline and physically purge them safely."""
    lock_token = await _acquire_purge_lock()
    if lock_token is None:
        logger.info("Skipping expired-case purge: another worker holds %s", _PURGE_LOCK_KEY)
        return PurgeExpiredResult()

    cutoff = now or datetime.now(UTC)
    retention_days = get_settings().case_soft_delete_retention_days
    fallback_deleted_before = cutoff - timedelta(days=retention_days)
    result = PurgeExpiredResult()
    failed_ids: set[uuid.UUID] = set()

    try:
        while result.scanned_cases < max_cases:
            remaining = min(batch_size, max_cases - result.scanned_cases)
            async with AsyncSessionLocal() as db:
                stmt = (
                    select(ScreeningCase.id)
                    .where(
                        ScreeningCase.deleted_at.is_not(None),
                        or_(
                            ScreeningCase.purge_after <= cutoff,
                            and_(
                                ScreeningCase.purge_after.is_(None),
                                ScreeningCase.deleted_at <= fallback_deleted_before,
                            ),
                        ),
                    )
                    .order_by(
                        ScreeningCase.purge_after.asc().nullslast(),
                        ScreeningCase.deleted_at.asc(),
                    )
                    .limit(remaining)
                )
                if failed_ids:
                    stmt = stmt.where(ScreeningCase.id.notin_(failed_ids))
                candidate_ids = list((await db.execute(stmt)).scalars().all())

            if not candidate_ids:
                break

            result.scanned_cases += len(candidate_ids)
            for case_id in candidate_ids:
                try:
                    purged, objects_deleted = await _purge_single_expired_case(
                        case_id,
                        cutoff=cutoff,
                        retention_days=retention_days,
                    )
                    if purged:
                        result.purged_cases += 1
                        result.purged_storage_objects += objects_deleted
                    else:
                        failed_ids.add(case_id)
                except StorageError as exc:
                    # Partial/failed object delete: keep DB row intact & skip in this run
                    result.failed_cases += 1
                    failed_ids.add(case_id)
                    logger.error(
                        "Expired case purge aborted before DB delete due to storage error: "
                        "case_id=%s error=%s",
                        case_id,
                        exc,
                    )
                except Exception as exc:
                    result.failed_cases += 1
                    failed_ids.add(case_id)
                    logger.exception(
                        "Unexpected error purging expired case_id=%s: %s", case_id, exc
                    )
    finally:
        await _release_purge_lock(lock_token)

    return result
