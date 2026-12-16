import contextlib
import json
import logging
import re
from dataclasses import dataclass
from datetime import date
from typing import Any

import httpx

from app.core.config import get_settings
from app.privacy.endpoints import assert_endpoint_allowed
from app.workflow_engine.clinical_calculators import (
    LabObservation,
    calculate_bedside_schwartz_egfr,
    calculate_exact_age,
    detect_nephrotoxic_drugs,
    evaluate_lab_uln_window,
    normalize_drug_aliases,
    normalize_lab_value,
)

logger = logging.getLogger(__name__)

_RE_DOB = re.compile(r"(?:出生日期|生日|DOB)\s*[:：]?\s*(\d{4})[-/.年](\d{1,2})[-/.月](\d{1,2})")
_RE_SEX = re.compile(r"(?:性别|Sex)\s*[:：]?\s*([男女])")
_RE_HEIGHT = re.compile(r"(?:身高|Height)\s*[:：]?\s*(\d{2,3}(?:\.\d+)?)\s*(?:cm|厘米)", re.I)
_RE_LANSKY = re.compile(r"(?:Lansky|PS|体能状态)\s*(?:评分)?\s*[:：=]?\s*(\d{1,3})", re.I)
_RE_UA = re.compile(r"(?:血尿酸|尿酸|UA)\s*[:：]?\s*(\d+(?:\.\d+)?)\s*(μmol/L|umol/L|mg/dL)?", re.I)
_RE_ALT = re.compile(
    r"(?:谷丙转氨酶|丙氨酸氨基转移酶|ALT)\s*[:：]?\s*(\d+(?:\.\d+)?)\s*(?:U/L)?(?:\s*[（(][^0-9]*?(\d+(?:\.\d+)?)\s*[-~～]\s*(\d+(?:\.\d+)?))?",
    re.I,
)
_RE_AST = re.compile(
    r"(?:谷草转氨酶|天门冬氨酸氨基转移酶|AST)\s*[:：]?\s*(\d+(?:\.\d+)?)\s*(?:U/L)?(?:\s*[（(][^0-9]*?(\d+(?:\.\d+)?)\s*[-~～]\s*(\d+(?:\.\d+)?))?",
    re.I,
)
_RE_CR = re.compile(
    r"(?:肌酐|血清肌酐|Cr|Scr)\s*[:：]?\s*(\d+(?:\.\d+)?)\s*(μmol/L|umol/L|mg/dL)?", re.I
)
_RE_DATE = re.compile(r"(20\d{2})[-/.年](\d{1,2})[-/.月](\d{1,2})")


@dataclass(slots=True)
class RedactedDocInput:
    document_id: str
    file_name: str
    category: str
    page_count: int
    pages: list[tuple[int, str]]  # (page_number, redacted_text)


def _find_date_near(text: str, fallback: date) -> date:
    cleaned = _RE_DOB.sub("", text)
    candidates: list[date] = []
    for m in _RE_DATE.finditer(cleaned):
        try:
            candidates.append(date(int(m.group(1)), int(m.group(2)), int(m.group(3))))
        except ValueError:
            continue
    return max(candidates) if candidates else fallback


