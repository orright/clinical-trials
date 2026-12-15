import io
import uuid
from datetime import date

import pytest
from cryptography.exceptions import InvalidTag
from PIL import Image, ImageDraw

from app.cases.models import PageQualityStatus
from app.core.config import Settings
from app.ingestion.overlap_dedup import assemble_paged_markdown, deduplicate_rolling_pages
from app.ingestion.page_filter import evaluate_page_image
from app.ingestion.validator import (
    FileValidationError,
    strip_image_exif,
    validate_uploaded_bytes,
)
from app.privacy.endpoints import EndpointNotAllowedError, assert_endpoint_allowed
from app.privacy.redactor import redact_clinical_pages
from app.privacy.vault import decrypt_pii_mapping, encrypt_pii_mapping


def _make_synthetic_doc_image(seed_variant: int) -> Image.Image:
    img = Image.new("RGB", (320, 420), color=(248, 250, 252))
    draw = ImageDraw.Draw(img)
    # Draw high-contrast synthetic text-like bars and header block
    draw.rectangle([20, 20, 300, 62], fill=(24, 52, 110))
    for i in range(8):
        y = 85 + i * 36
        width = 160 + ((i * 37 + seed_variant * 53) % 110)
        draw.rectangle([24, y, 24 + width, y + 12], fill=(30, 41, 59))
        if (i + seed_variant) % 2 == 0:
            draw.rectangle(
                [24, y + 18, 120 + (seed_variant * 19 % 80), y + 24], fill=(100, 116, 139)
            )
    return img


def test_pii_redactor_preserves_screening_id_and_eliminates_phi() -> None:
    pages = [
        (
            "病程记录.pdf",
            1,
            (
                "受试者筛选号：S03008\n"
                "患者姓名：张合成\n"
                "性别：男  出生日期：2024-07-23  年龄：1岁11月\n"
                "监护人：张监护  联系电话：13800138000\n"
                "身份证号：31010120240723123X  住院号：ZY20260715001\n"
                "家庭住址：上海市测试区虚拟路88号\n"
                "病程记录：张合成入院后基线血尿酸 452 μmol/L。"
            ),
        ),
        (
            "病程记录.pdf",
            15,
            "病程模板记录：患儿为1岁女童，张合成目前一般情况可。",
        ),
        (
            "G6PD外送.pdf",
            1,
            "姓名：S03008  性别：男  年龄：2岁  G-6-PD 活性正常。",
        ),
    ]
    res = redact_clinical_pages(
        pages,
        screening_id="S03008",
        anchor_date=date(2026, 7, 15),
    )

    joined = "\n".join(res.redacted_pages)
    # Zero PHI leakage invariant
    for forbidden in (
        "张合成",
        "张监护",
        "13800138000",
        "31010120240723123X",
        "ZY20260715001",
        "上海市测试区虚拟路88号",
    ):
        assert forbidden not in joined

    # Screening ID and clinical numbers MUST survive redaction
    assert "S03008" in joined
    assert "452" in joined
    assert res.demographics.sex == "男"
    assert res.demographics.age_label == "1岁11月"
    # Single-page sex typo + age rounding should classify as discrepancy, NOT cross-patient mix-up
    assert res.demographics.identity_alert_level == "discrepancy"
    codes = {d["code"] for d in res.demographics.discrepancies}
    assert "SEX_TYPO_DISCREPANCY" in codes
    assert "AGE_ROUNDING_DISCREPANCY" in codes


def test_identity_consistency_flags_cross_patient_mixup() -> None:
    pages = [
        ("病历A.pdf", 1, "患者姓名：张合成\n性别：男\n出生日期：2024-07-23"),
        ("化验B.pdf", 1, "患者姓名：李他人\n性别：男\n出生日期：2019-03-11"),
    ]
    res = redact_clinical_pages(pages, screening_id="S03009", anchor_date=date(2026, 7, 15))
    assert res.demographics.identity_alert_level == "cross_patient_mismatch"
    codes = {d["code"] for d in res.demographics.discrepancies}
    assert "CROSS_PATIENT_NAME_MISMATCH" in codes
    assert "CROSS_PATIENT_DOB_MISMATCH" in codes


