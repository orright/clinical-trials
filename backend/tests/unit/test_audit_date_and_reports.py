import uuid
from datetime import UTC, date, datetime

from app.cases.schemas import CaseCreateRequest
from app.reports.builder import GCP_DISCLAIMER_ZH, render_report_markdown
from app.reports.html_template import render_report_html
from app.reports.pdf_renderer import _render_pdf_reportlab
from app.reports.schemas import ReportPayload, ReportSummaryStats


def _sample_report_payload(*, icf_date: date | None = None) -> ReportPayload:
    return ReportPayload(
        study_id=uuid.uuid4(),
        study_code="CT-2026-DEMO",
        study_name="合成测试试验",
        site_id=uuid.uuid4(),
        site_code="Site 01",
        site_name="测试中心一",
        case_id=uuid.uuid4(),
        screening_id="S01-0100",
        workflow_status="open",
        workflow_status_zh="审核中",
        derived_sex="男",
        derived_age_label="6岁2月",
        icf_date=icf_date,
        icf_verified=True,
        screening_date=date(2026, 12, 17),
        planned_dosing_date=None,
        run_id=uuid.uuid4(),
        run_number=1,
        criteria_version_label="V1.0",
        llm_provider="deterministic_local",
        llm_model="clinical-rules-v1",
        overall_conclusion="eligible_preliminary",
        overall_conclusion_zh="初筛符合方案标准（待 PI 最终签批）",
        run_completed_at=datetime(2026, 12, 17, 8, 0, tzinfo=UTC),
        generated_at=datetime(2026, 12, 17, 8, 5, tzinfo=UTC),
        stats=ReportSummaryStats(
            total_criteria=0,
            inclusion_passed=0,
            inclusion_total=0,
            exclusion_cleared=0,
            exclusion_triggered=0,
            pending_pi_count=0,
            uncertain_count=0,
            insufficient_count=0,
            human_overridden_count=0,
        ),
        identity_alert_level="none",
        gcp_disclaimer=GCP_DISCLAIMER_ZH,
    )


def test_case_create_request_icf_date_optional_and_backwards_compatible() -> None:
    req_omitted = CaseCreateRequest(
        screening_id="S01-0100",
        screening_date=date(2026, 12, 17),
    )
    assert req_omitted.screening_date == date(2026, 12, 17)
    assert req_omitted.icf_date is None

    req_explicit_none = CaseCreateRequest(
        screening_id="S01-0101",
        screening_date=date(2026, 12, 17),
        icf_date=None,
    )
    assert req_explicit_none.icf_date is None

    req_legacy = CaseCreateRequest(
        screening_id="S01-0102",
        screening_date=date(2026, 12, 17),
        icf_date=date(2026, 12, 15),
    )
    assert req_legacy.icf_date == date(2026, 12, 15)


def test_report_renderers_show_audit_date_without_legacy_icf_date_placeholder() -> None:
    report = _sample_report_payload(icf_date=None)

    html = render_report_html(report)
    assert "审核日期" in html
    assert "2026-12-17" in html
    assert "筛选基准日" not in html
    assert "未填写" not in html

    md = render_report_markdown(report)
    assert "- **审核日期**：2026-12-17" in md
    assert "- **ICF 签署核验**：已核验" in md
    assert "筛选基准日期" not in md
    assert "未填写" not in md

    pdf_bytes = _render_pdf_reportlab(report)
    assert pdf_bytes.startswith(b"%PDF-")
    assert len(pdf_bytes) > 1000
