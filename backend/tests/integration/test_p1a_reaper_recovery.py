import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select, update

from app.audit.models import AuditLog
from app.cases.models import CaseDocument, DocumentParseStatus, ScreeningCase
from app.core.database import AsyncSessionLocal, engine
from app.ingestion.storage import get_storage_service
from app.main import app
from app.worker_recovery import (
    REAPER_TIMEOUT_MESSAGE,
    REAPER_UPLOAD_TIMEOUT_MESSAGE,
    reap_stale_tasks,
)
from app.workflow_engine.models import AssessmentRun, AssessmentRunStatus
from tests.integration._p1a_helpers import setup_p1a_case


@pytest.fixture(autouse=True)
async def dispose_engine_per_test() -> AsyncIterator[None]:
    await engine.dispose()
    yield
    await engine.dispose()


async def test_reaper_recovers_stale_documents_respects_thresholds_and_allows_retry() -> None:
    ctx = await setup_p1a_case()
    case_id = uuid.UUID(str(ctx["case_id"]))
    tenant_id = ctx["tenant_id"]
    tokens: dict[str, str] = ctx["tokens"]  # type: ignore[assignment]
    now = datetime.now(UTC)

    storage = get_storage_service()
    stale_parsing_id = uuid.uuid4()
    stale_verifying_id = uuid.uuid4()
    stale_uploading_id = uuid.uuid4()
    fresh_uploading_id = uuid.uuid4()
    fresh_parsing_id = uuid.uuid4()

    verified_key = f"cases/{tenant_id}/{case_id}/{stale_parsing_id}/source.txt"
    verified_sha = await storage.put_bytes(
        verified_key,
        "补充检验单\n2026-07-15 血尿酸：440 μmol/L\n".encode(),
        content_type="text/plain",
    )

    async with AsyncSessionLocal() as db:
        case = await db.get(ScreeningCase, case_id)
        assert case is not None
        docs = [
            CaseDocument(
                id=stale_parsing_id,
                tenant_id=case.tenant_id,
                study_id=case.study_id,
                site_id=case.site_id,
                case_id=case.id,
                original_filename="stale_parsing.txt",
                mime_type="text/plain",
                detected_extension="txt",
                file_size_bytes=64,
                sha256_hash=verified_sha,
                quarantine_key=f"quarantine/{case.tenant_id}/{case.id}/{stale_parsing_id}/u.txt",
                storage_key=verified_key,
                parse_status=DocumentParseStatus.PARSING.value,
            ),
            CaseDocument(
                id=stale_verifying_id,
                tenant_id=case.tenant_id,
                study_id=case.study_id,
                site_id=case.site_id,
                case_id=case.id,
                original_filename="stale_verifying.txt",
                mime_type="text/plain",
                detected_extension="txt",
                file_size_bytes=64,
                sha256_hash=uuid.uuid4().hex,
                quarantine_key=f"quarantine/{case.tenant_id}/{case.id}/{stale_verifying_id}/u.txt",
                storage_key=None,
                parse_status=DocumentParseStatus.VERIFYING.value,
            ),
            CaseDocument(
                id=stale_uploading_id,
                tenant_id=case.tenant_id,
                study_id=case.study_id,
                site_id=case.site_id,
                case_id=case.id,
                original_filename="stale_uploading.txt",
                mime_type="text/plain",
                detected_extension="txt",
                file_size_bytes=0,
                sha256_hash="",
                quarantine_key=f"quarantine/{case.tenant_id}/{case.id}/{stale_uploading_id}/u.txt",
                storage_key=None,
                parse_status=DocumentParseStatus.UPLOADING.value,
            ),
            CaseDocument(
                id=fresh_uploading_id,
                tenant_id=case.tenant_id,
                study_id=case.study_id,
                site_id=case.site_id,
                case_id=case.id,
                original_filename="fresh_uploading.txt",
                mime_type="text/plain",
                detected_extension="txt",
                file_size_bytes=0,
                sha256_hash="",
                quarantine_key=f"quarantine/{case.tenant_id}/{case.id}/{fresh_uploading_id}/u.txt",
                storage_key=None,
                parse_status=DocumentParseStatus.UPLOADING.value,
            ),
            CaseDocument(
                id=fresh_parsing_id,
                tenant_id=case.tenant_id,
                study_id=case.study_id,
                site_id=case.site_id,
                case_id=case.id,
                original_filename="fresh_parsing.txt",
                mime_type="text/plain",
                detected_extension="txt",
                file_size_bytes=64,
                sha256_hash=uuid.uuid4().hex,
                quarantine_key=f"quarantine/{case.tenant_id}/{case.id}/{fresh_parsing_id}/u.txt",
                storage_key=verified_key,
                parse_status=DocumentParseStatus.PARSING.value,
            ),
        ]
        db.add_all(docs)
        await db.flush()

        await db.execute(
            update(CaseDocument)
            .where(CaseDocument.id.in_([stale_parsing_id, stale_verifying_id]))
            .values(updated_at=now - timedelta(minutes=35))
        )
        await db.execute(
            update(CaseDocument)
            .where(CaseDocument.id == stale_uploading_id)
            .values(updated_at=now - timedelta(hours=25))
        )
        await db.execute(
            update(CaseDocument)
            .where(CaseDocument.id == fresh_uploading_id)
            .values(updated_at=now - timedelta(hours=2))
        )
        await db.execute(
            update(CaseDocument)
            .where(CaseDocument.id == fresh_parsing_id)
            .values(updated_at=now - timedelta(minutes=5))
        )
        await db.commit()

    result = await reap_stale_tasks(now=now)
    assert result["reaped_documents"] >= 3

    async with AsyncSessionLocal() as db:
        parsing_row = await db.get(CaseDocument, stale_parsing_id)
        assert parsing_row is not None
        assert parsing_row.parse_status == DocumentParseStatus.FAILED.value
        assert REAPER_TIMEOUT_MESSAGE in parsing_row.error_message

        for no_storage_id in (stale_verifying_id, stale_uploading_id):
            row = await db.get(CaseDocument, no_storage_id)
            assert row is not None
            assert row.parse_status == DocumentParseStatus.FAILED.value
            assert REAPER_UPLOAD_TIMEOUT_MESSAGE in row.error_message

        fresh_up = await db.get(CaseDocument, fresh_uploading_id)
        fresh_pa = await db.get(CaseDocument, fresh_parsing_id)
        assert fresh_up is not None and fresh_up.parse_status == DocumentParseStatus.UPLOADING.value
        assert fresh_pa is not None and fresh_pa.parse_status == DocumentParseStatus.PARSING.value

        audits = (
            (
                await db.execute(
                    select(AuditLog).where(
                        AuditLog.tenant_id == tenant_id,
                        AuditLog.action_code == "DOCUMENT_PARSE_REAPED",
                    )
                )
            )
            .scalars()
            .all()
        )
        reaped_audit_doc_ids = {str(a.extra_jsonb.get("document_id")) for a in audits}
        assert {
            str(stale_parsing_id),
            str(stale_verifying_id),
            str(stale_uploading_id),
        }.issubset(reaped_audit_doc_ids)

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        retry_resp = await client.post(
            f"/api/v1/cases/{case_id}/documents/{stale_parsing_id}/retry?sync=true",
            headers={"Authorization": f"Bearer {tokens['crc']}"},
        )
        assert retry_resp.status_code == 200, retry_resp.text
        assert retry_resp.json()["parse_status"] == "parsed"


