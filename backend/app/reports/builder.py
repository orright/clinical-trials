from datetime import UTC, datetime
from typing import Any

from app.cases.models import CaseDocument, DocumentParseStatus, ScreeningCase
from app.cases.review_status import derive_review_date, derive_review_status
from app.projects.models import Site, Study
from app.reports.html_template import render_report_html
from app.reports.schemas import (
    ReportCriterionRow,
    ReportDocumentSummary,
    ReportEvidenceItem,
    ReportFinalConclusion,
    ReportMissingItem,
    ReportPatientProfile,
    ReportPayload,
    ReportQueryItem,
    ReportSummaryStats,
)
from app.schemas.criteria import IMPACT_LABELS_ZH, EligibilityImpact
from app.workflow_engine.models import (
    AssessmentRun,
    AssessmentRunStatus,
    CaseQuery,
    CriterionAssessment,
)
from app.workflow_engine.stage3_synthesizer import (
    build_deterministic_report_synthesis,
    enforce_final_conclusion_consistency,
)

REPORT_TITLE_ZH = "筛选期入选评估"

GCP_DISCLAIMER_ZH = (
    "GCP 合规与医学免责声明：本报告基于已脱敏临床资料由辅助审核引擎自动生成并留存人工复核轨迹，"
    "仅用于临床监查员（CRA）与研究中心协调员（CRC）的资料核对与质控，不构成临床医疗诊断，"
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


def resolve_report_verdict(criterion_type: str, effective_impact: str) -> tuple[str, str, str]:
    """Return (emoji_icon, tone, zh_label) for the 4-section 筛选期入选评估 report."""
    if criterion_type == "inclusion":
        if effective_impact == EligibilityImpact.ELIGIBLE_PASS.value:
            return "✅", "pass", "满足"
        if effective_impact == EligibilityImpact.INELIGIBLE_FAIL.value:
            return "❌", "fail", "不满足"
        if effective_impact == EligibilityImpact.INSUFFICIENT.value:
            return "⚠️", "warn", "信息不足"
        if effective_impact == EligibilityImpact.PENDING_PI_CONFIRMATION.value:
            return "⚠️", "warn", "待确认（待PI问诊确认）"
        if effective_impact == EligibilityImpact.NOT_APPLICABLE.value:
            return "✅", "pass", "不适用"
        return "⚠️", "warn", "待确认"

    # Exclusion criteria: never use bare 符合/不符合 alone
    if effective_impact == EligibilityImpact.EXCLUSION_CLEARED.value:
        return "✅", "pass", "未触发（符合入组要求）"
    if effective_impact == EligibilityImpact.EXCLUDED_FAIL.value:
        return "❌", "fail", "触发"
    if effective_impact == EligibilityImpact.INSUFFICIENT.value:
        return "⚠️", "warn", "信息不足"
    if effective_impact == EligibilityImpact.PENDING_PI_CONFIRMATION.value:
        return "⚠️", "warn", "待确认（待PI问诊确认）"
    if effective_impact == EligibilityImpact.NOT_APPLICABLE.value:
        return "✅", "pass", "未触发（不适用，符合入组要求）"
    return "⚠️", "warn", "待确认"


def _dedupe_list(items: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for raw in items:
        s = raw.strip()
        if s and s not in seen:
            seen.add(s)
            out.append(s)
    return out


def build_report_payload(
    *,
    study: Study,
    site: Site,
    case: ScreeningCase,
    run: AssessmentRun,
    criteria_rows: list[CriterionAssessment],
    documents: list[CaseDocument],
    queries: list[CaseQuery],
    protocol_version: str | None = None,
) -> ReportPayload:
    """Assemble strictly PHI-free 4-section 筛选期入选评估 report from persisted DB records."""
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

    criteria_dicts: list[dict[str, Any]] = []
    for row in sorted_rows:
        eff = row.human_verdict or row.eligibility_impact
        eff_zh = _resolve_label_zh(eff, row.impact_label_zh)
        v_icon, v_tone, v_label = resolve_report_verdict(row.criterion_type, eff)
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
            verdict_icon=v_icon,
            verdict_tone=v_tone,
            verdict_label=v_label,
            reasoning=row.reasoning,
            evidences=evs,
            deterministic_check=row.deterministic_check_jsonb,
            human_verdict=row.human_verdict,
            human_note=row.human_note,
            human_reviewer_name=row.human_reviewer_name,
            human_reviewed_at=row.human_reviewed_at,
            needs_re_review=bool(row.needs_re_review),
            inherited_from_run_id=row.inherited_from_run_id,
        )
        criteria_dicts.append(
            {
                "criterion_code": row.criterion_code,
                "criterion_type": row.criterion_type,
                "criterion_text": row.criterion_text,
                "eligibility_impact": row.eligibility_impact,
                "human_verdict": row.human_verdict,
                "human_note": row.human_note,
                "reasoning": row.reasoning,
                "needs_re_review": row.needs_re_review,
            }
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

    # Assemble structured synthesis from persisted run.report_synthesis_jsonb (no LLM on download)
    det_synthesis = build_deterministic_report_synthesis(
        clinical_facts=dict(run.clinical_facts_jsonb or {}),
        criteria_items=criteria_dicts,
        derived_sex=case.derived_sex,
        derived_age_label=case.derived_age_label,
        identity_discrepancies=list(case.identity_discrepancies_jsonb or []),
        open_queries=[{"query_code": q.query_code, "text": q.text} for q in active_queries],
    )
    stored: dict[str, Any] = (
        run.report_synthesis_jsonb if isinstance(run.report_synthesis_jsonb, dict) else {}
    )
    raw_profile = stored.get("patient_profile")
    stored_profile: dict[str, Any] = raw_profile if isinstance(raw_profile, dict) else {}
    demographics = (
        str(stored_profile.get("demographics") or "").strip()
        or det_synthesis["patient_profile"]["demographics"]
    )
    core_diag = (
        str(stored_profile.get("core_diagnosis_and_status") or "").strip()
        or det_synthesis["patient_profile"]["core_diagnosis_and_status"]
    )

    stored_risks = (
        [str(x) for x in stored.get("key_risk_alerts", []) if isinstance(x, str) and x.strip()]
        if isinstance(stored.get("key_risk_alerts"), list)
        else []
    )
    key_risk_alerts = _dedupe_list(stored_risks + det_synthesis["key_risk_alerts"])

    stored_missing = (
        [str(x) for x in stored.get("missing_materials", []) if isinstance(x, str) and x.strip()]
        if isinstance(stored.get("missing_materials"), list)
        else []
    )
    missing_materials = _dedupe_list(stored_missing + det_synthesis["missing_materials"])

    raw_conc = stored.get("final_conclusion")
    stored_conc: dict[str, Any] = raw_conc if isinstance(raw_conc, dict) else {}
    enforced_conc = enforce_final_conclusion_consistency(
        criteria_dicts,
        str(stored_conc.get("recommendation_code") or stored_conc.get("recommendation_label") or "")
        or None,
        str(stored_conc.get("reason") or ""),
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

    review_status, review_status_zh = derive_review_status(
        workflow_status=case.workflow_status,
        latest_run_status=run.status,
        has_completed_run=run.status == AssessmentRunStatus.COMPLETED.value,
    )
    review_date = derive_review_date(run.completed_at)
    resolved_protocol_version = (
        protocol_version if protocol_version is not None else run.protocol_version
    )

    return ReportPayload(
        report_title=REPORT_TITLE_ZH,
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
        review_status=review_status.value,
        review_status_zh=review_status_zh,
        derived_sex=case.derived_sex or "未提取",
        derived_age_label=case.derived_age_label or "未提取",
        icf_date=case.icf_date,
        icf_verified=icf_verified,
        screening_date=case.screening_date,
        review_date=review_date,
        planned_dosing_date=case.planned_dosing_date,
        run_id=run.id,
        run_number=run.run_number,
        criteria_version_label=run.criteria_version_label,
        protocol_version=resolved_protocol_version,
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
        patient_profile=ReportPatientProfile(
            demographics=demographics,
            core_diagnosis_and_status=core_diag,
        ),
        key_risk_alerts=key_risk_alerts,
        missing_materials=missing_materials,
        final_conclusion=ReportFinalConclusion(**enforced_conc),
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
        return ""
    refs = [f"{e.file_name} P{e.page}" for e in row.evidences[:3]]
    return "；".join(refs)


def format_criterion_evidence_text(row: ReportCriterionRow) -> str:
    """Format evidence & scoring narrative with human override precedence and page citations."""
    parts: list[str] = []
    if row.reasoning.strip():
        parts.append(row.reasoning.strip())
    if row.human_note:
        reviewer = row.human_reviewer_name or "CRA"
        parts.append(f"人工复核结论（{reviewer}）：{row.human_note.strip()}")
    refs = _format_evidence_refs(row)
    if refs:
        parts.append(f"溯源页码：{refs}")
    return " ".join(parts) if parts else "暂无进一步医学证据描述。"


def render_report_markdown(report: ReportPayload) -> str:
    """Render canonical 4-section 筛选期入选评估 Markdown report."""
    proto_ver = report.protocol_version or "—"
    audit_date_str = (report.review_date or report.screening_date).isoformat()
    lines: list[str] = [
        f"# {report.report_title}",
        "",
        f"- **试验方案**：`{report.study_code}` · {report.study_name}",
        f"- **方案版本号**：`{proto_ver}`",
        f"- **研究中心**：[{report.site_code}] {report.site_name}",
        f"- **受试者筛选号**：`{report.screening_id}`（已执行 PII 脱敏）",
        f"- **ICF 签署核验**：{'已核验' if report.icf_verified else '待核验'}",
        f"- **审核日期**：{audit_date_str}",
        f"- **审核状态**：{report.review_status_zh} ｜ **审核轮次**：Run v{report.run_number}",
        "",
        "## 一、 患者基本医学画像",
        "",
        f"- **人口学特征**：{report.patient_profile.demographics}",
        f"- **核心诊断及现状**：{report.patient_profile.core_diagnosis_and_status}",
        "",
        "## 二、 纳入标准审核（Inclusion Criteria）",
        "",
    ]

    for idx, r in enumerate(report.inclusion_items, start=1):
        lines.append(f"- **[纳入标准 {idx}]**：{r.criterion_text}")
        lines.append(f"  - **判定结果**：{r.verdict_icon} {r.verdict_label}")
        lines.append(f"  - **医学证据与评分**：{format_criterion_evidence_text(r)}")

    lines.extend(["", "## 三、 排除标准审核（Exclusion Criteria）", ""])
    for idx, r in enumerate(report.exclusion_items, start=1):
        lines.append(f"- **[排除标准 {idx}]**：{r.criterion_text}")
        lines.append(f"  - **判定结果**：{r.verdict_icon} {r.verdict_label}")
        lines.append(f"  - **医学证据与评分**：{format_criterion_evidence_text(r)}")

    lines.extend(["", "## 四、 综合医学分析与最终结论", ""])
    lines.append("- **关键异常风险提示**：")
    if report.key_risk_alerts:
        for idx, alert in enumerate(report.key_risk_alerts, start=1):
            lines.append(f"  {idx}. {alert}")
    else:
        lines.append("  1. 暂无显著异常风险提示。")

    lines.append("- **缺失材料清单**：")
    if report.missing_materials:
        for idx, item in enumerate(report.missing_materials, start=1):
            lines.append(f"  {idx}. {item}")
    else:
        lines.append("  1. 暂无明显缺失材料。")

    lines.append(
        f"- **最终入组结论**：**{report.final_conclusion.recommendation_label}**"
        f" 理由：{report.final_conclusion.reason}"
    )

    lines.extend(["", "---", "", f"> {report.gcp_disclaimer}", ""])
    return "\n".join(lines)


def render_report_json(report: ReportPayload) -> dict[str, Any]:
    """Export canonical structured report plus assessment-table compatible view."""
    base = report.model_dump(mode="json")
    base["评估表兼容视图"] = {
        "报告标题": report.report_title,
        "受试者筛选号": report.screening_id,
        "试验方案": f"{report.study_code} ({report.protocol_version or '—'})",
        "方案版本号": report.protocol_version or "—",
        "审核状态": report.review_status_zh,
        "审核日期": (report.review_date or report.screening_date).isoformat(),
        "审核轮次": f"Run v{report.run_number}",
        "最终入组结论": (
            f"{report.final_conclusion.recommendation_label} {report.final_conclusion.reason}"
        ),
        "入选标准评估": [
            {
                "序号": r.criterion_code,
                "评估内容": r.criterion_text,
                "客观匹配": r.condition_match,
                "判定结果": f"{r.verdict_icon} {r.verdict_label}",
                "业务入组结论": r.effective_label_zh,
                "备注": format_criterion_evidence_text(r),
                "证据页码": _format_evidence_refs(r) or "—",
            }
            for r in report.inclusion_items
        ],
        "排除标准评估": [
            {
                "序号": r.criterion_code,
                "评估内容": r.criterion_text,
                "客观匹配": r.condition_match,
                "判定结果": f"{r.verdict_icon} {r.verdict_label}",
                "业务入组结论": r.effective_label_zh,
                "备注": format_criterion_evidence_text(r),
                "证据页码": _format_evidence_refs(r) or "—",
            }
            for r in report.exclusion_items
        ],
    }
    return base


__all__ = [
    "CONCLUSION_LABELS_ZH",
    "GCP_DISCLAIMER_ZH",
    "REPORT_TITLE_ZH",
    "WORKFLOW_LABELS_ZH",
    "build_report_payload",
    "format_criterion_evidence_text",
    "render_report_html",
    "render_report_json",
    "render_report_markdown",
    "resolve_report_verdict",
]