def test_aes256_gcm_vault_roundtrip_and_aad_isolation() -> None:
    org_a, org_b = uuid.uuid4(), uuid.uuid4()
    case_id = uuid.uuid4()
    mapping = {"[PATIENT_NAME_1]": "张合成", "[ID_CARD_1]": "31010120240723123X"}

    enc = encrypt_pii_mapping(mapping, tenant_id=org_a, case_id=case_id)
    assert enc.entity_count == 2
    assert "张合成" not in enc.ciphertext_b64

    dec = decrypt_pii_mapping(enc.ciphertext_b64, enc.nonce_b64, tenant_id=org_a, case_id=case_id)
    assert dec == mapping

    # Cross-tenant AAD mismatch MUST fail cryptographic authentication
    with pytest.raises(InvalidTag):
        decrypt_pii_mapping(enc.ciphertext_b64, enc.nonce_b64, tenant_id=org_b, case_id=case_id)


def test_compliant_endpoint_allowlist_blocks_untrusted_hosts() -> None:
    assert assert_endpoint_allowed("https://api.textin.com/ai/service/v1/pdf_to_markdown")
    assert assert_endpoint_allowed(
        "https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions"
    )
    with pytest.raises(EndpointNotAllowedError):
        assert_endpoint_allowed("https://untrusted-ai.example.com/v1/ocr")
    with pytest.raises(EndpointNotAllowedError):
        assert_endpoint_allowed("http://api.textin.com/ai/service/v1/pdf_to_markdown")


def test_tencent_cos_settings_use_virtual_hosted_addressing() -> None:
    cfg = Settings(
        app_env="production",
        jwt_secret_key="x" * 40,
        pii_encryption_key="y" * 40,
        storage_provider="cos",
        cos_region="ap-shanghai",
        cos_bucket="crassistant-1250000000",
        cos_secret_id="AKID_SYNTHETIC",
        cos_secret_key="SECRET_SYNTHETIC",
    )
    assert cfg.use_tencent_cos is True
    assert cfg.resolved_storage_endpoint == "https://cos.ap-shanghai.myqcloud.com"
    assert cfg.resolved_addressing_style == "virtual"

    with pytest.raises(ValueError, match="COS_BUCKET"):
        Settings(
            app_env="production",
            jwt_secret_key="x" * 40,
            pii_encryption_key="y" * 40,
            storage_provider="cos",
            cos_bucket="",
            cos_secret_id="",
            cos_secret_key="",
        )


def test_validator_magic_bytes_and_exif_stripping() -> None:
    # Spoofed PDF bytes rejected
    with pytest.raises(FileValidationError):
        validate_uploaded_bytes(b"\x00\x01\x02MZ_NOT_A_PDF")

    # Build a synthetic JPEG containing EXIF metadata
    img = _make_synthetic_doc_image(1)
    exif = img.getexif()
    exif[271] = "SyntheticPhoneBrand"
    exif[270] = "ContainsSensitiveCameraNote"
    buf = io.BytesIO()
    img.save(buf, format="JPEG", exif=exif)
    jpeg_bytes = buf.getvalue()

    meta = validate_uploaded_bytes(jpeg_bytes)
    assert meta.detected_extension == "jpg"
    assert meta.page_count == 1

    clean_bytes, had_exif = strip_image_exif(jpeg_bytes, output_format="PNG")
    assert had_exif is True
    with Image.open(io.BytesIO(clean_bytes)) as clean_img:
        assert len(clean_img.getexif()) == 0
        assert "exif" not in clean_img.info


