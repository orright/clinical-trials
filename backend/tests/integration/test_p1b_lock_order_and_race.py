"""Concurrency & lock-order regression tests for PR #8 R2 review findings."""

import asyncio
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import event, select

from app.auth.models import Tenant, User
from app.auth.security import hash_password
from app.cases.models import CaseDocument, DocumentParseStatus, ScreeningCase
from app.core.database import AsyncSessionLocal, engine
from app.ingestion import pipeline as pipeline_mod
from app.ingestion.storage import S3StorageService, StorageError, get_storage_service
from app.main import app
from app.projects.models import CriteriaVersion, CriteriaVersionStatus, Criterion
from app.workflow_engine import orchestrator as orch_mod
from app.workflow_engine.models import AssessmentRun, AssessmentRunStatus


@pytest.fixture(autouse=True)
async def dispose_engine_per_test() -> AsyncIterator[None]:
    await engine.dispose()
    yield
    await engine.dispose()


async def _setup_env() -> dict[str, object]:
    suffix = uuid.uuid4().hex[:8]
    password = "SyntheticR2!2026"
    admin_email = f"r2-admin-{suffix}@synthetic.local"
    crc_email = f"r2-crc-{suffix}@synthetic.local"

    async with AsyncSessionLocal() as db:
        tenant = Tenant(code=f"R2-{suffix}", name=f"R2租户-{suffix}")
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
                json={"code": f"STR2-{suffix}", "name": "R2并发锁序测试"},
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
            version_label="v1.0-r2",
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
        "crc_tok": crc_tok,
    }


