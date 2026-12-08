import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import date
from typing import Any

# Patterns tuned for Chinese clinical EMR / lab reports / ICF / medication orders
_RE_SCREENING_ID = re.compile(r"\bS\d{2,3}-?\d{3,6}\b")
_RE_ID_CARD = re.compile(
    r"(?<!\d)[1-9]\d{5}(?:19|20)\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])\d{3}[\dXx](?!\d)"
)
_RE_PHONE = re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)")
_RE_BIRTH_DATE = re.compile(
    r"(?:出生日期|生日|DOB)\s*[:：]?\s*(\d{4})[-/.年](\d{1,2})[-/.月](\d{1,2})日?"
)
_RE_SEX_LABELED = re.compile(r"(?:性别|Sex)\s*[:：]?\s*([男女])")
_RE_SEX_PEDIATRIC_NOTE = re.compile(r"(\d{1,2})\s*岁(?:\d{1,2}月)?\s*([男女])(?:童|孩|患儿|性)")
_RE_AGE_LABELED = re.compile(
    r"(?:年龄|Age)\s*[:：]?\s*(\d{1,3}\s*岁(?:\s*\d{1,2}\s*(?:个?月|月))?|\d{1,2}\s*个?月)"
)
_RE_PATIENT_NAME = re.compile(
    r"(?:患者姓名|受试者姓名|姓\s*名|患儿姓名)\s*[:：]\s*([\u4e00-\u9fa5·]{2,6})"
)
_RE_GUARDIAN_NAME = re.compile(
    r"(?:监护人(?:姓名)?|法定监护人|联系人|父亲|母亲|家属)\s*[:：]\s*([\u4e00-\u9fa5·]{2,6})"
)
_RE_MRN = re.compile(
    r"(?:住院号|病案号|门诊号|ID号|登记号|就诊卡号|条码号)\s*[:：]?\s*([A-Za-z0-9-]{5,24})"
)
_RE_ADDRESS = re.compile(
    r"(?:家庭住址|居住地址|联系地址|住\s*址|地\s*址)\s*[:：]\s*([^\n\r，。；]{4,60})"
)


@dataclass(slots=True)
class PageIdentityObservation:
    document_name: str
    page_number: int
    patient_name: str | None = None
    mrn: str | None = None
    sex: str | None = None
    birth_date: date | None = None
    age_text: str | None = None
    screening_id: str | None = None


@dataclass(slots=True)
class DerivedDemographics:
    sex: str
    birth_date: date | None
    age_label: str
    identity_alert_level: str  # none | discrepancy | cross_patient_mismatch
    discrepancies: list[dict[str, Any]] = field(default_factory=list)


@dataclass(slots=True)
class RedactionResult:
    redacted_pages: list[str]
    mapping: dict[str, str]  # placeholder -> original PII value
    demographics: DerivedDemographics


def compute_exact_age_label(birth_date: date, anchor_date: date) -> str:
    """Compute exact Chinese clinical age label (e.g. '2岁3月') relative to anchor_date."""
    if anchor_date < birth_date:
        return "待核实"
    months = (anchor_date.year - birth_date.year) * 12 + (anchor_date.month - birth_date.month)
    if anchor_date.day < birth_date.day:
        months -= 1
    months = max(months, 0)
    years, rem_months = divmod(months, 12)
    if years == 0:
        return f"{rem_months}月"
    if rem_months == 0:
        return f"{years}岁"
    return f"{years}岁{rem_months}月"


def extract_page_identity(
    text: str,
    *,
    document_name: str,
    page_number: int,
) -> PageIdentityObservation:
    obs = PageIdentityObservation(document_name=document_name, page_number=page_number)
    if m := _RE_SCREENING_ID.search(text):
        obs.screening_id = m.group(0)
    if m := _RE_PATIENT_NAME.search(text):
        candidate = m.group(1).strip()
        if not _RE_SCREENING_ID.fullmatch(candidate):
            obs.patient_name = candidate
    if m := _RE_MRN.search(text):
        obs.mrn = m.group(1).strip()
    if m := _RE_BIRTH_DATE.search(text):
        try:
            obs.birth_date = date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            obs.birth_date = None
    if m := _RE_SEX_LABELED.search(text):
        obs.sex = m.group(1)
    elif m := _RE_SEX_PEDIATRIC_NOTE.search(text):
        obs.sex = m.group(2)
    if m := _RE_AGE_LABELED.search(text):
        obs.age_text = re.sub(r"\s+", "", m.group(1))
    return obs


