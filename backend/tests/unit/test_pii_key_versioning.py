import base64
import logging
import uuid

import pytest
from cryptography.exceptions import InvalidTag

from app.core.config import Settings, get_settings
from app.privacy.vault import (
    PiiKeyMismatchError,
    UnknownKeyVersionError,
    build_pii_keyring,
    compute_key_check_value,
    decrypt_pii_mapping,
    encrypt_pii_mapping,
    verify_key_check_values,
    verify_pii_keyring_on_startup,
)


def _synth_b64_key(seed: int) -> str:
    raw = bytes([(seed + i) % 256 for i in range(32)])
    return base64.b64encode(raw).decode("ascii")


def test_single_legacy_key_backward_compatible_version_1() -> None:
    secret = _synth_b64_key(1)
    ring = build_pii_keyring(pii_encryption_key=secret)

    assert ring.active_version == 1
    assert ring.versions() == [1]

    tenant_id, case_id = uuid.uuid4(), uuid.uuid4()
    mapping = {"[PATIENT_NAME_1]": "张合成"}

    enc = encrypt_pii_mapping(mapping, tenant_id=tenant_id, case_id=case_id, keyring=ring)
    assert enc.key_version == 1

    # Backward-compatible decrypt using raw master_secret directly
    dec_legacy = decrypt_pii_mapping(
        enc.ciphertext_b64,
        enc.nonce_b64,
        tenant_id=tenant_id,
        case_id=case_id,
        master_secret=secret,
    )
    assert dec_legacy == mapping


def test_multi_version_keyring_encrypts_with_active_and_decrypts_by_row_version() -> None:
    key_v1 = _synth_b64_key(10)
    key_v2 = _synth_b64_key(20)
    ring_v1 = build_pii_keyring(pii_encryption_keys=f"1:{key_v1}")
    ring_v12 = build_pii_keyring(pii_encryption_keys=f"v1:{key_v1}, v2:{key_v2}")

    assert ring_v12.versions() == [1, 2]
    assert ring_v12.active_version == 2

    tenant_id, case_id = uuid.uuid4(), uuid.uuid4()
    mapping_old = {"[PATIENT_NAME_1]": "王旧版"}
    mapping_new = {"[PATIENT_NAME_1]": "李新版"}

    # Row encrypted when only v1 existed
    enc_v1 = encrypt_pii_mapping(mapping_old, tenant_id=tenant_id, case_id=case_id, keyring=ring_v1)
    assert enc_v1.key_version == 1

    # Row encrypted after v2 added -> automatically writes key_version=2
    enc_v2 = encrypt_pii_mapping(
        mapping_new, tenant_id=tenant_id, case_id=case_id, keyring=ring_v12
    )
    assert enc_v2.key_version == 2

    # Multi-version ring decrypts both v1 and v2 rows by their row key_version
    assert (
        decrypt_pii_mapping(
            enc_v1.ciphertext_b64,
            enc_v1.nonce_b64,
            tenant_id=tenant_id,
            case_id=case_id,
            key_version=enc_v1.key_version,
            keyring=ring_v12,
        )
        == mapping_old
    )
    assert (
        decrypt_pii_mapping(
            enc_v2.ciphertext_b64,
            enc_v2.nonce_b64,
            tenant_id=tenant_id,
            case_id=case_id,
            key_version=enc_v2.key_version,
            keyring=ring_v12,
        )
        == mapping_new
    )

    # Wrong key_version fails cryptographic auth; unknown key_version raises UnknownKeyVersionError
    with pytest.raises(InvalidTag):
        decrypt_pii_mapping(
            enc_v1.ciphertext_b64,
            enc_v1.nonce_b64,
            tenant_id=tenant_id,
            case_id=case_id,
            key_version=2,
            keyring=ring_v12,
        )

    with pytest.raises(UnknownKeyVersionError):
        decrypt_pii_mapping(
            enc_v1.ciphertext_b64,
            enc_v1.nonce_b64,
            tenant_id=tenant_id,
            case_id=case_id,
            key_version=99,
            keyring=ring_v12,
        )


