import io
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import pytest
from httpx import ASGITransport, AsyncClient
from PIL import Image, ImageDraw
from sqlalchemy import select

from app.audit.models import AuditLog
from app.auth.models import Tenant, User
from app.auth.security import hash_password
from app.cases import document_helpers
from app.cases.models import CaseDocument, DocumentPage, ScreeningCase
from app.cases.retention import purge_expired_soft_deleted_cases
from app.core.database import AsyncSessionLocal, engine
from app.ingestion.storage import (
    S3StorageService,
    StorageDeleteError,
    StorageError,
    StorageIntegrityError,
    get_storage_service,
)
from app.main import app
from app.privacy.models import PiiVaultEntry
from app.worker import reconcile_storage_cron


@pytest.fixture(autouse=True)
async def dispose_engine_per_test() -> AsyncIterator[None]:
    await engine.dispose()
    yield
    await engine.dispose()


def _make_synthetic_png() -> bytes:
    img = Image.new("RGB", (240, 320), color=(250, 252, 255))
    draw = ImageDraw.Draw(img)
    draw.rectangle([20, 24, 220, 90], fill=(30, 64, 175))
    draw.rectangle([20, 120, 200, 240], fill=(15, 23, 42))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


async def _setup_tenant_study_site_users(password: str) -> dict[str, object]:
    suffix = uuid.uuid4().hex[:8]
    admin_email = f"p1b-admin-{suffix}@synthetic-p1b.local"
    crc_email = f"p1b-crc-{suffix}@synthetic-p1b.local"

    async with AsyncSessionLocal() as db:
        tenant = Tenant(code=f"P1B-{suffix}", name=f"P1B测试租户-{suffix}")
        db.add(tenant)
        await db.flush()
        pw_hash = hash_password(password)
        admin = User(
            tenant_id=tenant.id,
            email=admin_email,
            full_name=f"管理员{suffix[:3]}",
            password_hash=pw_hash,
            is_tenant_admin=True,
        )
        crc = User(
            tenant_id=tenant.id,
            email=crc_email,
            full_name=f"协调员{suffix[:3]}",
            password_hash=pw_hash,
            is_tenant_admin=False,
        )
        db.add_all([admin, crc])
        await db.commit()
        tenant_id = tenant.id
        crc_id = str(crc.id)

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
                json={"code": f"P1BST-{suffix}", "name": "P1B存储可靠性集成测试"},
            )
        ).json()["id"]
        site_id = (
            await client.post(
                f"/api/v1/studies/{study_id}/sites",
                headers={"Authorization": f"Bearer {admin_tok}"},
                json={"code": "Site 01", "name": "测试中心"},
            )
        ).json()["id"]
        r = await client.post(
            f"/api/v1/studies/{study_id}/memberships",
            headers={"Authorization": f"Bearer {admin_tok}"},
            json={
                "user_id": crc_id,
                "site_id": site_id,
                "role": "crc",
                "unredacted_pii_view": True,
            },
        )
        assert r.status_code == 201, r.text
        crc_tok = (
            await client.post("/api/v1/auth/login", json={"email": crc_email, "password": password})
        ).json()["access_token"]

    return {
        "tenant_id": tenant_id,
        "study_id": study_id,
        "site_id": site_id,
        "admin_tok": admin_tok,
        "crc_tok": crc_tok,
    }


