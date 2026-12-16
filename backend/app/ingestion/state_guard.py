import uuid
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.cases.models import (
    CaseDocument,
    CaseWorkflowStatus,
    DocumentParseStatus,
    ScreeningCase,
)
from app.core.database import AsyncSessionLocal
from app.projects.models import Study
from app.worker_recovery import next_monotonic_utc


@dataclass(slots=True)
class DocumentParseLease:
    case_id: uuid.UUID
    storage_key: str
    detected_extension: str
    filename: str
    strict_pii: bool
    lease_updated_at: datetime


async def is_case_deleting(db: AsyncSession, case_id: uuid.UUID) -> bool:
    status_val = (
        await db.execute(select(ScreeningCase.workflow_status).where(ScreeningCase.id == case_id))
    ).scalar_one_or_none()
    return status_val is None or status_val == CaseWorkflowStatus.DELETING.value


async def claim_document_for_parsing(
    doc_id: uuid.UUID,
    *,
    expected_updated_at: datetime | None = None,
) -> tuple[str | None, DocumentParseLease | None]:
    """Lock CaseDocument, verify parse_status=='parsing' (+ generation), and refresh updated_at."""
    async with AsyncSessionLocal() as db:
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
        case = await db.get(ScreeningCase, doc.case_id)
        if case is None or case.workflow_status == CaseWorkflowStatus.DELETING.value:
            return "deleting", None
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
            detected_extension=doc.detected_extension,
            filename=doc.original_filename,
            strict_pii=strict_pii,
            lease_updated_at=lease_updated_at,
        )


async def mark_document_failed_if_leased(
    doc_id: uuid.UUID,
    case_id: uuid.UUID,
    lease_updated_at: datetime,
    err_text: str,
) -> tuple[bool, str]:
    """Transition doc to FAILED only if this worker's lease_updated_at is still active."""
    async with AsyncSessionLocal() as db:
        if await is_case_deleting(db, case_id):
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
    """Transition doc to CANCELLED only if this worker's lease_updated_at is still active."""
    async with AsyncSessionLocal() as db:
        if await is_case_deleting(db, case_id):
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
