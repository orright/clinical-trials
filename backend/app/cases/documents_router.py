import asyncio
import uuid
from urllib.parse import quote

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    File,
    HTTPException,
    Query,
    Response,
    UploadFile,
    status,
)
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.service import record_audit_event
from app.auth.deps import AuthContext, get_auth_context
from app.cases.document_helpers import (
    dispatch_parse,
    extract_safe_ext,
    load_active_case,
    load_verified_document_bytes,
    lock_case_document,
    record_integrity_failure_audit,
    render_source_page_jpeg,
    sanitize_filename,
    verify_quarantine_and_promote,
)
from app.cases.models import (
    CaseDocument,
    DocumentPage,
    DocumentParseStatus,
    PageQualityStatus,
)
from app.cases.router import _to_doc_out
from app.cases.schemas import (
    DocumentOut,
    DocumentPageOut,
    PresignUploadOut,
    PresignUploadRequest,
)
from app.core.database import get_db
from app.ingestion.events import clear_document_cancelled, mark_document_cancelled
from app.ingestion.pipeline import _refresh_case_privacy_and_demographics
from app.ingestion.storage import StorageError, StorageIntegrityError, get_storage_service
from app.projects.models import Study, StudyRole
from app.worker_recovery import next_monotonic_utc

router = APIRouter(prefix="/cases/{case_id}/documents", tags=["case-documents"])

_UPLOAD_ROLES = {StudyRole.ADMIN, StudyRole.PM, StudyRole.CRA, StudyRole.CRC}


@router.post("/presign", response_model=PresignUploadOut, status_code=status.HTTP_201_CREATED)
async def presign_quarantine_upload(
    case_id: uuid.UUID,
    payload: PresignUploadRequest,
    auth: AuthContext = Depends(get_auth_context),
    db: AsyncSession = Depends(get_db),
) -> PresignUploadOut:
    case = await load_active_case(db, auth, case_id, allowed_roles=_UPLOAD_ROLES)
    safe_name = sanitize_filename(payload.filename)
    safe_ext = extract_safe_ext(safe_name)
    doc_id = uuid.uuid4()
    quarantine_key = f"quarantine/{case.tenant_id}/{case.id}/{doc_id}/upload.{safe_ext}"

    doc = CaseDocument(
        id=doc_id,
        tenant_id=case.tenant_id,
        study_id=case.study_id,
        site_id=case.site_id,
        case_id=case.id,
        original_filename=safe_name,
        mime_type=payload.content_type,
        quarantine_key=quarantine_key,
        parse_status=DocumentParseStatus.UPLOADING.value,
        uploaded_by=auth.user.id,
    )
    db.add(doc)
    await db.commit()

    storage = get_storage_service()
    url = await storage.create_presigned_put(
        quarantine_key, content_type=payload.content_type, expires_in=600
    )
    return PresignUploadOut(
        document_id=doc.id,
        quarantine_key=quarantine_key,
        presigned_put_url=url,
        expires_in=600,
    )


@router.post("/{doc_id}/complete", response_model=DocumentOut)
async def complete_quarantine_upload(
    case_id: uuid.UUID,
    doc_id: uuid.UUID,
    background_tasks: BackgroundTasks,
    sync: bool = Query(default=False),
    auth: AuthContext = Depends(get_auth_context),
    db: AsyncSession = Depends(get_db),
) -> DocumentOut:
    case = await load_active_case(db, auth, case_id, allowed_roles=_UPLOAD_ROLES)
    # Atomically claim uploading -> verifying so concurrent /complete requests cannot race
    claimed_id = (
        await db.execute(
            update(CaseDocument)
            .where(
                CaseDocument.id == doc_id,
                CaseDocument.case_id == case.id,
                CaseDocument.parse_status == DocumentParseStatus.UPLOADING.value,
            )
            .values(parse_status=DocumentParseStatus.VERIFYING.value)
            .returning(CaseDocument.id)
        )
    ).scalar_one_or_none()
    if claimed_id is None:
        existing = await db.get(CaseDocument, doc_id)
        if existing is None or existing.case_id != case.id:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="文档记录不存在")
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="该文档已完成提交或已失效")
    await db.commit()

    doc = await db.get(CaseDocument, doc_id)
    assert doc is not None
    storage = get_storage_service()
    try:
        raw_bytes = await storage.get_bytes(doc.quarantine_key)
    except StorageError as exc:
        # Conditional revert: never overwrite a concurrently cancelled document back to uploading
        await db.execute(
            update(CaseDocument)
            .where(
                CaseDocument.id == doc_id,
                CaseDocument.parse_status == DocumentParseStatus.VERIFYING.value,
            )
            .values(parse_status=DocumentParseStatus.UPLOADING.value)
        )
        await db.commit()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="隔离区中未找到已上传文件，请重新上传",
        ) from exc

    expected_updated_at = await verify_quarantine_and_promote(db, auth, case, doc, raw_bytes)
    await dispatch_parse(
        doc.id, background_tasks, sync=sync, expected_updated_at=expected_updated_at
    )
    await db.refresh(doc)
    return _to_doc_out(doc)


