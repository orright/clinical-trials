from html import escape

from app.reports.schemas import ReportCriterionRow, ReportPayload

_REPORT_CSS = """
  @page { size: A4; margin: 14mm 14mm 16mm 14mm; }
  body {
    font-family: "Noto Sans CJK SC", "Noto Sans SC", "PingFang SC",
      "Hiragino Sans GB", "STHeiti", sans-serif;
    color: #0f172a;
    font-size: 9.5pt;
    line-height: 1.55;
    margin: 0;
  }
  header {
    border-bottom: 2px solid #1e3a8a;
    padding-bottom: 9px;
    margin-bottom: 12px;
    display: flex;
    justify-content: space-between;
    align-items: flex-start;
  }
  .eyebrow { font-size: 7.8pt; font-weight: 700; color: #2563eb; letter-spacing: 0.6px; }
  h1 { font-size: 16pt; margin: 3px 0 4px 0; color: #0f172a; }
  .sub { font-size: 8.5pt; color: #475569; margin: 0; }
  .right-box { text-align: right; }
  .sid { font-size: 13pt; font-weight: 700; color: #0f172a; }
  .meta-grid {
    display: table;
    width: 100%;
    border-collapse: separate;
    border-spacing: 6px;
    background: #f8fafc;
    border: 1px solid #e2e8f0;
    border-radius: 6px;
    padding: 5px;
    margin-bottom: 12px;
  }
  .meta-cell { display: table-cell; width: 25%; vertical-align: top; padding: 2px 6px; }
  .label { font-size: 7.5pt; color: #64748b; }
  .val { font-size: 9pt; font-weight: 700; color: #0f172a; margin-top: 2px; }
  h2 {
    font-size: 11.2pt;
    color: #1e293b;
    border-left: 3.5px solid #2563eb;
    padding-left: 8px;
    margin: 14px 0 8px 0;
  }
  .profile-box {
    background: #f8fafc;
    border: 1px solid #e2e8f0;
    border-radius: 6px;
    padding: 9px 12px;
    margin-bottom: 10px;
  }
  .profile-row { margin: 4px 0; font-size: 9pt; }
  .profile-row strong { color: #0f172a; }
  .criterion-card {
    border: 1px solid #e2e8f0;
    border-radius: 5px;
    padding: 7px 10px;
    margin-bottom: 7px;
    page-break-inside: avoid;
  }
  .criterion-head { font-weight: 700; color: #0f172a; font-size: 9pt; }
  .criterion-tag { color: #1d4ed8; }
  .criterion-verdict { margin-top: 4px; font-size: 8.8pt; }
  .criterion-evidence { margin-top: 4px; font-size: 8.5pt; color: #334155; }
  .human-note {
    background: #eff6ff;
    color: #1e40af;
    padding: 3px 6px;
    border-radius: 3px;
    margin-top: 4px;
    font-size: 8.2pt;
  }
  .ev-ref { color: #64748b; font-size: 8pt; margin-top: 3px; }
  .badge {
    display: inline-flex;
    align-items: center;
    gap: 4px;
    padding: 2px 7px;
    border-radius: 4px;
    font-size: 8.2pt;
    font-weight: 700;
    vertical-align: middle;
  }
  .badge-pass { background: #dcfce7; color: #166534; }
  .badge-fail { background: #fee2e2; color: #991b1b; }
  .badge-warn { background: #fef3c7; color: #92400e; }
  .badge-muted { background: #f1f5f9; color: #475569; }
  .icon-svg { width: 11px; height: 11px; display: inline-block; vertical-align: -1.5px; }
  .analysis-block {
    border: 1px solid #e2e8f0;
    border-radius: 6px;
    padding: 9px 12px;
    margin-bottom: 8px;
    page-break-inside: avoid;
  }
  .analysis-title { font-weight: 700; color: #0f172a; font-size: 9.2pt; margin-bottom: 4px; }
  ol { margin: 4px 0 0 18px; padding: 0; font-size: 8.8pt; color: #1e293b; }
  ol li { margin-bottom: 3px; }
  .conclusion-box {
    border-radius: 6px;
    padding: 10px 12px;
    margin-top: 8px;
    page-break-inside: avoid;
  }
  .conclusion-pass { background: #f0fdf4; border: 1.2px solid #86efac; }
  .conclusion-fail { background: #fef2f2; border: 1.2px solid #fca5a5; }
  .conclusion-warn { background: #fffbeb; border: 1.2px solid #fcd34d; }
  .conclusion-label { font-size: 10.5pt; font-weight: 700; margin-bottom: 4px; }
  footer {
    margin-top: 14px;
    border-top: 1px solid #cbd5e1;
    padding-top: 7px;
    font-size: 7.8pt;
    color: #64748b;
  }
"""

