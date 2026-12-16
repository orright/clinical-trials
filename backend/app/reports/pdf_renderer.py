import io
import logging
import os
from xml.sax.saxutils import escape as xml_escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from app.reports.schemas import ReportCriterionRow, ReportPayload

logger = logging.getLogger(__name__)

_CJK_FONT_NAME: str | None = None
_TTF_CANDIDATES = (
    "/Library/Fonts/Arial Unicode.ttf",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/noto/NotoSansSC-Regular.ttf",
)


def _ensure_cjk_font() -> str:
    global _CJK_FONT_NAME
    if _CJK_FONT_NAME is not None:
        return _CJK_FONT_NAME
    for path in _TTF_CANDIDATES:
        if path.endswith(".ttf") and os.path.exists(path):
            try:
                pdfmetrics.registerFont(TTFont("CRA_CJK", path))
                _CJK_FONT_NAME = "CRA_CJK"
                return _CJK_FONT_NAME
            except Exception as exc:
                logger.warning(
                    "Failed to register CJK font candidate",
                    extra={"font_path": path, "error_type": type(exc).__name__},
                )
                continue
    pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))
    _CJK_FONT_NAME = "STSong-Light"
    return _CJK_FONT_NAME


def _impact_color(impact: str) -> str:
    if impact in {"eligible_pass", "exclusion_cleared"}:
        return "#166534"
    if impact in {"excluded_fail", "ineligible_fail"}:
        return "#991b1b"
    if impact in {"uncertain", "insufficient"}:
        return "#92400e"
    return "#475569"