@router.post("/upload", response_model=DocumentOut, status_code=status.HTTP_201_CREATED)
async def direct_quarantine_upload(
    case_id: uuid.UUID,
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    sync: bool = Query(default=False),
    auth: AuthContext = Depends(get_auth_context),
    db: AsyncSession = Depends(get_db),
) -> DocumentOut:
    """Multipart upload routed through quarantine -> magic validation -> verified storage."""
    case = await load_active_case(db, auth, case_id, allowed_roles=_UPLOAD_ROLES)
    safe_name = sanitize_filename(file.filename or "upload.bin")
    safe_ext = extract_safe_ext(safe_name)
    raw_bytes = await file.read()

    doc_id = uuid.uuid4()
    quarantine_key = f"quarantine/{case.tenant_id}/{case.id}/{doc_id}/upload.{safe_ext}"
    storage = get_storage_service()
    try:
        # Skip redundant readback on short-lived quarantine staging; verify_quarantine_and_promote
        # strictly verifies the final archived object against the original raw_bytes SHA-256.
        await storage.put_bytes(
            quarantine_key,
            raw_bytes,
            content_type=file.content_type or "application/octet-stream",
            verify=False,
        )
    except StorageIntegrityError as exc:
        await record_integrity_failure_audit(
            db,
            tenant_id=auth.tenant.id,
            study_id=case.study_id,
            site_id=case.site_id,
            actor_user_id=auth.user.id,
            actor_name=auth.user.full_name,
            actor_role=auth.primary_role_label(),
            screening_id=case.screening_id,
            document_id=doc_id,
            stage="quarantine_upload",
            exc=exc,
        )
        await db.commit()
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"上传完整性校验失败，请重试：{exc}",
        ) from exc
    except StorageError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"上传云端存储超时或异常，请重试：{exc}",
        ) from exc

    doc = CaseDocument(
        id=doc_id,
        tenant_id=case.tenant_id,
        study_id=case.study_id,
        site_id=case.site_id,
        case_id=case.id,
        original_filename=safe_name,
        mime_type=file.content_type or "application/octet-stream",
        quarantine_key=quarantine_key,
        parse_status=DocumentParseStatus.UPLOADING.value,
        uploaded_by=auth.user.id,
    )
    db.add(doc)
    await db.flush()

    expected_updated_at = await verify_quarantine_and_promote(db, auth, case, doc, raw_bytes)
    await dispatch_parse(
        doc.id, background_tasks, sync=sync, expected_updated_at=expected_updated_at
    )
    await db.refresh(doc)
    return _to_doc_out(doc)


@router.post("/{doc_id}/cancel", response_model=DocumentOut)
async def cancel_document_parse(
    case_id: uuid.UUID,
    doc_id: uuid.UUID,
    auth: AuthContext = Depends(get_auth_context),
    db: AsyncSession = Depends(get_db),
) -> DocumentOut:
    """Cancel an in-flight document parse without mutating Case.workflow_status."""
    case = await load_active_case(db, auth, case_id, allowed_roles=_UPLOAD_ROLES)
    doc = await lock_case_document(db, case.id, doc_id)

    await mark_document_cancelled(case.id, doc.id)
    if doc.parse_status in {
        DocumentParseStatus.UPLOADING.value,
        DocumentParseStatus.VERIFYING.value,
        DocumentParseStatus.PARSING.value,
    }:
        doc.parse_status = DocumentParseStatus.CANCELLED.value
        doc.updated_at = next_monotonic_utc(doc.updated_at)
        await record_audit_event(
            db,
            tenant_id=auth.tenant.id,
            study_id=case.study_id,
            site_id=case.site_id,
            actor_user_id=auth.user.id,
            actor_name=auth.user.full_name,
            actor_role=auth.primary_role_label(),
            action_code="DOCUMENT_PARSE_CANCELLED",
            action_label="中途取消文档解析",
            target_label=f"{case.screening_id} · {doc.original_filename}",
            detail="已下发取消令牌，未影响案例人工复核状态",
        )
        await db.commit()
        await db.refresh(doc)
    return _to_doc_out(doc)


