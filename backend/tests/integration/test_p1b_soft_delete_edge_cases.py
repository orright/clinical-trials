"""Integration tests for PR #8 review findings: child-state cancellation, migration 0007
downgrade with reused screening_id, concurrent /complete, cross-tenant & visibility isolation,
and retention purge lock / dead-letter pagination."""

import asyncio
import os
import subprocess
import sys
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import create_async_engine

from app.auth.models import Tenant, User
from app.auth.security import hash_password
from app.cases.models import (
    CaseDocument,
    CaseWorkflowStatus,
    DocumentParseStatus,
    ScreeningCase,
)
from app.cases.retention import purge_expired_soft_deleted_cases
from app.core.config import get_settings
from app.core.database import AsyncSessionLocal, engine, prepare_asyncpg_connection
from app.core.redis_client import get_redis
from app.ingestion.pipeline import _finalize_cancelled, process_document_ingestion
from app.ingestion.reconcile import run_storage_reconciliation
from app.ingestion.storage import (
    S3StorageService,
    StorageDeleteError,
    StorageError,
    get_storage_service,
)
from app.main import app
from app.projects.models import CriteriaVersion, CriteriaVersionStatus, Criterion
from app.workflow_engine.models import AssessmentRun, AssessmentRunStatus
from app.workflow_engine.orchestrator import execute_assessment_run

_BACKEND_DIR = Path(__file__).resolve().parents[2]


@pytest.fixture(autouse=True)
async def dispose_engine_per_test() -> AsyncIterator[None]:
    await engine.dispose()
    yield
    await engine.dispose()


