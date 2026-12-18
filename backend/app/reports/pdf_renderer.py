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
from reportlab.platypus import KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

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


def _verdict_markup(tone: str, label: str) -> str:
    """Render color-coded verdict symbol + label using glyphs safe in CJK/Arial Unicode fonts."""
    if tone == "pass":
        return (
            f"<font backColor='#16a34a' color='#ffffff'><b> ✓ </b></font> "
            f"<font color='#166534'><b>{xml_escape(label)}</b></font>"
        )
    if tone == "fail":
        return (
            f"<font backColor='#dc2626' color='#ffffff'><b> ✗ </b></font> "
            f"<font color='#991b1b'><b>{xml_escape(label)}</b></font>"
        )
    return (
        f"<font backColor='#d97706' color='#ffffff'><b> ! </b></font> "
        f"<font color='#92400e'><b>{xml_escape(label)}</b></font>"
    )


def _conclusion_palette(code: str) -> tuple[str, str, str]:
    if code == "recommend_enroll":
        return "#f0fdf4", "#86efac", "#166534"
    if code == "not_recommend_enroll":
        return "#fef2f2", "#fca5a5", "#991b1b"
    return "#fffbeb", "#fcd34d", "#92400e"


def _render_pdf_reportlab(report: ReportPayload) -> bytes:
    """Zero-C-dependency CJK fallback PDF renderer for 4-section 筛选期入选评估."""
    font_name = _ensure_cjk_font()
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=14 * mm,
        rightMargin=14 * mm,
        topMargin=14 * mm,
        bottomMargin=16 * mm,
        title=f"{report.report_title} - {report.screening_id}",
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
        fontSize=16,
        textColor=colors.HexColor("#0f172a"),
        leading=21,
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
        fontSize=11,
        textColor=colors.HexColor("#1e3a8a"),
        leading=15,
        spaceBefore=10,
        spaceAfter=5,
        keepWithNext=True,
    )
    s_body = ParagraphStyle(
        "BodyZh",
        parent=styles["Normal"],
        fontName=font_name,
        fontSize=8.6,
        textColor=colors.HexColor("#0f172a"),
        leading=12.8,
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
        Paragraph("SCREENING PERIOD ELIGIBILITY ASSESSMENT", s_eyebrow),
        Paragraph(f"{xml_escape(report.report_title)}", s_title),
        Paragraph(
            f"试验方案：{xml_escape(report.study_code)} · {xml_escape(report.study_name)} ｜ "
            f"研究中心：[{xml_escape(report.site_code)}] {xml_escape(report.site_name)}",
            s_sub,
        ),
        Spacer(1, 6),
    ]

    proto_ver = report.protocol_version or "—"
    audit_date_str = (report.review_date or report.screening_date).isoformat()
    conc_bg, conc_border, conc_color = _conclusion_palette(
        report.final_conclusion.recommendation_code
    )

    meta_data = [
        [
            Paragraph(f"<b>受试者筛选号</b><br/>{xml_escape(report.screening_id)}", s_body),
            Paragraph(f"<b>方案版本号</b><br/>{xml_escape(proto_ver)}", s_body),
            Paragraph(f"<b>审核状态</b><br/>{xml_escape(report.review_status_zh)}", s_body),
            Paragraph(
                f"<b>审核日期 / 轮次</b><br/>"
                f"{xml_escape(audit_date_str)} · Run v{report.run_number}",
                s_body,
            ),
        ]
    ]
    meta_tbl = Table(meta_data, colWidths=[45 * mm, 45 * mm, 42 * mm, 50 * mm])
    meta_tbl.setStyle(
        TableStyle(
            [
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
    story.append(meta_tbl)

    # Section 1: 患者基本医学画像
    story.append(Paragraph("一、患者基本医学画像", s_h2))
    profile_tbl = Table(
        [
            [
                Paragraph(
                    f"<b>● 人口学特征：</b>{xml_escape(report.patient_profile.demographics)}<br/>"
                    f"<b>● 核心诊断及现状：</b>"
                    f"{xml_escape(report.patient_profile.core_diagnosis_and_status)}",
                    s_body,
                )
            ]
        ],
        colWidths=[182 * mm],
    )
    profile_tbl.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#f8fafc")),
                ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#e2e8f0")),
                ("TOPPADDING", (0, 0), (-1, -1), 6),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
                ("LEFTPADDING", (0, 0), (-1, -1), 8),
                ("RIGHTPADDING", (0, 0), (-1, -1), 8),
            ]
        )
    )
    story.append(profile_tbl)

    def _add_criteria_section(heading: str, prefix_zh: str, rows: list[ReportCriterionRow]) -> None:
        story.append(Paragraph(heading, s_h2))
        if not rows:
            story.append(Paragraph("暂无配置条文。", s_body))
            return
        for idx, r in enumerate(rows, start=1):
            ev_refs = "；".join(f"{e.file_name} P{e.page}" for e in r.evidences[:3])
            lines = [
                f"<font color='#1d4ed8'><b>[{prefix_zh} {idx}]</b></font>："
                f"<b>{xml_escape(r.criterion_text)}</b>",
                f"<b>判定结果：</b>{_verdict_markup(r.verdict_tone, r.verdict_label)}",
                f"<b>医学证据与评分：</b>{xml_escape(r.reasoning or '暂无详细医学证据描述。')}",
            ]
            if r.human_note:
                reviewer = xml_escape(r.human_reviewer_name or "CRA")
                lines.append(
                    f"<font color='#1e40af'><b>人工复核（{reviewer}）：</b>"
                    f"{xml_escape(r.human_note)}</font>"
                )
            if ev_refs:
                lines.append(f"<font color='#64748b'>溯源页码：{xml_escape(ev_refs)}</font>")

            card = Table([[Paragraph("<br/>".join(lines), s_body)]], colWidths=[182 * mm])
            card.setStyle(
                TableStyle(
                    [
                        ("BOX", (0, 0), (-1, -1), 0.45, colors.HexColor("#e2e8f0")),
                        ("TOPPADDING", (0, 0), (-1, -1), 5),
                        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                        ("LEFTPADDING", (0, 0), (-1, -1), 7),
                        ("RIGHTPADDING", (0, 0), (-1, -1), 7),
                    ]
                )
            )
            story.append(KeepTogether([card, Spacer(1, 4)]))

    # Section 2 & 3
    _add_criteria_section(
        "二、纳入标准审核（Inclusion Criteria）", "纳入标准", report.inclusion_items
    )
    _add_criteria_section(
        "三、排除标准审核（Exclusion Criteria）", "排除标准", report.exclusion_items
    )

    # Section 4: 综合医学分析与最终结论
    story.append(Paragraph("四、综合医学分析与最终结论", s_h2))
    risk_lines = [
        f"{idx}. {xml_escape(item)}"
        for idx, item in enumerate(report.key_risk_alerts or ["暂无显著异常风险提示。"], start=1)
    ]
    missing_lines = [
        f"{idx}. {xml_escape(item)}"
        for idx, item in enumerate(report.missing_materials or ["暂无明显缺失材料。"], start=1)
    ]

    analysis_tbl = Table(
        [
            [Paragraph("<b>● 关键异常风险提示：</b><br/>" + "<br/>".join(risk_lines), s_body)],
            [Paragraph("<b>● 缺失材料清单：</b><br/>" + "<br/>".join(missing_lines), s_body)],
        ],
        colWidths=[182 * mm],
    )
    analysis_tbl.setStyle(
        TableStyle(
            [
                ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#e2e8f0")),
                ("LINEBELOW", (0, 0), (-1, 0), 0.4, colors.HexColor("#e2e8f0")),
                ("TOPPADDING", (0, 0), (-1, -1), 6),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
                ("LEFTPADDING", (0, 0), (-1, -1), 8),
                ("RIGHTPADDING", (0, 0), (-1, -1), 8),
            ]
        )
    )
    story.append(analysis_tbl)
    story.append(Spacer(1, 6))

    conc_tbl = Table(
        [
            [
                Paragraph(
                    f"<b>● 最终入组结论：</b>"
                    f"<font color='{conc_color}'><b>"
                    f"{xml_escape(report.final_conclusion.recommendation_label)}</b></font><br/>"
                    f"<b>理由：</b>{xml_escape(report.final_conclusion.reason)}",
                    s_body,
                )
            ]
        ],
        colWidths=[182 * mm],
    )
    conc_tbl.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor(conc_bg)),
                ("BOX", (0, 0), (-1, -1), 0.8, colors.HexColor(conc_border)),
                ("TOPPADDING", (0, 0), (-1, -1), 7),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
                ("LEFTPADDING", (0, 0), (-1, -1), 8),
                ("RIGHTPADDING", (0, 0), (-1, -1), 8),
            ]
        )
    )
    story.append(KeepTogether([conc_tbl]))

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