_SVG_ICONS: dict[str, str] = {
    "pass": (
        '<svg class="icon-svg" viewBox="0 0 16 16" aria-label="满足/未触发">'
        '<rect x="1" y="1" width="14" height="14" rx="3" fill="#16a34a"/>'
        '<path d="M4.5 8.2L7 10.7L11.8 5.5" fill="none" stroke="#ffffff" '
        'stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg>'
    ),
    "fail": (
        '<svg class="icon-svg" viewBox="0 0 16 16" aria-label="不满足/触发">'
        '<rect x="1" y="1" width="14" height="14" rx="3" fill="#dc2626"/>'
        '<path d="M5 5L11 11M11 5L5 11" fill="none" stroke="#ffffff" '
        'stroke-width="2" stroke-linecap="round"/></svg>'
    ),
    "warn": (
        '<svg class="icon-svg" viewBox="0 0 16 16" aria-label="待确认/信息不足">'
        '<path d="M8 1.5L14.8 13.8H1.2Z" fill="#d97706"/>'
        '<path d="M8 5.8V9.4" stroke="#ffffff" stroke-width="1.8" stroke-linecap="round"/>'
        '<circle cx="8" cy="11.7" r="1" fill="#ffffff"/></svg>'
    ),
}


def _tone_badge_class(tone: str) -> str:
    if tone == "pass":
        return "badge-pass"
    if tone == "fail":
        return "badge-fail"
    if tone == "warn":
        return "badge-warn"
    return "badge-muted"


def _conclusion_box_class(code: str) -> tuple[str, str]:
    if code == "recommend_enroll":
        return "conclusion-pass", "#166534"
    if code == "not_recommend_enroll":
        return "conclusion-fail", "#991b1b"
    return "conclusion-warn", "#92400e"


def _render_criterion_cards(prefix_zh: str, rows: list[ReportCriterionRow]) -> str:
    parts: list[str] = []
    for idx, r in enumerate(rows, start=1):
        icon_svg = _SVG_ICONS.get(r.verdict_tone, _SVG_ICONS["warn"])
        badge_cls = _tone_badge_class(r.verdict_tone)
        reviewer = escape(r.human_reviewer_name or "CRA")
        human_html = (
            f"<div class='human-note'>人工复核（{reviewer}）：{escape(r.human_note)}</div>"
            if r.human_note
            else ""
        )
        ev_refs = "；".join(f"{e.file_name} P{e.page}" for e in r.evidences[:3])
        ev_html = f"<div class='ev-ref'>溯源页码：{escape(ev_refs)}</div>" if ev_refs else ""
        parts.append(
            "<div class='criterion-card'>"
            f"<div class='criterion-head'><span class='criterion-tag'>[{prefix_zh} {idx}]</span>："
            f"{escape(r.criterion_text)}</div>"
            "<div class='criterion-verdict'><strong>判定结果：</strong>"
            f"<span class='badge {badge_cls}'>{icon_svg} {escape(r.verdict_label)}</span></div>"
            f"<div class='criterion-evidence'><strong>医学证据与评分：</strong>"
            f"{escape(r.reasoning or '暂无详细医学证据描述。')}{human_html}{ev_html}</div>"
            "</div>"
        )
    return "".join(parts) or "<div class='criterion-card'>暂无配置条文</div>"


