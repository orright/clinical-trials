"""Stage 3: Structured clinical report synthesis with PII-redacted LLM & deterministic guardrail."""

import json
from datetime import UTC, datetime
from typing import Any

import httpx

from app.core.config import get_settings
from app.privacy.endpoints import assert_endpoint_allowed
from app.schemas.criteria import EligibilityImpact
from app.workflow_engine.stage1_extractor import RedactedDocInput

RECOMMEND_ENROLL = "recommend_enroll"
NOT_RECOMMEND_ENROLL = "not_recommend_enroll"
PENDING_ADDITIONAL_INFO = "pending_additional_info"

RECOMMENDATION_LABELS_ZH: dict[str, str] = {
    RECOMMEND_ENROLL: "【建议入组】",
    NOT_RECOMMEND_ENROLL: "【不建议入组】",
    PENDING_ADDITIONAL_INFO: "【待补充材料后再评估】",
}

_LLM_TIMEOUT = httpx.Timeout(90.0, connect=15.0)


def _normalize_recommendation_code(raw: str | None) -> str | None:
    if not raw:
        return None
    text = raw.strip()
    if text in RECOMMENDATION_LABELS_ZH:
        return text
    if "不建议入组" in text:
        return NOT_RECOMMEND_ENROLL
    if "待补充" in text or "再评估" in text:
        return PENDING_ADDITIONAL_INFO
    if "建议入组" in text:
        return RECOMMEND_ENROLL
    return None


def _criterion_effective_impact(item: dict[str, Any]) -> str:
    return str(
        item.get("human_verdict")
        or item.get("effective_impact")
        or item.get("eligibility_impact")
        or ""
    )


