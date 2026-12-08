from datetime import UTC, datetime
from typing import Any

from app.cases.models import CaseDocument, DocumentParseStatus, ScreeningCase
from app.projects.models import Site, Study
from app.reports.html_template import render_report_html
from app.reports.schemas import (
    ReportCriterionRow,
    ReportDocumentSummary,
    ReportEvidenceItem,
    ReportMissingItem,
    ReportPayload,
    ReportQueryItem,
    ReportSummaryStats,
)
from app.schemas.criteria import IMPACT_LABELS_ZH, EligibilityImpact
from app.workflow_engine.models import AssessmentRun, CaseQuery, CriterionAssessment

GCP_DISCLAIMER_ZH = (
    "GCP 合规与医学免责声明：本报告基于已脱敏临床资料由辅助审核引擎自动生成并留存人工复核轨迹，"
    "仅用于临床监查员（CRA）与研究中心协调员（CRC）的资料核对与质疑管理，不构成临床医疗诊断，"
    "最终受试者入组资格必须由主要研究者（PI）结合医院原始病历确认并签批。"
)

WORKFLOW_LABELS_ZH: dict[str, str] = {
    "open": "审核中",
    "need_more_info": "退回补材",
    "finalized": "已定稿锁定",
    "amended": "修订重开",
    "deleting": "清理中",
}

CONCLUSION_LABELS_ZH: dict[str, str] = {
    "eligible_preliminary": "初筛符合方案标准（待 PI 最终签批）",
    "excluded_alert": "存在疑似排除/不符合项（待研究者确认）",
    "missing_info": "存在缺项或信息不足（待补充资料）",
    "pending_review": "待人工核对与确认",
}


def _resolve_label_zh(impact: str, fallback: str) -> str:
    try:
        return IMPACT_LABELS_ZH[EligibilityImpact(impact)]
    except ValueError:
        return fallback or impact