async def test_reaper_recovers_stale_runs_releases_active_slot_and_allows_new_run() -> None:
    ctx = await setup_p1a_case()
    case_id = str(ctx["case_id"])
    tenant_id = ctx["tenant_id"]
    tokens: dict[str, str] = ctx["tokens"]  # type: ignore[assignment]

    ctx_fresh = await setup_p1a_case()
    fresh_case_id = str(ctx_fresh["case_id"])
    fresh_tokens: dict[str, str] = ctx_fresh["tokens"]  # type: ignore[assignment]

    ctx_queued = await setup_p1a_case()
    queued_case_id = str(ctx_queued["case_id"])
    queued_tokens: dict[str, str] = ctx_queued["tokens"]  # type: ignore[assignment]

    now = datetime.now(UTC)

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        first_run_resp = await client.post(
            f"/api/v1/cases/{case_id}/runs?sync=true",
            headers={"Authorization": f"Bearer {tokens['cra']}"},
            json={},
        )
        assert first_run_resp.status_code == 201, first_run_resp.text
        v1_id = uuid.UUID(first_run_resp.json()["id"])
        criteria_version_id = uuid.UUID(first_run_resp.json()["criteria_version_id"])

        fresh_v1_resp = await client.post(
            f"/api/v1/cases/{fresh_case_id}/runs?sync=true",
            headers={"Authorization": f"Bearer {fresh_tokens['cra']}"},
            json={},
        )
        assert fresh_v1_resp.status_code == 201, fresh_v1_resp.text
        fresh_cv_id = uuid.UUID(fresh_v1_resp.json()["criteria_version_id"])

        queued_v1_resp = await client.post(
            f"/api/v1/cases/{queued_case_id}/runs?sync=true",
            headers={"Authorization": f"Bearer {queued_tokens['cra']}"},
            json={},
        )
        assert queued_v1_resp.status_code == 201, queued_v1_resp.text
        queued_cv_id = uuid.UUID(queued_v1_resp.json()["criteria_version_id"])

        stale_run_id = uuid.uuid4()
        stale_queued_run_id = uuid.uuid4()
        fresh_run_id = uuid.uuid4()
        async with AsyncSessionLocal() as db:
            c1 = await db.get(ScreeningCase, uuid.UUID(case_id))
            c2 = await db.get(ScreeningCase, uuid.UUID(fresh_case_id))
            c3 = await db.get(ScreeningCase, uuid.UUID(queued_case_id))
            assert c1 is not None and c2 is not None and c3 is not None
            db.add(
                AssessmentRun(
                    id=stale_run_id,
                    tenant_id=c1.tenant_id,
                    study_id=c1.study_id,
                    site_id=c1.site_id,
                    case_id=c1.id,
                    run_number=2,
                    criteria_version_id=criteria_version_id,
                    criteria_version_label="V1.0",
                    frozen_document_ids_jsonb=[str(ctx["baseline_doc_id"])],
                    status=AssessmentRunStatus.RUNNING.value,
                    started_at=now - timedelta(minutes=35),
                    created_at=now - timedelta(minutes=36),
                )
            )
            db.add(
                AssessmentRun(
                    id=stale_queued_run_id,
                    tenant_id=c3.tenant_id,
                    study_id=c3.study_id,
                    site_id=c3.site_id,
                    case_id=c3.id,
                    run_number=2,
                    criteria_version_id=queued_cv_id,
                    criteria_version_label="V1.0",
                    frozen_document_ids_jsonb=[str(ctx_queued["baseline_doc_id"])],
                    status=AssessmentRunStatus.QUEUED.value,
                    started_at=None,
                    created_at=now - timedelta(minutes=35),
                )
            )
            db.add(
                AssessmentRun(
                    id=fresh_run_id,
                    tenant_id=c2.tenant_id,
                    study_id=c2.study_id,
                    site_id=c2.site_id,
                    case_id=c2.id,
                    run_number=2,
                    criteria_version_id=fresh_cv_id,
                    criteria_version_label="V1.0",
                    frozen_document_ids_jsonb=[str(ctx_fresh["baseline_doc_id"])],
                    status=AssessmentRunStatus.RUNNING.value,
                    started_at=now - timedelta(minutes=5),
                    created_at=now - timedelta(minutes=6),
                )
            )
            await db.commit()

        blocked = await client.post(
            f"/api/v1/cases/{case_id}/runs?sync=true",
            headers={"Authorization": f"Bearer {tokens['cra']}"},
            json={},
        )
        assert blocked.status_code == 409

        reap_res = await reap_stale_tasks(now=now)
        assert reap_res["reaped_runs"] >= 2

        async with AsyncSessionLocal() as db:
            stale_row = await db.get(AssessmentRun, stale_run_id)
            stale_queued_row = await db.get(AssessmentRun, stale_queued_run_id)
            fresh_row = await db.get(AssessmentRun, fresh_run_id)
            case_row = await db.get(ScreeningCase, uuid.UUID(case_id))
            assert stale_row is not None
            assert stale_row.status == AssessmentRunStatus.FAILED.value
            assert REAPER_TIMEOUT_MESSAGE in stale_row.error_message
            assert stale_row.completed_at is not None
            assert stale_queued_row is not None
            assert stale_queued_row.status == AssessmentRunStatus.FAILED.value
            assert REAPER_TIMEOUT_MESSAGE in stale_queued_row.error_message
            assert stale_queued_row.completed_at is not None
            assert case_row is not None and case_row.active_run_id == v1_id
            assert fresh_row is not None
            assert fresh_row.status == AssessmentRunStatus.RUNNING.value

            audits = (
                (
                    await db.execute(
                        select(AuditLog).where(
                            AuditLog.tenant_id == tenant_id,
                            AuditLog.action_code == "ASSESSMENT_RUN_REAPED",
                        )
                    )
                )
                .scalars()
                .all()
            )
            assert any(str(a.extra_jsonb.get("run_id")) == str(stale_run_id) for a in audits)

        retry_run = await client.post(
            f"/api/v1/cases/{case_id}/runs?sync=true",
            headers={"Authorization": f"Bearer {tokens['cra']}"},
            json={},
        )
        assert retry_run.status_code == 201, retry_run.text
        assert retry_run.json()["status"] == "completed"
        assert retry_run.json()["run_number"] == 3