def analyze_identity_consistency(
    observations: list[PageIdentityObservation],
    *,
    anchor_date: date,
) -> DerivedDemographics:
    """Distinguish high-risk cross-patient mix-ups from single-page typos or age rounding."""
    names = Counter(o.patient_name for o in observations if o.patient_name)
    mrns = Counter(o.mrn for o in observations if o.mrn)
    sexes = Counter(o.sex for o in observations if o.sex)
    dobs = Counter(o.birth_date for o in observations if o.birth_date)
    ages = Counter(o.age_text for o in observations if o.age_text)

    consensus_sex = sexes.most_common(1)[0][0] if sexes else ""
    consensus_dob = dobs.most_common(1)[0][0] if dobs else None
    if consensus_dob is not None:
        age_label = compute_exact_age_label(consensus_dob, anchor_date)
    elif ages:
        age_label = ages.most_common(1)[0][0]
    else:
        age_label = ""

    discrepancies: list[dict[str, Any]] = []
    alert_level = "none"

    # 1. Cross-patient mix-up detection (distinct patient names or distinct DOBs)
    if len(names) > 1:
        alert_level = "cross_patient_mismatch"
        pages = sorted(
            {f"{o.document_name} P{o.page_number}" for o in observations if o.patient_name}
        )
        discrepancies.append(
            {
                "severity": "critical",
                "code": "CROSS_PATIENT_NAME_MISMATCH",
                "message": (
                    f"检测到 {len(names)} 个不同的患者姓名记录，疑似混入他人病历，请立即核对原件"
                ),
                "pages": pages[:10],
            }
        )

    if len(dobs) > 1:
        alert_level = "cross_patient_mismatch"
        dob_list = ", ".join(sorted(d.isoformat() for d in dobs))
        discrepancies.append(
            {
                "severity": "critical",
                "code": "CROSS_PATIENT_DOB_MISMATCH",
                "message": f"文档中出现多个不一致的出生日期（{dob_list}），疑似混入他人资料",
                "pages": sorted(
                    {f"{o.document_name} P{o.page_number}" for o in observations if o.birth_date}
                )[:10],
            }
        )

    # 2. Single-page typo / source data discrepancies (avoid mix-up false alarms)
    if len(sexes) > 1 and consensus_sex:
        minority_pages = [
            f"{o.document_name} P{o.page_number}"
            for o in observations
            if o.sex and o.sex != consensus_sex
        ]
        if alert_level == "none":
            alert_level = "discrepancy"
        discrepancies.append(
            {
                "severity": "warning",
                "code": "SEX_TYPO_DISCREPANCY",
                "message": (
                    f"多数源文档记录性别为「{consensus_sex}」，但部分页面出现相反性别表述，"
                    "建议 CRA 核实是否为病程模板笔误并发出源文档 Query"
                ),
                "pages": minority_pages[:10],
            }
        )

    if len(ages) > 1:
        if alert_level == "none":
            alert_level = "discrepancy"
        age_summary = " / ".join(a for a, _ in ages.most_common(4))
        discrepancies.append(
            {
                "severity": "warning",
                "code": "AGE_ROUNDING_DISCREPANCY",
                "message": (
                    f"跨报告年龄表述存在差异（{age_summary}），"
                    f"系统已按出生日期/锚点日期统一折算为「{age_label or '待核实'}」"
                ),
                "pages": sorted(
                    {f"{o.document_name} P{o.page_number}" for o in observations if o.age_text}
                )[:10],
            }
        )

    if len(mrns) > 1 and alert_level == "none":
        alert_level = "discrepancy"
        discrepancies.append(
            {
                "severity": "warning",
                "code": "MULTIPLE_MRN_RECORDED",
                "message": (
                    f"检测到 {len(mrns)} 个不同住院/门诊登记号，请确认是否跨院区或门急诊转住院"
                ),
                "pages": sorted(
                    {f"{o.document_name} P{o.page_number}" for o in observations if o.mrn}
                )[:10],
            }
        )

    return DerivedDemographics(
        sex=consensus_sex,
        birth_date=consensus_dob,
        age_label=age_label,
        identity_alert_level=alert_level,
        discrepancies=discrepancies,
    )