def render_report_html(report: ReportPayload) -> str:
    """Clean A4 HTML template for 筛选期入选评估 rendered by WeasyPrint with CJK fonts."""
    proto_ver = report.protocol_version or "—"
    audit_date_str = (report.review_date or report.screening_date).isoformat()
    gen_str = report.generated_at.strftime("%Y-%m-%d %H:%M UTC")
    box_cls, conc_color = _conclusion_box_class(report.final_conclusion.recommendation_code)

    risk_list = report.key_risk_alerts or ["暂无显著异常风险提示。"]
    risk_items_html = "".join(f"<li>{escape(item)}</li>" for item in risk_list)
    missing_list = report.missing_materials or ["暂无明显缺失材料。"]
    missing_items_html = "".join(f"<li>{escape(item)}</li>" for item in missing_list)
    sub_line = (
        f"试验方案：{escape(report.study_code)} · {escape(report.study_name)} ｜ "
        f"中心：[{escape(report.site_code)}] {escape(report.site_name)}"
    )
    footer_meta = (
        f"报告生成时间：{escape(gen_str)} ｜ 推理通道：{escape(report.llm_provider)} / "
        f"{escape(report.llm_model)} ｜ 人工复核改判：{report.stats.human_overridden_count} 项"
    )
    conc_badge_cls = _tone_badge_class(
        "pass"
        if report.final_conclusion.recommendation_code == "recommend_enroll"
        else "fail"
        if report.final_conclusion.recommendation_code == "not_recommend_enroll"
        else "warn"
    )

    return (
        f'<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8" />'
        f"<title>{escape(report.report_title)} - {escape(report.screening_id)}</title>"
        f"<style>{_REPORT_CSS}</style></head><body>"
        "<header><div>"
        '<div class="eyebrow">SCREENING PERIOD ELIGIBILITY ASSESSMENT</div>'
        f"<h1>{escape(report.report_title)}</h1><p class='sub'>{sub_line}</p>"
        "</div><div class='right-box'>"
        f"<div class='sid'>{escape(report.screening_id)}</div>"
        f"<div style='margin-top:4px;'><span class='badge {conc_badge_cls}'>"
        f"{escape(report.final_conclusion.recommendation_label)}</span></div>"
        "</div></header>"
        "<div class='meta-grid'>"
        "<div class='meta-cell'><div class='label'>受试者筛选号（脱敏）</div>"
        f"<div class='val'>{escape(report.screening_id)}</div></div>"
        "<div class='meta-cell'><div class='label'>方案版本号</div>"
        f"<div class='val'>{escape(proto_ver)}</div></div>"
        "<div class='meta-cell'><div class='label'>审核状态</div>"
        f"<div class='val'>{escape(report.review_status_zh)}</div></div>"
        "<div class='meta-cell'><div class='label'>审核日期 / 轮次</div>"
        f"<div class='val'>{escape(audit_date_str)} · Run v{report.run_number}</div></div>"
        "</div>"
        "<h2>一、患者基本医学画像</h2>"
        "<div class='profile-box'>"
        f"<div class='profile-row'><strong>● 人口学特征：</strong>"
        f"{escape(report.patient_profile.demographics)}</div>"
        f"<div class='profile-row'><strong>● 核心诊断及现状：</strong>"
        f"{escape(report.patient_profile.core_diagnosis_and_status)}</div>"
        "</div>"
        "<h2>二、纳入标准审核（Inclusion Criteria）</h2>"
        f"{_render_criterion_cards('纳入标准', report.inclusion_items)}"
        "<h2>三、排除标准审核（Exclusion Criteria）</h2>"
        f"{_render_criterion_cards('排除标准', report.exclusion_items)}"
        "<h2>四、综合医学分析与最终结论</h2>"
        "<div class='analysis-block'>"
        "<div class='analysis-title'>● 关键异常风险提示</div>"
        f"<ol>{risk_items_html}</ol>"
        "</div>"
        "<div class='analysis-block'>"
        "<div class='analysis-title'>● 缺失材料清单</div>"
        f"<ol>{missing_items_html}</ol>"
        "</div>"
        f"<div class='conclusion-box {box_cls}'>"
        f"<div class='conclusion-label' style='color:{conc_color};'>● 最终入组结论："
        f"{escape(report.final_conclusion.recommendation_label)}</div>"
        f"<div style='font-size:8.8pt;color:#0f172a;'><strong>理由：</strong>"
        f"{escape(report.final_conclusion.reason)}</div>"
        "</div>"
        f"<footer><div>{escape(report.gcp_disclaimer)}</div>"
        f"<div style='margin-top:3px;'>{footer_meta}</div></footer>"
        "</body></html>"
    )