def _extract_deterministic_facts(
    docs: list[RedactedDocInput],
    *,
    screening_id: str,
    screening_date: date,
    icf_date: date | None,
) -> dict[str, Any]:
    anchor = icf_date or screening_date
    birth_date: date | None = None
    sex = ""
    height_cm: float | None = None
    lansky_score: int | None = None
    uric_acid_records: list[dict[str, Any]] = []
    alt_obs: list[LabObservation] = []
    ast_obs: list[LabObservation] = []
    cr_records: list[dict[str, Any]] = []
    med_lines: list[str] = []
    icf_evidences: list[dict[str, Any]] = []
    diagnosis_evidences: list[dict[str, Any]] = []
    serology_evidences: list[dict[str, Any]] = []
    g6pd_evidences: list[dict[str, Any]] = []
    all_page_snippets: list[dict[str, Any]] = []

    for doc in docs:
        for page_num, text in doc.pages:
            if not text.strip():
                continue
            norm_text = normalize_drug_aliases(text)
            all_page_snippets.append(
                {
                    "document_id": doc.document_id,
                    "file_name": doc.file_name,
                    "page": page_num,
                    "category": doc.category,
                    "text": norm_text,
                }
            )
            page_date = _find_date_near(norm_text, screening_date)

            if birth_date is None and (m := _RE_DOB.search(norm_text)):
                with contextlib.suppress(ValueError):
                    birth_date = date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
            if not sex and (m := _RE_SEX.search(norm_text)):
                sex = m.group(1)
            if height_cm is None and (m := _RE_HEIGHT.search(norm_text)):
                height_cm = float(m.group(1))
            if lansky_score is None and (m := _RE_LANSKY.search(norm_text)):
                lansky_score = int(m.group(1))

            for line in norm_text.splitlines():
                stripped = line.strip()
                if not stripped:
                    continue
                line_date = _find_date_near(stripped, page_date)
                if m := _RE_UA.search(stripped):
                    val = float(m.group(1))
                    unit = m.group(2) or "μmol/L"
                    canon_val, canon_unit = normalize_lab_value("尿酸", val, unit)
                    uric_acid_records.append(
                        {
                            "value_umol_l": canon_val,
                            "unit": canon_unit,
                            "exam_date": line_date.isoformat(),
                            "document_id": doc.document_id,
                            "file_name": doc.file_name,
                            "page": page_num,
                            "quote": stripped[:180],
                        }
                    )
                if m := _RE_ALT.search(stripped):
                    ref_upper = float(m.group(3)) if m.group(3) else None
                    alt_obs.append(
                        LabObservation(
                            lab_name="ALT",
                            value=float(m.group(1)),
                            unit="U/L",
                            ref_upper=ref_upper,
                            exam_date=line_date,
                            page=page_num,
                            document_name=doc.file_name,
                        )
                    )
                if m := _RE_AST.search(stripped):
                    ref_upper = float(m.group(3)) if m.group(3) else None
                    ast_obs.append(
                        LabObservation(
                            lab_name="AST",
                            value=float(m.group(1)),
                            unit="U/L",
                            ref_upper=ref_upper,
                            exam_date=line_date,
                            page=page_num,
                            document_name=doc.file_name,
                        )
                    )
                if m := _RE_CR.search(stripped):
                    val = float(m.group(1))
                    unit = m.group(2) or "μmol/L"
                    canon_cr, _ = normalize_lab_value("肌酐", val, unit)
                    cr_records.append(
                        {
                            "value_umol_l": canon_cr,
                            "exam_date": line_date.isoformat(),
                            "document_id": doc.document_id,
                            "file_name": doc.file_name,
                            "page": page_num,
                            "quote": stripped[:180],
                        }
                    )
                if any(
                    k in stripped
                    for k in (
                        "医嘱",
                        "静脉",
                        "iv",
                        "别嘌呤醇",
                        "拉布立酶",
                        "万古霉素",
                        "阿昔洛韦",
                        "两性霉素",
                        "利福平",
                        "阿米卡星",
                        "庆大霉素",
                        "多西环素",
                    )
                ):
                    med_lines.append(f"[{doc.file_name} P{page_num}] {stripped[:180]}")

                if any(k in stripped for k in ("知情同意", "ICF", "监护人签字")):
                    icf_evidences.append(
                        {
                            "document_id": doc.document_id,
                            "file_name": doc.file_name,
                            "page": page_num,
                            "quote": stripped[:180],
                        }
                    )
                if any(
                    k in stripped
                    for k in ("白血病", "淋巴瘤", "神经母细胞瘤", "横纹肌肉瘤", "急性早幼粒")
                ):
                    diagnosis_evidences.append(
                        {
                            "document_id": doc.document_id,
                            "file_name": doc.file_name,
                            "page": page_num,
                            "quote": stripped[:180],
                        }
                    )
                if any(
                    k in stripped for k in ("HBsAg", "HBeAg", "HCV", "HIV", "梅毒", "TP-Ab", "乙肝")
                ):
                    serology_evidences.append(
                        {
                            "document_id": doc.document_id,
                            "file_name": doc.file_name,
                            "page": page_num,
                            "quote": stripped[:180],
                        }
                    )
                if any(k in stripped.upper() for k in ("G6PD", "G-6-PD", "葡萄糖-6-磷酸脱氢酶")):
                    g6pd_evidences.append(
                        {
                            "document_id": doc.document_id,
                            "file_name": doc.file_name,
                            "page": page_num,
                            "quote": stripped[:180],
                        }
                    )

    age_check = (
        calculate_exact_age(birth_date, anchor).to_dict() if birth_date is not None else None
    )
    egfr_check = (
        calculate_bedside_schwartz_egfr(height_cm, cr_records[-1]["value_umol_l"])
        if height_cm is not None and cr_records
        else None
    )
    alt_check = evaluate_lab_uln_window("ALT", alt_obs, screening_date)
    ast_check = evaluate_lab_uln_window("AST", ast_obs, screening_date)
    nephrotoxic_hits = detect_nephrotoxic_drugs(med_lines)

    return {
        "screening_id": screening_id,
        "anchor_date": anchor.isoformat(),
        "screening_date": screening_date.isoformat(),
        "icf_date": icf_date.isoformat() if icf_date else None,
        "demographics": {
            "sex": sex,
            "birth_date": birth_date.isoformat() if birth_date else None,
            "height_cm": height_cm,
            "lansky_score": lansky_score,
            "age_check": age_check,
        },
        "icf_verification": {
            "signed_record_found": len(icf_evidences) > 0,
            "evidences": icf_evidences[:5],
        },
        "diagnoses": diagnosis_evidences[:8],
        "labs": {
            "uric_acid": uric_acid_records[:8],
            "alt_uln_check": alt_check,
            "ast_uln_check": ast_check,
            "creatinine": cr_records[:6],
            "egfr_check": egfr_check,
            "serology": serology_evidences[:8],
            "g6pd": g6pd_evidences[:5],
        },
        "medication_orders": {
            "lines": med_lines[:30],
            "nephrotoxic_hits": nephrotoxic_hits,
        },
        "_page_count_scanned": len(all_page_snippets),
    }


