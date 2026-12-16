import uuid
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.service import record_audit_event
from app.cases.models import (
    CaseDocument,
    CaseWorkflowStatus,
    DocumentParseStatus,
    ScreeningCase,
)
from app.core.database import AsyncSessionLocal
from app.ingestion.storage import StorageIntegrityError
from app.projects.models import Study
from app.worker_recovery import next_monotonic_utc


@dataclass(slots=True)
class DocumentParseLease:
    case_id: uuid.UUID
    storage_key: str
    expected_sha256: str | None
    detected_extension: str
    filename: str
    screening_id: str
    strict_pii: bool
    lease_updated_at: datetime


async def is_case_deleting(db: AsyncSession, case_id: uuid.UUID) -> bool:
    row = (
        await db.execute(
            select(ScreeningCase.workflow_status, ScreeningCase.deleted_at).where(
                ScreeningCase.id == case_id
            )
        )
    ).one_or_none()
    if row is None:
        return True
    return row[0] == CaseWorkflowStatus.DELETING.value or row[1] is not None


async def claim_document_for_parsing(
    doc_id: uuid.UUID,
    *,
    expected_updated_at: datetime | None = None,
) -> tuple[str | None, DocumentParseLease | None]:
    """Lock ScreeningCase then CaseDocument (global lock order), verify lease, refresh timestamp."""
    async with AsyncSessionLocal() as db:
        doc_case_id = (
            await db.execute(select(CaseDocument.case_id).where(CaseDocument.id == doc_id))
        ).scalar_one_or_none()
        if doc_case_id is None:
            return "missing", None

        # Lock parent ScreeningCase BEFORE child CaseDocument (matches DELETE /cases/{id})
        case = (
            await db.execute(
                select(ScreeningCase).where(ScreeningCase.id == doc_case_id).with_for_update()
            )
        ).scalar_one_or_none()
        if (
            case is None
            or case.workflow_status == CaseWorkflowStatus.DELETING.value
            or case.deleted_at is not None
        ):
            return "deleting", None

        doc = (
            await db.execute(
                select(CaseDocument).where(CaseDocument.id == doc_id).with_for_update()
            )
        ).scalar_one_or_none()
        if doc is None or not doc.storage_key:
            return "missing", None
        if doc.parse_status != DocumentParseStatus.PARSING.value:
            return f"skipped:{doc.parse_status}", None
        if expected_updated_at is not None and doc.updated_at != expected_updated_at:
            return "skipped:stale_generation", None

        study = await db.get(Study, doc.study_id)
        strict_pii = study.strict_pii_redaction if study is not None else True

        lease_updated_at = next_monotonic_utc(doc.updated_at)
        doc.parse_status = DocumentParseStatus.PARSING.value
        doc.error_message = ""
        doc.updated_at = lease_updated_at
        await db.commit()

        return None, DocumentParseLease(
            case_id=doc.case_id,
            storage_key=doc.storage_key,
            expected_sha256=doc.sha256_hash or None,
            detected_extension=doc.detected_extension,
            filename=doc.original_filename,
            screening_id=case.screening_id,
            strict_pii=strict_pii,
            lease_updated_at=lease_updated_at,
        )


async def mark_document_failed_if_leased(
    doc_id: uuid.UUID,
    case_id: uuid.UUID,
    lease_updated_at: datetime,
    err_text: str,
    *,
    integrity_exc: StorageIntegrityError | None = None,
    screening_id: str = "",
) -> tuple[bool, str]:
    """Transition doc to FAILED only if parent case is active and worker lease matches."""
    async with AsyncSessionLocal() as db:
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
            return False, "deleting"

        doc = (
            await db.execute(
                select(CaseDocument).where(CaseDocument.id == doc_id).with_for_update()
            )
        ).scalar_one_or_none()
        if doc is None:
            return False, "missing"
        if (
            doc.parse_status != DocumentParseStatus.PARSING.value
            or doc.updated_at != lease_updated_at
        ):
            return False, f"skipped:{doc.parse_status}"

        if integrity_exc is not None:
            label_screening = screening_id or case.screening_id
            await record_audit_event(
                db,
                tenant_id=doc.tenant_id,
                study_id=doc.study_id,
                site_id=doc.site_id,
                actor_user_id=doc.uploaded_by,
                actor_name="系统解析引擎",
                actor_role="自动摄取",
                action_code="DOCUMENT_INTEGRITY_FAILED",
                action_label="文档对象完整性校验失败",
                target_label=f"{label_screening} · doc:{str(doc.id)[:8]}",
                detail=f"阶段=ingestion_read，{err_text[:200]}",
            )

        doc.parse_status = DocumentParseStatus.FAILED.value
        doc.error_message = err_text[:500]
        doc.updated_at = next_monotonic_utc(doc.updated_at)
        await db.commit()
        return True, "failed"


async def mark_document_cancelled_if_leased(
    doc_id: uuid.UUID,
    case_id: uuid.UUID,
    lease_updated_at: datetime,
) -> tuple[bool, str]:
    """Transition doc to CANCELLED only if parent case is active and worker lease matches."""
    async with AsyncSessionLocal() as db:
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
            return False, "deleting"

        doc = (
            await db.execute(
                select(CaseDocument).where(CaseDocument.id == doc_id).with_for_update()
            )
        ).scalar_one_or_none()
        if doc is None:
            return False, "missing"
        if (
            doc.parse_status != DocumentParseStatus.PARSING.value
            or doc.updated_at != lease_updated_at
        ):
            return False, f"skipped:{doc.parse_status}"

        doc.parse_status = DocumentParseStatus.CANCELLED.value
        doc.updated_at = next_monotonic_utc(doc.updated_at)
        await db.commit()
        return True, "cancelled"
