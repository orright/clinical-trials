from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

# Drug alias & protocol typo normalization (from DIFY-MAPPING.md)
DRUG_SYNONYMS: dict[str, str] = {
    "拉布立海": "拉布立酶",
    "rasburicase": "拉布立酶",
    "尿酸氧化酶": "拉布立酶/重组尿酸氧化酶",
    "别嘌醇": "别嘌呤醇",
    "allopurinol": "别嘌呤醇",
}

NEPHROTOXIC_DRUG_GROUPS: dict[str, tuple[str, ...]] = {
    "四环素类": ("四环素", "多西环素", "米诺环素", "替加环素", "doxycycline", "minocycline"),
    "氨基糖苷类": ("庆大霉素", "阿米卡星", "妥布霉素", "链霉素", "amikacin", "gentamicin"),
    "糖肽类": ("万古霉素", "替考拉宁", "去甲万古霉素", "vancomycin", "teicoplanin"),
    "两性霉素B": ("两性霉素b", "两性霉素", "amphotericin"),
    "阿昔洛韦": ("阿昔洛韦", "acyclovir"),
    "利福平": ("利福平", "rifampicin", "rifampin"),
}


@dataclass(slots=True)
class AgeCheckResult:
    years: int
    months: int
    decimal_years: float
    label_zh: str
    is_1_to_18_exclusive: bool
    requires_child_cosign: bool
    uric_acid_threshold_umol_l: float
    uric_acid_threshold_mg_dl: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "rule_type": "exact_age_anchor",
            "years": self.years,
            "months": self.months,
            "decimal_years": self.decimal_years,
            "label_zh": self.label_zh,
            "is_1_to_18_exclusive": self.is_1_to_18_exclusive,
            "requires_child_cosign": self.requires_child_cosign,
            "uric_acid_threshold_umol_l": self.uric_acid_threshold_umol_l,
            "uric_acid_threshold_mg_dl": self.uric_acid_threshold_mg_dl,
        }


@dataclass(slots=True)
class LabObservation:
    lab_name: str
    value: float
    unit: str
    ref_upper: float | None
    exam_date: date
    page: int | None = None
    document_name: str = ""


def calculate_exact_age(birth_date: date, anchor_date: date) -> AgeCheckResult:
    """Compute deterministic pediatric/adult age relative to icf_date or screening_date."""
    if anchor_date < birth_date:
        return AgeCheckResult(
            years=0,
            months=0,
            decimal_years=0.0,
            label_zh="日期异常",
            is_1_to_18_exclusive=False,
            requires_child_cosign=False,
            uric_acid_threshold_umol_l=387.0,
            uric_acid_threshold_mg_dl=6.5,
        )

    total_months = (anchor_date.year - birth_date.year) * 12 + (
        anchor_date.month - birth_date.month
    )
    if anchor_date.day < birth_date.day:
        total_months -= 1
    total_months = max(total_months, 0)
    years, rem_months = divmod(total_months, 12)
    decimal_years = round((anchor_date - birth_date).days / 365.2425, 2)

    if years == 0:
        label = f"{rem_months}月"
    elif rem_months == 0:
        label = f"{years}岁"
    else:
        label = f"{years}岁{rem_months}月"

    is_1_to_18 = 1 <= years < 18
    requires_cosign = years >= 8
    ua_umol = 446.0 if years >= 13 else 387.0
    ua_mg = 7.5 if years >= 13 else 6.5

    return AgeCheckResult(
        years=years,
        months=rem_months,
        decimal_years=decimal_years,
        label_zh=label,
        is_1_to_18_exclusive=is_1_to_18,
        requires_child_cosign=requires_cosign,
        uric_acid_threshold_umol_l=ua_umol,
        uric_acid_threshold_mg_dl=ua_mg,
    )


def evaluate_time_window(
    event_time: date | datetime,
    anchor_time: date | datetime,
    *,
    window_hours: float | None = None,
    window_days: int | None = None,
) -> dict[str, Any]:
    """Deterministically evaluate whether an event falls in a clinical washout/screening window."""
    ev_dt = (
        event_time
        if isinstance(event_time, datetime)
        else datetime(event_time.year, event_time.month, event_time.day)
    )
    an_dt = (
        anchor_time
        if isinstance(anchor_time, datetime)
        else datetime(anchor_time.year, anchor_time.month, anchor_time.day)
    )
    delta_seconds = (an_dt - ev_dt).total_seconds()
    delta_hours = round(delta_seconds / 3600.0, 2)
    delta_days = round(delta_seconds / 86400.0, 2)

    within = False
    limit_desc = ""
    if window_hours is not None:
        within = 0 <= delta_hours <= window_hours
        limit_desc = f"{window_hours:g}h"
    elif window_days is not None:
        within = 0 <= delta_days <= window_days
        limit_desc = f"{window_days}d"

    return {
        "rule_type": "time_window",
        "event_time": ev_dt.isoformat(),
        "anchor_time": an_dt.isoformat(),
        "delta_hours": delta_hours,
        "delta_days": delta_days,
        "window_limit": limit_desc,
        "within_window": within,
    }


