import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.audit.models import AuditLog
from app.auth.models import Tenant, User
from app.auth.security import hash_password
from app.cases.models import CaseDocument, DocumentPage, ScreeningCase
from app.cases.retention import purge_expired_soft_deleted_cases
from app.core.database import AsyncSessionLocal, engine
from app.ingestion.storage import get_storage_service
from app.main import app
from app.privacy.models import PiiVaultEntry
from app.privacy.vault import decrypt_pii_mapping


@pytest.fixture(autouse=True)
async def dispose_engine_per_test() -> AsyncIterator[None]:
    await engine.dispose()
    yield
    await engine.dispose()


async def _setup_org_study_and_roles(password: str) -> dict[str, object]:
    suffix = uuid.uuid4().hex[:8]
    admin_email = f"m2-admin-{suffix}@synthetic-m2.local"
    crc_s1_email = f"m2-crc1-{suffix}@synthetic-m2.local"
    crc_s2_email = f"m2-crc2-{suffix}@synthetic-m2.local"
    cra_s2_email = f"m2-cra2-{suffix}@synthetic-m2.local"
    auditor_email = f"m2-aud-{suffix}@synthetic-m2.local"

    async with AsyncSessionLocal() as db:
        org = Tenant(code=f"M2ORG-{suffix}", name=f"M2测试租户-{suffix}")
        db.add(org)
        await db.flush()
        pw_hash = hash_password(password)
        users: dict[str, User] = {}
        for key, email, is_admin in [
            ("admin", admin_email, True),
            ("crc1", crc_s1_email, False),
            ("crc2", crc_s2_email, False),
            ("cra2", cra_s2_email, False),
            ("aud", auditor_email, False),
        ]:
            u = User(
                tenant_id=org.id,
                email=email,
                full_name=f"测试{key}{suffix[:3]}",
                password_hash=pw_hash,
                is_tenant_admin=is_admin,
            )
            db.add(u)
            await db.flush()
            users[key] = u
        await db.commit()
        tenant_id = org.id
        user_ids = {k: str(v.id) for k, v in users.items()}

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        admin_tok = (
            await client.post(
                "/api/v1/auth/login", json={"email": admin_email, "password": password}
            )
        ).json()["access_token"]
        study_id = (
            await client.post(
                "/api/v1/studies",
                headers={"Authorization": f"Bearer {admin_tok}"},
                json={"code": f"M2ST-{suffix}", "name": "M2摄取与脱敏集成测试"},
            )
        ).json()["id"]
        site1_id = (
            await client.post(
                f"/api/v1/studies/{study_id}/sites",
                headers={"Authorization": f"Bearer {admin_tok}"},
                json={"code": "Site 01", "name": "中心一"},
            )
        ).json()["id"]
        site2_id = (
            await client.post(
                f"/api/v1/studies/{study_id}/sites",
                headers={"Authorization": f"Bearer {admin_tok}"},
                json={"code": "Site 02", "name": "中心二"},
            )
        ).json()["id"]

        for uid, sid, role, pii in [
            (user_ids["crc1"], site1_id, "crc", True),
            (user_ids["crc2"], site2_id, "crc", True),
            (user_ids["cra2"], site2_id, "cra", False),
            (user_ids["aud"], None, "auditor", False),
        ]:
            r = await client.post(
                f"/api/v1/studies/{study_id}/memberships",
                headers={"Authorization": f"Bearer {admin_tok}"},
                json={
                    "user_id": uid,
                    "site_id": sid,
                    "role": role,
                    "unredacted_pii_view": pii,
                },
            )
            assert r.status_code == 201, r.text

        tokens: dict[str, str] = {"admin": admin_tok}
        for key, email in [
            ("crc1", crc_s1_email),
            ("crc2", crc_s2_email),
            ("cra2", cra_s2_email),
            ("aud", auditor_email),
        ]:
            tokens[key] = (
                await client.post("/api/v1/auth/login", json={"email": email, "password": password})
            ).json()["access_token"]

    return {
        "tenant_id": tenant_id,
        "study_id": study_id,
        "site1_id": site1_id,
        "site2_id": site2_id,
        "tokens": tokens,
    }