def test_key_check_value_verification_passes_and_rejects_mismatch_without_secret_leak() -> None:
    key_v1 = _synth_b64_key(31)
    key_v2 = _synth_b64_key(32)
    wrong_key = _synth_b64_key(99)

    kcv_v1 = compute_key_check_value(key_v1)
    kcv_v2 = compute_key_check_value(key_v2)
    assert len(kcv_v1) == 16
    assert kcv_v1 == compute_key_check_value(key_v1)
    assert kcv_v1 != kcv_v2

    ring_ok = build_pii_keyring(pii_encryption_keys=f"1:{key_v1},2:{key_v2}")
    verify_key_check_values(ring_ok, f"1:{kcv_v1},2:{kcv_v2}")

    # Swapping v1 for a wrong key must fail startup KCV verification without printing raw secret
    ring_bad = build_pii_keyring(pii_encryption_keys=f"1:{wrong_key},2:{key_v2}")
    with pytest.raises(PiiKeyMismatchError) as exc_info:
        verify_key_check_values(ring_bad, f"1:{kcv_v1},2:{kcv_v2}")
    assert wrong_key not in str(exc_info.value)
    assert key_v1 not in str(exc_info.value)

    # Missing expected version in keyring also raises PiiKeyMismatchError
    ring_missing_v1 = build_pii_keyring(pii_encryption_keys=f"2:{key_v2}")
    with pytest.raises(PiiKeyMismatchError):
        verify_key_check_values(ring_missing_v1, f"1:{kcv_v1},2:{kcv_v2}")


def test_production_settings_accept_strong_multiversion_keys_and_reject_placeholders() -> None:
    key_v1 = _synth_b64_key(41)
    key_v2 = _synth_b64_key(42)

    cfg = Settings(
        app_env="production",
        jwt_secret_key="x" * 40,
        pii_encryption_keys=f"1:{key_v1},2:{key_v2}",
        pii_encryption_active_key_version=2,
        storage_provider="s3",
    )
    assert cfg.resolved_pii_key_startup_check_mode == "strict"

    # Placeholder inside PII_ENCRYPTION_KEYS rejected in production
    with pytest.raises(ValueError, match="PII_ENCRYPTION_KEYS"):
        Settings(
            app_env="production",
            jwt_secret_key="x" * 40,
            pii_encryption_keys="1:dev-only-secret",
            storage_provider="s3",
        )

    # Active version not present in keyring rejected
    with pytest.raises(ValueError, match="PII_ENCRYPTION_ACTIVE_KEY_VERSION"):
        Settings(
            app_env="development",
            pii_encryption_keys=f"1:{key_v1}",
            pii_encryption_active_key_version=3,
        )

    # Short (< 32 chars) PII keys rejected in production
    with pytest.raises(ValueError, match="32\\+ char"):
        Settings(
            app_env="production",
            jwt_secret_key="x" * 40,
            pii_encryption_key="too-short-secret",
            storage_provider="s3",
        )
    with pytest.raises(ValueError, match="32\\+ char"):
        Settings(
            app_env="production",
            jwt_secret_key="x" * 40,
            pii_encryption_keys="1:short-v1-key",
            storage_provider="s3",
        )


@pytest.mark.asyncio
async def test_startup_kcv_verification_honors_startup_check_mode(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    key_v1 = _synth_b64_key(71)
    bad_kcv = "0000000000000000"
    settings = get_settings()

    monkeypatch.setattr(settings, "pii_encryption_keys", f"1:{key_v1}")
    monkeypatch.setattr(settings, "pii_key_check_values", f"1:{bad_kcv}")

    # 1. mode=off skips KCV mismatch without raising
    monkeypatch.setattr(settings, "pii_key_startup_check_mode", "off")
    await verify_pii_keyring_on_startup()

    # 2. mode=warn logs ERROR and continues startup instead of deadlocking boot
    monkeypatch.setattr(settings, "pii_key_startup_check_mode", "warn")

    class _NoDbSessionFactory:
        async def __aenter__(self) -> None:
            raise ConnectionRefusedError("skip db")

        async def __aexit__(self, *args: object) -> None:
            return None

    with caplog.at_level(logging.ERROR, logger="app.privacy.vault"):
        await verify_pii_keyring_on_startup(session_factory=_NoDbSessionFactory)
    assert any(
        "KCV" in r.getMessage() or "key check value" in r.getMessage().lower()
        for r in caplog.records
    )

    # 3. mode=strict raises PiiKeyMismatchError
    monkeypatch.setattr(settings, "pii_key_startup_check_mode", "strict")
    with pytest.raises(PiiKeyMismatchError):
        await verify_pii_keyring_on_startup(session_factory=_NoDbSessionFactory)