def test_waste_and_duplicate_page_filter() -> None:
    blank_white = Image.new("RGB", (300, 400), color=(252, 252, 252))
    r_white = evaluate_page_image(blank_white)
    assert r_white.quality_status == PageQualityStatus.ACCIDENTAL_PHOTO

    dark_lens = Image.new("RGB", (300, 400), color=(6, 6, 8))
    r_dark = evaluate_page_image(dark_lens)
    assert r_dark.quality_status == PageQualityStatus.ACCIDENTAL_PHOTO

    doc_p1 = _make_synthetic_doc_image(1)
    r_p1 = evaluate_page_image(doc_p1)
    assert r_p1.quality_status == PageQualityStatus.VALID

    # Identical repeat photo -> duplicate_page
    r_dup = evaluate_page_image(doc_p1, prev_valid_phash=r_p1.phash)
    assert r_dup.quality_status == PageQualityStatus.DUPLICATE_PAGE

    # Distinct page (two-column lab report layout vs progress note) -> valid
    doc_p2 = Image.new("RGB", (320, 420), color=(248, 250, 252))
    draw2 = ImageDraw.Draw(doc_p2)
    draw2.rectangle([160, 20, 304, 160], fill=(15, 23, 42))
    draw2.rectangle([16, 200, 150, 390], fill=(29, 78, 216))
    draw2.rectangle([170, 220, 300, 260], fill=(15, 118, 110))
    draw2.rectangle([170, 300, 300, 380], fill=(51, 65, 85))
    r_p2 = evaluate_page_image(doc_p2, prev_valid_phash=r_p1.phash)
    assert r_p2.quality_status == PageQualityStatus.VALID


def test_rolling_overlap_deduplicator_trims_duplicates_and_keeps_page_index() -> None:
    pages = [
        (
            1,
            "长期医嘱单\n"
            "2026-07-13 08:00 注射用头孢哌酮钠舒巴坦钠 1.0g ivgtt\n"
            "2026-07-13 09:00 0.9%氯化钠注射液 250ml ivgtt\n"
            "2026-07-13 10:30 呋塞米注射液 5mg iv",
        ),
        (
            2,
            "长期医嘱单\n"
            "2026-07-13 09:00 0.9%氯化钠注射液 250ml ivgtt\n"
            "2026-07-13 10:30 呋塞米注射液 5mg iv\n"
            "2026-07-14 08:00 地塞米松磷酸钠注射液 2.5mg iv",
        ),
    ]
    dedup = deduplicate_rolling_pages(pages)
    assert dedup[0].overlap_trimmed_chars == 0
    assert dedup[1].overlap_trimmed_chars > 0
    # Original page 2 text remains untouched for page-level citation
    assert "呋塞米注射液" in dedup[1].original_text
    assert "呋塞米注射液" not in dedup[1].deduplicated_text
    assert "地塞米松磷酸钠注射液" in dedup[1].deduplicated_text

    assembled = assemble_paged_markdown(dedup)
    assert "### [Page 1]" in assembled
    assert "### [Page 2]" in assembled
    assert assembled.count("呋塞米注射液") == 1


@pytest.mark.asyncio
async def test_vlm_fallback_timeout_preserves_primary_textin_result(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import httpx

    from app.core.config import get_settings
    from app.ingestion import ocr_providers

    settings = get_settings()
    monkeypatch.setattr(settings, "ocr_provider", "textin")
    monkeypatch.setattr(settings, "textin_app_id", "unit-test-app")
    monkeypatch.setattr(settings, "textin_secret_code", "unit-test-secret")
    monkeypatch.setattr(settings, "vlm_api_key", "unit-test-vlm-key")

    async def fake_textin(
        self: ocr_providers.TextInOcrProvider,
        clean_image_bytes: bytes,
        *,
        client: httpx.AsyncClient | None = None,
    ) -> ocr_providers.OcrPageResult:
        return ocr_providers.OcrPageResult(
            text="入院记录 CDSS 辅助提示：急性淋巴细胞白血病，尿酸 540 umol/L",
            confidence=0.92,
            provider="textin",
            needs_vlm_fallback=True,
        )

    async def fake_vlm_timeout(
        self: ocr_providers.CloudVlmOcrProvider,
        clean_image_bytes: bytes,
        *,
        client: httpx.AsyncClient | None = None,
    ) -> ocr_providers.OcrPageResult:
        raise httpx.ReadTimeout("")

    monkeypatch.setattr(ocr_providers.TextInOcrProvider, "parse_page_image", fake_textin)
    monkeypatch.setattr(ocr_providers.CloudVlmOcrProvider, "parse_page_image", fake_vlm_timeout)

    res = await ocr_providers.run_page_ocr(b"fake-png-bytes", page_number=3)
    assert res.provider == "textin"
    assert "540 umol/L" in res.text
    assert ocr_providers.format_exc(httpx.ReadTimeout("")) == "ReadTimeout"