async def _create_tenant_env(password: str = "SyntheticP1B!2026") -> dict[str, object]:
    suffix = uuid.uuid4().hex[:8]
    admin_email = f"p1b2-admin-{suffix}@synthetic.local"
    crc_email = f"p1b2-crc-{suffix}@synthetic.local"

    async with AsyncSessionLocal() as db:
        tenant = Tenant(code=f"P1B2-{suffix}", name=f"P1B2租户-{suffix}")
        db.add(tenant)
        await db.flush()
        pw = hash_password(password)
        admin = User(
            tenant_id=tenant.id,
            email=admin_email,
            full_name=f"管理员{suffix[:3]}",
            password_hash=pw,
            is_tenant_admin=True,
        )
        crc = User(
            tenant_id=tenant.id,
            email=crc_email,
            full_name=f"协调员{suffix[:3]}",
            password_hash=pw,
            is_tenant_admin=False,
        )
        db.add_all([admin, crc])
        await db.commit()
        tenant_id = tenant.id
        admin_id = admin.id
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
                json={"code": f"ST2-{suffix}", "name": "P1B2测试项目"},
            )
        ).json()["id"]
        site_id = (
            await client.post(
                f"/api/v1/studies/{study_id}/sites",
                headers={"Authorization": f"Bearer {admin_tok}"},
                json={"code": "Site 01", "name": "中心一"},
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

    async with AsyncSessionLocal() as db:
        ver = CriteriaVersion(
            tenant_id=tenant_id,
            study_id=uuid.UUID(study_id),
            version_label="v1.0-test",
            status=CriteriaVersionStatus.PUBLISHED.value,
            created_by=admin_id,
            published_at=datetime.now(UTC),
        )
        db.add(ver)
        await db.flush()
        db.add(
            Criterion(
                version_id=ver.id,
                code="I1",
                criterion_type="inclusion",
                sort_order=1,
                text="年龄 >= 1岁",
                evidence_policy="must_have_objective_record",
            )
        )
        await db.commit()
        ver_id = ver.id

    return {
        "tenant_id": tenant_id,
        "study_id": study_id,
        "site_id": site_id,
        "criteria_version_id": ver_id,
        "admin_tok": admin_tok,
        "crc_tok": crc_tok,
    }


async def test_soft_delete_cancels_active_run_and_parsing_doc_and_restore_allows_new_run(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ctx = await _create_tenant_env()
    tenant_id = ctx["tenant_id"]
    study_id = str(ctx["study_id"])
    site_id = str(ctx["site_id"])
    ver_id = ctx["criteria_version_id"]
    admin_tok = str(ctx["admin_tok"])
    crc_tok = str(ctx["crc_tok"])

    transport = ASGITransport(app=app)
    storage = get_storage_service()
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        case_resp = await client.post(
            f"/api/v1/studies/{study_id}/sites/{site_id}/cases",
            headers={"Authorization": f"Bearer {crc_tok}"},
            json={"screening_id": "S01-ACT01", "screening_date": "2026-08-01"},
        )
        assert case_resp.status_code == 201
        case_id = uuid.UUID(case_resp.json()["id"])

        # Upload a parsed document first so run can start after restore
        up = await client.post(
            f"/api/v1/cases/{case_id}/documents/upload?sync=true",
            headers={"Authorization": f"Bearer {crc_tok}"},
            files={"file": ("good.txt", b"screening S01-ACT01 age 5y", "text/plain")},
        )
        assert up.status_code == 201

        # Create an active running AssessmentRun and a parsing CaseDocument
        async with AsyncSessionLocal() as db:
            active_run = AssessmentRun(
                tenant_id=tenant_id,
                study_id=uuid.UUID(study_id),
                site_id=uuid.UUID(site_id),
                case_id=case_id,
                run_number=1,
                criteria_version_id=ver_id,
                criteria_version_label="v1.0-test",
                status=AssessmentRunStatus.RUNNING.value,
                started_at=datetime.now(UTC),
            )
            parsing_doc = CaseDocument(
                tenant_id=tenant_id,
                study_id=uuid.UUID(study_id),
                site_id=uuid.UUID(site_id),
                case_id=case_id,
                original_filename="in-flight.txt",
                detected_extension="txt",
                quarantine_key=f"quarantine/{tenant_id}/{case_id}/inflight/upload.txt",
                storage_key=f"cases/{tenant_id}/{case_id}/inflight/source.txt",
                parse_status=DocumentParseStatus.PARSING.value,
            )
            db.add_all([active_run, parsing_doc])
            await db.commit()
            run_id = active_run.id
            parsing_doc_id = parsing_doc.id

        await storage.put_bytes(
            f"cases/{tenant_id}/{case_id}/inflight/source.txt", b"in-flight text", verify=False
        )

        # 1. Soft delete MUST cancel active run & parsing doc in same transaction
        del_resp = await client.delete(
            f"/api/v1/cases/{case_id}", headers={"Authorization": f"Bearer {crc_tok}"}
        )
        assert del_resp.status_code == 200

        async with AsyncSessionLocal() as db:
            run_after = await db.get(AssessmentRun, run_id)
            doc_after = await db.get(CaseDocument, parsing_doc_id)
            assert run_after is not None
            assert run_after.status == AssessmentRunStatus.CANCELLED.value
            assert run_after.completed_at is not None
            assert doc_after is not None
            assert doc_after.parse_status == DocumentParseStatus.CANCELLED.value

        # 2. Restoring case MUST allow starting a fresh AssessmentRun (not blocked by 409)
        restore_resp = await client.post(
            f"/api/v1/cases/{case_id}/restore", headers={"Authorization": f"Bearer {admin_tok}"}
        )
        assert restore_resp.status_code == 200, restore_resp.text

        # Stale worker finishing _finalize_cancelled or process_document_ingestion on already
        # cancelled doc MUST NOT overwrite status or revive it
        assert await process_document_ingestion(parsing_doc_id) == "skipped:cancelled"
        assert (
            await _finalize_cancelled(parsing_doc_id, case_id, doc_after.updated_at)
            == "skipped:cancelled"
        )

        # Stale orchestrator invoked on already cancelled run MUST exit without modifying status
        assert await execute_assessment_run(run_id) in {
            "skipped:cancelled",
            "cancelled",
            "deleting",
        }

        # Starting a new AssessmentRun succeeds (201)!
        new_run_resp = await client.post(
            f"/api/v1/cases/{case_id}/runs?sync=true",
            headers={"Authorization": f"Bearer {crc_tok}"},
            json={"criteria_version_id": str(ver_id)},
        )
        assert new_run_resp.status_code == 201, new_run_resp.text
        assert new_run_resp.json()["status"] == "completed"

        # 3. Mid-flight orchestrator abort when soft-deleted between Stage 1 and Stage 2
        from app.workflow_engine import orchestrator as orch_mod

        sse_events: list[str] = []

        async def capture_sse(cid: uuid.UUID, ev: str, payload: dict[str, object]) -> None:
            _ = (cid, payload)
            sse_events.append(ev)

        stage2_called = False
        real_extract = orch_mod.extract_clinical_facts

        async def soft_delete_during_stage1(*args: object, **kwargs: object) -> object:
            res = await real_extract(*args, **kwargs)  # type: ignore[arg-type]
            # Simulate soft-delete happening while Stage 1 was running
            r = await client.delete(
                f"/api/v1/cases/{case_id}", headers={"Authorization": f"Bearer {crc_tok}"}
            )
            assert r.status_code == 200
            return res

        async def spy_stage2(*args: object, **kwargs: object) -> object:
            nonlocal stage2_called
            stage2_called = True
            return []

        async with AsyncSessionLocal() as db:
            mid_run = AssessmentRun(
                tenant_id=tenant_id,
                study_id=uuid.UUID(study_id),
                site_id=uuid.UUID(site_id),
                case_id=case_id,
                run_number=3,
                criteria_version_id=ver_id,
                criteria_version_label="v1.0-test",
                status=AssessmentRunStatus.QUEUED.value,
            )
            db.add(mid_run)
            await db.commit()
            mid_run_id = mid_run.id

        monkeypatch.setattr(orch_mod, "publish_case_event", capture_sse)
        monkeypatch.setattr(orch_mod, "extract_clinical_facts", soft_delete_during_stage1)
        monkeypatch.setattr(orch_mod, "evaluate_criteria_batches", spy_stage2)

        outcome = await execute_assessment_run(mid_run_id)
        assert outcome == "cancelled"
        assert stage2_called is False
        assert "run_stage1_done" not in sse_events
        assert "run_completed" not in sse_events
        assert "run_failed" not in sse_events

        await storage.delete_prefix(f"cases/{tenant_id}/{case_id}/")


async def test_cross_tenant_isolation_and_soft_delete_invisibility_across_all_surfaces() -> None:
    ctx_a = await _create_tenant_env()
    ctx_b = await _create_tenant_env()
    tenant_a = ctx_a["tenant_id"]
    study_a = str(ctx_a["study_id"])
    site_a = str(ctx_a["site_id"])
    ver_a = ctx_a["criteria_version_id"]
    admin_a = str(ctx_a["admin_tok"])
    crc_a = str(ctx_a["crc_tok"])
    admin_b = str(ctx_b["admin_tok"])

    transport = ASGITransport(app=app)
    storage = get_storage_service()
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        case_resp = await client.post(
            f"/api/v1/studies/{study_a}/sites/{site_a}/cases",
            headers={"Authorization": f"Bearer {crc_a}"},
            json={"screening_id": "S01-VIS01", "screening_date": "2026-08-01"},
        )
        assert case_resp.status_code == 201
        case_id = case_resp.json()["id"]

        up = await client.post(
            f"/api/v1/cases/{case_id}/documents/upload?sync=true",
            headers={"Authorization": f"Bearer {crc_a}"},
            files={"file": ("note.txt", b"S01-VIS01 clinical text", "text/plain")},
        )
        assert up.status_code == 201

        run_resp = await client.post(
            f"/api/v1/cases/{case_id}/runs?sync=true",
            headers={"Authorization": f"Bearer {crc_a}"},
            json={"criteria_version_id": str(ver_a)},
        )
        assert run_resp.status_code == 201

        # Before soft delete: visible in reports, portal stats, tenant overview
        assert any(
            r["case_id"] == case_id
            for r in (
                await client.get(
                    f"/api/v1/studies/{study_a}/reports",
                    headers={"Authorization": f"Bearer {admin_a}"},
                )
            ).json()
        )
        assert (
            await client.get("/api/v1/tenant", headers={"Authorization": f"Bearer {admin_a}"})
        ).json()["case_count"] == 1

        # Soft delete
        assert (
            await client.delete(
                f"/api/v1/cases/{case_id}", headers={"Authorization": f"Bearer {crc_a}"}
            )
        ).status_code == 200

        # Invisible across reports, portal stats, tenant overview, workflow, SSE
        reports_after = (
            await client.get(
                f"/api/v1/studies/{study_a}/reports",
                headers={"Authorization": f"Bearer {admin_a}"},
            )
        ).json()
        assert all(r["case_id"] != case_id for r in reports_after)
        assert (
            await client.get(
                f"/api/v1/cases/{case_id}/report",
                headers={"Authorization": f"Bearer {admin_a}"},
            )
        ).status_code == 404
        studies_after = (
            await client.get("/api/v1/studies", headers={"Authorization": f"Bearer {admin_a}"})
        ).json()
        matching_study = next(s for s in studies_after if s["id"] == study_a)
        assert matching_study["case_stats"]["total_cases"] == 0
        assert matching_study["case_stats"]["report_ready_cases"] == 0
        assert (
            await client.get("/api/v1/tenant", headers={"Authorization": f"Bearer {admin_a}"})
        ).json()["case_count"] == 0
        assert (
            await client.get(
                f"/api/v1/cases/{case_id}/events",
                headers={"Authorization": f"Bearer {crc_a}"},
            )
        ).status_code == 404
        assert (
            await client.post(
                f"/api/v1/cases/{case_id}/runs",
                headers={"Authorization": f"Bearer {crc_a}"},
            )
        ).status_code == 404

        # Cross-tenant isolation: Tenant B admin CANNOT see/restore Tenant A's case or storage
        b_deleted = (
            await client.get(
                "/api/v1/admin/cases/deleted", headers={"Authorization": f"Bearer {admin_b}"}
            )
        ).json()
        assert all(item["id"] != case_id for item in b_deleted)
        assert (
            await client.post(
                f"/api/v1/cases/{case_id}/restore", headers={"Authorization": f"Bearer {admin_b}"}
            )
        ).status_code == 404

        orphan_a = f"cases/{tenant_a}/{case_id}/orphan.txt"
        await storage.put_bytes(orphan_a, b"orphan", verify=False)
        b_recon = (
            await client.get(
                "/api/v1/admin/storage/reconciliation",
                headers={"Authorization": f"Bearer {admin_b}"},
            )
        ).json()
        assert all(item["storage_key"] != orphan_a for item in b_recon["orphan_storage_objects"])

        # Fallback expiry check when purge_after IS NULL and deleted_at > retention_days
        async with AsyncSessionLocal() as db:
            c = await db.get(ScreeningCase, uuid.UUID(case_id))
            assert c is not None
            c.purge_after = None
            c.deleted_at = datetime.now(UTC) - timedelta(days=35)
            await db.commit()
        assert (
            await client.post(
                f"/api/v1/cases/{case_id}/restore", headers={"Authorization": f"Bearer {admin_a}"}
            )
        ).status_code == 409

        await storage.delete_prefix(f"cases/{tenant_a}/{case_id}/")


async def test_concurrent_complete_and_promote_failure_quarantine_cleanup(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ctx = await _create_tenant_env()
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
            json={"screening_id": "S01-CONC1", "screening_date": "2026-08-01"},
        )
        assert case_resp.status_code == 201
        case_id = case_resp.json()["id"]

        # 1. Concurrent /complete requests: strictly one succeeds, one gets 409, storage_key intact
        presign = await client.post(
            f"/api/v1/cases/{case_id}/documents/presign",
            headers={"Authorization": f"Bearer {crc_tok}"},
            json={"filename": "concurrent.txt", "content_type": "text/plain"},
        )
        assert presign.status_code == 201
        doc_id = presign.json()["document_id"]
        q_key = presign.json()["quarantine_key"]
        await storage.put_bytes(q_key, b"concurrent upload body", content_type="text/plain")

        r1, r2 = await asyncio.gather(
            client.post(
                f"/api/v1/cases/{case_id}/documents/{doc_id}/complete?sync=true",
                headers={"Authorization": f"Bearer {crc_tok}"},
            ),
            client.post(
                f"/api/v1/cases/{case_id}/documents/{doc_id}/complete?sync=true",
                headers={"Authorization": f"Bearer {crc_tok}"},
            ),
        )
        codes = sorted([r1.status_code, r2.status_code])
        assert codes == [200, 409], (r1.status_code, r1.text, r2.status_code, r2.text)

        async with AsyncSessionLocal() as db:
            doc = await db.get(CaseDocument, uuid.UUID(doc_id))
            assert doc is not None
            assert doc.storage_key is not None
            assert doc.parse_status == DocumentParseStatus.PARSED.value

        # 2. Promote copy_object failure cleans up BOTH verified_key AND quarantine_key
        async def fail_copy(*args: object, **kwargs: object) -> None:
            _ = (args, kwargs)
            raise StorageError("Simulated copy failure")

        monkeypatch.setattr(S3StorageService, "copy_object", fail_copy)
        up_fail = await client.post(
            f"/api/v1/cases/{case_id}/documents/upload?sync=true",
            headers={"Authorization": f"Bearer {crc_tok}"},
            files={"file": ("fail-copy.txt", b"another file content", "text/plain")},
        )
        assert up_fail.status_code == 502
        assert await storage.list_keys(f"quarantine/{tenant_id}/{case_id}/") == []

        await storage.delete_prefix(f"cases/{tenant_id}/{case_id}/")


async def test_retention_purge_lock_dead_letter_skip_and_reconcile_deleting_not_orphan(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ctx = await _create_tenant_env()
    tenant_id = ctx["tenant_id"]
    study_id = str(ctx["study_id"])
    site_id = str(ctx["site_id"])
    crc_tok = str(ctx["crc_tok"])

    transport = ASGITransport(app=app)
    storage = get_storage_service()
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        case_ids: list[str] = []
        for idx in range(3):
            r = await client.post(
                f"/api/v1/studies/{study_id}/sites/{site_id}/cases",
                headers={"Authorization": f"Bearer {crc_tok}"},
                json={"screening_id": f"S01-DLQ0{idx}", "screening_date": "2026-08-01"},
            )
            assert r.status_code == 201
            cid = r.json()["id"]
            case_ids.append(cid)
            up = await client.post(
                f"/api/v1/cases/{cid}/documents/upload?sync=true",
                headers={"Authorization": f"Bearer {crc_tok}"},
                files={"file": (f"f{idx}.txt", f"body {idx}".encode(), "text/plain")},
            )
            assert up.status_code == 201
            assert (
                await client.delete(
                    f"/api/v1/cases/{cid}", headers={"Authorization": f"Bearer {crc_tok}"}
                )
            ).status_code == 200

        base_past = datetime.now(UTC) - timedelta(hours=5)
        async with AsyncSessionLocal() as db:
            for idx, cid in enumerate(case_ids):
                c = await db.get(ScreeningCase, uuid.UUID(cid))
                assert c is not None
                c.purge_after = base_past + timedelta(minutes=idx)
            await db.commit()

        # 1. Holding distributed lock skips concurrent run
        redis = get_redis()
        await redis.set("lock:cron:purge_expired_cases", "external-holder", ex=60)
        try:
            skipped = await purge_expired_soft_deleted_cases(batch_size=1)
            assert skipped.scanned_cases == 0
            assert skipped.purged_cases == 0
        finally:
            await redis.delete("lock:cron:purge_expired_cases")

        # 2. Case #0 fails storage delete -> dead-letter skipped; cases #1 and #2 still purged!
        real_del_prefix = S3StorageService.delete_prefix
        bad_cid = case_ids[0]

        async def fail_first_case(self: S3StorageService, prefix: str) -> int:
            if bad_cid in prefix:
                raise StorageDeleteError(
                    "Persistent failure on bad case",
                    failed_keys=[{"key": prefix, "code": "AccessDenied", "message": "denied"}],
                )
            return await real_del_prefix(self, prefix)

        monkeypatch.setattr(S3StorageService, "delete_prefix", fail_first_case)
        res = await purge_expired_soft_deleted_cases(batch_size=1)
        monkeypatch.setattr(S3StorageService, "delete_prefix", real_del_prefix)

        assert res.failed_cases >= 1
        assert res.purged_cases >= 2

        async with AsyncSessionLocal() as db:
            c0 = await db.get(ScreeningCase, uuid.UUID(case_ids[0]))
            assert c0 is not None
            assert c0.workflow_status == CaseWorkflowStatus.DELETING.value
            assert await db.get(ScreeningCase, uuid.UUID(case_ids[1])) is None
            assert await db.get(ScreeningCase, uuid.UUID(case_ids[2])) is None

            # 3. Reconcile MUST NOT report deleting case's object as orphan
            report = await run_storage_reconciliation(db, storage, tenant_id=tenant_id)  # type: ignore[arg-type]
            orphan_keys = {item.storage_key for item in report.orphan_storage_objects}
            assert not any(bad_cid in k for k in orphan_keys)

        # Final cleanup of bad_cid
        ok_res = await purge_expired_soft_deleted_cases()
        assert ok_res.purged_cases >= 1


async def test_alembic_0007_downgrade_with_soft_deleted_reused_screening_id() -> None:
    """Regression: downgrade 0007 -> 0006 with soft-deleted + reused screening_id must succeed."""
    base_url = make_url(get_settings().database_url)
    temp_db_name = f"crassistant_mig_{uuid.uuid4().hex[:8]}"
    admin_url, admin_args = prepare_asyncpg_connection(
        base_url.set(database="postgres").render_as_string(hide_password=False)
    )
    temp_db_url_str = base_url.set(database=temp_db_name).render_as_string(hide_password=False)

    admin_engine = create_async_engine(
        admin_url, connect_args=admin_args, isolation_level="AUTOCOMMIT"
    )
    async with admin_engine.connect() as conn:
        await conn.execute(text(f'CREATE DATABASE "{temp_db_name}"'))

    env = dict(os.environ)
    env["DATABASE_URL"] = temp_db_url_str
    env["DATABASE_URL_UNPOOLED"] = ""

    def _run_alembic(*args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, "-m", "alembic", *args],
            cwd=_BACKEND_DIR,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )

    temp_url, temp_args = prepare_asyncpg_connection(temp_db_url_str)
    temp_engine = create_async_engine(temp_url, connect_args=temp_args)
    try:
        up1 = _run_alembic("upgrade", "head")
        assert up1.returncode == 0, up1.stderr

        # Seed soft-deleted case + active case sharing (study_id, site_id, screening_id) + audit log
        tenant_id = uuid.uuid4()
        study_id = uuid.uuid4()
        site_id = uuid.uuid4()
        soft_case_id = uuid.uuid4()
        active_case_id = uuid.uuid4()
        async with temp_engine.begin() as conn:
            await conn.execute(
                text("INSERT INTO tenants (id, code, name) VALUES (:id, 'MIGT', 'Mig Tenant')"),
                {"id": tenant_id},
            )
            await conn.execute(
                text(
                    "INSERT INTO studies (id, tenant_id, code, name) "
                    "VALUES (:id, :tid, 'MIGS', 'Mig Study')"
                ),
                {"id": study_id, "tid": tenant_id},
            )
            await conn.execute(
                text(
                    "INSERT INTO sites (id, tenant_id, study_id, code, name) "
                    "VALUES (:id, :tid, :sid, 'S01', 'Site 1')"
                ),
                {"id": site_id, "tid": tenant_id, "sid": study_id},
            )
            await conn.execute(
                text(
                    "INSERT INTO screening_cases "
                    "(id, tenant_id, study_id, site_id, screening_id, screening_date, "
                    "workflow_status, deleted_at) "
                    "VALUES (:id, :tid, :sid, :site_id, 'S01-MIG01', '2026-08-01', 'open', now())"
                ),
                {"id": soft_case_id, "tid": tenant_id, "sid": study_id, "site_id": site_id},
            )
            await conn.execute(
                text(
                    "INSERT INTO screening_cases "
                    "(id, tenant_id, study_id, site_id, screening_id, screening_date, "
                    "workflow_status, deleted_at) "
                    "VALUES (:id, :tid, :sid, :site_id, 'S01-MIG01', '2026-08-02', 'open', NULL)"
                ),
                {"id": active_case_id, "tid": tenant_id, "sid": study_id, "site_id": site_id},
            )
            await conn.execute(
                text(
                    "INSERT INTO audit_logs "
                    "(id, event_code, tenant_id, actor_name, actor_role, action_code, "
                    "action_label, target_label, detail) "
                    "VALUES (:id, 'AUD-MIGTEST1', :tid, 'tester', 'admin', 'CASE_SOFT_DELETED', "
                    "'软删除', 'S01-MIG01', 'migration test')"
                ),
                {"id": uuid.uuid4(), "tid": tenant_id},
            )

        await temp_engine.dispose()

        # Downgrade 0007 -> 0006 MUST succeed without UniqueViolationError
        down = _run_alembic("downgrade", "0006_rename_org_to_tenant")
        assert down.returncode == 0, f"Downgrade failed:\n{down.stdout}\n{down.stderr}"

        # Verify soft-deleted row became 'deleting', active row stayed 'open', audit intact
        async with temp_engine.connect() as conn:
            statuses = dict(
                (await conn.execute(text("SELECT id, workflow_status FROM screening_cases"))).all()
            )
            assert statuses[soft_case_id] == "deleting"
            assert statuses[active_case_id] == "open"
            audit_cnt = (await conn.execute(text("SELECT count(*) FROM audit_logs"))).scalar_one()
            assert audit_cnt == 1

        await temp_engine.dispose()

        # Re-upgrade to head MUST succeed cleanly
        up2 = _run_alembic("upgrade", "head")
        assert up2.returncode == 0, up2.stderr
    finally:
        await temp_engine.dispose()
        async with admin_engine.connect() as conn:
            await conn.execute(
                text(
                    "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                    "WHERE datname = :db AND pid <> pg_backend_pid()"
                ),
                {"db": temp_db_name},
            )
            await conn.execute(text(f'DROP DATABASE IF EXISTS "{temp_db_name}"'))
        await admin_engine.dispose()