@router.post("/{doc_id}/retry", response_model=DocumentOut)
async def retry_document_parse(
    case_id: uuid.UUID,
    doc_id: uuid.UUID,
    background_tasks: BackgroundTasks,
    sync: bool = Query(default=False),
    auth: AuthContext = Depends(get_auth_context),
    db: AsyncSession = Depends(get_db),
) -> DocumentOut:
    """Re-run OCR & redaction for a failed or cancelled document stored in verified S3/COS."""
    case = await load_active_case(db, auth, case_id, allowed_roles=_UPLOAD_ROLES)
    doc = await lock_case_document(db, case.id, doc_id)
    if not doc.storage_key:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="该文档尚未完成上传转存，请重新上传原件"
        )
    if doc.parse_status not in {
        DocumentParseStatus.FAILED.value,
        DocumentParseStatus.CANCELLED.value,
    }:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="仅支持重试解析失败或已取消的文档"
        )

    await clear_document_cancelled(case.id, doc.id)
    expected_updated_at = next_monotonic_utc(doc.updated_at)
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
        action_code="DOCUMENT_PARSE_RETRIED",
        action_label="重试文档 OCR 解析",
        target_label=f"{case.screening_id} · {doc.original_filename}",
        detail="已清除取消标记并重新触发解析与脱敏流水线",
    )
    await db.commit()
    await dispatch_parse(
        doc.id,
        background_tasks,
        sync=sync,
        force_requeue=True,
        expected_updated_at=expected_updated_at,
    )
    await db.refresh(doc)
    return _to_doc_out(doc)


@router.get("/{doc_id}/pages", response_model=list[DocumentPageOut])
async def list_document_pages(
    case_id: uuid.UUID,
    doc_id: uuid.UUID,
    include_raw: bool = Query(default=False),
    auth: AuthContext = Depends(get_auth_context),
    db: AsyncSession = Depends(get_db),
) -> list[DocumentPageOut]:
    """Return page texts; raw_text strictly requires unredacted_pii_view (blocks Auditor)."""
    case = await load_active_case(db, auth, case_id, require_unredacted_pii=include_raw)
    doc = await db.get(CaseDocument, doc_id)
    if doc is None or doc.case_id != case.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="文档记录不存在")

    if include_raw:
        await record_audit_event(
            db,
            tenant_id=auth.tenant.id,
            study_id=case.study_id,
            site_id=case.site_id,
            actor_user_id=auth.user.id,
            actor_name=auth.user.full_name,
            actor_role=auth.primary_role_label(),
            action_code="PII_RAW_TEXT_VIEWED",
            action_label="查阅未脱敏原件文本",
            target_label=f"{case.screening_id} · {doc.original_filename}",
            detail="已通过四级作用域与 unredacted_pii_view 鉴权核验",
        )
        await db.commit()

    pages = list(
        (
            await db.execute(
                select(DocumentPage)
                .where(DocumentPage.document_id == doc.id)
                .order_by(DocumentPage.page_number.asc())
            )
        )
        .scalars()
        .all()
    )
    return [
        DocumentPageOut(
            id=p.id,
            page_number=p.page_number,
            quality_status=p.quality_status,
            restored_by_human=p.restored_by_human,
            ocr_provider=p.ocr_provider,
            ocr_confidence=p.ocr_confidence,
            overlap_trimmed_chars=p.overlap_trimmed_chars,
            exif_stripped=p.exif_stripped,
            redacted_text=p.redacted_text,
            raw_text=p.raw_text if include_raw else None,
        )
        for p in pages
    ]


