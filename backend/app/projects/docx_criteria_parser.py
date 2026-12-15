from __future__ import annotations

import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from typing import Any

from app.projects.docx_criteria_rules import (
    CLEAN_SEQ_RE,
    FILENAME_PROTOCOL_VERSION_PATTERNS,
    GENERIC_VERSION_PATTERN,
    INSTRUCTION_ROW_RE,
    LEADING_INDEX_RE,
    PARAGRAPH_ITEM_RE,
    PROTOCOL_VERSION_PATTERNS,
    ColumnMapping,
    detect_category_cell,
    detect_column_header,
    detect_section_banner,
    extract_meta_from_row,
    extract_version_from_text,
    normalize_result_options,
    read_cell_for_role,
)
from app.projects.docx_xml_reader import (
    W_TAG_P,
    W_TAG_TBL,
    DocxValidationError,
    TableRow,
    extract_paragraph_text,
    extract_table_rows,
    load_safe_docx_parts,
    normalize_line,
)
from app.schemas.criteria import (
    CriterionDefinition,
    CriterionType,
    ImportedCriteriaBundle,
    clean_criterion_text,
    infer_evidence_policy,
)

__all__ = [
    "DocxParseError",
    "DocxParseSummary",
    "DocxValidationError",
    "ParsedDocxCriteria",
    "parse_enrollment_criteria_docx",
]


class DocxParseError(ValueError):
    """Raised when a structurally valid DOCX contains no recognizable enrollment criteria."""


@dataclass(slots=True)
class DocxParseSummary:
    inclusion_count: int
    exclusion_count: int
    total_count: int
    table_count: int
    skipped_rows: int
    warning_count: int


@dataclass(slots=True)
class ParsedDocxCriteria:
    detected_version_label: str | None
    version_source: str | None
    form_title: str | None
    document_meta: dict[str, str]
    bundle: ImportedCriteriaBundle
    warnings: list[str]
    summary: DocxParseSummary
    assessment_table_payload: dict[str, Any]


@dataclass
class _ParseState:
    active_section: CriterionType | None = None
    inclusions: list[CriterionDefinition] = field(default_factory=list)
    exclusions: list[CriterionDefinition] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    document_meta: dict[str, str] = field(default_factory=dict)
    skipped_rows: int = 0
    seen_codes: set[str] = field(default_factory=set)
    last_item_by_section: dict[CriterionType, CriterionDefinition] = field(default_factory=dict)


def _register_criterion(
    state: _ParseState,
    criterion_type: CriterionType,
    raw_seq: str,
    raw_content: str,
    raw_result: str,
    raw_note: str,
    row_hint: str,
) -> None:
    prefix = "INC" if criterion_type == CriterionType.INCLUSION else "EXC"
    target_list = (
        state.inclusions if criterion_type == CriterionType.INCLUSION else state.exclusions
    )
    sort_order = len(target_list) + 1
    cleaned_text = clean_criterion_text(raw_content)
    if not cleaned_text:
        return

    seq_match = CLEAN_SEQ_RE.match(raw_seq.strip())
    seq_token = seq_match.group(1) if seq_match else ""
    if not seq_token:
        seq_token = str(sort_order)
        state.warnings.append(f"{row_hint} 缺少序号，已自动编号为 {prefix}-{seq_token}")

    upper_seq = seq_token.upper()
    code = (
        upper_seq.replace("_", "-")
        if upper_seq.startswith((f"{prefix}-", f"{prefix}_"))
        else f"{prefix}-{seq_token}"
    )
    if len(code) > 32:
        code = f"{prefix}-{sort_order}"
        state.warnings.append(f"{row_hint} 原始序号过长，已规范化为 {code}")

    if code in state.seen_codes:
        dedup_idx = sort_order
        while f"{prefix}-{dedup_idx}" in state.seen_codes:
            dedup_idx += 1
        old_code = code
        code = f"{prefix}-{dedup_idx}"
        state.warnings.append(f"{row_hint} 序号 {old_code} 重复，已自动调整为 {code}")

    state.seen_codes.add(code)
    policy = infer_evidence_policy(criterion_type, cleaned_text)
    metadata: dict[str, Any] = {
        "source_seq": seq_token,
        "template_result_options": normalize_result_options(raw_result),
    }
    cleaned_note = clean_criterion_text(raw_note) if raw_note.strip() else ""
    if cleaned_note:
        metadata["note"] = cleaned_note

    item = CriterionDefinition(
        code=code,
        criterion_type=criterion_type,
        sort_order=sort_order,
        text=cleaned_text,
        evidence_policy=policy,
        metadata=metadata,
    )
    target_list.append(item)
    state.last_item_by_section[criterion_type] = item