def enforce_final_conclusion_consistency(
    criteria_items: list[dict[str, Any]],
    proposed_code: str | None,
    proposed_reason: str = "",
) -> dict[str, str]:
    """Deterministically enforce consistency between per-criterion verdicts and final conclusion.

    Hard clinical safety invariants:
    1. If ANY inclusion criterion is not met (`ineligible_fail`) OR ANY exclusion criterion
       is triggered (`excluded_fail`), MUST output `【不建议入组】` — NEVER `【建议入组】`.
    2. If no hard failure exists, but ANY criterion is `insufficient` (missing objective data),
       MUST NOT output `【建议入组】`; downgrade to `【待补充材料后再评估】`.
    3. Never upgrade a proposed `【不建议入组】` to `【建议入组】`.
    """
    failed_inclusions: list[str] = []
    triggered_exclusions: list[str] = []
    insufficient_codes: list[str] = []
    uncertain_codes: list[str] = []
    pending_pi_codes: list[str] = []

    for item in criteria_items:
        code = str(item.get("criterion_code") or "")
        ctype = str(item.get("criterion_type") or "")
        eff = _criterion_effective_impact(item)
        if ctype == "inclusion" and eff == EligibilityImpact.INELIGIBLE_FAIL.value:
            failed_inclusions.append(code)
        elif ctype == "exclusion" and eff == EligibilityImpact.EXCLUDED_FAIL.value:
            triggered_exclusions.append(code)
        elif eff == EligibilityImpact.INSUFFICIENT.value:
            insufficient_codes.append(code)
        elif eff == EligibilityImpact.UNCERTAIN.value or bool(item.get("needs_re_review")):
            uncertain_codes.append(code)
        elif eff == EligibilityImpact.PENDING_PI_CONFIRMATION.value:
            pending_pi_codes.append(code)

    normalized_code = _normalize_recommendation_code(proposed_code)
    clean_reason = proposed_reason.strip()

    # Rule 1: Any inclusion fail or exclusion trigger -> strictly NOT_RECOMMEND_ENROLL
    if failed_inclusions or triggered_exclusions:
        detail_parts: list[str] = []
        if failed_inclusions:
            detail_parts.append(f"纳入标准不满足（{', '.join(failed_inclusions)}）")
        if triggered_exclusions:
            detail_parts.append(f"排除标准已触发（{', '.join(triggered_exclusions)}）")
        guard_note = f"经逐条入排核查一致性校验：存在{'且'.join(detail_parts)}，不符合入组条件。"
        if normalized_code == NOT_RECOMMEND_ENROLL and clean_reason:
            final_reason = clean_reason
        elif clean_reason:
            final_reason = f"{guard_note} 原分析备注：{clean_reason}"
        else:
            final_reason = f"{guard_note} 建议由主要研究者（PI）结合原始病历最终确认排除。"
        return {
            "recommendation_code": NOT_RECOMMEND_ENROLL,
            "recommendation_label": RECOMMENDATION_LABELS_ZH[NOT_RECOMMEND_ENROLL],
            "reason": final_reason,
        }

    # Rule 2: Missing objective data (`insufficient`) -> cannot recommend direct enrollment
    if insufficient_codes:
        guard_note = (
            f"当前存在 {len(insufficient_codes)} 项标准缺少必需客观材料"
            f"（{', '.join(insufficient_codes[:6])}），需补齐材料后再行评估。"
        )
        if normalized_code == NOT_RECOMMEND_ENROLL:
            return {
                "recommendation_code": NOT_RECOMMEND_ENROLL,
                "recommendation_label": RECOMMENDATION_LABELS_ZH[NOT_RECOMMEND_ENROLL],
                "reason": clean_reason or guard_note,
            }
        if normalized_code == PENDING_ADDITIONAL_INFO and clean_reason:
            final_reason = clean_reason
        elif clean_reason:
            final_reason = f"{guard_note} {clean_reason}"
        else:
            final_reason = guard_note
        return {
            "recommendation_code": PENDING_ADDITIONAL_INFO,
            "recommendation_label": RECOMMENDATION_LABELS_ZH[PENDING_ADDITIONAL_INFO],
            "reason": final_reason,
        }

    # Rule 3: No hard fail and no missing objective data
    if normalized_code in RECOMMENDATION_LABELS_ZH:
        if not clean_reason:
            if normalized_code == RECOMMEND_ENROLL:
                clean_reason = (
                    "受试者符合核心纳入标准且未触发排除标准，建议结合研究者临床评估后入组。"
                )
            elif normalized_code == PENDING_ADDITIONAL_INFO:
                clean_reason = (
                    "部分条文尚需研究者结合原始资料进一步确认或补充证明材料后再行入组评估。"
                )
            else:
                clean_reason = "经综合临床评估暂不建议入组，请由主要研究者最终确认。"
        return {
            "recommendation_code": normalized_code,
            "recommendation_label": RECOMMENDATION_LABELS_ZH[normalized_code],
            "reason": clean_reason,
        }

    if uncertain_codes:
        return {
            "recommendation_code": PENDING_ADDITIONAL_INFO,
            "recommendation_label": RECOMMENDATION_LABELS_ZH[PENDING_ADDITIONAL_INFO],
            "reason": (
                f"核心客观标准未见触发排除，但存在 {len(uncertain_codes)} 项待人工确认条文"
                f"（{', '.join(uncertain_codes[:6])}），建议补充核实或由研究者确认后再评估。"
            ),
        }

    pi_suffix = (
        f"（另需研究者问诊确认：{', '.join(pending_pi_codes[:6])}）" if pending_pi_codes else ""
    )
    return {
        "recommendation_code": RECOMMEND_ENROLL,
        "recommendation_label": RECOMMENDATION_LABELS_ZH[RECOMMEND_ENROLL],
        "reason": (
            f"受试者满足全部已评估纳入标准，且未触发排除标准{pi_suffix}，"
            "最终入组资格须由主要研究者（PI）确认并签批。"
        ),
    }