@router.post("/{doc_id}/pages/{page_number}/restore", response_model=DocumentPageOut)
async def restore_filtered_page(
    case_id: uuid.UUID,
    doc_id: uuid.UUID,
    page_number: int,
    auth: AuthContext = Depends(get_auth_context),
    db: AsyncSession = Depends(get_db),
) -> DocumentPageOut:
    """Allow CRA/CRC to restore an auto-filtered waste/duplicate page back into active text."""
    case = await load_active_case(db, auth, case_id, allowed_roles=_UPLOAD_ROLES)
    doc = await db.get(CaseDocument, doc_id)
    if doc is None or doc.case_id != case.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="文档记录不存在")

    page = (
        await db.execute(
            select(DocumentPage).where(
                DocumentPage.document_id == doc.id,
                DocumentPage.page_number == page_number,
            )
        )
    ).scalar_one_or_none()
    if page is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="页面记录不存在")

    if not page.restored_by_human and page.quality_status != PageQualityStatus.VALID.value:
        page.restored_by_human = True
        doc.valid_page_count += 1
        doc.filtered_page_count = max(0, doc.filtered_page_count - 1)
        study = await db.get(Study, case.study_id)
        strict_pii = study.strict_pii_redaction if study is not None else True
        await _refresh_case_privacy_and_demographics(db, case, strict_pii_redaction=strict_pii)
        await record_audit_event(
            db,
            tenant_id=auth.tenant.id,
            study_id=case.study_id,
            site_id=case.site_id,
            actor_user_id=auth.user.id,
            actor_name=auth.user.full_name,
            actor_role=auth.primary_role_label(),
            action_code="DOCUMENT_PAGE_RESTORED",
            action_label="人工恢复被过滤页面",
            target_label=f"{case.screening_id} · {doc.original_filename} P{page_number}",
            detail=f"原标记={page.quality_status}，已恢复纳入有效解析上下文",
        )
        await db.commit()
        await db.refresh(page)

    return DocumentPageOut(
        id=page.id,
        page_number=page.page_number,
        quality_status=page.quality_status,
        restored_by_human=page.restored_by_human,
        ocr_provider=page.ocr_provider,
        ocr_confidence=page.ocr_confidence,
        overlap_trimmed_chars=page.overlap_trimmed_chars,
        exif_stripped=page.exif_stripped,
        redacted_text=page.redacted_text,
        raw_text=None,
    )


@router.get("/{doc_id}/pages/{page_number}/image")
async def get_document_page_image(
    case_id: uuid.UUID,
    doc_id: uuid.UUID,
    page_number: int,
    auth: AuthContext = Depends(get_auth_context),
    db: AsyncSession = Depends(get_db),
) -> Response:
    """Render original uploaded page as EXIF-free JPEG (strictly requires unredacted_pii_view)."""
    case = await load_active_case(db, auth, case_id, require_unredacted_pii=True)
    doc = await db.get(CaseDocument, doc_id)
    if doc is None or doc.case_id != case.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="文档记录不存在")
    if not doc.storage_key:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="原件尚未完成存储归档")

    raw_bytes = await load_verified_document_bytes(db, auth, case, doc, stage="read_page_image")

    try:
        jpeg_bytes = await asyncio.to_thread(
            render_source_page_jpeg,
            raw_bytes,
            detected_extension=doc.detected_extension,
            page_number=page_number,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc

    await record_audit_event(
        db,
        tenant_id=auth.tenant.id,
        study_id=case.study_id,
        site_id=case.site_id,
        actor_user_id=auth.user.id,
        actor_name=auth.user.full_name,
        actor_role=auth.primary_role_label(),
        action_code="PII_ORIGINAL_PAGE_VIEWED",
        action_label="查阅未脱敏原件扫描页",
        target_label=f"{case.screening_id} · {doc.original_filename} P{page_number}",
        detail="已通过四级作用域与 unredacted_pii_view 鉴权核验",
    )
    await db.commit()
    return Response(
        content=jpeg_bytes,
        media_type="image/jpeg",
        headers={"Cache-Control": "private, max-age=180"},
    )


@router.get("/{doc_id}/file")
async def get_document_original_file(
    case_id: uuid.UUID,
    doc_id: uuid.UUID,
    auth: AuthContext = Depends(get_auth_context),
    db: AsyncSession = Depends(get_db),
) -> Response:
    """Stream original uploaded file (strictly requires unredacted_pii_view + audit log)."""
    case = await load_active_case(db, auth, case_id, require_unredacted_pii=True)
    doc = await db.get(CaseDocument, doc_id)
    if doc is None or doc.case_id != case.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="文档记录不存在")
    if not doc.storage_key:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="原件尚未完成存储归档")

    raw_bytes = await load_verified_document_bytes(db, auth, case, doc, stage="read_original_file")

    await record_audit_event(
        db,
        tenant_id=auth.tenant.id,
        study_id=case.study_id,
        site_id=case.site_id,
        actor_user_id=auth.user.id,
        actor_name=auth.user.full_name,
        actor_role=auth.primary_role_label(),
        action_code="PII_ORIGINAL_FILE_VIEWED",
        action_label="打开/下载未脱敏临床原件",
        target_label=f"{case.screening_id} · {doc.original_filename}",
        detail="已通过四级作用域与 unredacted_pii_view 鉴权核验",
    )
    await db.commit()

    media_type = doc.mime_type or "application/octet-stream"
    ext = doc.detected_extension or "bin"
    return Response(
        content=raw_bytes,
        media_type=media_type,
        headers={
            "Content-Disposition": (
                f'inline; filename="source.{ext}"; '
                f"filename*=UTF-8''{quote(doc.original_filename)}"
            ),
            "Cache-Control": "no-store",
        },
    )