def build_report_payload(
    *,
    study: Study,
    site: Site,
    case: ScreeningCase,
    run: AssessmentRun,
    criteria_rows: list[CriterionAssessment],
    documents: list[CaseDocument],
    queries: list[CaseQuery],
) -> ReportPayload:
    """Assemble strictly PHI-free clinical screening report from persisted DB records."""
    sorted_rows = sorted(
        criteria_rows,
        key=lambda r: (0 if r.criterion_type == "inclusion" else 1, r.sort_order),
    )

    inclusion_items: list[ReportCriterionRow] = []
    exclusion_items: list[ReportCriterionRow] = []
    missing_items: list[ReportMissingItem] = []

    inc_passed = 0
    exc_cleared = 0
    exc_triggered = 0
    pending_pi = 0
    uncertain = 0
    insufficient = 0
    overridden = 0

    for row in sorted_rows:
        eff = row.human_verdict or row.eligibility_impact
        eff_zh = _resolve_label_zh(eff, row.impact_label_zh)
        if row.human_verdict is not None:
            overridden += 1

        evs: list[ReportEvidenceItem] = []
        for raw_ev in row.evidences_jsonb or []:
            if isinstance(raw_ev, dict):
                evs.append(
                    ReportEvidenceItem(
                        document_id=str(raw_ev.get("document_id", "")),
                        file_name=str(raw_ev.get("file_name", "")),
                        page=int(raw_ev.get("page", 0) or 0),
                        quote=str(raw_ev.get("quote", ""))[:240],
                    )
                )

        item = ReportCriterionRow(
            criterion_code=row.criterion_code,
            criterion_type=row.criterion_type,
            sort_order=row.sort_order,
            criterion_text=row.criterion_text,
            evidence_policy=row.evidence_policy,
            condition_match=row.condition_match,
            eligibility_impact=row.eligibility_impact,
            impact_label_zh=row.impact_label_zh,
            effective_impact=eff,
            effective_label_zh=eff_zh,
            reasoning=row.reasoning,
            evidences=evs,
            deterministic_check=row.deterministic_check_jsonb,
            human_verdict=row.human_verdict,
            human_note=row.human_note,
            human_reviewer_name=row.human_reviewer_name,
            human_reviewed_at=row.human_reviewed_at,
            needs_re_review=row.needs_re_review,
            inherited_from_run_id=row.inherited_from_run_id,
        )

        if row.criterion_type == "inclusion":
            inclusion_items.append(item)
            if eff == EligibilityImpact.ELIGIBLE_PASS.value:
                inc_passed += 1
        else:
            exclusion_items.append(item)
            if eff == EligibilityImpact.EXCLUSION_CLEARED.value:
                exc_cleared += 1
            elif eff == EligibilityImpact.EXCLUDED_FAIL.value:
                exc_triggered += 1

        if eff == EligibilityImpact.PENDING_PI_CONFIRMATION.value:
            pending_pi += 1
        elif eff == EligibilityImpact.UNCERTAIN.value:
            uncertain += 1
            missing_items.append(
                ReportMissingItem(
                    source="入排核查",
                    code=row.criterion_code,
                    title=row.criterion_text,
                    reason=row.human_note or row.reasoning or "需人工核对原始病历证据",
                )
            )
        elif eff == EligibilityImpact.INSUFFICIENT.value:
            insufficient += 1
            missing_items.append(
                ReportMissingItem(
                    source="资料缺失",
                    code=row.criterion_code,
                    title=row.criterion_text,
                    reason=row.human_note or row.reasoning or "缺少必需的客观检验/影像证明文件",
                )
            )

    active_queries = [q for q in queries if q.status == "open"]
    for q in active_queries:
        missing_items.append(
            ReportMissingItem(
                source="源文档质疑",
                code=q.query_code,
                title=q.text,
                reason=f"由 {q.created_by_name} 发起，待研究者澄清",
            )
        )

    icf_facts = (run.clinical_facts_jsonb or {}).get("icf_verification", {})
    icf_verified = bool(
        case.icf_date is not None
        or (isinstance(icf_facts, dict) and icf_facts.get("signed_record_found"))
    )

    doc_summaries = [
        ReportDocumentSummary(
            document_id=d.id,
            original_filename=d.original_filename,
            document_category=d.document_category,
            page_count=d.page_count,
            valid_page_count=d.valid_page_count,
            filtered_page_count=d.filtered_page_count,
            parse_provider=d.parse_provider,
        )
        for d in documents
        if d.parse_status == DocumentParseStatus.PARSED.value
    ]

    return ReportPayload(
        study_id=study.id,
        study_code=study.code,
        study_name=study.name,
        site_id=site.id,
        site_code=site.code,
        site_name=site.name,
        case_id=case.id,
        screening_id=case.screening_id,
        workflow_status=case.workflow_status,
        workflow_status_zh=WORKFLOW_LABELS_ZH.get(case.workflow_status, case.workflow_status),
        derived_sex=case.derived_sex or "未提取",
        derived_age_label=case.derived_age_label or "未提取",
        icf_date=case.icf_date,
        icf_verified=icf_verified,
        screening_date=case.screening_date,
        planned_dosing_date=case.planned_dosing_date,
        run_id=run.id,
        run_number=run.run_number,
        criteria_version_label=run.criteria_version_label,
        llm_provider=run.llm_provider or "deterministic_local",
        llm_model=run.llm_model or "clinical-rules-v1",
        overall_conclusion=run.overall_conclusion,
        overall_conclusion_zh=CONCLUSION_LABELS_ZH.get(
            run.overall_conclusion, run.overall_conclusion
        ),
        run_completed_at=run.completed_at,
        generated_at=datetime.now(UTC),
        stats=ReportSummaryStats(
            total_criteria=len(sorted_rows),
            inclusion_passed=inc_passed,
            inclusion_total=len(inclusion_items),
            exclusion_cleared=exc_cleared,
            exclusion_triggered=exc_triggered,
            pending_pi_count=pending_pi,
            uncertain_count=uncertain,
            insufficient_count=insufficient,
            human_overridden_count=overridden,
        ),
        documents=doc_summaries,
        identity_alert_level=case.identity_alert_level,
        identity_discrepancies=list(case.identity_discrepancies_jsonb or []),
        queries=[
            ReportQueryItem(
                query_code=q.query_code,
                text=q.text,
                status=q.status,
                created_by_name=q.created_by_name,
                created_at=q.created_at,
            )
            for q in active_queries
        ],
        missing_items=missing_items,
        inclusion_items=inclusion_items,
        exclusion_items=exclusion_items,
        gcp_disclaimer=GCP_DISCLAIMER_ZH,
    )


def _format_evidence_refs(row: ReportCriterionRow) -> str:
    if not row.evidences:
        return "—"
    refs = [f"{e.file_name} P{e.page}" for e in row.evidences[:3]]
    return "；".join(refs)


