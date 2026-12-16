import base64
import json
import os
import subprocess
import sys
import uuid
from datetime import date
from pathlib import Path

import pytest
from sqlalchemy import delete, select

from app.auth.models import Tenant
from app.cases.models import ScreeningCase
from app.core.database import AsyncSessionLocal, engine
from app.privacy.models import PiiVaultEntry
from app.privacy.vault import (
    PiiKeyMismatchError,
    build_pii_keyring,
    decrypt_pii_mapping,
    encrypt_pii_mapping,
    verify_pii_keyring_against_db,
)
from app.projects.models import Site, Study
from scripts.rotate_pii_key import rotate_pii_vault_entries


@pytest.fixture(autouse=True)
async def dispose_engine_per_test() -> None:
    await engine.dispose()


def _synth_b64_key(seed: int) -> str:
    return base64.b64encode(bytes([(seed + i * 7) % 256 for i in range(32)])).decode("ascii")


async def _seed_vault_case(
    *,
    mapping: dict[str, str],
    key_v1: str,
) -> tuple[uuid.UUID, uuid.UUID, uuid.UUID]:
    suffix = uuid.uuid4().hex[:8]
    ring_v1 = build_pii_keyring(pii_encryption_keys=f"1:{key_v1}")
    async with AsyncSessionLocal() as db:
        tenant = Tenant(code=f"ROT-{suffix}", name=f"轮换测试租户-{suffix}")
        db.add(tenant)
        await db.flush()

        study = Study(tenant_id=tenant.id, code=f"ST-{suffix}", name=f"轮换测试试验-{suffix}")
        db.add(study)
        await db.flush()

        site = Site(
            tenant_id=tenant.id,
            study_id=study.id,
            code=f"S{suffix[:4]}",
            name=f"轮换测试中心-{suffix}",
        )
        db.add(site)
        await db.flush()

        case = ScreeningCase(
            tenant_id=tenant.id,
            study_id=study.id,
            site_id=site.id,
            screening_id=f"SCR-{suffix}",
            screening_date=date(2026, 7, 15),
        )
        db.add(case)
        await db.flush()

        enc = encrypt_pii_mapping(mapping, tenant_id=tenant.id, case_id=case.id, keyring=ring_v1)
        vault = PiiVaultEntry(
            tenant_id=tenant.id,
            study_id=study.id,
            site_id=site.id,
            case_id=case.id,
            ciphertext_b64=enc.ciphertext_b64,
            nonce_b64=enc.nonce_b64,
            key_version=enc.key_version,
            entity_count=enc.entity_count,
        )
        db.add(vault)
        await db.commit()
        return tenant.id, case.id, vault.id


