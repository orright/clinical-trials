from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import AuthContext, ensure_study_access, get_auth_context
from app.core.database import get_db
from app.projects.criteria_router import persist_imported_criteria_version
from app.projects.docx_criteria_parser import (
    DocxParseError,
    DocxValidationError,
    ParsedDocxCriteria,
    parse_enrollment_criteria_docx,
)
from app.projects.docx_xml_reader import MAX_DOCX_SIZE_BYTES
from app.projects.models import StudyRole
from app.projects.schemas import (
    CriteriaDocxParseOut,
    CriteriaVersionOut,
    DocxParseSummaryOut,
    ParsedCriterionPreviewOut,
)

router = APIRouter(prefix="/studies", tags=["criteria"])

_MANAGE_ROLES = {StudyRole.ADMIN, StudyRole.PM}


async def _read_and_parse_docx(file: UploadFile) -> tuple[str, ParsedDocxCriteria]:
    filename = (file.filename or "criteria.docx").strip() or "criteria.docx"
    raw_bytes = await file.read(MAX_DOCX_SIZE_BYTES + 1)
    try:
        parsed = parse_enrollment_criteria_docx(
            raw_bytes,
            filename=filename,
            content_type=file.content_type,
        )
    except (DocxValidationError, DocxParseError) as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc
    return filename, parsed


@router.post(
    "/{study_id}/criteria-versions/parse-docx",
    response_model=CriteriaDocxParseOut,
)
async def parse_criteria_docx(
    study_id: uuid.UUID,
    file: UploadFile = File(...),
    auth: AuthContext = Depends(get_auth_context),
    db: AsyncSession = Depends(get_db),
) -> CriteriaDocxParseOut:
    await ensure_study_access(
        db, auth, study_id, allowed_roles=_MANAGE_ROLES, require_study_wide=True
    )
    filename, parsed = await _read_and_parse_docx(file)

    criteria_preview = [
        ParsedCriterionPreviewOut(
            code=item.code,
            criterion_type=item.criterion_type.value,
            sort_order=item.sort_order,
            text=item.text,
            evidence_policy=item.evidence_policy.value,
            note=(
                str(item.metadata["note"])
                if isinstance(item.metadata.get("note"), str) and item.metadata["note"]
                else None
            ),
            metadata=dict(item.metadata),
        )
        for item in parsed.bundle.all_criteria
    ]

    return CriteriaDocxParseOut(
        filename=filename,
        detected_version_label=parsed.detected_version_label,
        version_source=parsed.version_source,
        form_title=parsed.form_title,
        document_meta=dict(parsed.document_meta),
        summary=DocxParseSummaryOut(
            inclusion_count=parsed.summary.inclusion_count,
            exclusion_count=parsed.summary.exclusion_count,
            total_count=parsed.summary.total_count,
            table_count=parsed.summary.table_count,
            skipped_rows=parsed.summary.skipped_rows,
            warning_count=parsed.summary.warning_count,
        ),
        warnings=list(parsed.warnings),
        criteria=criteria_preview,
        payload=parsed.assessment_table_payload,
    )


@router.post(
    "/{study_id}/criteria-versions/import-docx",
    response_model=CriteriaVersionOut,
    status_code=status.HTTP_201_CREATED,
)
async def import_criteria_docx(
    study_id: uuid.UUID,
    file: UploadFile = File(...),
    version_label: str | None = Form(default=None),
    auto_publish: bool = Form(default=False),
    auth: AuthContext = Depends(get_auth_context),
    db: AsyncSession = Depends(get_db),
) -> CriteriaVersionOut:
    study = await ensure_study_access(
        db, auth, study_id, allowed_roles=_MANAGE_ROLES, require_study_wide=True
    )
    filename, parsed = await _read_and_parse_docx(file)

    effective_label = (version_label or "").strip() or (parsed.detected_version_label or "").strip()
    if not effective_label:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="未能从 Word 文档自动识别方案版本号，请手动填写 version_label（如 V2.1）",
        )
    if len(effective_label) > 64:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="标准版本号长度不能超过 64 个字符",
        )

    return await persist_imported_criteria_version(
        db,
        auth=auth,
        study=study,
        version_label=effective_label,
        bundle=parsed.bundle,
        auto_publish=auto_publish,
        action_code=(
            "CRITERIA_VERSION_PUBLISHED" if auto_publish else "CRITERIA_DOCX_IMPORTED"
        ),
        action_label="导入 Word 并发布入排标准" if auto_publish else "导入 Word 入组审核表",
        detail=(
            f"从 Word 文档《{filename}》导入 "
            f"{parsed.summary.inclusion_count} 条入选标准与 "
            f"{parsed.summary.exclusion_count} 条排除标准"
        ),
    )
