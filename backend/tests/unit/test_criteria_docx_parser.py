from __future__ import annotations

import io
import zipfile
from xml.sax.saxutils import escape

import docx
import pytest

from app.projects.docx_criteria_parser import (
    DocxParseError,
    DocxValidationError,
    parse_enrollment_criteria_docx,
)
from app.projects.docx_xml_reader import MAX_DOCX_SIZE_BYTES, MAX_ZIP_ENTRIES
from app.schemas.criteria import CriterionType, EvidencePolicy, parse_assessment_table_json

_W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_CONTENT_TYPES_XML = (
    '<?xml version="1.0" encoding="UTF-8"?>'
    '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
    '<Default Extension="xml" ContentType="application/xml"/>'
    "</Types>"
)


def _cell_xml(
    text: str,
    *,
    colspan: int = 1,
    vmerge: str | None = None,
    with_checkbox_sym: bool = False,
) -> str:
    tc_pr_parts: list[str] = []
    if colspan > 1:
        tc_pr_parts.append(f'<w:gridSpan w:val="{colspan}"/>')
    if vmerge == "restart":
        tc_pr_parts.append('<w:vMerge w:val="restart"/>')
    elif vmerge == "continue":
        tc_pr_parts.append("<w:vMerge/>")
    tc_pr = f"<w:tcPr>{''.join(tc_pr_parts)}</w:tcPr>" if tc_pr_parts else ""

    lines = text.split("\n") if text else [""]
    paras: list[str] = []
    for line in lines:
        sym = '<w:sym w:font="Wingdings 2" w:char="00A3"/>' if with_checkbox_sym and line else ""
        run = f"<w:r>{sym}<w:t>{escape(line)}</w:t></w:r>" if line else ""
        paras.append(f"<w:p>{run}</w:p>")
    return f"<w:tc>{tc_pr}{''.join(paras)}</w:tc>"


def _build_raw_docx(
    body_xml: str,
    *,
    header_xml: str | None = None,
    footer_xml: str | None = None,
    extra_entries: dict[str, bytes] | None = None,
) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", _CONTENT_TYPES_XML)
        zf.writestr(
            "word/document.xml",
            f'<?xml version="1.0" encoding="UTF-8"?>'
            f'<w:document xmlns:w="{_W_NS}"><w:body>{body_xml}</w:body></w:document>',
        )
        if header_xml is not None:
            zf.writestr(
                "word/header1.xml",
                f'<?xml version="1.0" encoding="UTF-8"?>'
                f'<w:hdr xmlns:w="{_W_NS}">{header_xml}</w:hdr>',
            )
        if footer_xml is not None:
            zf.writestr(
                "word/footer1.xml",
                f'<?xml version="1.0" encoding="UTF-8"?>'
                f'<w:ftr xmlns:w="{_W_NS}">{footer_xml}</w:ftr>',
            )
        if extra_entries:
            for name, content in extra_entries.items():
                zf.writestr(name, content)
    return buf.getvalue()