async def extract_clinical_facts(
    docs: list[RedactedDocInput],
    *,
    screening_id: str,
    screening_date: date,
    icf_date: date | None,
    http_client: httpx.AsyncClient | None = None,
) -> tuple[dict[str, Any], str, str]:
    """Stage 1: Extract compact clinical facts from REDACTED paged markdown + deterministic math."""
    facts = _extract_deterministic_facts(
        docs,
        screening_id=screening_id,
        screening_date=screening_date,
        icf_date=icf_date,
    )
    settings = get_settings()
    if not settings.llm_api_key.strip() or settings.app_env == "test":
        return facts, "deterministic_local", "clinical-rules-v1"

    # Enrich with compliant zero-retention cloud LLM on REDACTED text ONLY
    endpoint = f"{settings.llm_base_url.rstrip('/')}/chat/completions"
    assert_endpoint_allowed(endpoint)
    compact_corpus = "\n\n".join(
        f"## {d.file_name}\n"
        + "\n".join(f"[Page {p}] {txt[:1200]}" for p, txt in d.pages if txt.strip())
        for d in docs
    )[:24000]

    body = {
        "model": settings.llm_model,
        "temperature": 0,
        "response_format": {"type": "json_object"},
        "messages": [
            {
                "role": "system",
                "content": (
                    "你是临床试验医学信息抽取专家。请仅基于已脱敏病历文本抽取结构化临床事实 JSON："
                    "{primary_diagnosis, has_apl, has_severe_infection_or_bleeding, "
                    "allopurinol_within_72h, prior_rasburicase, summary_zh}。"
                    "严禁编造病历中未出现的信息。"
                ),
            },
            {"role": "user", "content": compact_corpus},
        ],
    }
    headers = {
        "Authorization": f"Bearer {settings.llm_api_key}",
        "Content-Type": "application/json",
    }
    own_client = http_client is None
    client = http_client or httpx.AsyncClient(timeout=httpx.Timeout(90.0, connect=15.0))
    try:
        resp = await client.post(endpoint, json=body, headers=headers)
        resp.raise_for_status()
        raw_content = resp.json()["choices"][0]["message"]["content"]
        llm_facts = json.loads(raw_content)
        if isinstance(llm_facts, dict):
            facts["llm_summary"] = llm_facts
        return facts, "openai_compatible", settings.llm_model
    except Exception as exc:
        # Never block screening on transient LLM JSON glitch; preserve deterministic facts
        logger.warning(
            "Stage 1 LLM extraction failed; falling back to deterministic facts",
            extra={"error_type": type(exc).__name__, "model": settings.llm_model},
        )
        return facts, "deterministic_fallback", settings.llm_model
    finally:
        if own_client:
            await client.aclose()