async def test_m2_quarantine_upload_pii_guard_cancel_and_two_phase_purge() -> None:
    pw = "SyntheticM2!2026"
    ctx = await _setup_org_study_and_roles(pw)
    tenant_id = ctx["tenant_id"]
    study_id = str(ctx["study_id"])
    site2_id = str(ctx["site2_id"])
    tokens: dict[str, str] = ctx["tokens"]  # type: ignore[assignment]

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # 1. Auditor CANNOT create a case (403)
        aud_create = await client.post(
            f"/api/v1/studies/{study_id}/sites/{site2_id}/cases",
            headers={"Authorization": f"Bearer {tokens['aud']}"},
            json={"screening_id": "S02-9001", "screening_date": "2026-07-15"},
        )
        assert aud_create.status_code == 403

        # 2. Site 02 CRC creates screening case S02-9001
        created_resp = await client.post(
            f"/api/v1/studies/{study_id}/sites/{site2_id}/cases",
            headers={"Authorization": f"Bearer {tokens['crc2']}"},
            json={
                "screening_id": "S02-9001",
                "screening_date": "2026-07-15",
                "icf_date": "2026-07-13",
            },
        )
        assert created_resp.status_code == 201, created_resp.text
        case_id = created_resp.json()["id"]

        # 3. Cross-site CRC (Site 01) blocked from Site 02 case (403)
        idor_resp = await client.get(
            f"/api/v1/cases/{case_id}",
            headers={"Authorization": f"Bearer {tokens['crc1']}"},
        )
        assert idor_resp.status_code == 403

        # 4. Spoofed binary uploaded as .pdf fails magic-byte check (422) & cleans quarantine
        bad_up = await client.post(
            f"/api/v1/cases/{case_id}/documents/upload?sync=true",
            headers={"Authorization": f"Bearer {tokens['crc2']}"},
            files={"file": ("fake.pdf", b"\x00\x01\x02MZ_BAD_EXE", "application/pdf")},
        )
        assert bad_up.status_code == 422

        # 5. Valid synthetic clinical note via presign -> quarantine -> /complete?sync=true
        clinical_txt = (
            "受试者筛选号：S02-9001\n"
            "患者姓名：陈虚拟\n"
            "性别：男  出生日期：2024-04-10\n"
            "监护人：陈家长  联系电话：13912345678\n"
            "身份证号：310104202404102218  住院号：ZY2026071088\n"
            "血尿酸：462 μmol/L（参考范围 120-387）"
        ).encode()

        presign = await client.post(
            f"/api/v1/cases/{case_id}/documents/presign",
            headers={"Authorization": f"Bearer {tokens['crc2']}"},
            json={"filename": "S02-9001-病历摘要.txt", "content_type": "text/plain"},
        )
        assert presign.status_code == 201, presign.text
        doc_id = presign.json()["document_id"]
        quarantine_key = presign.json()["quarantine_key"]
        assert quarantine_key.startswith(f"quarantine/{tenant_id}/{case_id}/")

        storage = get_storage_service()
        await storage.put_bytes(quarantine_key, clinical_txt, content_type="text/plain")

        complete = await client.post(
            f"/api/v1/cases/{case_id}/documents/{doc_id}/complete?sync=true",
            headers={"Authorization": f"Bearer {tokens['crc2']}"},
        )
        assert complete.status_code == 200, complete.text
        doc_data = complete.json()
        assert doc_data["parse_status"] == "parsed"
        assert doc_data["valid_page_count"] == 1
        assert (
            doc_data["document_category"] == "lab_report"
            or doc_data["document_category"] == "medical_record"
        )

        # Verify quarantine object was deleted & promoted to cases/
        assert await storage.list_keys(f"quarantine/{tenant_id}/{case_id}/") == []
        verified_keys = await storage.list_keys(f"cases/{tenant_id}/{case_id}/")
        assert len(verified_keys) == 1

        # 6. Duplicate SHA-256 upload in same case MUST return 409
        dup_up = await client.post(
            f"/api/v1/cases/{case_id}/documents/upload?sync=true",
            headers={"Authorization": f"Bearer {tokens['crc2']}"},
            files={"file": ("dup.txt", clinical_txt, "text/plain")},
        )
        assert dup_up.status_code == 409

        # 7. Permission-aware page read:
        #    - Auditor can read redacted text (zero PHI), MUST be 403 for include_raw=true
        aud_redacted = await client.get(
            f"/api/v1/cases/{case_id}/documents/{doc_id}/pages?include_raw=false",
            headers={"Authorization": f"Bearer {tokens['aud']}"},
        )
        assert aud_redacted.status_code == 200
        page0 = aud_redacted.json()[0]
        assert page0["raw_text"] is None
        assert "S02-9001" in page0["redacted_text"]
        assert "陈虚拟" not in page0["redacted_text"]
        assert "13912345678" not in page0["redacted_text"]
        assert "310104202404102218" not in page0["redacted_text"]

        aud_raw = await client.get(
            f"/api/v1/cases/{case_id}/documents/{doc_id}/pages?include_raw=true",
            headers={"Authorization": f"Bearer {tokens['aud']}"},
        )
        assert aud_raw.status_code == 403

        #    - CRA without unredacted_pii_view MUST be 403 for include_raw=true
        cra_raw = await client.get(
            f"/api/v1/cases/{case_id}/documents/{doc_id}/pages?include_raw=true",
            headers={"Authorization": f"Bearer {tokens['cra2']}"},
        )
        assert cra_raw.status_code == 403

        #    - Site 02 CRC WITH unredacted_pii_view=True CAN read raw_text & original file/image
        crc_raw = await client.get(
            f"/api/v1/cases/{case_id}/documents/{doc_id}/pages?include_raw=true",
            headers={"Authorization": f"Bearer {tokens['crc2']}"},
        )
        assert crc_raw.status_code == 200
        assert "陈虚拟" in crc_raw.json()[0]["raw_text"]

        #    - Original file endpoint strictly blocks Auditor & CRA without unredacted_pii_view
        assert (
            await client.get(
                f"/api/v1/cases/{case_id}/documents/{doc_id}/file",
                headers={"Authorization": f"Bearer {tokens['aud']}"},
            )
        ).status_code == 403
        assert (
            await client.get(
                f"/api/v1/cases/{case_id}/documents/{doc_id}/file",
                headers={"Authorization": f"Bearer {tokens['cra2']}"},
            )
        ).status_code == 403
        crc_file = await client.get(
            f"/api/v1/cases/{case_id}/documents/{doc_id}/file",
            headers={"Authorization": f"Bearer {tokens['crc2']}"},
        )
        assert crc_file.status_code == 200
        assert b"S02-9001" in crc_file.content

        #    - Upload synthetic PNG scan & verify /pages/1/image returns JPEG for authorized CRC
        import io

        from PIL import Image, ImageDraw

        scan_img = Image.new("RGB", (320, 400), color=(250, 252, 255))
        draw = ImageDraw.Draw(scan_img)
        draw.rectangle([20, 30, 300, 120], fill=(30, 64, 175))
        draw.rectangle([20, 150, 260, 280], fill=(15, 23, 42))
        png_buf = io.BytesIO()
        scan_img.save(png_buf, format="PNG")
        img_up = await client.post(
            f"/api/v1/cases/{case_id}/documents/upload?sync=true",
            headers={"Authorization": f"Bearer {tokens['crc2']}"},
            files={"file": ("synthetic-lab.png", png_buf.getvalue(), "image/png")},
        )
        assert img_up.status_code == 201, img_up.text
        img_doc_id = img_up.json()["id"]
        assert (
            await client.get(
                f"/api/v1/cases/{case_id}/documents/{img_doc_id}/pages/1/image",
                headers={"Authorization": f"Bearer {tokens['aud']}"},
            )
        ).status_code == 403
        crc_img = await client.get(
            f"/api/v1/cases/{case_id}/documents/{img_doc_id}/pages/1/image",
            headers={"Authorization": f"Bearer {tokens['crc2']}"},
        )
        assert crc_img.status_code == 200
        assert crc_img.headers["content-type"] == "image/jpeg"
        assert crc_img.content[:3] == b"\xff\xd8\xff"

        # 8. Verify AES-256-GCM PiiVaultEntry exists and decrypts cleanly with tenant_id:case_id AAD
        async with AsyncSessionLocal() as db:
            vault = (
                await db.execute(
                    select(PiiVaultEntry).where(PiiVaultEntry.case_id == uuid.UUID(case_id))
                )
            ).scalar_one()
            decrypted = decrypt_pii_mapping(
                vault.ciphertext_b64,
                vault.nonce_b64,
                tenant_id=tenant_id,  # type: ignore[arg-type]
                case_id=uuid.UUID(case_id),
            )
            assert "陈虚拟" in decrypted.values()

        # 9. Mid-upload cancel sets Document=cancelled WITHOUT mutating Case.workflow_status
        cancel_presign = await client.post(
            f"/api/v1/cases/{case_id}/documents/presign",
            headers={"Authorization": f"Bearer {tokens['crc2']}"},
            json={"filename": "cancelled.txt", "content_type": "text/plain"},
        )
        cancel_doc_id = cancel_presign.json()["document_id"]
        cancel_resp = await client.post(
            f"/api/v1/cases/{case_id}/documents/{cancel_doc_id}/cancel",
            headers={"Authorization": f"Bearer {tokens['crc2']}"},
        )
        assert cancel_resp.status_code == 200
        assert cancel_resp.json()["parse_status"] == "cancelled"

        case_after_cancel = await client.get(
            f"/api/v1/cases/{case_id}",
            headers={"Authorization": f"Bearer {tokens['crc2']}"},
        )
        assert case_after_cancel.json()["workflow_status"] == "open"
        assert case_after_cancel.json()["derived_sex"] == "男"
        assert case_after_cancel.json()["derived_age_label"] == "2岁3月"

        # 9b. Retry failed document re-parses cleanly without re-upload
        async with AsyncSessionLocal() as db:
            failed_doc = await db.get(CaseDocument, uuid.UUID(doc_id))
            assert failed_doc is not None
            failed_doc.parse_status = "failed"
            failed_doc.error_message = "ReadTimeout"
            await db.commit()

        retry_resp = await client.post(
            f"/api/v1/cases/{case_id}/documents/{doc_id}/retry?sync=true",
            headers={"Authorization": f"Bearer {tokens['crc2']}"},
        )
        assert retry_resp.status_code == 200, retry_resp.text
        assert retry_resp.json()["parse_status"] == "parsed"
        assert retry_resp.json()["error_message"] == ""

        # 10. Soft delete with retention window, then expired physical purge wipes S3 & DB
        aud_del = await client.delete(
            f"/api/v1/cases/{case_id}",
            headers={"Authorization": f"Bearer {tokens['aud']}"},
        )
        assert aud_del.status_code == 403

        purge_resp = await client.delete(
            f"/api/v1/cases/{case_id}",
            headers={"Authorization": f"Bearer {tokens['crc2']}"},
        )
        assert purge_resp.status_code == 200, purge_resp.text
        assert purge_resp.json()["status"] == "soft_deleted"
        assert purge_resp.json()["purged_storage_objects"] == 0
        assert (
            await client.get(
                f"/api/v1/cases/{case_id}",
                headers={"Authorization": f"Bearer {tokens['crc2']}"},
            )
        ).status_code == 404

        # Objects & DB rows remain during retention; simulate expiry and run physical purge cron
        async with AsyncSessionLocal() as db:
            cid = uuid.UUID(case_id)
            soft_case = await db.get(ScreeningCase, cid)
            assert soft_case is not None and soft_case.deleted_at is not None
            soft_case.purge_after = datetime.now(UTC) - timedelta(minutes=1)
            await db.commit()

        cron_result = await purge_expired_soft_deleted_cases()
        assert cron_result.purged_cases >= 1
        assert cron_result.purged_storage_objects >= 1

        # Zero S3 leftovers in both quarantine and verified prefixes
        assert await storage.list_keys(f"quarantine/{tenant_id}/{case_id}/") == []
        assert await storage.list_keys(f"cases/{tenant_id}/{case_id}/") == []

        # Zero DB leftovers across ScreeningCase, CaseDocument, DocumentPage, PiiVaultEntry
        async with AsyncSessionLocal() as db:
            cid = uuid.UUID(case_id)
            assert await db.get(ScreeningCase, cid) is None
            assert (
                await db.execute(select(CaseDocument).where(CaseDocument.case_id == cid))
            ).scalars().all() == []
            assert (
                await db.execute(select(DocumentPage).where(DocumentPage.case_id == cid))
            ).scalars().all() == []
            assert (
                await db.execute(select(PiiVaultEntry).where(PiiVaultEntry.case_id == cid))
            ).scalars().all() == []

            soft_receipt = (
                await db.execute(
                    select(AuditLog).where(
                        AuditLog.tenant_id == tenant_id,
                        AuditLog.action_code == "CASE_SOFT_DELETED",
                    )
                )
            ).scalar_one_or_none()
            assert soft_receipt is not None
            assert "S02-9001" in soft_receipt.target_label
            assert "陈虚拟" not in soft_receipt.detail

            receipt = (
                await db.execute(
                    select(AuditLog).where(
                        AuditLog.tenant_id == tenant_id,
                        AuditLog.action_code == "CASE_PURGED",
                    )
                )
            ).scalar_one_or_none()
            assert receipt is not None
            assert "S02-9001" in receipt.target_label
            assert "陈虚拟" not in receipt.detail