def build_synthetic_single_table_docx() -> bytes:
    """Synthetic merged-cell enrollment form mirroring clinical table layout (zero real data)."""
    rows = [
        _cell_xml("项目名称", colspan=2) + _cell_xml("合成临床试验项目-用于自动化测试", colspan=8),
        _cell_xml("申办者", colspan=2) + _cell_xml("合成医药研发测试机构", colspan=8),
        _cell_xml("受试者信息", colspan=10),
        _cell_xml("筛选号", colspan=3)
        + _cell_xml("", colspan=2)
        + _cell_xml("姓名缩写", colspan=2)
        + _cell_xml("", colspan=3),
        _cell_xml("入选标准评估", colspan=10),
        _cell_xml("请确认以下各项是否均符合入选标准", colspan=10),
        _cell_xml("序号")
        + _cell_xml("评估内容", colspan=6)
        + _cell_xml("审核结果", colspan=2)
        + _cell_xml("备注"),
        _cell_xml("1")
        + _cell_xml("受试者年龄在 18~70 岁之间（签署知情同意书当日）；", colspan=6)
        + _cell_xml("符合入选标准\n不符合入选标准\n待确认", colspan=2, with_checkbox_sym=True)
        + _cell_xml("核对身份证或出生日期"),
        _cell_xml("2")
        + _cell_xml(
            "基线实验室指标满足方案阈值要求；\n基线指标=          mmol/L",
            colspan=6,
        )
        + _cell_xml("符合入选标准\n不符合入选标准\n待确认", colspan=2, with_checkbox_sym=True)
        + _cell_xml(""),
        _cell_xml("排除标准评估", colspan=10),
        _cell_xml("请确认以下各项是否均不符合排除标准", colspan=10),
        _cell_xml("序号")
        + _cell_xml("评估内容", colspan=6)
        + _cell_xml("审核结果", colspan=2)
        + _cell_xml("备注"),
        _cell_xml("1")
        + _cell_xml("合并未控制的活动性重度感染；", colspan=6)
        + _cell_xml("符合排除标准\n不符合排除标准\n待确认", colspan=2, with_checkbox_sym=True)
        + _cell_xml("核查近 14 天病程记录"),
        _cell_xml("2")
        + _cell_xml("已知对试验用药物成分有过敏史者；", colspan=6)
        + _cell_xml("符合排除标准\n不符合排除标准\n待确认", colspan=2, with_checkbox_sym=True)
        + _cell_xml(""),
        _cell_xml("3")
        + _cell_xml("研究者认为不适合参与本研究的其他情况。", colspan=6)
        + _cell_xml("符合排除标准\n不符合排除标准\n待确认", colspan=2, with_checkbox_sym=True)
        + _cell_xml(""),
        _cell_xml("研究者评估意见", colspan=10),
        _cell_xml("建议入组\n建议筛选失败，原因：", colspan=10),
        _cell_xml("评估人员", colspan=4)
        + _cell_xml("", colspan=2)
        + _cell_xml("评估日期", colspan=2)
        + _cell_xml("", colspan=2),
    ]
    tbl_xml = "<w:tbl>" + "".join(f"<w:tr>{r}</w:tr>" for r in rows) + "</w:tbl>"
    body_xml = "<w:p><w:r><w:t>入组审核表</w:t></w:r></w:p>" + tbl_xml
    header_xml = "<w:p><w:r><w:t>SYN-2026-001 项目-入组审核表</w:t></w:r></w:p>"
    footer_xml = "<w:p><w:r><w:t>版本号：V1.0   版本日期：2026-04-01</w:t></w:r></w:p>"
    return _build_raw_docx(body_xml, header_xml=header_xml, footer_xml=footer_xml)


def test_parse_single_table_merged_cells_and_filename_version() -> None:
    raw = build_synthetic_single_table_docx()
    parsed = parse_enrollment_criteria_docx(
        raw,
        filename="04-【测试版】入组审核表-适用于V2.1版本方案-.docx",
        content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )

    assert parsed.detected_version_label == "V2.1"
    assert parsed.version_source == "filename"
    assert parsed.form_title == "入组审核表"
    assert parsed.document_meta["study_name"] == "合成临床试验项目-用于自动化测试"
    assert parsed.document_meta["template_version"] == "V1.0"
    assert parsed.summary.inclusion_count == 2
    assert parsed.summary.exclusion_count == 3
    assert parsed.summary.total_count == 5
    assert parsed.warnings == []

    inc1, inc2 = parsed.bundle.inclusion_criteria
    assert inc1.code == "INC-1"
    assert inc1.metadata["note"] == "核对身份证或出生日期"
    assert inc1.metadata["template_result_options"] == "符合入选标准/不符合入选标准/待确认"
    assert "基线指标= mmol/L" in inc2.text

    exc1, exc2, exc3 = parsed.bundle.exclusion_criteria
    assert exc1.code == "EXC-1"
    assert exc1.evidence_policy == EvidencePolicy.MUST_HAVE_OBJECTIVE_RECORD
    assert exc2.evidence_policy == EvidencePolicy.NEGATIVE_IF_UNMENTIONED_PENDING_PI
    assert exc3.evidence_policy == EvidencePolicy.NEGATIVE_IF_UNMENTIONED_PENDING_PI

    # Returned JSON payload stays 100% compatible with legacy JSON parser
    roundtrip = parse_assessment_table_json(parsed.assessment_table_payload)
    assert len(roundtrip.inclusion_criteria) == 2
    assert len(roundtrip.exclusion_criteria) == 3
    assert roundtrip.inclusion_criteria[0].metadata["note"] == "核对身份证或出生日期"