def normalize_lab_value(lab_name: str, value: float, unit: str) -> tuple[float, str]:
    """Convert common clinical units into canonical SI units without altering raw values."""
    name = lab_name.strip().lower()
    u = unit.strip().lower().replace("µ", "μ").replace(" ", "")

    if any(k in name for k in ("尿酸", "ua", "uric")):
        if u in {"mg/dl", "mg/100ml"}:
            return round(value * 59.48, 1), "μmol/L"
        return round(value, 1), unit or "μmol/L"

    if any(k in name for k in ("肌酐", "cr", "creatinine")):
        if u in {"mg/dl", "mg/100ml"}:
            return round(value * 88.4, 1), "μmol/L"
        return round(value, 1), unit or "μmol/L"

    if any(k in name for k in ("血红蛋白", "hb", "hgb", "hemoglobin")):
        if u in {"g/dl", "g/100ml"}:
            return round(value * 10.0, 1), "g/L"
        return round(value, 1), unit or "g/L"

    return round(value, 2), unit


def evaluate_lab_uln_window(
    lab_name: str,
    observations: list[LabObservation],
    anchor_date: date,
    *,
    window_days: int = 14,
    threshold_uln_ratio: float = 2.5,
) -> dict[str, Any]:
    """Evaluate latest vs worst lab observation in window. NEVER guesses a missing ref_upper."""
    in_window = [
        obs for obs in observations if 0 <= (anchor_date - obs.exam_date).days <= window_days
    ]
    if not in_window:
        return {
            "rule_type": "lab_uln_window",
            "lab_name": lab_name,
            "window_days": window_days,
            "status": "no_observation_in_window",
            "threshold_uln_ratio": threshold_uln_ratio,
        }

    missing_ref = [o for o in in_window if o.ref_upper is None or o.ref_upper <= 0]
    if missing_ref:
        latest = max(in_window, key=lambda o: o.exam_date)
        return {
            "rule_type": "lab_uln_window",
            "lab_name": lab_name,
            "window_days": window_days,
            "status": "missing_reference_range",
            "threshold_uln_ratio": threshold_uln_ratio,
            "observed_latest": {
                "value": latest.value,
                "unit": latest.unit,
                "ref_upper": None,
                "uln_ratio": None,
                "exam_date": latest.exam_date.isoformat(),
            },
            "warning": "化验单缺少实验室参考值上限，严禁估算默认 ULN，请人工核对中心参考值表",
        }

    def _pack(o: LabObservation) -> dict[str, Any]:
        assert o.ref_upper is not None and o.ref_upper > 0
        ratio = round(o.value / o.ref_upper, 2)
        return {
            "value": o.value,
            "unit": o.unit,
            "ref_upper": o.ref_upper,
            "uln_ratio": ratio,
            "exam_date": o.exam_date.isoformat(),
        }

    latest_obs = max(in_window, key=lambda o: o.exam_date)
    worst_obs = max(in_window, key=lambda o: o.value / (o.ref_upper or 1.0))
    latest_packed = _pack(latest_obs)
    worst_packed = _pack(worst_obs)

    latest_exceeds = latest_packed["uln_ratio"] > threshold_uln_ratio
    worst_exceeds = worst_packed["uln_ratio"] > threshold_uln_ratio

    return {
        "rule_type": "lab_uln_window",
        "lab_name": lab_name,
        "window_days": window_days,
        "threshold_uln_ratio": threshold_uln_ratio,
        "status": "evaluated",
        "observed_latest": latest_packed,
        "observed_worst": worst_packed,
        "worst_exceeds_threshold": worst_exceeds,
        "latest_exceeds_threshold": latest_exceeds,
        "has_conflict_within_window": latest_exceeds != worst_exceeds,
    }


def calculate_bedside_schwartz_egfr(
    height_cm: float,
    creatinine_value: float,
    creatinine_unit: str = "μmol/L",
) -> dict[str, Any]:
    """Pediatric Bedside Schwartz eGFR = 0.413 * height(cm) / Cr(mg/dL)."""
    if height_cm <= 0 or creatinine_value <= 0:
        return {
            "rule_type": "bedside_schwartz_egfr",
            "status": "invalid_input",
        }
    cr_umol, _ = normalize_lab_value("creatinine", creatinine_value, creatinine_unit)
    cr_mg_dl = cr_umol / 88.4
    egfr = round(0.413 * height_cm / cr_mg_dl, 1)
    return {
        "rule_type": "bedside_schwartz_egfr",
        "status": "evaluated",
        "height_cm": height_cm,
        "creatinine_umol_l": cr_umol,
        "creatinine_mg_dl": round(cr_mg_dl, 3),
        "egfr_ml_min_173m2": egfr,
        "below_60_threshold": egfr < 60.0,
    }


def normalize_drug_aliases(text: str) -> str:
    normalized = text
    for alias, canonical in DRUG_SYNONYMS.items():
        if alias.lower() in normalized.lower():
            normalized = normalized.replace(alias, canonical)
    return normalized


def detect_nephrotoxic_drugs(medication_lines: list[str]) -> list[dict[str, str]]:
    hits: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for line in medication_lines:
        low = normalize_drug_aliases(line).lower()
        for group, keywords in NEPHROTOXIC_DRUG_GROUPS.items():
            for kw in keywords:
                if kw.lower() in low:
                    key = (group, kw)
                    if key not in seen:
                        seen.add(key)
                        hits.append({"drug_class": group, "matched_drug": kw, "source_line": line})
    return hits
