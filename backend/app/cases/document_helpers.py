import io
import os
import re
import time
import uuid
from datetime import datetime

import pypdfium2 as pdfium
from arq import create_pool
from arq.connections import ArqRedis, RedisSettings
from arq.constants import job_key_prefix
from fastapi import BackgroundTasks, HTTPException, status
from PIL import Image
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.service import record_audit_event
from app.auth.deps import AuthContext, ensure_site_access
from app.cases.models import (
    CaseDocument,
    CaseWorkflowStatus,
    DocumentParseStatus,
    ScreeningCase,
)
from app.core.config import get_settings
from app.ingestion.pipeline import process_document_ingestion
from app.ingestion.storage import StorageError, get_storage_service
from app.ingestion.validator import FileValidationError, validate_uploaded_bytes
from app.projects.models import StudyRole
from app.worker_recovery import (
    clear_arq_job_keys,
    close_arq_pool,
    mark_document_enqueue_failed,
    next_monotonic_utc,
)

_RE_SAFE_EXT = re.compile(r"[^a-z0-9]")
_PREVIEW_CACHE_TTL_SEC = 90.0
_PREVIEW_CACHE_MAX_ITEMS = 3
_PREVIEW_DOC_CACHE: dict[str, tuple[float, bytes]] = {}


def _prune_preview_cache() -> None:
    now = time.monotonic()
    expired = [
        k for k, (ts, _) in _PREVIEW_CACHE_CACHE_ITEMS() if now - ts > _PREVIEW_CACHE_TTL_SEC
    ]
    for k in expired:
        _PREVIEW_DOC_CACHE.pop(k, None)
    while len(_PREVIEW_DOC_CACHE) > _PREVIEW_CACHE_MAX_ITEMS:
        oldest = min(_PREVIEW_DOC_CACHE.items(), key=lambda kv: kv[1][0])[0]
        _PREVIEW_DOC_CACHE.pop(oldest, None)


def _PREVIEW_CACHE_CACHE_ITEMS() -> list[tuple[str, tuple[float, bytes]]]:
    return list(_PREVIEW_DOC_CACHE.items())


def evict_preview_cache_prefix(prefix: str) -> None:
    for k in [key for key in _PREVIEW_DOC_CACHE if key.startswith(prefix)]:
        _PREVIEW_DOC_CACHE.pop(k, None)


async def fetch_verified_doc_bytes_cached(storage_key: str) -> bytes:
    """Short-lived (90s) bounded cache so flipping PDF pages doesn't re-fetch COS each click."""
    _prune_preview_cache()
    now = time.monotonic()
    hit = _PREVIEW_DOC_CACHE.get(storage_key)
    if hit is not None and now - hit[0] <= _PREVIEW_CACHE_TTL_SEC:
        _PREVIEW_DOC_CACHE[storage_key] = (now, hit[1])
        return hit[1]
    raw = await get_storage_service().get_bytes(storage_key)
    _PREVIEW_DOC_CACHE[storage_key] = (now, raw)
    _prune_preview_cache()
    return raw


def render_source_page_jpeg(
    raw_bytes: bytes,
    *,
    detected_extension: str,
    page_number: int,
    max_dim: int = 1800,
) -> bytes:
    """Render 1-based page of a PDF or image document to an EXIF-free JPEG for viewer display."""
    ext = detected_extension.lower()
    if ext == "pdf":
        pdf = pdfium.PdfDocument(raw_bytes)
        try:
            total = len(pdf)
            if page_number < 1 or page_number > total:
                raise ValueError(f"页码超出范围（1-{total}）")
            pdf_page = pdf[page_number - 1]
            try:
                bitmap = pdf_page.render(scale=2)
                img = bitmap.to_pil()
                bitmap.close()
            finally:
                pdf_page.close()
        finally:
            pdf.close()
        try:
            rgb = img.convert("RGB")
            if max(rgb.size) > max_dim:
                rgb.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)
            buf = io.BytesIO()
            rgb.save(buf, format="JPEG", quality=88, optimize=True)
            return buf.getvalue()
        finally:
            img.close()

    if ext in {"jpg", "jpeg", "png", "webp"}:
        if page_number != 1:
            raise ValueError("图片原件仅包含第 1 页")
        with Image.open(io.BytesIO(raw_bytes)) as img:
            rgb = img.convert("RGB")
            if max(rgb.size) > max_dim:
                rgb.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)
            buf = io.BytesIO()
            rgb.save(buf, format="JPEG", quality=88, optimize=True)
            return buf.getvalue()

    raise ValueError("该文档类型为纯文本/Word，无扫描原件图像")


def sanitize_filename(name: str) -> str:
    base = os.path.basename(name.strip().replace("\\", "/"))
    return (base or "document.bin")[:240]


def extract_safe_ext(filename: str) -> str:
    _, ext = os.path.splitext(filename.lower())
    cleaned = _RE_SAFE_EXT.sub("", ext.lstrip("."))
    return cleaned[:10] or "bin"


async def load_active_case(
    db: AsyncSession,
    auth: AuthContext,
    case_id: uuid.UUID,
    *,
    allowed_roles: set[StudyRole] | None = None,
    require_unredacted_pii: bool = False,
) -> ScreeningCase:
    case = await db.get(ScreeningCase, case_id)
    if (
        case is None
        or case.tenant_id != auth.tenant.id
        or case.workflow_status == CaseWorkflowStatus.DELETING.value
    ):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="受试者案例不存在")
    await ensure_site_access(
        db,
        auth,
        case.study_id,
        case.site_id,
        allowed_roles=allowed_roles,
        require_unredacted_pii=require_unredacted_pii,
    )
    return case