def render_report_markdown(report: ReportPayload) -> str:
    lines: list[str] = [
        f"# 临床试验受试者入组审核评估报告（{report.screening_id}）",
        "",
        f"- **试验方案**：`{report.study_code}` · {report.study_name}",
        f"- **研究中心**：[{report.site_code}] {report.site_name}",
        f"- **受试者筛选号**：`{report.screening_id}`（已执行 PII 脱敏）",
        f"- **人口学派生特征**：{report.derived_sex} · {report.derived_age_label}",
        f"- **ICF 签署核验**：{report.icf_date.isoformat() if report.icf_date else '未填写'}"
        f"（{'已核验' if report.icf_verified else '待核验'}）",
        f"- **筛选基准日期**：{report.screening_date.isoformat()}",
        f"- **审核轮次快照**：Run v{report.run_number} · 标准版本 `{report.criteria_version_label}`"
        f" · 引擎 `{report.llm_provider}/{report.llm_model}`",
        f"- **案例流转状态**：{report.workflow_status_zh}",
        f"- **综合初筛结论**：**{report.overall_conclusion_zh}**",
        "",
        "## 一、评估统计与资料质检概览",
        "",
        f"- 入选符合：**{report.stats.inclusion_passed}/{report.stats.inclusion_total}**"
        f" ｜ 未触发排除：**{report.stats.exclusion_cleared}**"
        f" ｜ 触发排除：**{report.stats.exclusion_triggered}**"
        f" ｜ 待 PI 问诊：**{report.stats.pending_pi_count}**"
        f" ｜ 待人工确认：**{report.stats.uncertain_count}**"
        f" ｜ 信息不足：**{report.stats.insufficient_count}**"
        f" ｜ 人工复核改判：**{report.stats.human_overridden_count}**",
        "",
    ]

    if report.documents:
        lines.append("| 文档名称 | 分类 | 有效页 / 总页 | 滤除废页 | 解析通道 |")
        lines.append("| --- | --- | --- | --- | --- |")
        for d in report.documents:
            lines.append(
                f"| {d.original_filename} | {d.document_category} | "
                f"{d.valid_page_count}/{d.page_count} | {d.filtered_page_count} | "
                f"{d.parse_provider} |"
            )
        lines.append("")

    if report.identity_discrepancies or report.queries:
        lines.append("## 二、源文档矛盾提示与未关闭质疑")
        lines.append("")
        for disc in report.identity_discrepancies:
            lines.append(f"- **[系统提示]** {disc.get('message', '')}")
        for q in report.queries:
            lines.append(f"- **[{q.query_code}]** {q.text}（{q.created_by_name}）")
        lines.append("")

    if report.missing_items:
        lines.append("## 三、缺项与待复核行动清单")
        lines.append("")
        for m in report.missing_items:
            lines.append(f"- **[{m.source} · {m.code}]** {m.title} — {m.reason}")
        lines.append("")

    def _append_table(title: str, rows: list[ReportCriterionRow]) -> None:
        lines.append(f"## {title}")
        lines.append("")
        lines.append("| 编号 | 标准条文 | 业务入组结论 | 客观依据与人工批注 | 证据页码 |")
        lines.append("| --- | --- | --- | --- | --- |")
        for r in rows:
            note = r.reasoning.replace("\n", " ")
            if r.human_note:
                note = f"{note}；**人工复核（{r.human_reviewer_name or 'CRA'}）**：{r.human_note}"
            lines.append(
                f"| {r.criterion_code} | {r.criterion_text.replace('|', '｜')} | "
                f"**{r.effective_label_zh}** | {note.replace('|', '｜')} | "
                f"{_format_evidence_refs(r).replace('|', '｜')} |"
            )
        lines.append("")

    _append_table("四、入选标准逐条核对明细", report.inclusion_items)
    _append_table("五、排除标准逐条核对明细", report.exclusion_items)

    lines.extend(["---", "", f"> {report.gcp_disclaimer}", ""])
    return "\n".join(lines)


def render_report_json(report: ReportPayload) -> dict[str, Any]:
    """Export both canonical structured report and Dify/assessment-table compatible sections."""
    base = report.model_dump(mode="json")
    base["评估表兼容视图"] = {
        "受试者筛选号": report.screening_id,
        "试验方案": f"{report.study_code} ({report.criteria_version_label})",
        "审核轮次": f"Run v{report.run_number}",
        "综合结论": report.overall_conclusion_zh,
        "入选标准评估": [
            {
                "序号": r.criterion_code,
                "评估内容": r.criterion_text,
                "客观匹配": r.condition_match,
                "业务入组结论": r.effective_label_zh,
                "备注": r.human_note or r.reasoning,
                "证据页码": _format_evidence_refs(r),
            }
            for r in report.inclusion_items
        ],
        "排除标准评估": [
            {
                "序号": r.criterion_code,
                "评估内容": r.criterion_text,
                "客观匹配": r.condition_match,
                "业务入组结论": r.effective_label_zh,
                "备注": r.human_note or r.reasoning,
                "证据页码": _format_evidence_refs(r),
            }
            for r in report.exclusion_items
        ],
    }
    return base


__all__ = [
    "CONCLUSION_LABELS_ZH",
    "GCP_DISCLAIMER_ZH",
    "WORKFLOW_LABELS_ZH",
    "build_report_payload",
    "render_report_html",
    "render_report_json",
    "render_report_markdown",
]