def redact_clinical_pages(
    pages: list[tuple[str, int, str]],
    *,
    screening_id: str,
    anchor_date: date,
    existing_mapping: dict[str, str] | None = None,
) -> RedactionResult:
    """Extract derived demographics first, then deterministically redact PHI/PII across pages.

    Guarantees:
    - Preserves `screening_id` (e.g. S03008), derived age/sex, clinical dates, and lab values.
    - Replaces patient/guardian names, 18-digit ID cards, phone numbers, MRNs, and addresses.
    - Returns reversible placeholder -> original mapping for AES-256-GCM vault storage.
    """
    observations = [
        extract_page_identity(text, document_name=doc_name, page_number=page_num)
        for doc_name, page_num, text in pages
    ]
    demographics = analyze_identity_consistency(observations, anchor_date=anchor_date)

    # Reverse lookup original -> placeholder so identical PII maps stably across documents
    placeholder_to_orig: dict[str, str] = dict(existing_mapping or {})
    orig_to_placeholder: dict[str, str] = {v: k for k, v in placeholder_to_orig.items()}

    def _register(prefix: str, value: str) -> str:
        clean = value.strip()
        if not clean or clean == screening_id or _RE_SCREENING_ID.fullmatch(clean):
            return value
        if clean in orig_to_placeholder:
            return orig_to_placeholder[clean]
        idx = sum(1 for k in placeholder_to_orig if k.startswith(f"[{prefix}_")) + 1
        token = f"[{prefix}_{idx}]"
        placeholder_to_orig[token] = clean
        orig_to_placeholder[clean] = token
        return token

    # Pass 1: discover labeled names/MRNs/IDs/phones/addresses across all pages
    discovered_names: list[str] = []
    for _, _, text in pages:
        for m in _RE_PATIENT_NAME.finditer(text):
            name = m.group(1).strip()
            if name and not _RE_SCREENING_ID.fullmatch(name):
                _register("PATIENT_NAME", name)
                if name not in discovered_names:
                    discovered_names.append(name)
        for m in _RE_GUARDIAN_NAME.finditer(text):
            gname = m.group(1).strip()
            if gname and not _RE_SCREENING_ID.fullmatch(gname):
                _register("GUARDIAN", gname)
                if gname not in discovered_names:
                    discovered_names.append(gname)

    # Pass 2: redact every page consistently (longest discovered names first)
    discovered_names.sort(key=len, reverse=True)
    redacted_pages: list[str] = []
    for _, _, raw in pages:
        out = raw
        out = _RE_ID_CARD.sub(lambda m: _register("ID_CARD", m.group(0)), out)
        out = _RE_PHONE.sub(lambda m: _register("PHONE", m.group(0)), out)
        out = _RE_MRN.sub(
            lambda m: m.group(0).replace(m.group(1), _register("MRN", m.group(1))), out
        )
        out = _RE_ADDRESS.sub(
            lambda m: m.group(0).replace(m.group(1), _register("ADDRESS", m.group(1))), out
        )
        for name in discovered_names:
            token = orig_to_placeholder.get(name)
            if token:
                out = out.replace(name, token)
        redacted_pages.append(out)

    return RedactionResult(
        redacted_pages=redacted_pages,
        mapping=placeholder_to_orig,
        demographics=demographics,
    )