def _dedupe_strings(items: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for raw in items:
        s = raw.strip()
        if s and s not in seen:
            seen.add(s)
            result.append(s)
    return result


def build_deterministic_report_synthesis(
    *,
    clinical_facts: dict[str, Any],
    criteria_items: list[dict[str, Any]],
    derived_sex: str = "",
    derived_age_label: str = "",
    identity_discrepancies: list[dict[str, Any]] | None = None,
    open_queries: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Build 4-section synthesis deterministically from redacted clinical facts & verdicts."""
    demo = clinical_facts.get("demographics", {}) if isinstance(clinical_facts, dict) else {}
    labs = clinical_facts.get("labs", {}) if isinstance(clinical_facts, dict) else {}
    meds = clinical_facts.get("medication_orders", {}) if isinstance(clinical_facts, dict) else {}
    llm_summary = clinical_facts.get("llm_summary", {}) if isinstance(clinical_facts, dict) else {}
    diagnoses = clinical_facts.get("diagnoses", []) if isinstance(clinical_facts, dict) else []

    sex = str(demo.get("sex") or derived_sex or "").strip()
    age_check = demo.get("age_check") if isinstance(demo.get("age_check"), dict) else None
    age_label = str((age_check or {}).get("label_zh") or derived_age_label or "").strip()
    height_cm = demo.get("height_cm")

    demo_parts: list[str] = []
    if sex and sex != "未提取":
        demo_parts.append(f"{sex}性" if sex in {"男", "女"} else sex)
    if age_label and age_label != "未提取":
        demo_parts.append(age_label)
    if height_cm is not None:
        demo_parts.append(f"身高 {height_cm} cm")
    demographics_text = (
        "，".join(demo_parts) + "。" if demo_parts else "已脱敏资料中暂未提取到完整人口学信息。"
    )

    diag_parts: list[str] = []
    if isinstance(llm_summary, dict) and str(llm_summary.get("summary_zh") or "").strip():
        diag_parts.append(str(llm_summary["summary_zh"]).strip())
    elif isinstance(llm_summary, dict) and str(llm_summary.get("primary_diagnosis") or "").strip():
        diag_parts.append(f"核心诊断：{str(llm_summary['primary_diagnosis']).strip()}。")
    elif diagnoses and isinstance(diagnoses[0], dict) and diagnoses[0].get("quote"):
        diag_parts.append(f"病历摘录诊断相关记录：{str(diagnoses[0]['quote']).strip()}。")

    ua_records = labs.get("uric_acid", []) if isinstance(labs, dict) else []
    if ua_records and isinstance(ua_records, list):
        peak_ua = max(ua_records, key=lambda r: float(r.get("value_umol_l", 0) or 0))
        diag_parts.append(f"基线峰值血尿酸 {peak_ua.get('value_umol_l')} μmol/L。")

    if not diag_parts:
        diag_parts.append(
            "已完成已上传脱敏病历与检验单的自动抽取与入排比对，详见下方逐条医学证据。"
        )

    # Key abnormal risk alerts
    risk_alerts: list[str] = []
    for item in criteria_items:
        eff = _criterion_effective_impact(item)
        code = str(item.get("criterion_code") or "")
        reason = str(item.get("human_note") or item.get("reasoning") or "").strip()
        if eff == EligibilityImpact.EXCLUDED_FAIL.value:
            detail = reason or str(item.get("criterion_text", ""))
            risk_alerts.append(f"触发排除标准（{code}）：{detail}")
        elif eff == EligibilityImpact.INELIGIBLE_FAIL.value:
            detail = reason or str(item.get("criterion_text", ""))
            risk_alerts.append(f"未满足纳入标准（{code}）：{detail}")

    if ua_records and isinstance(ua_records, list):
        threshold = float((age_check or {}).get("uric_acid_threshold_umol_l") or 387.0)
        peak_val = max(float(r.get("value_umol_l", 0) or 0) for r in ua_records)
        if peak_val > threshold:
            risk_alerts.append(
                f"高尿酸血症 / 肿瘤溶解综合征（TLS）风险：基线峰值血尿酸 {peak_val:.1f} μmol/L"
                f"（高于阈值 {threshold:.0f} μmol/L），需严密监测尿酸及电解质变化。"
            )

    alt_check = labs.get("alt_uln_check", {}) if isinstance(labs, dict) else {}
    ast_check = labs.get("ast_uln_check", {}) if isinstance(labs, dict) else {}
    if alt_check.get("worst_exceeds_threshold") or ast_check.get("worst_exceeds_threshold"):
        risk_alerts.append(
            "肝功能异常风险：窗口期内转氨酶（ALT/AST）超过 2.5×ULN 阈值，需研究者重点复核。"
        )

    egfr_check = labs.get("egfr_check") if isinstance(labs, dict) else None
    if isinstance(egfr_check, dict) and egfr_check.get("below_60_threshold"):
        egfr_val = egfr_check.get("egfr_ml_min_173m2")
        risk_alerts.append(
            f"肾功能不全风险：Bedside Schwartz 估算 eGFR = {egfr_val} ml/(min·1.73m²) < 60。"
        )

    nephro_hits = meds.get("nephrotoxic_hits", []) if isinstance(meds, dict) else []
    if nephro_hits:
        drugs = "、".join(
            str(h.get("matched_drug", "")) for h in nephro_hits if h.get("matched_drug")
        )
        if drugs:
            risk_alerts.append(
                f"合并用药风险：医嘱中检出潜在肾毒性药物（{drugs}），需核实给药时间窗与禁忌。"
            )

    for disc in identity_discrepancies or []:
        msg = str(disc.get("message") or "").strip()
        if msg:
            risk_alerts.append(f"源文档口径差异提示：{msg}")

    # Missing materials
    missing_materials: list[str] = []
    for item in criteria_items:
        eff = _criterion_effective_impact(item)
        code = str(item.get("criterion_code") or "")
        text = str(item.get("criterion_text") or "").strip()
        reason = str(item.get("human_note") or item.get("reasoning") or "").strip()
        if eff == EligibilityImpact.INSUFFICIENT.value:
            missing_materials.append(f"[{code}] {reason or text}")
        elif eff == EligibilityImpact.UNCERTAIN.value:
            missing_materials.append(f"[{code}] 待人工核实：{reason or text}")

    for q in open_queries or []:
        q_code = str(q.get("query_code") or "")
        q_text = str(q.get("text") or "").strip()
        if q_text:
            missing_materials.append(f"[{q_code}] {q_text}" if q_code else q_text)

    conclusion = enforce_final_conclusion_consistency(criteria_items, None, "")

    return {
        "patient_profile": {
            "demographics": demographics_text,
            "core_diagnosis_and_status": " ".join(diag_parts),
        },
        "key_risk_alerts": _dedupe_strings(risk_alerts),
        "missing_materials": _dedupe_strings(missing_materials),
        "final_conclusion": conclusion,
        "synthesis_source": "deterministic_local",
        "generated_at": datetime.now(UTC).isoformat(),
    }


async def synthesize_report_narrative(
    *,
    docs: list[RedactedDocInput],
    clinical_facts: dict[str, Any],
    criteria_items: list[dict[str, Any]],
    derived_sex: str = "",
    derived_age_label: str = "",
    http_client: httpx.AsyncClient | None = None,
) -> dict[str, Any]:
    """Stage 3: Generate 4-section narrative from REDACTED text & verdicts with guardrail."""
    baseline = build_deterministic_report_synthesis(
        clinical_facts=clinical_facts,
        criteria_items=criteria_items,
        derived_sex=derived_sex,
        derived_age_label=derived_age_label,
    )
    settings = get_settings()
    if not settings.llm_api_key.strip() or settings.app_env == "test":
        return baseline

    endpoint = f"{settings.llm_base_url.rstrip('/')}/chat/completions"
    assert_endpoint_allowed(endpoint)

    compact_corpus = "\n\n".join(
        f"## {d.file_name}\n"
        + "\n".join(f"[Page {p}] {txt[:900]}" for p, txt in d.pages if txt.strip())
        for d in docs
    )[:16000]

    criteria_digest = [
        {
            "code": c.get("criterion_code"),
            "type": c.get("criterion_type"),
            "text": c.get("criterion_text"),
            "effective_impact": _criterion_effective_impact(c),
            "reasoning": c.get("human_note") or c.get("reasoning"),
        }
        for c in criteria_items
    ]
    user_payload = {
        "clinical_facts": clinical_facts,
        "criteria_results": criteria_digest,
        "redacted_corpus_excerpt": compact_corpus,
    }
    sys_prompt = (
        "你是临床试验医学审核报告撰写专家。请仅基于已脱敏病历文本与逐条入排核查结果，"
        "严格禁止编造任何姓名、身份证号或病历未记载数据，输出结构化 JSON 对象：\n"
        "{\n"
        '  "patient_profile": {\n'
        '    "demographics": "人口学特征（性别、精确年龄、民族等已脱敏客观信息）",\n'
        '    "core_diagnosis_and_status": "核心诊断、当前治疗阶段与主要伴随临床状态"\n'
        "  },\n"
        '  "key_risk_alerts": ["关键异常风险提示1", "关键异常风险提示2"],\n'
        '  "missing_materials": ["缺失材料或待补充核查项1", "缺失材料2"],\n'
        '  "final_conclusion": {\n'
        '    "recommendation_code": '
        '"recommend_enroll 或 not_recommend_enroll 或 pending_additional_info",\n'
        '    "reason": "综合医学分析理由（不得与逐条结论矛盾：'
        '任一排除触发或纳入不满足严禁输出 recommend_enroll）"\n'
        "  }\n"
        "}"
    )
    body = {
        "model": settings.llm_model,
        "temperature": 0,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": sys_prompt},
            {"role": "user", "content": json.dumps(user_payload, ensure_ascii=False)},
        ],
    }
    headers = {
        "Authorization": f"Bearer {settings.llm_api_key}",
        "Content-Type": "application/json",
    }

    own_client = http_client is None
    client = http_client or httpx.AsyncClient(timeout=_LLM_TIMEOUT)
    try:
        resp = await client.post(endpoint, json=body, headers=headers)
        resp.raise_for_status()
        parsed = json.loads(resp.json()["choices"][0]["message"]["content"])
        if not isinstance(parsed, dict):
            return baseline

        raw_profile = parsed.get("patient_profile")
        profile = dict(baseline["patient_profile"])
        if isinstance(raw_profile, dict):
            raw_demo = raw_profile.get("demographics")
            if isinstance(raw_demo, str) and raw_demo.strip():
                profile["demographics"] = raw_demo.strip()
            raw_diag = raw_profile.get("core_diagnosis_and_status")
            if isinstance(raw_diag, str) and raw_diag.strip():
                profile["core_diagnosis_and_status"] = raw_diag.strip()

        raw_risks = parsed.get("key_risk_alerts")
        risks = (
            _dedupe_strings([str(x) for x in raw_risks if isinstance(x, str) and x.strip()])
            if isinstance(raw_risks, list)
            else []
        )
        merged_risks = (
            _dedupe_strings(risks + baseline["key_risk_alerts"])
            if risks
            else baseline["key_risk_alerts"]
        )

        raw_missing = parsed.get("missing_materials")
        missing = (
            _dedupe_strings([str(x) for x in raw_missing if isinstance(x, str) and x.strip()])
            if isinstance(raw_missing, list)
            else []
        )
        merged_missing = (
            _dedupe_strings(missing + baseline["missing_materials"])
            if missing
            else baseline["missing_materials"]
        )

        raw_conc = parsed.get("final_conclusion")
        proposed_code = None
        proposed_reason = ""
        if isinstance(raw_conc, dict):
            code_val = (
                raw_conc.get("recommendation_code") or raw_conc.get("recommendation_label") or ""
            )
            proposed_code = str(code_val)
            proposed_reason = str(raw_conc.get("reason") or "")

        guarded_conclusion = enforce_final_conclusion_consistency(
            criteria_items,
            proposed_code,
            proposed_reason,
        )
        return {
            "patient_profile": profile,
            "key_risk_alerts": merged_risks,
            "missing_materials": merged_missing,
            "final_conclusion": guarded_conclusion,
            "synthesis_source": "llm",
            "generated_at": datetime.now(UTC).isoformat(),
        }
    except Exception:
        return baseline
    finally:
        if own_client:
            await client.aclose()
