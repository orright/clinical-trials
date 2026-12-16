import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select, update

from app import worker_recovery
from app.cases.models import (
    CaseDocument,
    CaseWorkflowStatus,
    DocumentParseStatus,
    ScreeningCase,
)
from app.core.config import Settings
from app.core.database import AsyncSessionLocal, engine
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


async def test_reaper_boundary_coalesce_deleting_skip_locked_and_custom_thresholds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify == cutoff vs cutoff-1s, COALESCE, DELETING skip, SKIP LOCKED, and custom config."""
    ctx = await setup_p1a_case()
    case_id = uuid.UUID(str(ctx["case_id"]))
    tokens: dict[str, str] = ctx["tokens"]  # type: ignore[assignment]

    ctx_del = await setup_p1a_case()
    del_case_id = uuid.UUID(str(ctx_del["case_id"]))

    ctx_coal = await setup_p1a_case()
    coal_case_id = uuid.UUID(str(ctx_coal["case_id"]))

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        v1 = await client.post(
            f"/api/v1/cases/{case_id}/runs?sync=true",
            headers={"Authorization": f"Bearer {tokens['cra']}"},
            json={},
        )
        assert v1.status_code == 201, v1.text
        cv_id = uuid.UUID(v1.json()["criteria_version_id"])

        v1_del = await client.post(
            f"/api/v1/cases/{del_case_id}/runs?sync=true",
            headers={"Authorization": f"Bearer {ctx_del['tokens']['cra']}"},  # type: ignore[index]
            json={},
        )
        assert v1_del.status_code == 201
        del_cv_id = uuid.UUID(v1_del.json()["criteria_version_id"])

        v1_coal = await client.post(
            f"/api/v1/cases/{coal_case_id}/runs?sync=true",
            headers={"Authorization": f"Bearer {ctx_coal['tokens']['cra']}"},  # type: ignore[index]
            json={},
        )
        assert v1_coal.status_code == 201
        coal_cv_id = uuid.UUID(v1_coal.json()["criteria_version_id"])

    custom_settings = Settings(
        reaper_document_parse_timeout_minutes=10,
        reaper_assessment_run_timeout_minutes=10,
        reaper_document_upload_timeout_hours=2,
    )
    monkeypatch.setattr(worker_recovery, "get_settings", lambda: custom_settings)

    now = datetime.now(UTC)
    parse_cutoff = now - timedelta(minutes=10)
    upload_cutoff = now - timedelta(hours=2)
    run_cutoff = now - timedelta(minutes=10)

    exact_doc_id = uuid.uuid4()
    past_doc_id = uuid.uuid4()
    exact_up_id = uuid.uuid4()
    past_up_id = uuid.uuid4()
    locked_doc_id = uuid.uuid4()
    deleting_doc_id = uuid.uuid4()

    exact_run_id = uuid.uuid4()
    coalesce_run_id = uuid.uuid4()
    deleting_run_id = uuid.uuid4()

    async with AsyncSessionLocal() as db:
        c_main = await db.get(ScreeningCase, case_id)
        c_del = await db.get(ScreeningCase, del_case_id)
        c_coal = await db.get(ScreeningCase, coal_case_id)
        assert c_main is not None and c_del is not None and c_coal is not None
        c_del.workflow_status = CaseWorkflowStatus.DELETING.value

        def _make_doc(
            did: uuid.UUID,
            c: ScreeningCase,
            status: str,
            skey: str | None,
        ) -> CaseDocument:
            return CaseDocument(
                id=did,
                tenant_id=c.tenant_id,
                study_id=c.study_id,
                site_id=c.site_id,
                case_id=c.id,
                original_filename=f"{did.hex[:6]}.txt",
                mime_type="text/plain",
                detected_extension="txt",
                file_size_bytes=16,
                sha256_hash=uuid.uuid4().hex,
                quarantine_key=f"quarantine/{c.tenant_id}/{c.id}/{did}/u.txt",
                storage_key=skey,
                parse_status=status,
            )

        db.add_all(
            [
                _make_doc(exact_doc_id, c_main, DocumentParseStatus.PARSING.value, "cases/exact"),
                _make_doc(past_doc_id, c_main, DocumentParseStatus.PARSING.value, "cases/past"),
                _make_doc(exact_up_id, c_main, DocumentParseStatus.UPLOADING.value, None),
                _make_doc(past_up_id, c_main, DocumentParseStatus.UPLOADING.value, None),
                _make_doc(locked_doc_id, c_main, DocumentParseStatus.PARSING.value, "cases/locked"),
                _make_doc(
                    deleting_doc_id, c_del, DocumentParseStatus.PARSING.value, "cases/deleting"
                ),
            ]
        )
        db.add_all(
            [
                AssessmentRun(
                    id=exact_run_id,
                    tenant_id=c_main.tenant_id,
                    study_id=c_main.study_id,
                    site_id=c_main.site_id,
                    case_id=c_main.id,
                    run_number=2,
                    criteria_version_id=cv_id,
                    criteria_version_label="V1.0",
                    frozen_document_ids_jsonb=[str(ctx["baseline_doc_id"])],
                    status=AssessmentRunStatus.RUNNING.value,
                    started_at=run_cutoff,
                    created_at=run_cutoff - timedelta(minutes=1),
                ),
                AssessmentRun(
                    id=coalesce_run_id,
                    tenant_id=c_coal.tenant_id,
                    study_id=c_coal.study_id,
                    site_id=c_coal.site_id,
                    case_id=c_coal.id,
                    run_number=2,
                    criteria_version_id=coal_cv_id,
                    criteria_version_label="V1.0",
                    frozen_document_ids_jsonb=[str(ctx_coal["baseline_doc_id"])],
                    status=AssessmentRunStatus.RUNNING.value,
                    started_at=now - timedelta(minutes=3),
                    created_at=now - timedelta(minutes=40),
                ),
                AssessmentRun(
                    id=deleting_run_id,
                    tenant_id=c_del.tenant_id,
                    study_id=c_del.study_id,
                    site_id=c_del.site_id,
                    case_id=c_del.id,
                    run_number=2,
                    criteria_version_id=del_cv_id,
                    criteria_version_label="V1.0",
                    frozen_document_ids_jsonb=[str(ctx_del["baseline_doc_id"])],
                    status=AssessmentRunStatus.RUNNING.value,
                    started_at=run_cutoff - timedelta(minutes=5),
                    created_at=run_cutoff - timedelta(minutes=6),
                ),
            ]
        )
        await db.flush()
        await db.execute(
            update(CaseDocument)
            .where(CaseDocument.id == exact_doc_id)
            .values(updated_at=parse_cutoff)
        )
        await db.execute(
            update(CaseDocument)
            .where(CaseDocument.id == past_doc_id)
            .values(updated_at=parse_cutoff - timedelta(seconds=1))
        )
        await db.execute(
            update(CaseDocument)
            .where(CaseDocument.id == exact_up_id)
            .values(updated_at=upload_cutoff)
        )
        await db.execute(
            update(CaseDocument)
            .where(CaseDocument.id == past_up_id)
            .values(updated_at=upload_cutoff - timedelta(seconds=1))
        )
        await db.execute(
            update(CaseDocument)
            .where(CaseDocument.id.in_([locked_doc_id, deleting_doc_id]))
            .values(updated_at=parse_cutoff - timedelta(minutes=5))
        )
        await db.commit()

    async with AsyncSessionLocal() as lock_db:
        locked_row = (
            await lock_db.execute(
                select(CaseDocument).where(CaseDocument.id == locked_doc_id).with_for_update()
            )
        ).scalar_one()
        assert locked_row.parse_status == DocumentParseStatus.PARSING.value

        await reap_stale_tasks(now=now)
        await lock_db.rollback()

    async with AsyncSessionLocal() as db:
        exact_doc = await db.get(CaseDocument, exact_doc_id)
        assert exact_doc is not None and exact_doc.parse_status == "parsing"
        past_doc = await db.get(CaseDocument, past_doc_id)
        assert past_doc is not None and past_doc.parse_status == "failed"
        assert REAPER_TIMEOUT_MESSAGE in past_doc.error_message

        exact_up = await db.get(CaseDocument, exact_up_id)
        assert exact_up is not None and exact_up.parse_status == "uploading"
        past_up = await db.get(CaseDocument, past_up_id)
        assert past_up is not None and past_up.parse_status == "failed"
        assert REAPER_UPLOAD_TIMEOUT_MESSAGE in past_up.error_message

        locked_after = await db.get(CaseDocument, locked_doc_id)
        del_after = await db.get(CaseDocument, deleting_doc_id)
        assert locked_after is not None and locked_after.parse_status == "parsing"
        assert del_after is not None and del_after.parse_status == "parsing"

        exact_run = await db.get(AssessmentRun, exact_run_id)
        coal_run = await db.get(AssessmentRun, coalesce_run_id)
        del_run = await db.get(AssessmentRun, deleting_run_id)
        assert exact_run is not None and exact_run.status == "running"
        assert coal_run is not None and coal_run.status == "running"
        assert del_run is not None and del_run.status == "running"

    await reap_stale_tasks(now=now + timedelta(seconds=1))
    async with AsyncSessionLocal() as db:
        reaped_exact = await db.get(AssessmentRun, exact_run_id)
        assert reaped_exact is not None and reaped_exact.status == "failed"


async def test_reaper_savepoint_isolates_single_row_audit_failure_without_missing_greenlet(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Savepoint rollback on row 1 must not trigger MissingGreenlet or abort row 2 in same batch."""
    ctx1 = await setup_p1a_case()
    case1_id = uuid.UUID(str(ctx1["case_id"]))
    ctx2 = await setup_p1a_case()
    case2_id = uuid.UUID(str(ctx2["case_id"]))

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        v1_1 = await client.post(
            f"/api/v1/cases/{case1_id}/runs?sync=true",
            headers={"Authorization": f"Bearer {ctx1['tokens']['cra']}"},  # type: ignore[index]
            json={},
        )
        assert v1_1.status_code == 201
        cv1_id = uuid.UUID(v1_1.json()["criteria_version_id"])

        v1_2 = await client.post(
            f"/api/v1/cases/{case2_id}/runs?sync=true",
            headers={"Authorization": f"Bearer {ctx2['tokens']['cra']}"},  # type: ignore[index]
            json={},
        )
        assert v1_2.status_code == 201
        cv2_id = uuid.UUID(v1_2.json()["criteria_version_id"])

    now = datetime.now(UTC)
    doc1_id = uuid.uuid4()
    doc2_id = uuid.uuid4()
    run1_id = uuid.uuid4()
    run2_id = uuid.uuid4()

    async with AsyncSessionLocal() as db:
        c1 = await db.get(ScreeningCase, case1_id)
        c2 = await db.get(ScreeningCase, case2_id)
        assert c1 is not None and c2 is not None
        db.add_all(
            [
                CaseDocument(
                    id=doc1_id,
                    tenant_id=c1.tenant_id,
                    study_id=c1.study_id,
                    site_id=c1.site_id,
                    case_id=c1.id,
                    original_filename="fail_first.txt",
                    mime_type="text/plain",
                    detected_extension="txt",
                    file_size_bytes=16,
                    sha256_hash=uuid.uuid4().hex,
                    quarantine_key=f"quarantine/{c1.tenant_id}/{c1.id}/{doc1_id}/u.txt",
                    storage_key=f"cases/{c1.tenant_id}/{c1.id}/{doc1_id}/source.txt",
                    parse_status=DocumentParseStatus.PARSING.value,
                ),
                CaseDocument(
                    id=doc2_id,
                    tenant_id=c2.tenant_id,
                    study_id=c2.study_id,
                    site_id=c2.site_id,
                    case_id=c2.id,
                    original_filename="succeed_second.txt",
                    mime_type="text/plain",
                    detected_extension="txt",
                    file_size_bytes=16,
                    sha256_hash=uuid.uuid4().hex,
                    quarantine_key=f"quarantine/{c2.tenant_id}/{c2.id}/{doc2_id}/u.txt",
                    storage_key=f"cases/{c2.tenant_id}/{c2.id}/{doc2_id}/source.txt",
                    parse_status=DocumentParseStatus.PARSING.value,
                ),
                AssessmentRun(
                    id=run1_id,
                    tenant_id=c1.tenant_id,
                    study_id=c1.study_id,
                    site_id=c1.site_id,
                    case_id=c1.id,
                    run_number=2,
                    criteria_version_id=cv1_id,
                    criteria_version_label="V1.0",
                    frozen_document_ids_jsonb=[str(ctx1["baseline_doc_id"])],
                    status=AssessmentRunStatus.RUNNING.value,
                    started_at=now - timedelta(minutes=45),
                    created_at=now - timedelta(minutes=46),
                ),
                AssessmentRun(
                    id=run2_id,
                    tenant_id=c2.tenant_id,
                    study_id=c2.study_id,
                    site_id=c2.site_id,
                    case_id=c2.id,
                    run_number=2,
                    criteria_version_id=cv2_id,
                    criteria_version_label="V1.0",
                    frozen_document_ids_jsonb=[str(ctx2["baseline_doc_id"])],
                    status=AssessmentRunStatus.RUNNING.value,
                    started_at=now - timedelta(minutes=40),
                    created_at=now - timedelta(minutes=41),
                ),
            ]
        )
        await db.flush()
        await db.execute(
            update(CaseDocument)
            .where(CaseDocument.id == doc1_id)
            .values(updated_at=now - timedelta(minutes=45))
        )
        await db.execute(
            update(CaseDocument)
            .where(CaseDocument.id == doc2_id)
            .values(updated_at=now - timedelta(minutes=40))
        )
        await db.commit()

    orig_audit = worker_recovery.record_audit_event

    async def _flaky_audit(*args: object, **kwargs: object) -> object:
        extra = kwargs.get("extra")
        if isinstance(extra, dict) and (
            extra.get("document_id") == str(doc1_id) or extra.get("run_id") == str(run1_id)
        ):
            raise RuntimeError("simulated audit failure on first row")
        return await orig_audit(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(worker_recovery, "record_audit_event", _flaky_audit)

    summary = await reap_stale_tasks(now=now)
    assert summary["reaped_documents"] >= 1
    assert summary["reaped_runs"] >= 1

    async with AsyncSessionLocal() as db:
        d1 = await db.get(CaseDocument, doc1_id)
        d2 = await db.get(CaseDocument, doc2_id)
        r1 = await db.get(AssessmentRun, run1_id)
        r2 = await db.get(AssessmentRun, run2_id)
        assert d1 is not None and d1.parse_status == DocumentParseStatus.PARSING.value
        assert d2 is not None and d2.parse_status == DocumentParseStatus.FAILED.value
        assert r1 is not None and r1.status == AssessmentRunStatus.RUNNING.value
        assert r2 is not None and r2.status == AssessmentRunStatus.FAILED.value
