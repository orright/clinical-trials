from typing import Any

from app.projects.models import Criterion
from app.schemas.criteria import ConditionMatch, CriterionType, EvidencePolicy
from app.workflow_engine.stage1_extractor import RedactedDocInput


def search_keyword_evidences(
    docs: list[RedactedDocInput],
    keywords: tuple[str, ...],
    *,
    limit: int = 3,
) -> list[dict[str, Any]]:
    hits: list[dict[str, Any]] = []
    for d in docs:
        for page_num, text in d.pages:
            for line in text.splitlines():
                stripped = line.strip()
                if stripped and any(k.lower() in stripped.lower() for k in keywords):
                    hits.append(
                        {
                            "document_id": d.document_id,
                            "file_name": d.file_name,
                            "page": page_num,
                            "quote": stripped[:200],
                            "bbox": None,
                        }
                    )
                    if len(hits) >= limit:
                        return hits
    return hits


def evaluate_criterion_deterministic(
    criterion: Criterion,
    facts: dict[str, Any],
    docs: list[RedactedDocInput],
) -> tuple[ConditionMatch, list[dict[str, Any]], str, dict[str, Any] | None]:
    """Deterministic clinical evaluation covering the frozen pediatric TLS protocol rules."""
    text = criterion.text
    c_type = CriterionType(criterion.criterion_type)
    policy = EvidencePolicy(criterion.evidence_policy)
    demo = facts.get("demographics", {})
    labs = facts.get("labs", {})
    meds = facts.get("medication_orders", {})
    age_check = demo.get("age_check")

    if c_type == CriterionType.INCLUSION and "年龄" in text and "18" in text:
        ev = search_keyword_evidences(docs, ("出生日期", "年龄", "DOB"))
        if age_check is None:
            return ConditionMatch.INSUFFICIENT, ev, "病历中未检出完整出生日期或年龄记录", None
        matched = bool(age_check["is_1_to_18_exclusive"])
        return (
            ConditionMatch.MATCHED if matched else ConditionMatch.NOT_MATCHED,
            ev,
            f"按锚点日期折算精确年龄为 {age_check['label_zh']}（{age_check['decimal_years']} 岁），"
            f"{'满足' if matched else '不满足'} 1~18 岁（不含 18 岁）要求。",
            age_check,
        )

    if c_type == CriterionType.INCLUSION and ("Lansky" in text or "体能状态" in text):
        ev = search_keyword_evidences(docs, ("Lansky", "PS", "体能状态", "预期寿命"))
        score = demo.get("lansky_score")
        if score is None:
            return (
                ConditionMatch.INSUFFICIENT,
                ev,
                "资料中未见明确 Lansky/PS 评分记录，请补充或人工核对。",
                None,
            )
        matched = int(score) >= 30
        return (
            ConditionMatch.MATCHED if matched else ConditionMatch.NOT_MATCHED,
            ev,
            f"检出 Lansky 体能评分 {score} 分（阈值 ≥ 30）。",
            {"rule_type": "lansky_score", "score": score, "threshold": 30},
        )

    if c_type == CriterionType.INCLUSION and "血尿酸" in text:
        ua_records = labs.get("uric_acid", [])
        if not ua_records:
            return ConditionMatch.INSUFFICIENT, [], "未在化验单中检出血尿酸基线检验值。", None
        threshold = float(age_check["uric_acid_threshold_umol_l"]) if age_check else 387.0
        peak = max(ua_records, key=lambda r: float(r["value_umol_l"]))
        matched = float(peak["value_umol_l"]) > threshold
        return (
            ConditionMatch.MATCHED if matched else ConditionMatch.NOT_MATCHED,
            [peak],
            f"筛选期峰值血尿酸 {peak['value_umol_l']} μmol/L（分层阈值 > {threshold} μmol/L）。",
            {
                "rule_type": "uric_acid_stratified",
                "observed_umol_l": peak["value_umol_l"],
                "threshold_umol_l": threshold,
            },
        )

    if c_type == CriterionType.INCLUSION and "知情同意" in text:
        icf_ev = facts.get("icf_verification", {}).get("evidences", [])
        if not icf_ev:
            return (
                ConditionMatch.INSUFFICIENT,
                [],
                "未检出知情同意书签署记录，需补充 ICF 签字页。",
                None,
            )
        needs_cosign = bool(age_check and age_check.get("requires_child_cosign"))
        cosign_note = (
            "（满 8 岁需患儿与监护人共签）" if needs_cosign else "（8 岁以下监护人签署即可）"
        )
        return (
            ConditionMatch.MATCHED,
            icf_ev,
            f"已检出知情同意签署记录{cosign_note}。",
            {"rule_type": "icf_signature", "requires_child_cosign": needs_cosign},
        )

    if c_type == CriterionType.EXCLUSION and ("妊娠" in text or "月经初潮" in text):
        sex = demo.get("sex")
        if sex == "男" or (age_check and int(age_check["years"]) < 8):
            ev = search_keyword_evidences(docs, ("性别", "出生日期", "男"))
            age_desc = age_check["label_zh"] if age_check else "未明"
            return (
                ConditionMatch.NOT_APPLICABLE,
                ev,
                f"受试者（性别：{sex or '未明'}，年龄：{age_desc}）无月经初潮/妊娠适用性。",
                None,
            )

    if c_type == CriterionType.EXCLUSION and (
        "肝功能" in text or "肌酐清除率" in text or "肾毒性" in text
    ):
        alt_check = labs.get("alt_uln_check", {})
        ast_check = labs.get("ast_uln_check", {})
        egfr_check = labs.get("egfr_check")
        nephro_hits = meds.get("nephrotoxic_hits", [])
        ev = search_keyword_evidences(
            docs, ("ALT", "AST", "肌酐", "万古霉素", "阿昔洛韦", "两性霉素", "利福平")
        )
        det = {
            "alt_uln": alt_check,
            "ast_uln": ast_check,
            "egfr": egfr_check,
            "nephrotoxic_hits": nephro_hits,
        }
        if nephro_hits:
            drugs = "、".join(h["matched_drug"] for h in nephro_hits)
            return ConditionMatch.MATCHED, ev, f"医嘱中检出潜在肾毒性药物：{drugs}。", det
        if (
            alt_check.get("status") == "missing_reference_range"
            or ast_check.get("status") == "missing_reference_range"
        ):
            return (
                ConditionMatch.UNCERTAIN,
                ev,
                "肝酶化验单缺少参考上限，禁止估算 ULN，请人工核对中心参考范围。",
                det,
            )
        if alt_check.get("worst_exceeds_threshold") or ast_check.get("worst_exceeds_threshold"):
            return ConditionMatch.MATCHED, ev, "窗口内肝酶最差值超过 2.5×ULN 阈值。", det
        if egfr_check and egfr_check.get("below_60_threshold"):
            return (
                ConditionMatch.MATCHED,
                ev,
                f"Bedside Schwartz eGFR={egfr_check['egfr_ml_min_173m2']} < 60。",
                det,
            )
        if alt_check.get("status") == "evaluated" or ast_check.get("status") == "evaluated":
            return (
                ConditionMatch.NOT_MATCHED,
                ev,
                "窗口内肝酶均未超 2.5×ULN，且未检出肾毒性合并用药。",
                det,
            )
        return ConditionMatch.INSUFFICIENT, ev, "缺少完整的肝功能/肾功能检验报告或参考范围。", det

    if c_type == CriterionType.EXCLUSION and "急性早幼粒" in text:
        apl_ev = search_keyword_evidences(docs, ("急性早幼粒", "APL", "M3"))
        if apl_ev:
            return (
                ConditionMatch.MATCHED,
                apl_ev,
                "病历中检出急性早幼粒细胞白血病相关诊断表述。",
                None,
            )
        diag_ev = facts.get("diagnoses", [])
        if diag_ev:
            return (
                ConditionMatch.NOT_MATCHED,
                diag_ev[:2],
                "明确诊断为非急性早幼粒细胞白血病类型。",
                None,
            )
        return ConditionMatch.INSUFFICIENT, [], "未检出完整血液/肿瘤诊断结论。", None

    if c_type == CriterionType.EXCLUSION and "别嘌呤醇" in text:
        hits = search_keyword_evidences(docs, ("别嘌呤醇", "别嘌醇", "allopurinol"))
        if hits:
            return (
                ConditionMatch.MATCHED,
                hits,
                "医嘱或病历中检出别嘌呤醇用药记录，请核对 72 小时时间窗。",
                None,
            )
        if meds.get("lines"):
            med_ev = search_keyword_evidences(docs, ("医嘱", "静脉", "iv"))
            return (
                ConditionMatch.NOT_MATCHED,
                med_ev[:2],
                "已核对医嘱记录，未见给药前 72 小时内使用别嘌呤醇。",
                None,
            )
        return ConditionMatch.INSUFFICIENT, [], "未见完整医嘱单以排除别嘌呤醇使用。", None

    if c_type == CriterionType.EXCLUSION and ("拉布立酶" in text or "尿酸氧化酶" in text):
        hits = search_keyword_evidences(docs, ("拉布立酶", "拉布立海", "尿酸氧化酶", "rasburicase"))
        if hits:
            return ConditionMatch.MATCHED, hits, "病历或医嘱中检出拉布立酶/尿酸氧化酶使用史。", None
        if meds.get("lines"):
            med_ev = search_keyword_evidences(docs, ("医嘱", "静脉", "iv"))
            return (
                ConditionMatch.NOT_MATCHED,
                med_ev[:2],
                "已核对既往治疗与医嘱，未见拉布立酶/尿酸氧化酶使用史。",
                None,
            )
        return ConditionMatch.INSUFFICIENT, [], "缺少既往用药记录以确认是否用过拉布立酶。", None

    if c_type == CriterionType.EXCLUSION and (
        "G6PD" in text.upper() or "葡萄糖-6-磷酸脱氢酶" in text
    ):
        g6_ev = labs.get("g6pd", [])
        if not g6_ev:
            return ConditionMatch.INSUFFICIENT, [], "未检出 G6PD 活性检测报告。", None
        joined = " ".join(e["quote"] for e in g6_ev)
        if any(k in joined for k in ("缺乏", "缺陷", "降低", "阳性")):
            return ConditionMatch.MATCHED, g6_ev, "检出 G6PD 活性降低或缺陷提示。", None
        return ConditionMatch.NOT_MATCHED, g6_ev, "G6PD 检测结果未见缺陷提示。", None

    if c_type == CriterionType.EXCLUSION and ("HBsAg" in text or "HIV" in text or "梅毒" in text):
        ser_ev = labs.get("serology", [])
        if not ser_ev:
            return ConditionMatch.INSUFFICIENT, [], "未检出传染病四项/乙肝五项初筛报告。", None
        joined = " ".join(e["quote"] for e in ser_ev)
        if any(k in joined for k in ("阳性", "(+)", "＋", "reactive")):
            return (
                ConditionMatch.MATCHED,
                ser_ev,
                "传染病血清学初筛检出阳性提示，触发排除风险。",
                None,
            )
        return ConditionMatch.NOT_MATCHED, ser_ev, "血清学初筛报告均显示阴性/无反应性。", None

    if (
        c_type == CriterionType.EXCLUSION
        and policy == EvidencePolicy.NEGATIVE_IF_UNMENTIONED_PENDING_PI
    ):
        return (
            ConditionMatch.NO_POSITIVE_EVIDENCE_FOUND,
            [],
            "现有病历资料未见相关阳性记录，按方案策略记为待 PI 问诊确认。",
            None,
        )

    return (
        ConditionMatch.INSUFFICIENT,
        [],
        "已解析材料中未检出足够客观证据，请补充资料或由 CRA 人工核对原件。",
        None,
    )