async def lock_case_document(
    db: AsyncSession,
    case_id: uuid.UUID,
    doc_id: uuid.UUID,
) -> CaseDocument:
    """Lock a CaseDocument row FOR UPDATE within its parent case, raising 404 if missing."""
    doc = (
        await db.execute(
            select(CaseDocument)
            .where(CaseDocument.id == doc_id, CaseDocument.case_id == case_id)
            .with_for_update()
        )
    ).scalar_one_or_none()
    if doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="文档记录不存在")
    return doc


def build_parse_job_id(
    doc_id: uuid.UUID,
    *,
    force_requeue: bool = False,
    expected_updated_at: datetime | None = None,
) -> str:
    """Build deterministic ARQ job_id; retry generations isolate from old finish_job cleanup."""
    if force_requeue and expected_updated_at is not None:
        return f"parse:{doc_id}:{int(expected_updated_at.timestamp() * 1_000_000)}"
    return f"parse:{doc_id}"


async def dispatch_parse(
    doc_id: uuid.UUID,
    background_tasks: BackgroundTasks,
    *,
    sync: bool,
    force_requeue: bool = False,
    expected_updated_at: datetime | None = None,
) -> None:
    if sync:
        await process_document_ingestion(doc_id, expected_updated_at=expected_updated_at)
        return
    settings = get_settings()
    if settings.app_env == "production":
        job_id = build_parse_job_id(
            doc_id,
            force_requeue=force_requeue,
            expected_updated_at=expected_updated_at,
        )
        pool: ArqRedis | None = None
        try:
            pool = await create_pool(RedisSettings.from_dsn(settings.redis_url))
            if force_requeue:
                await clear_arq_job_keys(pool, job_id)
            if expected_updated_at is not None:
                job = await pool.enqueue_job(
                    "parse_document_task",
                    str(doc_id),
                    expected_updated_at.isoformat(),
                    _job_id=job_id,
                )
            else:
                job = await pool.enqueue_job("parse_document_task", str(doc_id), _job_id=job_id)
            if job is None and (
                force_requeue or not await pool.exists(f"{job_key_prefix}{job_id}")
            ):
                raise RuntimeError(f"ARQ 入队冲突或被残留结果阻塞（job_id={job_id}）")
        except Exception as exc:
            await mark_document_enqueue_failed(doc_id, exc, expected_updated_at=expected_updated_at)
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="文档解析任务入队失败，请稍后点击重试",
            ) from exc
        finally:
            await close_arq_pool(pool)
        return
    background_tasks.add_task(process_document_ingestion, doc_id, expected_updated_at)


async def verify_quarantine_and_promote(
    db: AsyncSession,
    auth: AuthContext,
    case: ScreeningCase,
    doc: CaseDocument,
    raw_bytes: bytes,
) -> datetime:
    """Validate real magic bytes, page limits, SHA-256 dedup, and promote quarantine -> verified."""
    storage = get_storage_service()
    doc.parse_status = DocumentParseStatus.VERIFYING.value
    await db.flush()

    try:
        meta = validate_uploaded_bytes(raw_bytes)
    except FileValidationError as exc:
        await storage.delete_object(doc.quarantine_key)
        doc.parse_status = DocumentParseStatus.FAILED.value
        doc.error_message = str(exc)
        await db.commit()
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc

    dup = (
        await db.execute(
            select(CaseDocument).where(
                CaseDocument.case_id == case.id,
                CaseDocument.sha256_hash == meta.sha256_hash,
                CaseDocument.id != doc.id,
                CaseDocument.parse_status != DocumentParseStatus.FAILED.value,
            )
        )
    ).scalar_one_or_none()
    if dup is not None:
        await storage.delete_object(doc.quarantine_key)
        doc.parse_status = DocumentParseStatus.FAILED.value
        doc.error_message = f"与已上传文件「{dup.original_filename}」内容完全重复（SHA-256 一致）"
        await db.commit()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=doc.error_message,
        )

    verified_key = f"cases/{case.tenant_id}/{case.id}/{doc.id}/source.{meta.detected_extension}"
    try:
        await storage.copy_object(doc.quarantine_key, verified_key)
        await storage.delete_object(doc.quarantine_key)
    except StorageError as exc:
        doc.parse_status = DocumentParseStatus.FAILED.value
        doc.error_message = str(exc)[:500]
        await db.commit()
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"对象存储转存失败，请重试：{exc}",
        ) from exc

    await db.refresh(doc, ["updated_at"])
    expected_updated_at = next_monotonic_utc(doc.updated_at)
    doc.detected_extension = meta.detected_extension
    doc.mime_type = meta.mime_type
    doc.file_size_bytes = meta.file_size_bytes
    doc.sha256_hash = meta.sha256_hash
    doc.page_count = meta.page_count
    doc.storage_key = verified_key
    doc.parse_status = DocumentParseStatus.PARSING.value
    doc.error_message = ""
    doc.updated_at = expected_updated_at

    await record_audit_event(
        db,
        tenant_id=auth.tenant.id,
        study_id=case.study_id,
        site_id=case.site_id,
        actor_user_id=auth.user.id,
        actor_name=auth.user.full_name,
        actor_role=auth.primary_role_label(),
        action_code="DOCUMENT_UPLOADED",
        action_label="上传并通过隔离区校验",
        target_label=f"{case.screening_id} · {doc.original_filename}",
        detail=f"类型={meta.detected_extension}，页数={meta.page_count}，SHA256={meta.sha256_hash[:12]}",
    )
    await db.commit()
    return expected_updated_at