def _handle_single_cell_row(
    row: TableRow,
    banner_text: str,
    table_num: int,
    mapping: ColumnMapping | None,
    state: _ParseState,
) -> ColumnMapping | None:
    kind, sec_type = detect_section_banner(banner_text)
    if kind == "section" and sec_type is not None:
        state.active_section = sec_type
        state.last_item_by_section.pop(sec_type, None)
        return mapping
    if kind == "stop":
        state.active_section = None
        return None
    if state.active_section is None or INSTRUCTION_ROW_RE.match(normalize_line(banner_text)):
        state.skipped_rows += 1
        return mapping
    if mapping is not None and mapping.content_col is not None:
        content_cell = read_cell_for_role(row, mapping, mapping.content_col, mapping.content_idx)
        if content_cell is not None and content_cell.text.strip():
            prev = state.last_item_by_section.get(state.active_section)
            if prev is not None and len(row.cells) > 1:
                prev.text = clean_criterion_text(f"{prev.text}\n{content_cell.text}")
                prev.evidence_policy = infer_evidence_policy(prev.criterion_type, prev.text)
                state.warnings.append(
                    f"表格 {table_num} 第 {row.row_index + 1} 行无序号，"
                    f"已作为续行合并至 {prev.code}"
                )
                return mapping
    snippet = normalize_line(banner_text)[:36]
    state.warnings.append(
        f"表格 {table_num} 第 {row.row_index + 1} 行未识别为标准条目，已跳过：{snippet}"
    )
    state.skipped_rows += 1
    return mapping