def _render_pdf_reportlab(report: ReportPayload) -> bytes:
    """Zero-C-dependency CJK fallback PDF renderer (produces crisp A4 Chinese PDF on all OSes)."""
    font_name = _ensure_cjk_font()
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=14 * mm,
        rightMargin=14 * mm,
        topMargin=14 * mm,
        bottomMargin=16 * mm,
        title=f"入组审核评估报告 - {report.screening_id}",
    )

    styles = getSampleStyleSheet()
    s_eyebrow = ParagraphStyle(
        "Eyebrow",
        parent=styles["Normal"],
        fontName=font_name,
        fontSize=8,
        textColor=colors.HexColor("#2563eb"),
        leading=11,
    )
    s_title = ParagraphStyle(
        "TitleZh",
        parent=styles["Normal"],
        fontName=font_name,
        fontSize=15,
        textColor=colors.HexColor("#0f172a"),
        leading=20,
        spaceAfter=3,
    )
    s_sub = ParagraphStyle(
        "SubZh",
        parent=styles["Normal"],
        fontName=font_name,
        fontSize=8.5,
        textColor=colors.HexColor("#475569"),
        leading=12,
    )
    s_h2 = ParagraphStyle(
        "H2Zh",
        parent=styles["Normal"],
        fontName=font_name,
        fontSize=10.5,
        textColor=colors.HexColor("#1e3a8a"),
        leading=15,
        spaceBefore=10,
        spaceAfter=4,
    )
    s_cell = ParagraphStyle(
        "CellZh",
        parent=styles["Normal"],
        fontName=font_name,
        fontSize=8.2,
        textColor=colors.HexColor("#0f172a"),
        leading=11.5,
        wordWrap="CJK",
    )
    s_small = ParagraphStyle(
        "SmallZh",
        parent=styles["Normal"],
        fontName=font_name,
        fontSize=7.6,
        textColor=colors.HexColor("#64748b"),
        leading=11,
        wordWrap="CJK",
    )

    story: list[object] = [
        Paragraph("CLINICAL TRIAL ENROLLMENT SCREENING REPORT", s_eyebrow),
        Paragraph(
            f"临床试验受试者入组审核评估报告 — {xml_escape(report.screening_id)}",
            s_title,
        ),
        Paragraph(
            f"试验方案：{xml_escape(report.study_code)} · {xml_escape(report.study_name)} ｜ "
            f"研究中心：[{xml_escape(report.site_code)}] {xml_escape(report.site_name)}",
            s_sub,
        ),
        Spacer(1, 6),
    ]

    icf_str = report.icf_date.isoformat() if report.icf_date else "未填写"
    overall_color = _impact_color(
        "excluded_fail"
        if report.overall_conclusion == "excluded_alert"
        else "eligible_pass"
        if report.overall_conclusion == "eligible_preliminary"
        else "uncertain"
    )
    sid_text = f"{xml_escape(report.screening_id)}（{xml_escape(report.workflow_status_zh)}）"
    demo_text = f"{xml_escape(report.derived_sex)} · {xml_escape(report.derived_age_label)}"
    date_text = f"{xml_escape(icf_str)} / {report.screening_date.isoformat()}"
    run_text = f"Run v{report.run_number} · {xml_escape(report.criteria_version_label)}"
    summary_data = [
        [
            Paragraph(f"<b>受试者筛选号</b><br/>{sid_text}", s_cell),
            Paragraph(f"<b>人口学派生特征</b><br/>{demo_text}", s_cell),
            Paragraph(f"<b>ICF / 筛选基准日</b><br/>{date_text}", s_cell),
            Paragraph(f"<b>审核轮次</b><br/>{run_text}", s_cell),
        ],
        [
            Paragraph(
                f"<b>综合初筛结论：</b><font color='{overall_color}'>"
                f"{xml_escape(report.overall_conclusion_zh)}</font>",
                s_cell,
            ),
            "",
            "",
            "",
        ],
    ]
    summary_tbl = Table(summary_data, colWidths=[45 * mm, 45 * mm, 46 * mm, 46 * mm])
    summary_tbl.setStyle(
        TableStyle(
            [
                ("SPAN", (0, 1), (3, 1)),
                ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#f8fafc")),
                ("BOX", (0, 0), (-1, -1), 0.6, colors.HexColor("#cbd5e1")),
                ("INNERGRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#e2e8f0")),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                ("LEFTPADDING", (0, 0), (-1, -1), 6),
                ("RIGHTPADDING", (0, 0), (-1, -1), 6),
            ]
        )
    )
    story.append(summary_tbl)

    if report.identity_discrepancies or report.queries:
        alert_lines = [
            f"· {xml_escape(str(d.get('message', '')))}" for d in report.identity_discrepancies
        ] + [
            f"· [{xml_escape(q.query_code)}] {xml_escape(q.text)}"
            f"（{xml_escape(q.created_by_name)}）"
            for q in report.queries
        ]
        story.append(Spacer(1, 6))
        alert_tbl = Table(
            [
                [
                    Paragraph(
                        "<b>源文档矛盾提示与未关闭质疑：</b><br/>" + "<br/>".join(alert_lines),
                        s_cell,
                    )
                ]
            ],
            colWidths=[182 * mm],
        )
        alert_tbl.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#fff7ed")),
                    ("BOX", (0, 0), (-1, -1), 0.6, colors.HexColor("#fdba74")),
                    ("TOPPADDING", (0, 0), (-1, -1), 5),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                    ("LEFTPADDING", (0, 0), (-1, -1), 7),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 7),
                ]
            )
        )
        story.append(alert_tbl)

    def _add_criteria_table(heading: str, rows: list[ReportCriterionRow]) -> None:
        story.append(Paragraph(heading, s_h2))
        table_rows: list[list[object]] = [
            [
                Paragraph("<b>编号</b>", s_cell),
                Paragraph("<b>标准条文与客观依据</b>", s_cell),
                Paragraph("<b>证据页码</b>", s_cell),
                Paragraph("<b>入组结论</b>", s_cell),
            ]
        ]
        for r in rows:
            ev_txt = (
                "；".join(f"{e.file_name} P{e.page}" for e in r.evidences[:3])
                if r.evidences
                else "—"
            )
            detail = (
                f"<b>{xml_escape(r.criterion_text)}</b><br/>"
                f"<font color='#475569'>{xml_escape(r.reasoning)}</font>"
            )
            if r.human_note:
                reviewer = xml_escape(r.human_reviewer_name or "CRA")
                detail += (
                    f"<br/><font color='#1e40af'>人工复核（{reviewer}）："
                    f"{xml_escape(r.human_note)}</font>"
                )
            verdict_html = (
                f"<font color='{_impact_color(r.effective_impact)}'><b>"
                f"{xml_escape(r.effective_label_zh)}</b></font>"
            )
            table_rows.append(
                [
                    Paragraph(
                        f"<font color='#1d4ed8'>{xml_escape(r.criterion_code)}</font>", s_cell
                    ),
                    Paragraph(detail, s_cell),
                    Paragraph(xml_escape(ev_txt), s_small),
                    Paragraph(verdict_html, s_cell),
                ]
            )

        tbl = Table(table_rows, colWidths=[18 * mm, 102 * mm, 34 * mm, 28 * mm], repeatRows=1)
        tbl.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#f1f5f9")),
                    ("LINEBELOW", (0, 0), (-1, 0), 0.8, colors.HexColor("#94a3b8")),
                    ("LINEBELOW", (0, 1), (-1, -1), 0.35, colors.HexColor("#e2e8f0")),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("TOPPADDING", (0, 0), (-1, -1), 4),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                    ("LEFTPADDING", (0, 0), (-1, -1), 4),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                ]
            )
        )
        story.append(tbl)

    inc_heading = (
        f"一、入选标准逐条核对（符合 {report.stats.inclusion_passed}/"
        f"{report.stats.inclusion_total}）"
    )
    exc_heading = (
        f"二、排除标准逐条核对（未触发 {report.stats.exclusion_cleared} · "
        f"触发 {report.stats.exclusion_triggered} · 待 PI {report.stats.pending_pi_count}）"
    )
    _add_criteria_table(inc_heading, report.inclusion_items)
    _add_criteria_table(exc_heading, report.exclusion_items)

    if report.documents:
        story.append(Paragraph(f"三、已摄取临床材料统计（共 {len(report.documents)} 份）", s_h2))
        doc_rows: list[list[object]] = [
            [
                Paragraph("<b>文档名称</b>", s_cell),
                Paragraph("<b>类别</b>", s_cell),
                Paragraph("<b>有效/总页</b>", s_cell),
                Paragraph("<b>解析通道</b>", s_cell),
            ]
        ]
        for d in report.documents:
            doc_rows.append(
                [
                    Paragraph(xml_escape(d.original_filename), s_small),
                    Paragraph(xml_escape(d.document_category), s_small),
                    Paragraph(f"{d.valid_page_count}/{d.page_count}", s_small),
                    Paragraph(xml_escape(d.parse_provider), s_small),
                ]
            )
        dtbl = Table(doc_rows, colWidths=[92 * mm, 30 * mm, 24 * mm, 36 * mm], repeatRows=1)
        dtbl.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#f1f5f9")),
                    ("LINEBELOW", (0, 0), (-1, -1), 0.35, colors.HexColor("#e2e8f0")),
                    ("TOPPADDING", (0, 0), (-1, -1), 4),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                ]
            )
        )
        story.append(dtbl)

    gen_str = report.generated_at.strftime("%Y-%m-%d %H:%M UTC")
    story.append(Spacer(1, 10))
    story.append(Paragraph(xml_escape(report.gcp_disclaimer), s_small))
    meta_line = (
        f"生成时间：{gen_str} ｜ 推理引擎：{xml_escape(report.llm_provider)} / "
        f"{xml_escape(report.llm_model)} ｜ 人工复核改判：{report.stats.human_overridden_count} 项"
    )
    story.append(Paragraph(meta_line, s_small))

    doc.build(story)  # type: ignore[arg-type]
    return buf.getvalue()


def render_report_pdf(report: ReportPayload, html_content: str) -> tuple[bytes, str]:
    """Render clinical A4 PDF via WeasyPrint (primary) with ReportLab CJK fallback."""
    try:
        from weasyprint import HTML  # type: ignore[import-untyped]

        pdf_bytes = HTML(string=html_content).write_pdf()
        if isinstance(pdf_bytes, (bytes, bytearray)) and bytes(pdf_bytes).startswith(b"%PDF"):
            return bytes(pdf_bytes), "weasyprint"
    except (ImportError, OSError):
        pass
    return _render_pdf_reportlab(report), "reportlab"
