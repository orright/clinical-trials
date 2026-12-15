from __future__ import annotations

import re
from dataclasses import dataclass

from app.projects.docx_xml_reader import TableCell, TableRow, normalize_line
from app.schemas.criteria import CriterionType

CHECKBOX_GLYPH_RE = re.compile(r"[□☐☑☒■▪•·]+")
LEADING_INDEX_RE = re.compile(r"^\s*(?:[\(（]?(\d+|[A-Za-z]{1,4}[-_]?\d+)[\)）]?[.、．:：]?\s*)")
PARAGRAPH_ITEM_RE = re.compile(
    r"^\s*(?:(?:[\(（](\d+)[\)）])|(?:(\d+)\s*[.、．\)）]))\s*(.+)$"
)
CLEAN_SEQ_RE = re.compile(r"^[\(（\s]*(.+?)[\)）\.、．:：\s]*$")

PROTOCOL_VERSION_PATTERNS = (
    re.compile(
        r"适用于\s*([Vv]?\d+(?:\.\d+)*(?:[A-Za-z0-9._-]*)?)\s*(?:版本|版)?\s*方案",
        re.IGNORECASE,
    ),
    re.compile(
        r"(?:方案|协议|Protocol)\s*(?:版本号|版本|Version|Ver\.?)\s*[:：]?\s*"
        r"([Vv]?\d+(?:\.\d+)*(?:[A-Za-z0-9._-]*)?)",
        re.IGNORECASE,
    ),
)
FILENAME_PROTOCOL_VERSION_PATTERNS = (
    *PROTOCOL_VERSION_PATTERNS,
    re.compile(
        r"(?:^|[^A-Za-z0-9])([Vv]\d+(?:\.\d+)+(?:[A-Za-z0-9._-]*)?)(?:$|[^A-Za-z0-9])"
    ),
    re.compile(r"(?:^|[^A-Za-z0-9])([Vv]\d+)(?:版本|版|$|[^A-Za-z0-9])"),
)
GENERIC_VERSION_PATTERN = re.compile(
    r"(?:版本号|版本|Version|Ver\.?)\s*[:：]\s*([Vv]?\d+(?:\.\d+)*(?:[A-Za-z0-9._-]*)?)",
    re.IGNORECASE,
)

_INCLUSION_BANNER_RE = re.compile(
    r"(?:入选标准|纳入标准|入组标准|inclusion\s*criteria|^inclusion$)",
    re.IGNORECASE,
)
_EXCLUSION_BANNER_RE = re.compile(
    r"(?:排除标准|exclusion\s*criteria|^exclusion$)",
    re.IGNORECASE,
)
_STOP_BANNER_RE = re.compile(
    r"(?:研究者评估意见|评估意见|审核意见|评估结论|审核结论|入组结论|筛选结论|"
    r"评估人员|审核人员|研究者签名|研究者签字|受试者信息|基本情况|基本信息|investigator)",
    re.IGNORECASE,
)
INSTRUCTION_ROW_RE = re.compile(
    r"^(?:请确认|请核对|请评估|注[:：]|说明[:：]|提示[:：]|填写说明)",
    re.IGNORECASE,
)
_META_LABEL_MAP = {
    "项目名称": "study_name",
    "试验名称": "study_name",
    "方案名称": "study_name",
    "方案编号": "protocol_code",
    "项目编号": "protocol_code",
    "申办者": "sponsor",
    "申办方": "sponsor",
}

_SEQ_HEADERS = {"序号", "编号", "条款编号", "条文编号", "项目编号", "no", "no.", "#", "id"}
_CATEGORY_HEADERS = {"类别", "标准类型", "类型", "分类", "入排类型", "category", "type"}
_CONTENT_HEADERS = {
    "评估内容",
    "标准内容",
    "入排标准",
    "入选标准",
    "排除标准",
    "纳入标准",
    "标准条文",
    "条文内容",
    "核查内容",
    "评估项目",
    "评估标准",
    "标准描述",
    "内容",
    "描述",
    "criteria",
    "criterion",
    "description",
    "content",
}
_RESULT_HEADERS = {
    "审核结果",
    "评估结果",
    "判断结果",
    "核查结果",
    "是否符合",
    "符合情况",
    "结果",
    "result",
    "status",
}
_NOTE_HEADERS = {
    "备注",
    "核查说明",
    "源文档要求",
    "核查提示",
    "证据要求",
    "核查依据",
    "参考来源",
    "说明",
    "提示",
    "remark",
    "remarks",
    "note",
    "notes",
    "comment",
    "comments",
}


@dataclass(slots=True)
class ColumnMapping:
    seq_col: int | None = None
    category_col: int | None = None
    content_col: int | None = None
    result_col: int | None = None
    note_col: int | None = None
    logical_count: int = 0
    seq_idx: int | None = None
    category_idx: int | None = None
    content_idx: int | None = None
    result_idx: int | None = None
    note_idx: int | None = None