def _parse_table(tbl_elem: ET.Element, table_num: int, state: _ParseState) -> None:
    rows = extract_table_rows(tbl_elem)
    mapping: ColumnMapping | None = None

    for row in rows:
        non_empty = [c for c in row.cells if c.text.strip()]
        if not non_empty:
            state.skipped_rows += 1
            continue
        if len(non_empty) == 1:
            banner_kind, _ = detect_section_banner(non_empty[0].text)
            if (
                banner_kind is not None
                or len(row.cells) == 1
                or mapping is None
                or INSTRUCTION_ROW_RE.match(normalize_line(non_empty[0].text))
            ):
                mapping = _handle_single_cell_row(
                    row, non_empty[0].text, table_num, mapping, state
                )
                continue

        if detected := detect_column_header(row):
            mapping = detected
            state.skipped_rows += 1
            continue

        if state.active_section is None and (mapping is None or mapping.category_col is None):
            extract_meta_from_row(row, state.document_meta)
            state.skipped_rows += 1
            continue

        row_section = state.active_section
        if mapping is not None and mapping.category_col is not None:
            cat_cell = read_cell_for_role(row, mapping, mapping.category_col, mapping.category_idx)
            if (
                cat_cell is not None
                and cat_cell.text.strip()
                and (cat_type := detect_category_cell(cat_cell.text))
            ):
                row_section = cat_type
                state.active_section = cat_type

        if row_section is None:
            state.skipped_rows += 1
            continue

        if mapping is None:
            if len(row.cells) >= 2 and LEADING_INDEX_RE.match(row.cells[0].text.strip()):
                mapping = ColumnMapping(
                    seq_col=row.cells[0].start_col,
                    content_col=row.cells[1].start_col,
                    result_col=row.cells[2].start_col if len(row.cells) >= 3 else None,
                    note_col=row.cells[3].start_col if len(row.cells) >= 4 else None,
                    logical_count=len(row.cells),
                    seq_idx=0,
                    content_idx=1,
                    result_idx=2 if len(row.cells) >= 3 else None,
                    note_idx=3 if len(row.cells) >= 4 else None,
                )
            else:
                snippet = normalize_line(" | ".join(c.text for c in non_empty))[:40]
                state.warnings.append(
                    f"表格 {table_num} 第 {row.row_index + 1} 行缺少表头且结构未识别，"
                    f"已跳过：{snippet}"
                )
                state.skipped_rows += 1
                continue

        seq_cell = read_cell_for_role(row, mapping, mapping.seq_col, mapping.seq_idx)
        content_cell = read_cell_for_role(row, mapping, mapping.content_col, mapping.content_idx)
        result_cell = read_cell_for_role(row, mapping, mapping.result_col, mapping.result_idx)
        note_cell = read_cell_for_role(row, mapping, mapping.note_col, mapping.note_idx)

        raw_seq = seq_cell.text.strip() if seq_cell is not None else ""
        raw_content = content_cell.text.strip() if content_cell is not None else ""
        raw_result = result_cell.text.strip() if result_cell is not None else ""
        raw_note = note_cell.text.strip() if note_cell is not None else ""

        if not raw_content:
            if raw_seq:
                state.warnings.append(
                    f"表格 {table_num} 第 {row.row_index + 1} 行（序号 {raw_seq}）"
                    "评估内容为空，已跳过"
                )
            state.skipped_rows += 1
            continue

        if (
            seq_cell is not None
            and seq_cell.vmerge == "continue"
            and row_section in state.last_item_by_section
        ):
            prev = state.last_item_by_section[row_section]
            if content_cell is not None and content_cell.vmerge != "continue":
                prev.text = clean_criterion_text(f"{prev.text}\n{raw_content}")
                prev.evidence_policy = infer_evidence_policy(prev.criterion_type, prev.text)
                state.warnings.append(
                    f"表格 {table_num} 第 {row.row_index + 1} 行为合并续行，已合并至 {prev.code}"
                )
            continue

        _register_criterion(
            state,
            row_section,
            raw_seq=raw_seq,
            raw_content=raw_content,
            raw_result=raw_result,
            raw_note=raw_note,
            row_hint=f"表格 {table_num} 第 {row.row_index + 1} 行",
        )


def _parse_paragraphs_fallback(body_paragraphs: list[str], state: _ParseState) -> None:
    current_section: CriterionType | None = None
    for idx, text in enumerate(body_paragraphs, start=1):
        kind, sec_type = detect_section_banner(text)
        if kind == "section" and sec_type is not None:
            current_section = sec_type
            continue
        if kind == "stop":
            current_section = None
            continue
        if current_section is None or INSTRUCTION_ROW_RE.match(text):
            continue
        if match := PARAGRAPH_ITEM_RE.match(text):
            _register_criterion(
                state,
                current_section,
                raw_seq=match.group(1) or match.group(2) or "",
                raw_content=match.group(3),
                raw_result="",
                raw_note="",
                row_hint=f"正文第 {idx} 段",
            )


def _resolve_version_label(
    *,
    filename: str | None,
    body_text: str,
    header_texts: list[str],
    footer_texts: list[str],
    document_meta: dict[str, str],
) -> tuple[str | None, str | None]:
    header_blob = "\n".join(header_texts)
    footer_blob = "\n".join(footer_texts)

    tpl_ver = extract_version_from_text(
        footer_blob, (GENERIC_VERSION_PATTERN,)
    ) or extract_version_from_text(header_blob, (GENERIC_VERSION_PATTERN,))
    if tpl_ver:
        document_meta["template_version"] = tpl_ver

    if body_ver := extract_version_from_text(body_text, PROTOCOL_VERSION_PATTERNS):
        return body_ver, "body"
    if header_ver := extract_version_from_text(header_blob, PROTOCOL_VERSION_PATTERNS):
        return header_ver, "header"

    if filename:
        stem = filename.rsplit("/", 1)[-1].rsplit("\\", 1)[-1]
        if stem.lower().endswith(".docx"):
            stem = stem[:-5]
        if fn_ver := extract_version_from_text(stem, FILENAME_PROTOCOL_VERSION_PATTERNS):
            return fn_ver, "filename"

    if generic_body := extract_version_from_text(body_text, (GENERIC_VERSION_PATTERN,)):
        return generic_body, "body"
    if generic_header := extract_version_from_text(header_blob, (GENERIC_VERSION_PATTERN,)):
        return generic_header, "header"
    if tpl_ver:
        return tpl_ver, "footer"
    return None, None