@pytest.mark.asyncio
async def test_startup_db_key_verification_and_rotation_dry_run_vs_apply() -> None:
    key_v1 = _synth_b64_key(11)
    key_v2 = _synth_b64_key(22)
    wrong_key = _synth_b64_key(99)

    mapping_a = {"[PATIENT_NAME_1]": "张轮换甲", "[PHONE_1]": "13900139001"}
    mapping_b = {"[PATIENT_NAME_1]": "李轮换乙", "[ID_CARD_1]": "310101202001011234"}

    tenant_a, case_a, vault_a_id = await _seed_vault_case(mapping=mapping_a, key_v1=key_v1)
    tenant_b, case_b, vault_b_id = await _seed_vault_case(mapping=mapping_b, key_v1=key_v1)

    ring_v12 = build_pii_keyring(pii_encryption_keys=f"1:{key_v1},2:{key_v2}")
    ring_wrong_v1 = build_pii_keyring(pii_encryption_keys=f"1:{wrong_key},2:{key_v2}")
    ring_missing_v1 = build_pii_keyring(pii_encryption_keys=f"2:{key_v2}")

    # 1. Startup DB check rejects mismatched key or missing key version in strict mode
    async with AsyncSessionLocal() as db:
        with pytest.raises(PiiKeyMismatchError):
            await verify_pii_keyring_against_db(
                db,
                ring_wrong_v1,
                strict=True,
                entry_ids=[vault_a_id, vault_b_id],
            )
        with pytest.raises(PiiKeyMismatchError):
            await verify_pii_keyring_against_db(
                db,
                ring_missing_v1,
                strict=True,
                entry_ids=[vault_a_id, vault_b_id],
            )
        # Warn mode returns issues without raising
        issues = await verify_pii_keyring_against_db(
            db,
            ring_wrong_v1,
            strict=False,
            entry_ids=[vault_a_id, vault_b_id],
        )
        assert len(issues) >= 1

        # Matching keyring passes cleanly
        ok_issues = await verify_pii_keyring_against_db(
            db,
            ring_v12,
            strict=True,
            entry_ids=[vault_a_id, vault_b_id],
        )
        assert ok_issues == []

    # Record original ciphertexts before dry-run
    async with AsyncSessionLocal() as db:
        orig_a = await db.get(PiiVaultEntry, vault_a_id)
        assert orig_a is not None
        orig_a_ct = orig_a.ciphertext_b64
        orig_a_nonce = orig_a.nonce_b64

    # 2. Dry-run (default apply=False): verifies decryption but MUST NOT mutate DB
    dry_summary = await rotate_pii_vault_entries(
        AsyncSessionLocal,
        keyring=ring_v12,
        target_version=2,
        apply=False,
        entry_ids=[vault_a_id, vault_b_id],
    )
    assert dry_summary.mode == "dry-run"
    assert dry_summary.scanned == 2
    assert dry_summary.would_rotate == 2
    assert dry_summary.rotated == 0
    assert dry_summary.failed == 0

    async with AsyncSessionLocal() as db:
        after_dry = await db.get(PiiVaultEntry, vault_a_id)
        assert after_dry is not None
        assert after_dry.key_version == 1
        assert after_dry.ciphertext_b64 == orig_a_ct
        assert after_dry.nonce_b64 == orig_a_nonce

    # 3. Apply mode (apply=True): re-encrypts rows to v2 with fresh nonces
    apply_summary = await rotate_pii_vault_entries(
        AsyncSessionLocal,
        keyring=ring_v12,
        target_version=2,
        apply=True,
        entry_ids=[vault_a_id, vault_b_id],
    )
    assert apply_summary.mode == "apply"
    assert apply_summary.scanned == 2
    assert apply_summary.rotated == 2
    assert apply_summary.failed == 0

    # Verify rows are now v2 and decrypt cleanly with v2-only keyring!
    async with AsyncSessionLocal() as db:
        rows = (
            (
                await db.execute(
                    select(PiiVaultEntry).where(PiiVaultEntry.id.in_([vault_a_id, vault_b_id]))
                )
            )
            .scalars()
            .all()
        )
        by_id = {r.id: r for r in rows}

        row_a = by_id[vault_a_id]
        row_b = by_id[vault_b_id]
        assert row_a.key_version == 2
        assert row_b.key_version == 2
        assert row_a.nonce_b64 != orig_a_nonce
        assert (
            decrypt_pii_mapping(
                row_a.ciphertext_b64,
                row_a.nonce_b64,
                tenant_id=tenant_a,
                case_id=case_a,
                key_version=row_a.key_version,
                keyring=ring_missing_v1,  # Only v2 key present!
            )
            == mapping_a
        )
        assert (
            decrypt_pii_mapping(
                row_b.ciphertext_b64,
                row_b.nonce_b64,
                tenant_id=tenant_b,
                case_id=case_b,
                key_version=row_b.key_version,
                keyring=ring_missing_v1,  # Only v2 key present!
            )
            == mapping_b
        )

    # 4. Re-running apply is idempotent (all already at target)
    rerun_summary = await rotate_pii_vault_entries(
        AsyncSessionLocal,
        keyring=ring_v12,
        target_version=2,
        apply=True,
        entry_ids=[vault_a_id, vault_b_id],
    )
    assert rerun_summary.scanned == 2
    assert rerun_summary.already_at_target == 2
    assert rerun_summary.rotated == 0
    assert rerun_summary.failed == 0

    # Clean up seeded test rows so other tests remain isolated
    async with AsyncSessionLocal() as db:
        await db.execute(
            delete(PiiVaultEntry).where(PiiVaultEntry.id.in_([vault_a_id, vault_b_id]))
        )
        await db.commit()