async def test_complete_get_bytes_error_does_not_revert_cancelled_doc_to_uploading(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Nit #2: If case is soft-deleted during quarantine read, failed read must not revert
    cancelled parse_status back to uploading."""
    ctx = await _setup_env()
    study_id = str(ctx["study_id"])
    site_id = str(ctx["site_id"])
    crc_tok = str(ctx["crc_tok"])

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        case_resp = await client.post(
            f"/api/v1/studies/{study_id}/sites/{site_id}/cases",
            headers={"Authorization": f"Bearer {crc_tok}"},
            json={"screening_id": "S01-REV01", "screening_date": "2026-08-01"},
        )
        assert case_resp.status_code == 201
        case_id = case_resp.json()["id"]

        presign = await client.post(
            f"/api/v1/cases/{case_id}/documents/presign",
            headers={"Authorization": f"Bearer {crc_tok}"},
            json={"filename": "race.txt", "content_type": "text/plain"},
        )
        assert presign.status_code == 201
        doc_id = presign.json()["document_id"]
        q_key = presign.json()["quarantine_key"]

        async def cancel_then_fail_get_bytes(
            self: S3StorageService,
            key: str,
            *,
            expected_sha256: str | None = None,
            verify: bool | None = None,
        ) -> bytes:
            _ = (self, expected_sha256, verify)
            if key == q_key:
                # Concurrent soft-delete cancels verifying document before get_bytes errors out
                del_resp = await client.delete(
                    f"/api/v1/cases/{case_id}",
                    headers={"Authorization": f"Bearer {crc_tok}"},
                )
                assert del_resp.status_code == 200
                raise StorageError("NoSuchKey")
            raise AssertionError(f"Unexpected key: {key}")

        monkeypatch.setattr(S3StorageService, "get_bytes", cancel_then_fail_get_bytes)
        comp = await client.post(
            f"/api/v1/cases/{case_id}/documents/{doc_id}/complete?sync=true",
            headers={"Authorization": f"Bearer {crc_tok}"},
        )
        assert comp.status_code == 400

        async with AsyncSessionLocal() as db:
            doc = await db.get(CaseDocument, uuid.UUID(doc_id))
            assert doc is not None
            assert doc.parse_status == DocumentParseStatus.CANCELLED.value


async def test_concurrent_soft_delete_and_worker_persist_parent_first_lock_order(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Major #1: Racing DELETE /cases/{id} with orchestrator & pipeline DB persist must follow
    uniform ScreeningCase -> child lock order with zero DeadlockDetectedError."""
    ctx = await _setup_env()
    tenant_id = ctx["tenant_id"]
    study_id = str(ctx["study_id"])
    site_id = str(ctx["site_id"])
    ver_id = ctx["criteria_version_id"]
    crc_tok = str(ctx["crc_tok"])

    transport = ASGITransport(app=app)
    storage = get_storage_service()
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # --- Part A: Concurrent DELETE /cases/{id} vs orchestrator.execute_assessment_run ---
        real_eval = orch_mod.evaluate_criteria_batches

        for round_idx in range(3):
            case_resp = await client.post(
                f"/api/v1/studies/{study_id}/sites/{site_id}/cases",
                headers={"Authorization": f"Bearer {crc_tok}"},
                json={"screening_id": f"S01-LOA0{round_idx}", "screening_date": "2026-08-01"},
            )
            assert case_resp.status_code == 201
            case_id = uuid.UUID(case_resp.json()["id"])

            async with AsyncSessionLocal() as db:
                run = AssessmentRun(
                    tenant_id=tenant_id,
                    study_id=uuid.UUID(study_id),
                    site_id=uuid.UUID(site_id),
                    case_id=case_id,
                    run_number=1,
                    criteria_version_id=ver_id,
                    criteria_version_label="v1.0-r2",
                    status=AssessmentRunStatus.QUEUED.value,
                )
                db.add(run)
                await db.commit()
                run_id = run.id

            barrier = asyncio.Barrier(2)

            async def synced_eval(
                *args: object, _b: asyncio.Barrier = barrier, **kwargs: object
            ) -> object:
                res = await real_eval(*args, **kwargs)  # type: ignore[arg-type]
                await _b.wait()
                return res

            async def synced_delete(cid: uuid.UUID, _b: asyncio.Barrier = barrier) -> int:
                await _b.wait()
                resp = await client.delete(
                    f"/api/v1/cases/{cid}",
                    headers={"Authorization": f"Bearer {crc_tok}"},
                )
                return resp.status_code

            monkeypatch.setattr(orch_mod, "evaluate_criteria_batches", synced_eval)
            orch_outcome, del_status = await asyncio.gather(
                orch_mod.execute_assessment_run(run_id),
                synced_delete(case_id),
            )
            monkeypatch.setattr(orch_mod, "evaluate_criteria_batches", real_eval)

            assert del_status == 200
            assert orch_outcome in {"completed", "cancelled", "deleting", "skipped:cancelled"}

            async with AsyncSessionLocal() as db:
                db_case = await db.get(ScreeningCase, case_id)
                db_run = await db.get(AssessmentRun, run_id)
                assert db_case is not None and db_case.deleted_at is not None
                assert db_run is not None
                assert db_run.status in {
                    AssessmentRunStatus.COMPLETED.value,
                    AssessmentRunStatus.CANCELLED.value,
                }

        # --- Part B: Concurrent DELETE /cases/{id} vs pipeline.process_document_ingestion ---
        real_is_cancelled = pipeline_mod.is_cancelled

        for round_idx in range(3):
            case_resp = await client.post(
                f"/api/v1/studies/{study_id}/sites/{site_id}/cases",
                headers={"Authorization": f"Bearer {crc_tok}"},
                json={"screening_id": f"S01-LOB0{round_idx}", "screening_date": "2026-08-01"},
            )
            assert case_resp.status_code == 201
            case_id = uuid.UUID(case_resp.json()["id"])

            doc_id = uuid.uuid4()
            s_key = f"cases/{tenant_id}/{case_id}/{doc_id}/source.txt"
            payload = f"受试者筛选号：S01-LOB0{round_idx}\n性别：男  出生日期：2024-01-01".encode()
            sha = await storage.put_bytes(s_key, payload, content_type="text/plain")

            async with AsyncSessionLocal() as db:
                db.add(
                    CaseDocument(
                        id=doc_id,
                        tenant_id=tenant_id,
                        study_id=uuid.UUID(study_id),
                        site_id=uuid.UUID(site_id),
                        case_id=case_id,
                        original_filename="note.txt",
                        mime_type="text/plain",
                        detected_extension="txt",
                        file_size_bytes=len(payload),
                        sha256_hash=sha,
                        quarantine_key=f"quarantine/{tenant_id}/{case_id}/{doc_id}/upload.txt",
                        storage_key=s_key,
                        page_count=1,
                        parse_status=DocumentParseStatus.PARSING.value,
                    )
                )
                await db.commit()

            barrier = asyncio.Barrier(2)

            async def synced_is_cancelled(
                cid: uuid.UUID, did: uuid.UUID, _b: asyncio.Barrier = barrier
            ) -> bool:
                res = await real_is_cancelled(cid, did)
                await _b.wait()
                return res

            async def synced_delete_doc_case(cid: uuid.UUID, _b: asyncio.Barrier = barrier) -> int:
                await _b.wait()
                resp = await client.delete(
                    f"/api/v1/cases/{cid}",
                    headers={"Authorization": f"Bearer {crc_tok}"},
                )
                return resp.status_code

            monkeypatch.setattr(pipeline_mod, "is_cancelled", synced_is_cancelled)
            pipe_outcome, del_status = await asyncio.gather(
                pipeline_mod.process_document_ingestion(doc_id),
                synced_delete_doc_case(case_id),
            )
            monkeypatch.setattr(pipeline_mod, "is_cancelled", real_is_cancelled)

            assert del_status == 200
            assert pipe_outcome in {"parsed", "cancelled", "deleting", "skipped:cancelled"}

            async with AsyncSessionLocal() as db:
                db_case = await db.get(ScreeningCase, case_id)
                db_doc = (
                    await db.execute(select(CaseDocument).where(CaseDocument.id == doc_id))
                ).scalar_one()
                assert db_case is not None and db_case.deleted_at is not None
                assert db_doc.parse_status in {
                    DocumentParseStatus.PARSED.value,
                    DocumentParseStatus.CANCELLED.value,
                }

            await storage.delete_prefix(f"cases/{tenant_id}/{case_id}/")


async def test_persist_transactions_lock_screening_case_before_child_tables() -> None:
    """Deterministic lock-order guard: orchestrator & pipeline write transactions must lock
    screening_cases FOR UPDATE before locking assessment_runs / case_documents FOR UPDATE."""
    ctx = await _setup_env()
    tenant_id = ctx["tenant_id"]
    study_id = str(ctx["study_id"])
    site_id = str(ctx["site_id"])
    ver_id = ctx["criteria_version_id"]
    crc_tok = str(ctx["crc_tok"])

    transport = ASGITransport(app=app)
    storage = get_storage_service()
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        case_resp = await client.post(
            f"/api/v1/studies/{study_id}/sites/{site_id}/cases",
            headers={"Authorization": f"Bearer {crc_tok}"},
            json={"screening_id": "S01-ORD01", "screening_date": "2026-08-01"},
        )
        assert case_resp.status_code == 201
        case_id = uuid.UUID(case_resp.json()["id"])

        doc_id = uuid.uuid4()
        s_key = f"cases/{tenant_id}/{case_id}/{doc_id}/source.txt"
        payload = b"S01-ORD01 note text"
        sha = await storage.put_bytes(s_key, payload, content_type="text/plain")
        async with AsyncSessionLocal() as db:
            db.add(
                CaseDocument(
                    id=doc_id,
                    tenant_id=tenant_id,
                    study_id=uuid.UUID(study_id),
                    site_id=uuid.UUID(site_id),
                    case_id=case_id,
                    original_filename="ord.txt",
                    mime_type="text/plain",
                    detected_extension="txt",
                    file_size_bytes=len(payload),
                    sha256_hash=sha,
                    quarantine_key=f"quarantine/{tenant_id}/{case_id}/{doc_id}/upload.txt",
                    storage_key=s_key,
                    page_count=1,
                    parse_status=DocumentParseStatus.PARSING.value,
                )
            )
            run = AssessmentRun(
                tenant_id=tenant_id,
                study_id=uuid.UUID(study_id),
                site_id=uuid.UUID(site_id),
                case_id=case_id,
                run_number=1,
                criteria_version_id=ver_id,
                criteria_version_label="v1.0-r2",
                status=AssessmentRunStatus.QUEUED.value,
            )
            db.add(run)
            await db.commit()
            run_id = run.id

        for_update_tables: list[str] = []

        def _capture_sql(
            conn: object,
            cursor: object,
            statement: str,
            parameters: object,
            context: object,
            executemany: bool,
        ) -> None:
            _ = (conn, cursor, parameters, context, executemany)
            low = " ".join(statement.lower().split())
            if "for update" in low:
                if "from screening_cases" in low:
                    for_update_tables.append("screening_cases")
                elif "from case_documents" in low:
                    for_update_tables.append("case_documents")
                elif "from assessment_runs" in low:
                    for_update_tables.append("assessment_runs")

        event.listen(engine.sync_engine, "before_cursor_execute", _capture_sql)
        try:
            for_update_tables.clear()
            assert await pipeline_mod.process_document_ingestion(doc_id) == "parsed"
            # Every case_documents FOR UPDATE must be immediately preceded by screening_cases
            assert "case_documents" in for_update_tables
            for idx, tbl in enumerate(for_update_tables):
                if tbl == "case_documents":
                    assert idx > 0 and for_update_tables[idx - 1] == "screening_cases", (
                        f"Wrong lock order in pipeline: {for_update_tables}"
                    )

            for_update_tables.clear()
            assert await orch_mod.execute_assessment_run(run_id) == "completed"
            assert "assessment_runs" in for_update_tables
            for idx, tbl in enumerate(for_update_tables):
                if tbl == "assessment_runs":
                    assert idx > 0 and for_update_tables[idx - 1] == "screening_cases", (
                        f"Wrong lock order in orchestrator: {for_update_tables}"
                    )
        finally:
            event.remove(engine.sync_engine, "before_cursor_execute", _capture_sql)
            await storage.delete_prefix(f"cases/{tenant_id}/{case_id}/")
