from html import escape

from app.reports.schemas import ReportCriterionRow, ReportPayload

_REPORT_CSS = """
  @page { size: A4; margin: 15mm 13mm 17mm 13mm; }
  body {
    font-family: "Noto Sans CJK SC", "Noto Sans SC", "PingFang SC",
      "Hiragino Sans GB", "STHeiti", sans-serif;
    color: #0f172a;
    font-size: 9.5pt;
    line-height: 1.5;
    margin: 0;
  }
  header {
    border-bottom: 2px solid #1e3a8a;
    padding-bottom: 10px;
    margin-bottom: 12px;
    display: flex;
    justify-content: space-between;
    align-items: flex-start;
  }
  .eyebrow { font-size: 8pt; font-weight: 700; color: #2563eb; letter-spacing: 0.5px; }
  h1 { font-size: 15pt; margin: 3px 0 4px 0; color: #0f172a; }
  .sub { font-size: 8.5pt; color: #475569; margin: 0; }
  .right-box { text-align: right; }
  .sid { font-size: 13pt; font-weight: 700; color: #0f172a; }
  .summary-grid {
    display: table;
    width: 100%;
    border-collapse: separate;
    border-spacing: 6px;
    background: #f8fafc;
    border: 1px solid #e2e8f0;
    border-radius: 6px;
    padding: 6px;
    margin-bottom: 12px;
  }
  .summary-cell { display: table-cell; width: 25%; vertical-align: top; padding: 2px 6px; }
  .label { font-size: 7.5pt; color: #64748b; }
  .val { font-size: 9.5pt; font-weight: 700; color: #0f172a; margin-top: 2px; }
  h2 {
    font-size: 11pt;
    color: #1e293b;
    border-left: 3px solid #2563eb;
    padding-left: 7px;
    margin: 14px 0 7px 0;
  }
  table { width: 100%; border-collapse: collapse; margin-bottom: 10px; font-size: 8.5pt; }
  th {
    background: #f1f5f9;
    color: #334155;
    text-align: left;
    padding: 5px 6px;
    border-bottom: 1px solid #cbd5e1;
    font-weight: 700;
  }
  td { padding: 5px 6px; border-bottom: 1px solid #e2e8f0; vertical-align: top; }
  tr { page-break-inside: avoid; }
  .code { width: 58px; font-weight: 700; color: #1d4ed8; white-space: nowrap; }
  .ev-ref { width: 112px; color: #475569; font-size: 8pt; }
  .verdict { width: 96px; text-align: right; white-space: nowrap; }
  .crit-title { font-weight: 600; color: #0f172a; }
  .reason { color: #475569; margin-top: 2px; font-size: 8pt; }
  .human-note {
    background: #eff6ff;
    color: #1e40af;
    padding: 2px 5px;
    border-radius: 3px;
    margin-top: 3px;
    font-size: 8pt;
  }
  .badge {
    display: inline-block;
    padding: 2px 6px;
    border-radius: 4px;
    font-size: 7.8pt;
    font-weight: 700;
  }
  .badge-pass { background: #dcfce7; color: #166534; }
  .badge-fail { background: #fee2e2; color: #991b1b; }
  .badge-warn { background: #fef3c7; color: #92400e; }
  .badge-muted { background: #f1f5f9; color: #475569; }
  .alert-box {
    background: #fff7ed;
    border: 1px solid #fdba74;
    border-radius: 5px;
    padding: 7px 10px;
    margin-bottom: 10px;
    font-size: 8.5pt;
    color: #9a3412;
  }
  .missing-box {
    background: #fefce8;
    border: 1px solid #fde047;
    border-radius: 5px;
    padding: 7px 10px;
    margin-bottom: 10px;
    font-size: 8.5pt;
    color: #854d0e;
  }
  .section-sub { font-weight: 700; margin-bottom: 3px; }
  ul { margin: 3px 0 0 16px; padding: 0; }
  footer {
    margin-top: 14px;
    border-top: 1px solid #cbd5e1;
    padding-top: 7px;
    font-size: 7.8pt;
    color: #64748b;
  }
"""


def _impact_css_class(impact: str) -> str:
    if impact in {"eligible_pass", "exclusion_cleared"}:
        return "badge-pass"
    if impact in {"excluded_fail", "ineligible_fail"}:
        return "badge-fail"
    if impact in {"uncertain", "insufficient"}:
        return "badge-warn"
    return "badge-muted"


def _format_evidence_refs(row: ReportCriterionRow) -> str:
    if not row.evidences:
        return "—"
    return "；".join(f"{e.file_name} P{e.page}" for e in row.evidences[:3])


def _render_rows_html(rows: list[ReportCriterionRow]) -> str:
    parts: list[str] = []
    for r in rows:
        cls = _impact_css_class(r.effective_impact)
        reviewer = escape(r.human_reviewer_name or "CRA")
        human_html = (
            f"<div class='human-note'>人工复核（{reviewer}）：{escape(r.human_note)}</div>"
            if r.human_note
            else ""
        )
        badge_html = f"<span class='badge {cls}'>{escape(r.effective_label_zh)}</span>"
        parts.append(
            "<tr>"
            f"<td class='code'>{escape(r.criterion_code)}</td>"
            f"<td><div class='crit-title'>{escape(r.criterion_text)}</div>"
            f"<div class='reason'>{escape(r.reasoning)}</div>{human_html}</td>"
            f"<td class='ev-ref'>{escape(_format_evidence_refs(r))}</td>"
            f"<td class='verdict'>{badge_html}</td>"
            "</tr>"
        )
    return "".join(parts)