def normalize_header_token(text: str) -> str:
    return re.sub(r"[\s:：()（）\[\]【】]+", "", text).lower()


def normalize_version_label(raw: str) -> str:
    cleaned = raw.strip().strip(".-_、，。;；:：()（）[]【】")
    if not cleaned:
        return ""
    if cleaned[0].isdigit():
        cleaned = f"V{cleaned}"
    elif cleaned[0] == "v":
        cleaned = f"V{cleaned[1:]}"
    return cleaned[:64]


def extract_version_from_text(
    text: str, patterns: tuple[re.Pattern[str], ...]
) -> str | None:
    for pattern in patterns:
        match = pattern.search(text)
        if match:
            normalized = normalize_version_label(match.group(1))
            if normalized:
                return normalized
    return None


def detect_section_banner(text: str) -> tuple[str | None, CriterionType | None]:
    compact = normalize_line(text.replace("\n", " "))
    if not compact or len(compact) > 48:
        return None, None
    if INSTRUCTION_ROW_RE.match(compact) or compact.startswith(("符合", "不符合", "是否")):
        return None, None
    if _STOP_BANNER_RE.search(compact):
        return "stop", None
    has_inc = bool(_INCLUSION_BANNER_RE.search(compact))
    has_exc = bool(_EXCLUSION_BANNER_RE.search(compact))
    if has_inc and not has_exc:
        return "section", CriterionType.INCLUSION
    if has_exc and not has_inc:
        return "section", CriterionType.EXCLUSION
    return None, None


def detect_category_cell(text: str) -> CriterionType | None:
    compact = normalize_line(text.replace("\n", " "))
    if not compact or len(compact) > 24:
        return None
    has_inc = bool(_INCLUSION_BANNER_RE.search(compact))
    has_exc = bool(_EXCLUSION_BANNER_RE.search(compact))
    if has_inc and not has_exc:
        return CriterionType.INCLUSION
    if has_exc and not has_inc:
        return CriterionType.EXCLUSION
    if compact in {"入选", "纳入", "入组"}:
        return CriterionType.INCLUSION
    if compact == "排除":
        return CriterionType.EXCLUSION
    return None


def detect_column_header(row: TableRow) -> ColumnMapping | None:
    if len(row.cells) < 2:
        return None
    mapping = ColumnMapping(logical_count=len(row.cells))
    matched_roles = 0
    for idx, cell in enumerate(row.cells):
        token = normalize_header_token(cell.text)
        if not token:
            continue
        if mapping.seq_col is None and token in _SEQ_HEADERS:
            mapping.seq_col, mapping.seq_idx = cell.start_col, idx
            matched_roles += 1
        elif mapping.category_col is None and token in _CATEGORY_HEADERS:
            mapping.category_col, mapping.category_idx = cell.start_col, idx
            matched_roles += 1
        elif mapping.content_col is None and token in _CONTENT_HEADERS:
            mapping.content_col, mapping.content_idx = cell.start_col, idx
            matched_roles += 1
        elif mapping.result_col is None and token in _RESULT_HEADERS:
            mapping.result_col, mapping.result_idx = cell.start_col, idx
            matched_roles += 1
        elif mapping.note_col is None and token in _NOTE_HEADERS:
            mapping.note_col, mapping.note_idx = cell.start_col, idx
            matched_roles += 1

    if mapping.content_col is not None and matched_roles >= 2:
        return mapping
    if mapping.seq_col is not None and mapping.result_col is not None and len(row.cells) >= 3:
        for idx, cell in enumerate(row.cells):
            if idx not in {mapping.seq_idx, mapping.result_idx, mapping.note_idx}:
                mapping.content_col, mapping.content_idx = cell.start_col, idx
                return mapping
    return None


def read_cell_for_role(
    row: TableRow,
    mapping: ColumnMapping,
    grid_col: int | None,
    logical_idx: int | None,
) -> TableCell | None:
    if logical_idx is not None and len(row.cells) == mapping.logical_count:
        return row.cells[logical_idx]
    if grid_col is not None and grid_col in row.grid:
        return row.grid[grid_col]
    return None


def normalize_result_options(raw: str) -> str | None:
    if not raw.strip():
        return None
    parts = [normalize_line(CHECKBOX_GLYPH_RE.sub("", line)) for line in raw.splitlines()]
    cleaned = [p for p in parts if p]
    return "/".join(cleaned) if cleaned else None


def extract_meta_from_row(row: TableRow, meta: dict[str, str]) -> None:
    non_empty = [c.text for c in row.cells if c.text.strip()]
    if len(non_empty) == 2:
        label = normalize_header_token(non_empty[0])
        val = normalize_line(non_empty[1].replace("\n", " "))
        for cn_label, key in _META_LABEL_MAP.items():
            if label == cn_label and val and key not in meta:
                meta[key] = val[:240]
                return