def test_version_detection_priority_body_over_filename_over_footer() -> None:
    doc = docx.Document()
    doc.add_paragraph("入组审核表（方案版本号：V3.2）")
    doc.add_paragraph("一、纳入标准")
    t1 = doc.add_table(rows=2, cols=3)
    t1.rows[0].cells[0].text = "编号"
    t1.rows[0].cells[1].text = "标准内容"
    t1.rows[0].cells[2].text = "核查说明"
    t1.rows[1].cells[0].text = "1"
    t1.rows[1].cells[1].text = "已签署书面知情同意书。"
    t1.rows[1].cells[2].text = "核查 ICF 签字页"

    doc.add_paragraph("二、排除标准")
    t2 = doc.add_table(rows=2, cols=3)
    t2.rows[0].cells[0].text = "编号"
    t2.rows[0].cells[1].text = "标准内容"
    t2.rows[0].cells[2].text = "核查说明"
    t2.rows[1].cells[0].text = "1"
    t2.rows[1].cells[1].text = "近 30 天参加过其他临床试验。"
    t2.rows[1].cells[2].text = "询问既往试验史"

    buf = io.BytesIO()
    doc.save(buf)
    parsed = parse_enrollment_criteria_docx(buf.getvalue(), filename="审核表-V2.0.docx")

    assert parsed.detected_version_label == "V3.2"
    assert parsed.version_source == "body"
    assert parsed.summary.inclusion_count == 1
    assert parsed.summary.exclusion_count == 1
    assert parsed.bundle.inclusion_criteria[0].metadata["note"] == "核查 ICF 签字页"
    assert (
        parsed.bundle.exclusion_criteria[0].evidence_policy
        == EvidencePolicy.NEGATIVE_IF_UNMENTIONED_PENDING_PI
    )


def test_vertical_merge_category_column_continuation_and_warnings() -> None:
    rows = [
        _cell_xml("类别") + _cell_xml("序号") + _cell_xml("标准内容") + _cell_xml("备注"),
        _cell_xml("纳入标准", vmerge="restart")
        + _cell_xml("1", vmerge="restart")
        + _cell_xml("经病理学确诊的目标适应症受试者；")
        + _cell_xml("需附病理报告"),
        _cell_xml("", vmerge="continue")
        + _cell_xml("", vmerge="continue")
        + _cell_xml("且具有至少一个可测量病灶。")
        + _cell_xml(""),
        _cell_xml("", vmerge="continue") + _cell_xml("") + _cell_xml("") + _cell_xml(""),
        _cell_xml("", vmerge="continue")
        + _cell_xml("1")
        + _cell_xml("重复编号条目用于验证自动去重。")
        + _cell_xml(""),
        _cell_xml("排除标准", vmerge="restart")
        + _cell_xml("")
        + _cell_xml("缺序号排除条目用于验证自动补号。")
        + _cell_xml(""),
        _cell_xml("", vmerge="continue") + _cell_xml("9") + _cell_xml("") + _cell_xml(""),
    ]
    tbl_xml = "<w:tbl>" + "".join(f"<w:tr>{r}</w:tr>" for r in rows) + "</w:tbl>"
    raw = _build_raw_docx(tbl_xml)

    parsed = parse_enrollment_criteria_docx(raw, filename="enrollment_no_version.docx")
    assert parsed.detected_version_label is None
    assert parsed.summary.inclusion_count == 2
    assert parsed.summary.exclusion_count == 1
    assert "且具有至少一个可测量病灶" in parsed.bundle.inclusion_criteria[0].text
    assert parsed.bundle.inclusion_criteria[1].code == "INC-2"
    assert parsed.bundle.exclusion_criteria[0].code == "EXC-1"
    assert any("合并续行" in w for w in parsed.warnings)
    assert any("重复" in w for w in parsed.warnings)
    assert any("缺少序号" in w for w in parsed.warnings)
    assert any("评估内容为空" in w for w in parsed.warnings)
    assert any("未能自动识别方案版本号" in w for w in parsed.warnings)