@pytest.mark.asyncio
async def test_rotate_pii_key_cli_dry_run_default_and_apply_flag() -> None:
    key_v1 = _synth_b64_key(55)
    key_v2 = _synth_b64_key(66)
    mapping = {"[PATIENT_NAME_1]": "赵脚本测试", "[ID_CARD_1]": "310101201805051234"}
    tenant_id, case_id, vault_id = await _seed_vault_case(mapping=mapping, key_v1=key_v1)

    script_path = Path(__file__).resolve().parents[2] / "scripts" / "rotate_pii_key.py"
    env = os.environ.copy()
    env["PII_ENCRYPTION_KEYS"] = f"1:{key_v1},2:{key_v2}"
    env["PII_ENCRYPTION_ACTIVE_KEY_VERSION"] = "2"

    try:
        # 1. --print-kcv outputs fingerprints without leaking raw keys
        kcv_proc = subprocess.run(
            [sys.executable, str(script_path), "--print-kcv"],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert kcv_proc.returncode == 0, kcv_proc.stderr
        kcv_data = json.loads(kcv_proc.stdout)
        assert kcv_data["active_key_version"] == 2
        assert key_v1 not in kcv_proc.stdout
        assert key_v2 not in kcv_proc.stdout

        # 2. Default invocation is dry-run (does not modify key_version in DB)
        dry_proc = subprocess.run(
            [sys.executable, str(script_path), "--case-id", str(case_id)],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert dry_proc.returncode == 0, dry_proc.stderr
        dry_out = json.loads(dry_proc.stdout)
        assert dry_out["mode"] == "dry-run"
        assert dry_out["would_rotate"] == 1
        assert dry_out["rotated"] == 0
        assert "赵脚本测试" not in dry_proc.stdout
        assert key_v1 not in dry_proc.stdout

        async with AsyncSessionLocal() as db:
            row_after_dry = await db.get(PiiVaultEntry, vault_id)
            assert row_after_dry is not None
            assert row_after_dry.key_version == 1

        # 2b. CLI --apply with mismatched PII_KEY_CHECK_VALUES MUST abort without mutating DB
        bad_kcv_env = env.copy()
        bad_kcv_env["PII_KEY_CHECK_VALUES"] = "1:0000000000000000,2:ffffffffffffffff"
        bad_kcv_proc = subprocess.run(
            [sys.executable, str(script_path), "--case-id", str(case_id), "--apply"],
            env=bad_kcv_env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert bad_kcv_proc.returncode != 0
        assert key_v1 not in bad_kcv_proc.stderr
        assert key_v2 not in bad_kcv_proc.stderr
        async with AsyncSessionLocal() as db:
            row_after_bad_kcv = await db.get(PiiVaultEntry, vault_id)
            assert row_after_bad_kcv is not None
            assert row_after_bad_kcv.key_version == 1

        # 3. Explicit --apply persists rotation to v2 (with valid KCV check)
        apply_proc = subprocess.run(
            [sys.executable, str(script_path), "--case-id", str(case_id), "--apply"],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert apply_proc.returncode == 0, apply_proc.stderr
        apply_out = json.loads(apply_proc.stdout)
        assert apply_out["mode"] == "apply"
        assert apply_out["rotated"] == 1
        assert apply_out["failed"] == 0
        assert "赵脚本测试" not in apply_proc.stdout

        ring_v2_only = build_pii_keyring(pii_encryption_keys=f"2:{key_v2}")
        async with AsyncSessionLocal() as db:
            row_after_apply = await db.get(PiiVaultEntry, vault_id)
            assert row_after_apply is not None
            assert row_after_apply.key_version == 2
            assert (
                decrypt_pii_mapping(
                    row_after_apply.ciphertext_b64,
                    row_after_apply.nonce_b64,
                    tenant_id=tenant_id,
                    case_id=case_id,
                    key_version=row_after_apply.key_version,
                    keyring=ring_v2_only,
                )
                == mapping
            )
    finally:
        async with AsyncSessionLocal() as db:
            await db.execute(delete(PiiVaultEntry).where(PiiVaultEntry.id == vault_id))
            await db.commit()