def _build_assessment_table_payload(bundle: ImportedCriteriaBundle) -> dict[str, Any]:
    def _serialize(items: list[CriterionDefinition]) -> list[dict[str, Any]]:
        return [
            {
                "序号": str(item.metadata.get("source_seq") or item.sort_order),
                "评估内容": item.text,
                "审核结果": item.metadata.get("template_result_options"),
                "备注": item.metadata.get("note"),
            }
            for item in items
        ]

    return {
        "入选标准评估": _serialize(bundle.inclusion_criteria),
        "排除标准评估": _serialize(bundle.exclusion_criteria),
    }


def parse_enrollment_criteria_docx(
    data: bytes,
    *,
    filename: str | None = None,
    content_type: str | None = None,
) -> ParsedDocxCriteria:
    """Safely validate and parse a clinical trial enrollment screening Word (.docx) document."""
    parts = load_safe_docx_parts(data, filename=filename, content_type=content_type)
    state = _ParseState()
    body_paragraphs: list[str] = []
    form_title: str | None = None
    table_count = 0

    for child in parts.body:
        if child.tag == W_TAG_P:
            para_text = extract_paragraph_text(child)
            if not para_text:
                continue
            body_paragraphs.append(para_text)
            if form_title is None and len(para_text) <= 80:
                form_title = para_text
            kind, sec_type = detect_section_banner(para_text)
            if kind == "section" and sec_type is not None:
                state.active_section = sec_type
            elif kind == "stop":
                state.active_section = None
        elif child.tag == W_TAG_TBL:
            table_count += 1
            _parse_table(child, table_count, state)

    if not state.inclusions and not state.exclusions and body_paragraphs:
        _parse_paragraphs_fallback(body_paragraphs, state)

    if not state.inclusions and not state.exclusions:
        raise DocxParseError(
            "未在 Word 文档中识别到有效的入选标准或排除标准条目，"
            "请确认文档包含「入选标准/纳入标准」或「排除标准」分段表格或编号列表"
        )

    if not state.inclusions:
        state.warnings.append("未识别到入选标准条目，请核对文档中是否包含「入选标准/纳入标准」分段")
    if not state.exclusions:
        state.warnings.append("未识别到排除标准条目，请核对文档中是否包含「排除标准」分段")

    if form_title is None and parts.header_texts:
        first_header = parts.header_texts[0].splitlines()[0].strip()
        if first_header:
            form_title = first_header[:120]

    body_text_for_version = "\n".join([*body_paragraphs[:10], *state.document_meta.values()])
    detected_version, version_source = _resolve_version_label(
        filename=filename,
        body_text=body_text_for_version,
        header_texts=parts.header_texts,
        footer_texts=parts.footer_texts,
        document_meta=state.document_meta,
    )
    if detected_version is None:
        state.warnings.append("未能自动识别方案版本号，请在导入前手动填写版本号（如 V2.1）")

    bundle = ImportedCriteriaBundle(
        inclusion_criteria=state.inclusions,
        exclusion_criteria=state.exclusions,
    )
    summary = DocxParseSummary(
        inclusion_count=len(bundle.inclusion_criteria),
        exclusion_count=len(bundle.exclusion_criteria),
        total_count=len(bundle.all_criteria),
        table_count=table_count,
        skipped_rows=state.skipped_rows,
        warning_count=len(state.warnings),
    )

    return ParsedDocxCriteria(
        detected_version_label=detected_version,
        version_source=version_source,
        form_title=form_title,
        document_meta=state.document_meta,
        bundle=bundle,
        warnings=state.warnings,
        summary=summary,
        assessment_table_payload=_build_assessment_table_payload(bundle),
    )
