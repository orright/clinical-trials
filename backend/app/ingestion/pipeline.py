import asyncio
import io
import logging
import uuid
from datetime import datetime
from typing import Any

import docx
import httpx
import pypdfium2 as pdfium
from PIL import Image
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.service import record_audit_event
from app.cases.models import (
    CaseDocument,
    CaseWorkflowStatus,
    DocumentPage,
    DocumentParseStatus,
    PageQualityStatus,
    ScreeningCase,
)
from app.core.database import AsyncSessionLocal
from app.ingestion.events import is_cancelled, publish_case_event
from app.ingestion.ocr_providers import classify_document_category, format_exc, run_page_ocr
from app.ingestion.overlap_dedup import assemble_paged_markdown, deduplicate_rolling_pages
from app.ingestion.page_filter import evaluate_page_image
from app.ingestion.state_guard import (
    claim_document_for_parsing,
    mark_document_cancelled_if_leased,
    mark_document_failed_if_leased,
)
from app.ingestion.storage import StorageIntegrityError, get_storage_service
from app.ingestion.validator import strip_image_exif
from app.privacy.models import PiiVaultEntry
from app.privacy.redactor import redact_clinical_pages
from app.privacy.vault import decrypt_pii_mapping, encrypt_pii_mapping
from app.worker_recovery import next_monotonic_utc

logger = logging.getLogger(__name__)


def _encode_sanitized_png(pil_img: Image.Image, *, max_dim: int = 2200) -> bytes:
    """Cap extreme mobile-photo pixel dimensions and strip EXIF via PNG re-encode."""
    rgb = pil_img.convert("RGB")
    if max(rgb.size) > max_dim:
        rgb.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    rgb.save(buf, format="PNG", optimize=True)
    clean_png, _ = strip_image_exif(buf.getvalue(), output_format="PNG")
    return clean_png


def _extract_docx_text(raw_bytes: bytes) -> str:
    doc = docx.Document(io.BytesIO(raw_bytes))
    parts: list[str] = []
    for p in doc.paragraphs:
        if p.text.strip():
            parts.append(p.text.strip())
    for table in doc.tables:
        for row in table.rows:
            cells = [c.text.strip().replace("\n", " ") for c in row.cells]
            if any(cells):
                parts.append(" | ".join(cells))
    return "\n".join(parts)