async def test_promote_failure_rolls_back_and_leaves_no_orphan(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ctx = await _setup_tenant_study_site_users("SyntheticP1B!2026")
    tenant_id = ctx["tenant_id"]
    study_id = str(ctx["study_id"])
    site_id = str(ctx["site_id"])
    crc_tok = str(ctx["crc_tok"])

    transport = ASGITransport(app=app)
    storage = get_storage_service()
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        case_resp = await client.post(
            f"/api/v1/studies/{study_id}/sites/{site_id}/cases",
            headers={"Authorization": f"Bearer {crc_tok}"},
            json={"screening_id": "S01-PROM01", "screening_date": "2026-08-01"},
        )
        assert case_resp.status_code == 201, case_resp.text
        case_id = case_resp.json()["id"]

        # Scenario 1: copy_object succeeds, then deleting quarantine object fails ->
        # promote must roll back verified_key so no orphan remains under cases/
        real_delete = S3StorageService.delete_object

        async def fail_quarantine_delete(self: S3StorageService, key: str) -> None:
            if key.startswith("quarantine/"):
                raise StorageError("Simulated quarantine delete failure")
            await real_delete(self, key)

        monkeypatch.setattr(S3StorageService, "delete_object", fail_quarantine_delete)
        up1 = await client.post(
            f"/api/v1/cases/{case_id}/documents/upload?sync=true",
            headers={"Authorization": f"Bearer {crc_tok}"},
            files={"file": ("rollback-test.txt", b"screening note content", "text/plain")},
        )
        assert up1.status_code == 502
        monkeypatch.setattr(S3StorageService, "delete_object", real_delete)

        assert await storage.list_keys(f"cases/{tenant_id}/{case_id}/") == []
        async with AsyncSessionLocal() as db:
            docs = list(
                (
                    await db.execute(
                        select(CaseDocument).where(CaseDocument.case_id == uuid.UUID(case_id))
                    )
                )
                .scalars()
                .all()
            )
            assert len(docs) == 1
            assert docs[0].storage_key is None
            assert docs[0].parse_status == "failed"

        # Scenario 2: post-copy sha256 verification fails -> no orphan + audit log
        real_copy = S3StorageService.copy_object

        async def copy_then_integrity_fail(
            self: S3StorageService,
            src_key: str,
            dst_key: str,
            *,
            expected_sha256: str | None = None,
            verify: bool | None = None,
        ) -> None:
            _ = (expected_sha256, verify)
            await real_copy(self, src_key, dst_key, verify=False)
            raise StorageIntegrityError("Simulated post-copy sha256 mismatch")

        monkeypatch.setattr(S3StorageService, "copy_object", copy_then_integrity_fail)
        up2 = await client.post(
            f"/api/v1/cases/{case_id}/documents/upload?sync=true",
            headers={"Authorization": f"Bearer {crc_tok}"},
            files={"file": ("integrity-fail.txt", b"another note content", "text/plain")},
        )
        assert up2.status_code in {500, 502}
        monkeypatch.setattr(S3StorageService, "copy_object", real_copy)

        assert await storage.list_keys(f"cases/{tenant_id}/{case_id}/") == []
        async with AsyncSessionLocal() as db:
            audit_rows = list(
                (
                    await db.execute(
                        select(AuditLog).where(
                            AuditLog.tenant_id == tenant_id,
                            AuditLog.action_code == "DOCUMENT_INTEGRITY_FAILED",
                        )
                    )
                )
                .scalars()
                .all()
            )
            assert len(audit_rows) >= 1

        # Clean up synthetic quarantine leftovers from simulated failures
        await storage.delete_prefix(f"quarantine/{tenant_id}/{case_id}/")


async def test_read_original_rejects_corrupted_object_and_writes_audit() -> None:
    ctx = await _setup_tenant_study_site_users("SyntheticP1B!2026")
    tenant_id = ctx["tenant_id"]
    study_id = str(ctx["study_id"])
    site_id = str(ctx["site_id"])
    crc_tok = str(ctx["crc_tok"])

    transport = ASGITransport(app=app)
    storage = get_storage_service()
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        case_resp = await client.post(
            f"/api/v1/studies/{study_id}/sites/{site_id}/cases",
            headers={"Authorization": f"Bearer {crc_tok}"},
            json={"screening_id": "S01-CORR01", "screening_date": "2026-08-01"},
        )
        assert case_resp.status_code == 201
        case_id = case_resp.json()["id"]

        png_bytes = _make_synthetic_png()
        up = await client.post(
            f"/api/v1/cases/{case_id}/documents/upload?sync=true",
            headers={"Authorization": f"Bearer {crc_tok}"},
            files={"file": ("lab.png", png_bytes, "image/png")},
        )
        assert up.status_code == 201, up.text
        doc_id = up.json()["id"]

        async with AsyncSessionLocal() as db:
            doc = await db.get(CaseDocument, uuid.UUID(doc_id))
            assert doc is not None and doc.storage_key is not None
            storage_key = doc.storage_key

        # Tamper object in storage directly and clear preview cache
        corrupted = b"TAMPERED_CORRUPT_CONTENT_NEVER_RETURN"
        await storage.put_bytes(storage_key, corrupted, content_type="image/png", verify=False)
        document_helpers.evict_preview_cache_prefix(f"cases/{tenant_id}/{case_id}/")

        # 1. GET /file must reject and NEVER return corrupted content
        file_resp = await client.get(
            f"/api/v1/cases/{case_id}/documents/{doc_id}/file",
            headers={"Authorization": f"Bearer {crc_tok}"},
        )
        assert file_resp.status_code == 500
        assert corrupted not in file_resp.content

        # 2. GET /pages/1/image must also reject and write audit
        img_resp = await client.get(
            f"/api/v1/cases/{case_id}/documents/{doc_id}/pages/1/image",
            headers={"Authorization": f"Bearer {crc_tok}"},
        )
        assert img_resp.status_code == 500
        assert corrupted not in img_resp.content

        # 3. Pipeline ingestion retry on corrupted object must fail and audit
        from app.cases.models import DocumentParseStatus
        from app.ingestion.pipeline import process_document_ingestion

        async with AsyncSessionLocal() as db:
            retry_doc = await db.get(CaseDocument, uuid.UUID(doc_id))
            assert retry_doc is not None
            retry_doc.parse_status = DocumentParseStatus.PARSING.value
            await db.commit()

        ingest_status = await process_document_ingestion(uuid.UUID(doc_id))
        assert ingest_status == "failed"

        async with AsyncSessionLocal() as db:
            failed_doc = await db.get(CaseDocument, uuid.UUID(doc_id))
            assert failed_doc is not None and failed_doc.parse_status == "failed"
            audit_rows = list(
                (
                    await db.execute(
                        select(AuditLog).where(
                            AuditLog.tenant_id == tenant_id,
                            AuditLog.action_code == "DOCUMENT_INTEGRITY_FAILED",
                        )
                    )
                )
                .scalars()
                .all()
            )
            assert len(audit_rows) >= 3

        await storage.delete_prefix(f"cases/{tenant_id}/{case_id}/")


async def test_soft_delete_restore_and_expired_purge_with_partial_delete_guard(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ctx = await _setup_tenant_study_site_users("SyntheticP1B!2026")
    tenant_id = ctx["tenant_id"]
    study_id = str(ctx["study_id"])
    site_id = str(ctx["site_id"])
    admin_tok = str(ctx["admin_tok"])
    crc_tok = str(ctx["crc_tok"])

    transport = ASGITransport(app=app)
    storage = get_storage_service()
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        case_resp = await client.post(
            f"/api/v1/studies/{study_id}/sites/{site_id}/cases",
            headers={"Authorization": f"Bearer {crc_tok}"},
            json={"screening_id": "S01-SOFT01", "screening_date": "2026-08-01"},
        )
        assert case_resp.status_code == 201
        case_id = case_resp.json()["id"]

        clinical_txt = (
            "受试者筛选号：S01-SOFT01\n患者姓名：李测试\n性别：女  出生日期：2023-05-01\n"
            "血尿酸：310 μmol/L"
        ).encode()
        up = await client.post(
            f"/api/v1/cases/{case_id}/documents/upload?sync=true",
            headers={"Authorization": f"Bearer {crc_tok}"},
            files={"file": ("note.txt", clinical_txt, "text/plain")},
        )
        assert up.status_code == 201, up.text
        doc_id = up.json()["id"]

        # Warm preview cache by fetching original file
        file_ok = await client.get(
            f"/api/v1/cases/{case_id}/documents/{doc_id}/file",
            headers={"Authorization": f"Bearer {crc_tok}"},
        )
        assert file_ok.status_code == 200
        prefix = f"cases/{tenant_id}/{case_id}/"
        assert any(k.startswith(prefix) for k in document_helpers._PREVIEW_DOC_CACHE)

        # 1. Soft delete case via DELETE /cases/{id}
        del_resp = await client.delete(
            f"/api/v1/cases/{case_id}",
            headers={"Authorization": f"Bearer {crc_tok}"},
        )
        assert del_resp.status_code == 200, del_resp.text
        body = del_resp.json()
        assert body["status"] == "soft_deleted"
        assert body["purged_storage_objects"] == 0
        assert body["deleted_at"] is not None
        assert body["purge_after"] is not None

        # Preview cache evicted on soft delete
        assert not any(k.startswith(prefix) for k in document_helpers._PREVIEW_DOC_CACHE)

        # Invisible in list, detail, and by-screening
        assert (
            await client.get(
                f"/api/v1/cases/{case_id}", headers={"Authorization": f"Bearer {crc_tok}"}
            )
        ).status_code == 404
        assert (
            await client.get(
                "/api/v1/cases/by-screening/S01-SOFT01",
                headers={"Authorization": f"Bearer {crc_tok}"},
            )
        ).status_code == 404
        listed = await client.get(
            f"/api/v1/studies/{study_id}/cases",
            headers={"Authorization": f"Bearer {crc_tok}"},
        )
        assert listed.status_code == 200
        assert all(item["id"] != case_id for item in listed.json())

        # Storage objects and DB rows retained during retention period
        assert len(await storage.list_keys(prefix)) == 1
        async with AsyncSessionLocal() as db:
            db_case = await db.get(ScreeningCase, uuid.UUID(case_id))
            assert db_case is not None and db_case.deleted_at is not None

        # 2. Non-admin CANNOT list deleted cases or restore
        assert (
            await client.get(
                "/api/v1/admin/cases/deleted", headers={"Authorization": f"Bearer {crc_tok}"}
            )
        ).status_code == 403
        assert (
            await client.post(
                f"/api/v1/cases/{case_id}/restore",
                headers={"Authorization": f"Bearer {crc_tok}"},
            )
        ).status_code == 403

        # 3. Tenant admin CAN list deleted cases and restore (evicting any stale preview cache)
        deleted_list = await client.get(
            "/api/v1/admin/cases/deleted", headers={"Authorization": f"Bearer {admin_tok}"}
        )
        assert deleted_list.status_code == 200, deleted_list.text
        assert any(item["id"] == case_id for item in deleted_list.json())

        document_helpers._PREVIEW_DOC_CACHE[f"{prefix}stale.txt"] = (0.0, b"stale", "0" * 64)
        restore_resp = await client.post(
            f"/api/v1/cases/{case_id}/restore",
            headers={"Authorization": f"Bearer {admin_tok}"},
        )
        assert restore_resp.status_code == 200, restore_resp.text
        assert restore_resp.json()["id"] == case_id
        assert not any(k.startswith(prefix) for k in document_helpers._PREVIEW_DOC_CACHE)

        # Visible again and file readable
        detail_after = await client.get(
            f"/api/v1/cases/{case_id}", headers={"Authorization": f"Bearer {crc_tok}"}
        )
        assert detail_after.status_code == 200
        file_after = await client.get(
            f"/api/v1/cases/{case_id}/documents/{doc_id}/file",
            headers={"Authorization": f"Bearer {crc_tok}"},
        )
        assert file_after.status_code == 200

        # 4. Soft-delete again and expire retention
        del_again = await client.delete(
            f"/api/v1/cases/{case_id}",
            headers={"Authorization": f"Bearer {crc_tok}"},
        )
        assert del_again.status_code == 200

        async with AsyncSessionLocal() as db:
            c = await db.get(ScreeningCase, uuid.UUID(case_id))
            assert c is not None
            c.purge_after = datetime.now(UTC) - timedelta(hours=1)
            await db.commit()

        # Restoring past retention deadline MUST be rejected (409)
        expired_restore = await client.post(
            f"/api/v1/cases/{case_id}/restore",
            headers={"Authorization": f"Bearer {admin_tok}"},
        )
        assert expired_restore.status_code == 409

        # 4a. If storage delete_prefix partially fails, DB rows MUST NOT be deleted
        real_delete_prefix = S3StorageService.delete_prefix

        async def fail_partial_delete(self: S3StorageService, pfx: str) -> int:
            if pfx.startswith(f"cases/{tenant_id}/{case_id}/"):
                raise StorageDeleteError(
                    "Partial delete failure",
                    failed_keys=[
                        {
                            "key": f"{pfx}source.txt",
                            "code": "InternalError",
                            "message": "err",
                        }
                    ],
                    deleted_count=0,
                )
            return await real_delete_prefix(self, pfx)

        monkeypatch.setattr(S3StorageService, "delete_prefix", fail_partial_delete)
        failed_summary = await purge_expired_soft_deleted_cases()
        assert failed_summary.failed_cases >= 1
        monkeypatch.setattr(S3StorageService, "delete_prefix", real_delete_prefix)

        async with AsyncSessionLocal() as db:
            still_there = await db.get(ScreeningCase, uuid.UUID(case_id))
            assert still_there is not None

        # 4b. When storage delete succeeds, cron physically purges storage + DB, keeping audit logs
        ok_summary = await purge_expired_soft_deleted_cases()
        assert ok_summary.purged_cases >= 1
        assert await storage.list_keys(f"cases/{tenant_id}/{case_id}/") == []
        assert await storage.list_keys(f"quarantine/{tenant_id}/{case_id}/") == []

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

            audit_codes = {
                row.action_code
                for row in (
                    await db.execute(select(AuditLog).where(AuditLog.tenant_id == tenant_id))
                )
                .scalars()
                .all()
            }
            assert "CASE_SOFT_DELETED" in audit_codes
            assert "CASE_RESTORED" in audit_codes
            assert "CASE_PURGED" in audit_codes


async def test_storage_reconciliation_report_all_three_categories_and_read_only() -> None:
    ctx = await _setup_tenant_study_site_users("SyntheticP1B!2026")
    tenant_id = ctx["tenant_id"]
    study_id = str(ctx["study_id"])
    site_id = str(ctx["site_id"])
    admin_tok = str(ctx["admin_tok"])
    crc_tok = str(ctx["crc_tok"])

    transport = ASGITransport(app=app)
    storage = get_storage_service()
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # Non-admin denied
        assert (
            await client.get(
                "/api/v1/admin/storage/reconciliation",
                headers={"Authorization": f"Bearer {crc_tok}"},
            )
        ).status_code == 403

        case_resp = await client.post(
            f"/api/v1/studies/{study_id}/sites/{site_id}/cases",
            headers={"Authorization": f"Bearer {crc_tok}"},
            json={"screening_id": "S01-RECON1", "screening_date": "2026-08-01"},
        )
        assert case_resp.status_code == 201
        case_id = case_resp.json()["id"]

        # 1. DB record exists with storage_key, but object missing in S3
        up = await client.post(
            f"/api/v1/cases/{case_id}/documents/upload?sync=true",
            headers={"Authorization": f"Bearer {crc_tok}"},
            files={"file": ("missing-obj.txt", b"content to vanish", "text/plain")},
        )
        assert up.status_code == 201, up.text
        missing_doc_id = up.json()["id"]
        async with AsyncSessionLocal() as db:
            missing_doc = await db.get(CaseDocument, uuid.UUID(missing_doc_id))
            assert missing_doc is not None and missing_doc.storage_key is not None
            missing_key = missing_doc.storage_key
        await storage.delete_object(missing_key)

        # 2. Orphan objects in cases/ and quarantine/ (plus ignored unrelated prefix)
        orphan_case_key = f"cases/{tenant_id}/{case_id}/{uuid.uuid4()}/source.txt"
        orphan_quar_key = f"quarantine/{tenant_id}/{case_id}/{uuid.uuid4()}/upload.txt"
        ignored_other_key = f"other/{tenant_id}/ignore-me.txt"
        await storage.put_bytes(orphan_case_key, b"orphan-case", verify=False)
        await storage.put_bytes(orphan_quar_key, b"orphan-quar", verify=False)
        await storage.put_bytes(ignored_other_key, b"ignore", verify=False)

        # 3. Document stuck in uploading for > 24 hours
        presign = await client.post(
            f"/api/v1/cases/{case_id}/documents/presign",
            headers={"Authorization": f"Bearer {crc_tok}"},
            json={"filename": "stale.pdf", "content_type": "application/pdf"},
        )
        assert presign.status_code == 201
        stale_doc_id = presign.json()["document_id"]
        async with AsyncSessionLocal() as db:
            stale_doc = await db.get(CaseDocument, uuid.UUID(stale_doc_id))
            assert stale_doc is not None
            stale_doc.created_at = datetime.now(UTC) - timedelta(hours=36)
            stale_doc.updated_at = datetime.now(UTC) - timedelta(hours=36)
            await db.commit()

        # Call admin read-only reconciliation endpoint
        rep = await client.get(
            "/api/v1/admin/storage/reconciliation",
            headers={"Authorization": f"Bearer {admin_tok}"},
        )
        assert rep.status_code == 200, rep.text
        data = rep.json()
        assert data["read_only"] is True

        missing_ids = {item["document_id"] for item in data["db_missing_objects"]}
        assert missing_doc_id in missing_ids

        orphan_keys = {item["storage_key"] for item in data["orphan_storage_objects"]}
        assert orphan_case_key in orphan_keys
        assert orphan_quar_key in orphan_keys
        assert ignored_other_key not in orphan_keys

        stale_ids = {item["document_id"] for item in data["stale_uploading_documents"]}
        assert stale_doc_id in stale_ids

        # Verify strictly read-only: orphan objects and DB rows were NOT deleted!
        assert orphan_case_key in await storage.list_keys(f"cases/{tenant_id}/")
        assert orphan_quar_key in await storage.list_keys(f"quarantine/{tenant_id}/")
        async with AsyncSessionLocal() as db:
            assert await db.get(CaseDocument, uuid.UUID(missing_doc_id)) is not None
            assert await db.get(CaseDocument, uuid.UUID(stale_doc_id)) is not None

        # Verify daily worker cron runs cleanly and caches report for ?source=cached
        await reconcile_storage_cron({})
        cached_rep = await client.get(
            "/api/v1/admin/storage/reconciliation?source=cached",
            headers={"Authorization": f"Bearer {admin_tok}"},
        )
        assert cached_rep.status_code == 200, cached_rep.text
        assert cached_rep.json()["source"] == "cached"
        assert orphan_case_key in {
            item["storage_key"] for item in cached_rep.json()["orphan_storage_objects"]
        }

        # Requesting ?source=cached with a different stale_hours MUST fall back to live
        mismatch_rep = await client.get(
            "/api/v1/admin/storage/reconciliation?source=cached&stale_hours=12",
            headers={"Authorization": f"Bearer {admin_tok}"},
        )
        assert mismatch_rep.status_code == 200, mismatch_rep.text
        assert mismatch_rep.json()["source"] == "live"
        assert mismatch_rep.json()["stale_uploading_hours"] == 12

        # Cleanup test artifacts in S3
        await storage.delete_object(orphan_case_key)
        await storage.delete_object(orphan_quar_key)
        await storage.delete_object(ignored_other_key)


async def test_restore_conflict_and_delete_study_partial_storage_error_preserves_db(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ctx = await _setup_tenant_study_site_users("SyntheticP1B!2026")
    study_id = str(ctx["study_id"])
    site_id = str(ctx["site_id"])
    admin_tok = str(ctx["admin_tok"])
    crc_tok = str(ctx["crc_tok"])

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        c1 = await client.post(
            f"/api/v1/studies/{study_id}/sites/{site_id}/cases",
            headers={"Authorization": f"Bearer {crc_tok}"},
            json={"screening_id": "S01-DUP01", "screening_date": "2026-08-01"},
        )
        assert c1.status_code == 201
        c1_id = c1.json()["id"]

        assert (
            await client.delete(
                f"/api/v1/cases/{c1_id}", headers={"Authorization": f"Bearer {crc_tok}"}
            )
        ).status_code == 200

        # Active screening_id can be re-created while old case is soft-deleted
        c2 = await client.post(
            f"/api/v1/studies/{study_id}/sites/{site_id}/cases",
            headers={"Authorization": f"Bearer {crc_tok}"},
            json={"screening_id": "S01-DUP01", "screening_date": "2026-08-02"},
        )
        assert c2.status_code == 201

        # Restoring old case collides with active case -> 409 Conflict
        restore_conflict = await client.post(
            f"/api/v1/cases/{c1_id}/restore",
            headers={"Authorization": f"Bearer {admin_tok}"},
        )
        assert restore_conflict.status_code == 409

        # Partial storage deletion failure during DELETE /studies/{id} MUST abort before DB delete
        async def fail_delete_prefix(self: S3StorageService, prefix: str) -> int:
            raise StorageDeleteError(
                "Simulated delete error",
                failed_keys=[{"key": f"{prefix}x", "code": "AccessDenied", "message": "denied"}],
            )

        monkeypatch.setattr(S3StorageService, "delete_prefix", fail_delete_prefix)
        del_study = await client.delete(
            f"/api/v1/studies/{study_id}",
            headers={"Authorization": f"Bearer {admin_tok}"},
        )
        assert del_study.status_code == 502

        async with AsyncSessionLocal() as db:
            assert await db.get(ScreeningCase, uuid.UUID(c1_id)) is not None
            assert await db.get(ScreeningCase, uuid.UUID(c2.json()["id"])) is not None