def test_paragraph_fallback_without_tables() -> None:
    body = "".join(
        f"<w:p><w:r><w:t>{escape(line)}</w:t></w:r></w:p>"
        for line in [
            "临床试验入组标准（方案版本：V1.5）",
            "入选标准",
            "1. 年龄 ≥ 18 岁；",
            "2. 肝肾功能正常。",
            "排除标准",
            "（1）妊娠或哺乳期女性。",
        ]
    )
    parsed = parse_enrollment_criteria_docx(_build_raw_docx(body), filename="fallback.docx")
    assert parsed.detected_version_label == "V1.5"
    assert parsed.summary.table_count == 0
    assert [c.criterion_type for c in parsed.bundle.all_criteria] == [
        CriterionType.INCLUSION,
        CriterionType.INCLUSION,
        CriterionType.EXCLUSION,
    ]


def test_security_validation_rejects_invalid_and_malicious_inputs() -> None:
    valid_bytes = build_synthetic_single_table_docx()

    with pytest.raises(DocxValidationError, match=r"\.doc"):
        parse_enrollment_criteria_docx(valid_bytes, filename="legacy.doc")

    with pytest.raises(DocxValidationError, match=r"\.docx"):
        parse_enrollment_criteria_docx(valid_bytes, filename="notes.pdf")

    with pytest.raises(DocxValidationError, match="不支持的文件类型"):
        parse_enrollment_criteria_docx(
            valid_bytes, filename="table.docx", content_type="application/pdf"
        )

    with pytest.raises(DocxValidationError, match="为空"):
        parse_enrollment_criteria_docx(b"", filename="empty.docx")

    with pytest.raises(DocxValidationError, match="大小上限"):
        parse_enrollment_criteria_docx(
            b"PK\x03\x04" + b"0" * MAX_DOCX_SIZE_BYTES,
            filename="big.docx",
        )

    with pytest.raises(DocxValidationError, match="魔数"):
        parse_enrollment_criteria_docx(b"%PDF-1.7 fake", filename="fake.docx")

    with pytest.raises(DocxValidationError, match="损坏"):
        parse_enrollment_criteria_docx(b"PK\x03\x04corrupted-zip-data", filename="broken.docx")

    # ZIP missing word/document.xml
    non_docx_zip = io.BytesIO()
    with zipfile.ZipFile(non_docx_zip, "w") as zf:
        zf.writestr("hello.txt", "world")
    with pytest.raises(DocxValidationError, match="word/document.xml"):
        parse_enrollment_criteria_docx(non_docx_zip.getvalue(), filename="not_word.docx")

    # Path traversal entry
    traversal_docx = _build_raw_docx(
        "<w:p><w:r><w:t>ok</w:t></w:r></w:p>",
        extra_entries={"../escape.txt": b"bad"},
    )
    with pytest.raises(DocxValidationError, match="非法路径"):
        parse_enrollment_criteria_docx(traversal_docx, filename="traversal.docx")

    # ZIP bomb: too many entries
    many_entries = {f"word/extra_{i}.txt": b"x" for i in range(MAX_ZIP_ENTRIES + 2)}
    bomb_docx = _build_raw_docx("<w:p><w:r><w:t>ok</w:t></w:r></w:p>", extra_entries=many_entries)
    with pytest.raises(DocxValidationError, match="文件数量超出安全上限"):
        parse_enrollment_criteria_docx(bomb_docx, filename="bomb.docx")

    # XXE declaration rejected
    xxe_buf = io.BytesIO()
    with zipfile.ZipFile(xxe_buf, "w") as zf:
        zf.writestr("[Content_Types].xml", _CONTENT_TYPES_XML)
        zf.writestr(
            "word/document.xml",
            '<?xml version="1.0"?>'
            '<!DOCTYPE foo [<!ENTITY xxe SYSTEM "file:///etc/passwd">]>'
            f'<w:document xmlns:w="{_W_NS}">'
            "<w:body><w:p><w:r><w:t>&xxe;</w:t></w:r></w:p></w:body></w:document>",
        )
    with pytest.raises(DocxValidationError, match="不安全的 XML 实体声明"):
        parse_enrollment_criteria_docx(xxe_buf.getvalue(), filename="xxe.docx")

    # Valid docx but zero recognizable criteria
    empty_criteria_docx = _build_raw_docx("<w:p><w:r><w:t>这是一份普通备忘录</w:t></w:r></w:p>")
    with pytest.raises(DocxParseError, match="未在 Word 文档中识别到有效"):
        parse_enrollment_criteria_docx(empty_criteria_docx, filename="memo.docx")
