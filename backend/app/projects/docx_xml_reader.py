from __future__ import annotations

import io
import re
import xml.etree.ElementTree as ET
import zipfile
import zlib
from dataclasses import dataclass
from pathlib import PurePosixPath

MAX_DOCX_SIZE_BYTES = 10 * 1024 * 1024  # 10 MB
MAX_ZIP_ENTRIES = 500
MAX_UNCOMPRESSED_TOTAL_BYTES = 50 * 1024 * 1024  # 50 MB
MAX_SINGLE_XML_BYTES = 10 * 1024 * 1024  # 10 MB

ALLOWED_DOCX_CONTENT_TYPES = {
    "",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "application/octet-stream",
    "application/zip",
    "application/x-zip-compressed",
}

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
W_XMLNS = {"w": W_NS}
W_VAL = f"{{{W_NS}}}val"
W_TAG_P = f"{{{W_NS}}}p"
W_TAG_TBL = f"{{{W_NS}}}tbl"
W_TAG_T = f"{{{W_NS}}}t"
W_TAG_BR = f"{{{W_NS}}}br"
W_TAG_CR = f"{{{W_NS}}}cr"
W_TAG_TAB = f"{{{W_NS}}}tab"

_XXE_DECL_RE = re.compile(rb"<!\s*(?:DOCTYPE|ENTITY)\b", re.IGNORECASE)
_SPACE_RUN_RE = re.compile(r"[ \t\u3000\u00a0]+")


class DocxValidationError(ValueError):
    """Raised when an uploaded DOCX fails file type, size, ZIP, or XML security checks."""


@dataclass(slots=True)
class TableCell:
    start_col: int
    span: int
    text: str
    vmerge: str | None  # None | "restart" | "continue"


@dataclass(slots=True)
class TableRow:
    row_index: int
    cells: list[TableCell]
    grid: dict[int, TableCell]


@dataclass(slots=True)
class DocxDocumentParts:
    body: ET.Element
    header_texts: list[str]
    footer_texts: list[str]


def normalize_line(raw: str) -> str:
    return _SPACE_RUN_RE.sub(" ", raw).strip()


def extract_paragraph_text(p_elem: ET.Element) -> str:
    parts: list[str] = []
    for elem in p_elem.iter():
        if elem.tag == W_TAG_T and elem.text:
            parts.append(elem.text)
        elif elem.tag in (W_TAG_BR, W_TAG_CR):
            parts.append("\n")
        elif elem.tag == W_TAG_TAB:
            parts.append(" ")
    joined = "".join(parts)
    lines = [normalize_line(line) for line in joined.splitlines()]
    return "\n".join(line for line in lines if line)


def extract_cell_text(tc_elem: ET.Element) -> str:
    direct_paras = tc_elem.findall("w:p", W_XMLNS)
    para_elems = direct_paras if direct_paras else tc_elem.findall(".//w:p", W_XMLNS)
    lines = [txt for p in para_elems if (txt := extract_paragraph_text(p))]
    return "\n".join(lines)


def extract_table_rows(tbl_elem: ET.Element) -> list[TableRow]:
    rows: list[TableRow] = []
    active_vmerge: dict[int, TableCell] = {}

    for row_idx, tr_elem in enumerate(tbl_elem.findall("w:tr", W_XMLNS)):
        cells: list[TableCell] = []
        grid: dict[int, TableCell] = {}
        col_cursor = 0

        for tc_elem in tr_elem.findall("w:tc", W_XMLNS):
            tc_pr = tc_elem.find("w:tcPr", W_XMLNS)
            span = 1
            vmerge: str | None = None
            if tc_pr is not None:
                grid_span = tc_pr.find("w:gridSpan", W_XMLNS)
                if grid_span is not None:
                    try:
                        span = max(1, int(grid_span.attrib.get(W_VAL, "1")))
                    except ValueError:
                        span = 1
                vmerge_el = tc_pr.find("w:vMerge", W_XMLNS)
                if vmerge_el is not None:
                    vmerge = vmerge_el.attrib.get(W_VAL, "continue") or "continue"

            text = extract_cell_text(tc_elem)
            cell = TableCell(start_col=col_cursor, span=span, text=text, vmerge=vmerge)
            cells.append(cell)

            for col in range(col_cursor, col_cursor + span):
                if vmerge == "continue" and not text and col in active_vmerge:
                    inherited = active_vmerge[col]
                    grid[col] = TableCell(
                        start_col=col_cursor,
                        span=span,
                        text=inherited.text,
                        vmerge="continue",
                    )
                else:
                    grid[col] = cell
                    if vmerge == "restart":
                        active_vmerge[col] = cell
                    elif vmerge is None:
                        active_vmerge.pop(col, None)
            col_cursor += span

        rows.append(TableRow(row_index=row_idx, cells=cells, grid=grid))
    return rows