def render_report_html(report: ReportPayload) -> str:
    """Single clean clinical A4 HTML template rendered by WeasyPrint with CJK fonts."""
    alerts_html = ""
    if report.identity_discrepancies or report.queries:
        d_items = [
            f"<li>{escape(str(d.get('message', '')))}</li>" for d in report.identity_discrepancies
        ]
        q_items = [
            f"<li><strong>{escape(q.query_code)}</strong>：{escape(q.text)}"
            f"（{escape(q.created_by_name)}）</li>"
            for q in report.queries
        ]
        alerts_html = (
            "<section class='alert-box'>"
            "<div class='section-sub'>源文档矛盾提示与待澄清质疑</div>"
            f"<ul>{''.join(d_items + q_items)}</ul></section>"
        )

    missing_html = ""
    if report.missing_items:
        m_items = [
            f"<li><strong>[{escape(m.source)} · {escape(m.code)}]</strong> "
            f"{escape(m.title)} — {escape(m.reason)}</li>"
            for m in report.missing_items
        ]
        missing_html = (
            "<section class='missing-box'>"
            "<div class='section-sub'>缺项与待复核清单</div>"
            f"<ul>{''.join(m_items)}</ul></section>"
        )

    doc_rows = "".join(
        f"<tr><td>{escape(d.original_filename)}</td>"
        f"<td>{escape(d.document_category)}</td>"
        f"<td>{d.valid_page_count}/{d.page_count}</td>"
        f"<td>{d.filtered_page_count}</td>"
        f"<td>{escape(d.parse_provider)}</td></tr>"
        for d in report.documents
    )
    gen_str = report.generated_at.strftime("%Y-%m-%d %H:%M UTC")
    icf_str = report.icf_date.isoformat() if report.icf_date else "未填写"
    overall_cls = _impact_css_class(
        "excluded_fail"
        if report.overall_conclusion == "excluded_alert"
        else "eligible_pass"
        if report.overall_conclusion == "eligible_preliminary"
        else "uncertain"
    )
    exc_summary = (
        f"未触发 {report.stats.exclusion_cleared} · "
        f"触发 {report.stats.exclusion_triggered} · "
        f"待 PI {report.stats.pending_pi_count}"
    )
    footer_meta = (
        f"报告生成时间：{escape(gen_str)} ｜ 推理通道：{escape(report.llm_provider)} / "
        f"{escape(report.llm_model)} ｜ 人工复核改判：{report.stats.human_overridden_count} 项"
    )
    sub_line = (
        f"试验方案：{escape(report.study_code)} · {escape(report.study_name)} ｜ "
        f"中心：[{escape(report.site_code)}] {escape(report.site_name)}"
    )
    table_head = (
        "<thead><tr><th>编号</th><th>标准条文与客观医学依据</th>"
        "<th>证据页码</th><th style='text-align:right'>入组结论</th></tr></thead>"
    )

    return (
        f'<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8" />'
        f"<title>入组审核评估报告 - {escape(report.screening_id)}</title>"
        f"<style>{_REPORT_CSS}</style></head><body>"
        "<header><div>"
        '<div class="eyebrow">CLINICAL TRIAL ENROLLMENT SCREENING REPORT</div>'
        f"<h1>临床试验受试者入组审核评估报告</h1><p class='sub'>{sub_line}</p>"
        "</div><div class='right-box'>"
        f"<div class='sid'>{escape(report.screening_id)}</div>"
        f"<div style='margin-top:4px;'><span class='badge {overall_cls}'>"
        f"{escape(report.overall_conclusion_zh)}</span></div>"
        "</div></header>"
        "<div class='summary-grid'>"
        "<div class='summary-cell'><div class='label'>受试者筛选号（脱敏）</div>"
        f"<div class='val'>{escape(report.screening_id)} · {escape(report.workflow_status_zh)}"
        "</div></div>"
        "<div class='summary-cell'><div class='label'>人口学派生特征</div>"
        f"<div class='val'>{escape(report.derived_sex)} · {escape(report.derived_age_label)}"
        "</div></div>"
        "<div class='summary-cell'><div class='label'>ICF 签署 / 筛选基准日</div>"
        f"<div class='val'>{escape(icf_str)} / {report.screening_date.isoformat()}</div></div>"
        "<div class='summary-cell'><div class='label'>审核轮次与版本</div>"
        f"<div class='val'>Run v{report.run_number} · {escape(report.criteria_version_label)}"
        "</div></div></div>"
        f"{alerts_html}{missing_html}"
        f"<h2>一、入选标准逐条核对（符合 {report.stats.inclusion_passed}/"
        f"{report.stats.inclusion_total}）</h2>"
        f"<table>{table_head}<tbody>{_render_rows_html(report.inclusion_items)}</tbody></table>"
        f"<h2>二、排除标准逐条核对（{exc_summary}）</h2>"
        f"<table>{table_head}<tbody>{_render_rows_html(report.exclusion_items)}</tbody></table>"
        f"<h2>三、已摄取临床材料与脱敏质检统计（共 {len(report.documents)} 份）</h2>"
        "<table><thead><tr><th>文档名称</th><th>文档类别</th>"
        "<th>有效/总页</th><th>滤除废页</th><th>解析通道</th></tr></thead>"
        f"<tbody>{doc_rows or '<tr><td colspan="5">暂无已解析文档记录</td></tr>'}</tbody>"
        "</table>"
        f"<footer><div>{escape(report.gcp_disclaimer)}</div>"
        f"<div style='margin-top:3px;'>{footer_meta}</div></footer>"
        "</body></html>"
    )