async def _refresh_case_privacy_and_demographics(
    db: AsyncSession,
    case: ScreeningCase,
    *,
    strict_pii_redaction: bool,
) -> None:
    """Re-run cross-document derived demographics, identity consistency, and PII redaction."""
    docs = list(
        (
            await db.execute(
                select(CaseDocument)
                .where(
                    CaseDocument.case_id == case.id,
                    CaseDocument.parse_status == DocumentParseStatus.PARSED.value,
                )
                .order_by(CaseDocument.created_at.asc())
            )
        )
        .scalars()
        .all()
    )
    if not docs:
        return

    doc_map = {d.id: d for d in docs}
    pages = list(
        (
            await db.execute(
                select(DocumentPage)
                .where(DocumentPage.case_id == case.id)
                .order_by(DocumentPage.document_id, DocumentPage.page_number)
            )
        )
        .scalars()
        .all()
    )
    valid_pages = [
        p
        for p in pages
        if p.document_id in doc_map
        and (p.quality_status == PageQualityStatus.VALID.value or p.restored_by_human)
    ]
    if not valid_pages:
        return

    existing_vault = (
        await db.execute(select(PiiVaultEntry).where(PiiVaultEntry.case_id == case.id))
    ).scalar_one_or_none()
    existing_mapping: dict[str, str] = {}
    if existing_vault is not None:
        try:
            existing_mapping = decrypt_pii_mapping(
                existing_vault.ciphertext_b64,
                existing_vault.nonce_b64,
                tenant_id=case.tenant_id,
                case_id=case.id,
                key_version=existing_vault.key_version,
            )
        except Exception as exc:
            logger.warning(
                "Failed to decrypt existing PII vault entry; aborting to preserve historical vault",
                extra={
                    "case_id": str(case.id),
                    "key_version": existing_vault.key_version,
                    "error_type": type(exc).__name__,
                },
            )
            raise RuntimeError(
                "既有 PII 脱敏映射解密失败，已中止更新以避免覆盖历史密文，请检查加密密钥配置"
            ) from exc

    anchor = case.icf_date or case.screening_date
    page_tuples = [
        (doc_map[p.document_id].original_filename, p.page_number, p.raw_text) for p in valid_pages
    ]
    redaction = redact_clinical_pages(
        page_tuples,
        screening_id=case.screening_id,
        anchor_date=anchor,
        existing_mapping=existing_mapping,
    )

    # Update case-level derived demographics & identity discrepancy alerts
    case.derived_sex = redaction.demographics.sex or case.derived_sex
    case.derived_age_label = redaction.demographics.age_label or case.derived_age_label
    case.identity_alert_level = redaction.demographics.identity_alert_level
    case.identity_discrepancies_jsonb = redaction.demographics.discrepancies

    # Persist per-page redacted text and re-assemble per-document deduplicated redacted markdown
    pages_by_doc: dict[uuid.UUID, list[tuple[int, str, str]]] = {}
    for page_obj, redacted_str in zip(valid_pages, redaction.redacted_pages, strict=True):
        page_obj.redacted_text = redacted_str if strict_pii_redaction else page_obj.raw_text
        pages_by_doc.setdefault(page_obj.document_id, []).append(
            (page_obj.page_number, page_obj.raw_text, page_obj.redacted_text)
        )

    for doc_id, doc_pages in pages_by_doc.items():
        doc_pages.sort(key=lambda t: t[0])
        raw_dedup = deduplicate_rolling_pages([(n, raw) for n, raw, _ in doc_pages])
        red_dedup = deduplicate_rolling_pages([(n, red) for n, _, red in doc_pages])
        trimmed_by_num = {d.page_number: d.overlap_trimmed_chars for d in raw_dedup}
        for page_obj in valid_pages:
            if page_obj.document_id == doc_id:
                page_obj.overlap_trimmed_chars = trimmed_by_num.get(page_obj.page_number, 0)
        doc_row = doc_map[doc_id]
        doc_row.deduplicated_markdown = assemble_paged_markdown(raw_dedup)
        doc_row.redacted_markdown = assemble_paged_markdown(red_dedup)

    # Encrypt and upsert AES-256-GCM PII vault entry
    encrypted = encrypt_pii_mapping(redaction.mapping, tenant_id=case.tenant_id, case_id=case.id)
    if existing_vault is None:
        db.add(
            PiiVaultEntry(
                tenant_id=case.tenant_id,
                study_id=case.study_id,
                site_id=case.site_id,
                case_id=case.id,
                ciphertext_b64=encrypted.ciphertext_b64,
                nonce_b64=encrypted.nonce_b64,
                key_version=encrypted.key_version,
                entity_count=encrypted.entity_count,
            )
        )
    else:
        existing_vault.ciphertext_b64 = encrypted.ciphertext_b64
        existing_vault.nonce_b64 = encrypted.nonce_b64
        existing_vault.key_version = encrypted.key_version
        existing_vault.entity_count = encrypted.entity_count