def _parse_xml_safe(xml_bytes: bytes, entry_name: str) -> ET.Element:
    if len(xml_bytes) > MAX_SINGLE_XML_BYTES:
        raise DocxValidationError(f"DOCX 内部 XML 体积超出安全限制（{entry_name}）")
    if _XXE_DECL_RE.search(xml_bytes):
        raise DocxValidationError(f"检测到不安全的 XML 实体声明（{entry_name}），已拒绝解析")
    try:
        return ET.fromstring(xml_bytes)
    except ET.ParseError as exc:
        raise DocxValidationError(f"DOCX 内部 XML 结构损坏（{entry_name}）") from exc


def validate_docx_upload(
    data: bytes,
    *,
    filename: str | None = None,
    content_type: str | None = None,
) -> None:
    if filename:
        lower_name = filename.strip().lower()
        if lower_name.endswith(".doc"):
            raise DocxValidationError(
                "暂不支持旧版 .doc 格式，请在 Word 或 WPS 中另存为 .docx 后重新上传"
            )
        if not lower_name.endswith(".docx"):
            raise DocxValidationError("仅支持 .docx 格式的 Word 文档")

    if content_type is not None:
        normalized_mime = content_type.split(";", 1)[0].strip().lower()
        if normalized_mime not in ALLOWED_DOCX_CONTENT_TYPES:
            raise DocxValidationError(f"不支持的文件类型（{normalized_mime}），请上传 .docx 文档")

    if not data:
        raise DocxValidationError("上传的 Word 文件为空")
    if len(data) > MAX_DOCX_SIZE_BYTES:
        raise DocxValidationError(
            f"Word 文件超过大小上限（上限 {MAX_DOCX_SIZE_BYTES // (1024 * 1024)} MB）"
        )
    if not data.startswith(b"PK\x03\x04"):
        raise DocxValidationError("文件魔数校验失败，不是有效的 .docx 文档")


def load_safe_docx_parts(
    data: bytes,
    *,
    filename: str | None = None,
    content_type: str | None = None,
) -> DocxDocumentParts:
    validate_docx_upload(data, filename=filename, content_type=content_type)
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except (zipfile.BadZipFile, zlib.error, RuntimeError) as exc:
        raise DocxValidationError("DOCX 文件已损坏或非标准压缩格式，无法解析") from exc

    with zf:
        infos = zf.infolist()
        if len(infos) > MAX_ZIP_ENTRIES:
            raise DocxValidationError("DOCX 压缩包内文件数量超出安全上限，已拒绝解析")

        total_uncompressed = 0
        names: set[str] = set()
        for info in infos:
            posix = PurePosixPath(info.filename)
            if posix.is_absolute() or ".." in posix.parts:
                raise DocxValidationError("DOCX 压缩包包含非法路径，已拒绝解析")
            total_uncompressed += info.file_size
            if total_uncompressed > MAX_UNCOMPRESSED_TOTAL_BYTES:
                raise DocxValidationError("DOCX 解压后体积超出安全上限，已拒绝解析")
            if info.filename.lower().endswith(".xml") and info.file_size > MAX_SINGLE_XML_BYTES:
                raise DocxValidationError("DOCX 内部 XML 文件超过大小上限，已拒绝解析")
            names.add(info.filename)

        if "word/document.xml" not in names or "[Content_Types].xml" not in names:
            raise DocxValidationError("无效的 DOCX 文档（缺少 word/document.xml 正文结构）")

        try:
            doc_root = _parse_xml_safe(zf.read("word/document.xml"), "word/document.xml")
            header_texts: list[str] = []
            footer_texts: list[str] = []
            for entry in sorted(names):
                if re.fullmatch(r"word/header\d*\.xml", entry):
                    root = _parse_xml_safe(zf.read(entry), entry)
                    txt = "\n".join(
                        t
                        for p in root.findall(".//w:p", W_XMLNS)
                        if (t := extract_paragraph_text(p))
                    )
                    if txt:
                        header_texts.append(txt)
                elif re.fullmatch(r"word/footer\d*\.xml", entry):
                    root = _parse_xml_safe(zf.read(entry), entry)
                    txt = "\n".join(
                        t
                        for p in root.findall(".//w:p", W_XMLNS)
                        if (t := extract_paragraph_text(p))
                    )
                    if txt:
                        footer_texts.append(txt)
        except (zipfile.BadZipFile, zlib.error, RuntimeError) as exc:
            raise DocxValidationError("DOCX 压缩内容损坏或受密码保护，无法读取") from exc

    body = doc_root.find("w:body", W_XMLNS)
    if body is None:
        raise DocxValidationError("DOCX 文档缺少正文主体（w:body）")
    return DocxDocumentParts(body=body, header_texts=header_texts, footer_texts=footer_texts)