async def process_document_ingestion(
    doc_id: uuid.UUID,
    expected_updated_at: datetime | None = None,
) -> str:
    """Streaming page-by-page ingestion: quality filter, EXIF strip, OCR/VLM, dedup, PII redact."""
    storage = get_storage_service()
    skip_status, lease = await claim_document_for_parsing(
        doc_id, expected_updated_at=expected_updated_at
    )
    if skip_status is not None or lease is None:
        return skip_status or "missing"

    case_id, storage_key, expected_sha256, detected_ext, filename = (
        lease.case_id,
        lease.storage_key,
        lease.expected_sha256,
        lease.detected_extension,
        lease.filename,
    )
    strict_pii, lease_updated_at, screening_id = (
        lease.strict_pii,
        lease.lease_updated_at,
        lease.screening_id,
    )

    await publish_case_event(
        case_id,
        "document_parsing",
        {"document_id": str(doc_id), "filename": filename, "progress": 5},
    )

    try:
        raw_bytes = await storage.get_bytes(storage_key, expected_sha256=expected_sha256)
        page_rows: list[dict[str, Any]] = []
        providers_used: set[str] = set()

        if detected_ext == "pdf":
            pdf = pdfium.PdfDocument(raw_bytes)
            prepared_valid: list[tuple[int, str, str, bytes]] = []
            page_rows_by_num: dict[int, dict[str, Any]] = {}
            page_errors: list[str] = []
            try:
                total = len(pdf)
                prev_valid_phash: str | None = None
                for idx in range(total):
                    if await is_cancelled(case_id, doc_id):
                        return await _finalize_cancelled(doc_id, case_id, lease_updated_at)
                    page_num = idx + 1
                    pdf_page = pdf[idx]
                    try:
                        textpage = pdf_page.get_textpage()
                        embedded_text = textpage.get_text_bounded() or ""
                        textpage.close()
                        bitmap = pdf_page.render(scale=2)
                        pil_img = bitmap.to_pil()
                        bitmap.close()
                    finally:
                        pdf_page.close()

                    quality = evaluate_page_image(pil_img, prev_valid_phash=prev_valid_phash)
                    if quality.quality_status == PageQualityStatus.VALID:
                        prev_valid_phash = quality.phash
                        clean_png = _encode_sanitized_png(pil_img)
                        pil_img.close()
                        prepared_valid.append((page_num, quality.phash, embedded_text, clean_png))
                    else:
                        pil_img.close()
                        page_rows_by_num[page_num] = {
                            "page_number": page_num,
                            "quality_status": quality.quality_status.value,
                            "phash": quality.phash,
                            "ocr_provider": "filtered",
                            "ocr_confidence": 0.0,
                            "raw_text": embedded_text.strip(),
                            "exif_stripped": True,
                        }
            finally:
                pdf.close()

            completed_pages = len(page_rows_by_num)
            sem = asyncio.Semaphore(3)
            async with httpx.AsyncClient(timeout=httpx.Timeout(90.0, connect=15.0)) as shared_http:

                async def _ocr_one(item: tuple[int, str, str, bytes]) -> None:
                    nonlocal completed_pages
                    page_num, phash, embedded_text, clean_png = item
                    async with sem:
                        if await is_cancelled(case_id, doc_id):
                            return
                        try:
                            ocr = await run_page_ocr(
                                clean_png,
                                embedded_pdf_text=embedded_text,
                                page_number=page_num,
                                http_client=shared_http,
                            )
                            providers_used.add(ocr.provider)
                            page_rows_by_num[page_num] = {
                                "page_number": page_num,
                                "quality_status": PageQualityStatus.VALID.value,
                                "phash": phash,
                                "ocr_provider": ocr.provider,
                                "ocr_confidence": ocr.confidence,
                                "raw_text": ocr.text,
                                "exif_stripped": True,
                            }
                        except Exception as page_exc:
                            err_label = format_exc(page_exc)
                            page_errors.append(f"P{page_num}: {err_label}")
                            fallback_txt = embedded_text.strip()
                            page_rows_by_num[page_num] = {
                                "page_number": page_num,
                                "quality_status": PageQualityStatus.LOW_QUALITY.value,
                                "phash": phash,
                                "ocr_provider": "ocr_error",
                                "ocr_confidence": 0.0,
                                "raw_text": fallback_txt
                                or f"[第 {page_num} 页 OCR 解析失败: {err_label}]",
                                "exif_stripped": True,
                            }
                        completed_pages += 1
                        pct = min(90, int(10 + (completed_pages / max(total, 1)) * 80))
                        await publish_case_event(
                            case_id,
                            "document_progress",
                            {
                                "document_id": str(doc_id),
                                "page": completed_pages,
                                "total_pages": total,
                                "progress": pct,
                            },
                        )

                await asyncio.gather(*(_ocr_one(item) for item in prepared_valid))

            if await is_cancelled(case_id, doc_id):
                return await _finalize_cancelled(doc_id, case_id, lease_updated_at)
            page_rows = [page_rows_by_num[n] for n in sorted(page_rows_by_num)]
            succeeded_valid = sum(
                1 for r in page_rows if r["quality_status"] == PageQualityStatus.VALID.value
            )
            if prepared_valid and succeeded_valid == 0 and page_errors:
                raise RuntimeError(f"全部有效页 OCR 失败: {'; '.join(page_errors[:3])}")

        elif detected_ext in {"jpg", "png", "webp"}:
            if await is_cancelled(case_id, doc_id):
                return await _finalize_cancelled(doc_id, case_id, lease_updated_at)
            clean_png, had_exif = strip_image_exif(raw_bytes, output_format="PNG")
            with Image.open(io.BytesIO(clean_png)) as pil_img:
                quality = evaluate_page_image(pil_img, prev_valid_phash=None)
            if quality.quality_status == PageQualityStatus.VALID:
                ocr = await run_page_ocr(clean_png, page_number=1)
                providers_used.add(ocr.provider)
                raw_txt = ocr.text
                provider_name = ocr.provider
                conf = ocr.confidence
            else:
                raw_txt = ""
                provider_name = "filtered"
                conf = 0.0
            page_rows.append(
                {
                    "page_number": 1,
                    "quality_status": quality.quality_status.value,
                    "phash": quality.phash,
                    "ocr_provider": provider_name,
                    "ocr_confidence": conf,
                    "raw_text": raw_txt,
                    "exif_stripped": had_exif or True,
                }
            )

        elif detected_ext == "docx":
            txt = _extract_docx_text(raw_bytes)
            providers_used.add("local_text")
            page_rows.append(
                {
                    "page_number": 1,
                    "quality_status": PageQualityStatus.VALID.value,
                    "phash": "",
                    "ocr_provider": "local_text",
                    "ocr_confidence": 1.0,
                    "raw_text": txt,
                    "exif_stripped": False,
                }
            )

        else:  # txt
            txt = raw_bytes.decode("utf-8", errors="replace").strip()
            providers_used.add("local_text")
            page_rows.append(
                {
                    "page_number": 1,
                    "quality_status": PageQualityStatus.VALID.value,
                    "phash": "",
                    "ocr_provider": "local_text",
                    "ocr_confidence": 1.0,
                    "raw_text": txt,
                    "exif_stripped": False,
                }
            )

        # Final safety guard before committing: check cancellation AND case tombstone deleting
        if await is_cancelled(case_id, doc_id):
            return await _finalize_cancelled(doc_id, case_id, lease_updated_at)

        async with AsyncSessionLocal() as db:
            # Lock parent ScreeningCase BEFORE child CaseDocument (matches DELETE /cases/{id})
            case = (
                await db.execute(
                    select(ScreeningCase).where(ScreeningCase.id == case_id).with_for_update()
                )
            ).scalar_one_or_none()
            if (
                case is None
                or case.workflow_status == CaseWorkflowStatus.DELETING.value
                or case.deleted_at is not None
            ):
                return "deleting"
            doc = (
                await db.execute(
                    select(CaseDocument).where(CaseDocument.id == doc_id).with_for_update()
                )
            ).scalar_one_or_none()
            if doc is None:
                return "missing"
            if (
                doc.parse_status != DocumentParseStatus.PARSING.value
                or doc.updated_at != lease_updated_at
            ):
                return f"skipped:{doc.parse_status}"

            await db.execute(delete(DocumentPage).where(DocumentPage.document_id == doc.id))
            valid_count = 0
            filtered_count = 0
            sample_chunks: list[str] = []
            for row in page_rows:
                if row["quality_status"] == PageQualityStatus.VALID.value:
                    valid_count += 1
                    sample_chunks.append(str(row["raw_text"])[:300])
                else:
                    filtered_count += 1
                db.add(
                    DocumentPage(
                        document_id=doc.id,
                        case_id=case.id,
                        page_number=int(row["page_number"]),
                        quality_status=str(row["quality_status"]),
                        phash=str(row["phash"]),
                        ocr_provider=str(row["ocr_provider"]),
                        ocr_confidence=float(row["ocr_confidence"]),
                        raw_text=str(row["raw_text"]),
                        redacted_text="",
                        exif_stripped=bool(row["exif_stripped"]),
                    )
                )

            doc.page_count = len(page_rows)
            doc.valid_page_count = valid_count
            doc.filtered_page_count = filtered_count
            doc.parse_provider = ",".join(sorted(providers_used)) or "filtered"
            doc.document_category = classify_document_category(
                doc.original_filename, "\n".join(sample_chunks)
            )
            doc.parse_status = DocumentParseStatus.PARSED.value
            doc.updated_at = next_monotonic_utc(lease_updated_at)
            await db.flush()

            await _refresh_case_privacy_and_demographics(db, case, strict_pii_redaction=strict_pii)
            await record_audit_event(
                db,
                tenant_id=doc.tenant_id,
                study_id=doc.study_id,
                site_id=doc.site_id,
                actor_user_id=doc.uploaded_by,
                actor_name="系统解析引擎",
                actor_role="自动摄取",
                action_code="DOCUMENT_PARSED",
                action_label="文档解析与脱敏完成",
                target_label=f"{case.screening_id} · {doc.original_filename}",
                detail=(
                    f"共 {doc.page_count} 页（有效 {doc.valid_page_count} 页，"
                    f"滤除废页/重复页 {doc.filtered_page_count} 页），通道={doc.parse_provider}"
                ),
            )
            await db.commit()

        await publish_case_event(
            case_id,
            "document_parsed",
            {
                "document_id": str(doc_id),
                "page_count": len(page_rows),
                "valid_page_count": valid_count,
                "filtered_page_count": filtered_count,
                "progress": 100,
            },
        )
        return "parsed"

    except Exception as exc:
        err_text = format_exc(exc)
        marked, final_status = await mark_document_failed_if_leased(
            doc_id,
            case_id,
            lease_updated_at,
            err_text,
            integrity_exc=exc if isinstance(exc, StorageIntegrityError) else None,
            screening_id=screening_id,
        )
        if marked:
            await publish_case_event(
                case_id,
                "document_failed",
                {"document_id": str(doc_id), "error": err_text[:200]},
            )
        return final_status


async def _finalize_cancelled(
    doc_id: uuid.UUID, case_id: uuid.UUID, lease_updated_at: datetime
) -> str:
    """Mark ONLY Document.parse_status=cancelled if lease still matches; never touch Case."""
    marked, final_status = await mark_document_cancelled_if_leased(
        doc_id, case_id, lease_updated_at
    )
    if marked:
        await publish_case_event(case_id, "document_cancelled", {"document_id": str(doc_id)})
    return final_status
