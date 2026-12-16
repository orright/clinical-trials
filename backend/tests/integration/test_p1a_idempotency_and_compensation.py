import asyncio
import uuid
from collections.abc import AsyncIterator
from unittest.mock import AsyncMock

import pytest
from arq import create_pool
from arq.connections import RedisSettings
from cryptography.exceptions import InvalidTag
from fastapi import BackgroundTasks, HTTPException
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.cases import document_helpers
from app.cases.models import CaseDocument, DocumentParseStatus, ScreeningCase
from app.core.config import get_settings
from app.core.database import AsyncSessionLocal, engine
from app.ingestion import pipeline
from app.main import app
from app.privacy.models import PiiVaultEntry
from app.privacy.vault import decrypt_pii_mapping
from app.workflow_engine import orchestrator
from app.workflow_engine import router as wf_router
from app.workflow_engine.models import AssessmentRun, AssessmentRunStatus, CriterionAssessment
from app.workflow_engine.orchestrator import execute_assessment_run
from tests.integration._p1a_helpers import setup_p1a_case


@pytest.fixture(autouse=True)
async def dispose_engine_per_test() -> AsyncIterator[None]:
    await engine.dispose()
    yield
    await engine.dispose()


async def test_execute_assessment_run_is_idempotent_for_terminal_runs() -> None:
    ctx = await setup_p1a_case()
    case_id = str(ctx["case_id"])
    tokens: dict[str, str] = ctx["tokens"]  # type: ignore[assignment]

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        r1 = await client.post(
            f"/api/v1/cases/{case_id}/runs?sync=true",
            headers={"Authorization": f"Bearer {tokens['cra']}"},
            json={},
        )
        assert r1.status_code == 201, r1.text
        run_id = uuid.UUID(r1.json()["id"])

        ov = await client.patch(
            f"/api/v1/cases/{case_id}/runs/{run_id}/criteria/EXC-9",
            headers={"Authorization": f"Bearer {tokens['cra']}"},
            json={
                "human_verdict": "exclusion_cleared",
                "human_note": "已与研究者确认无药物过敏史",
            },
        )
        assert ov.status_code == 200, ov.text

    async with AsyncSessionLocal() as db:
        before_run = await db.get(AssessmentRun, run_id)
        assert before_run is not None
        before_completed_at = before_run.completed_at
        before_conclusion = before_run.overall_conclusion
        before_started_at = before_run.started_at

    res = await execute_assessment_run(run_id)
    assert res == "skipped:completed"

    async with AsyncSessionLocal() as db:
        after_run = await db.get(AssessmentRun, run_id)
        assert after_run is not None
        assert after_run.status == AssessmentRunStatus.COMPLETED.value
        assert after_run.started_at == before_started_at
        assert after_run.completed_at == before_completed_at
        assert after_run.overall_conclusion == before_conclusion

        exc9 = (
            await db.execute(
                select(CriterionAssessment).where(
                    CriterionAssessment.run_id == run_id,
                    CriterionAssessment.criterion_code == "EXC-9",
                )
            )
        ).scalar_one()
        assert exc9.human_verdict == "exclusion_cleared"
        assert exc9.human_note == "已与研究者确认无药物过敏史"

        case_obj = await db.get(ScreeningCase, uuid.UUID(case_id))
        assert case_obj is not None
        failed_run = AssessmentRun(
            tenant_id=case_obj.tenant_id,
            study_id=case_obj.study_id,
            site_id=case_obj.site_id,
            case_id=case_obj.id,
            run_number=2,
            criteria_version_id=after_run.criteria_version_id,
            criteria_version_label="V1.0",
            frozen_document_ids_jsonb=after_run.frozen_document_ids_jsonb,
            status=AssessmentRunStatus.FAILED.value,
            error_message="original_failure_reason",
        )
        cancelled_run = AssessmentRun(
            tenant_id=case_obj.tenant_id,
            study_id=case_obj.study_id,
            site_id=case_obj.site_id,
            case_id=case_obj.id,
            run_number=3,
            criteria_version_id=after_run.criteria_version_id,
            criteria_version_label="V1.0",
            frozen_document_ids_jsonb=after_run.frozen_document_ids_jsonb,
            status=AssessmentRunStatus.CANCELLED.value,
            error_message="cancelled_by_user",
        )
        db.add_all([failed_run, cancelled_run])
        await db.commit()
        failed_id = failed_run.id
        cancelled_id = cancelled_run.id

    assert await execute_assessment_run(failed_id) == "skipped:failed"
    assert await execute_assessment_run(cancelled_id) == "skipped:cancelled"

    async with AsyncSessionLocal() as db:
        f_row = await db.get(AssessmentRun, failed_id)
        c_row = await db.get(AssessmentRun, cancelled_id)
        assert f_row is not None and f_row.status == "failed"
        assert f_row.error_message == "original_failure_reason"
        assert c_row is not None and c_row.status == "cancelled"
        assert c_row.error_message == "cancelled_by_user"


async def test_enqueue_failure_compensates_document_and_run_to_retryable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ctx = await setup_p1a_case()
    case_id = str(ctx["case_id"])
    tokens: dict[str, str] = ctx["tokens"]  # type: ignore[assignment]

    class _ProdSettings:
        app_env = "production"
        redis_url = get_settings().redis_url

    boom = AsyncMock(side_effect=ConnectionError("redis connection refused"))

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        monkeypatch.setattr(document_helpers, "get_settings", lambda: _ProdSettings())
        monkeypatch.setattr(document_helpers, "create_pool", boom)

        doc_bytes = "补充检查报告\n2026-07-15 ALT: 24 U/L\n".encode()
        up_fail = await client.post(
            f"/api/v1/cases/{case_id}/documents/upload?sync=false",
            headers={"Authorization": f"Bearer {tokens['crc']}"},
            files={"file": ("enqueue_fail.txt", doc_bytes, "text/plain")},
        )
        assert up_fail.status_code == 503, up_fail.text

        async with AsyncSessionLocal() as db:
            failed_doc = (
                await db.execute(
                    select(CaseDocument).where(
                        CaseDocument.case_id == uuid.UUID(case_id),
                        CaseDocument.original_filename == "enqueue_fail.txt",
                    )
                )
            ).scalar_one()
            assert failed_doc.parse_status == DocumentParseStatus.FAILED.value
            assert "入队失败" in failed_doc.error_message
            failed_doc_id = failed_doc.id

        monkeypatch.undo()
        retry_doc = await client.post(
            f"/api/v1/cases/{case_id}/documents/{failed_doc_id}/retry?sync=true",
            headers={"Authorization": f"Bearer {tokens['crc']}"},
        )
        assert retry_doc.status_code == 200, retry_doc.text
        assert retry_doc.json()["parse_status"] == "parsed"

        monkeypatch.setattr(wf_router, "get_settings", lambda: _ProdSettings())
        monkeypatch.setattr(wf_router, "create_pool", boom)

        run_fail = await client.post(
            f"/api/v1/cases/{case_id}/runs?sync=false",
            headers={"Authorization": f"Bearer {tokens['cra']}"},
            json={},
        )
        assert run_fail.status_code == 503, run_fail.text

        async with AsyncSessionLocal() as db:
            runs = (
                (
                    await db.execute(
                        select(AssessmentRun).where(AssessmentRun.case_id == uuid.UUID(case_id))
                    )
                )
                .scalars()
                .all()
            )
            assert len(runs) == 1
            assert runs[0].status == AssessmentRunStatus.FAILED.value
            assert "入队失败" in runs[0].error_message
            assert runs[0].completed_at is not None

        monkeypatch.undo()
        run_ok = await client.post(
            f"/api/v1/cases/{case_id}/runs?sync=true",
            headers={"Authorization": f"Bearer {tokens['cra']}"},
            json={},
        )
        assert run_ok.status_code == 201, run_ok.text
        assert run_ok.json()["status"] == "completed"
        assert run_ok.json()["run_number"] == 2

        # 3. Verify enqueue_job returning None on start_assessment_run compensates & returns 503
        none_pool = AsyncMock()
        none_pool.enqueue_job = AsyncMock(return_value=None)
        none_pool.aclose = AsyncMock(return_value=None)
        monkeypatch.setattr(wf_router, "get_settings", lambda: _ProdSettings())
        monkeypatch.setattr(wf_router, "create_pool", AsyncMock(return_value=none_pool))

        run_none = await client.post(
            f"/api/v1/cases/{case_id}/runs?sync=false",
            headers={"Authorization": f"Bearer {tokens['cra']}"},
            json={},
        )
        assert run_none.status_code == 503, run_none.text

        # 4. Verify production assessment run enqueue succeeds with stable job_id assess:{run_id}
        fake_pool = AsyncMock()
        fake_pool.enqueue_job = AsyncMock(return_value=object())
        fake_pool.aclose = AsyncMock(return_value=None)
        monkeypatch.setattr(wf_router, "create_pool", AsyncMock(return_value=fake_pool))

        run_prod = await client.post(
            f"/api/v1/cases/{case_id}/runs?sync=false",
            headers={"Authorization": f"Bearer {tokens['cra']}"},
            json={},
        )
        assert run_prod.status_code == 201, run_prod.text
        prod_run_id = run_prod.json()["id"]
        fake_pool.enqueue_job.assert_awaited_once_with(
            "run_assessment_task",
            prod_run_id,
            _job_id=f"assess:{prod_run_id}",
        )


async def test_pii_vault_decrypt_failure_marks_doc_failed_without_overwriting_vault(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ctx = await setup_p1a_case()
    case_id = uuid.UUID(str(ctx["case_id"]))
    tenant_id = ctx["tenant_id"]
    tokens: dict[str, str] = ctx["tokens"]  # type: ignore[assignment]

    async with AsyncSessionLocal() as db:
        vault_before = (
            await db.execute(select(PiiVaultEntry).where(PiiVaultEntry.case_id == case_id))
        ).scalar_one()
        orig_ciphertext = vault_before.ciphertext_b64
        orig_nonce = vault_before.nonce_b64
        orig_count = vault_before.entity_count
        assert orig_count >= 1

    def _fail_decrypt(*args: object, **kwargs: object) -> dict[str, str]:
        raise InvalidTag("key mismatch")

    monkeypatch.setattr(pipeline, "decrypt_pii_mapping", _fail_decrypt)

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        second_txt = (
            "补充病历\n患者姓名：赵合成\n联系电话：13800138000\n2026-07-15 ALT: 25 U/L\n"
        ).encode()
        up2 = await client.post(
            f"/api/v1/cases/{case_id}/documents/upload?sync=true",
            headers={"Authorization": f"Bearer {tokens['crc']}"},
            files={"file": ("second_doc.txt", second_txt, "text/plain")},
        )
        assert up2.status_code == 201, up2.text
        doc2 = up2.json()
        assert doc2["parse_status"] == DocumentParseStatus.FAILED.value
        assert "解密失败" in doc2["error_message"]

    async with AsyncSessionLocal() as db:
        vault_after = (
            await db.execute(select(PiiVaultEntry).where(PiiVaultEntry.case_id == case_id))
        ).scalar_one()
        assert vault_after.ciphertext_b64 == orig_ciphertext
        assert vault_after.nonce_b64 == orig_nonce
        assert vault_after.entity_count == orig_count

        decrypted = decrypt_pii_mapping(
            vault_after.ciphertext_b64,
            vault_after.nonce_b64,
            tenant_id=tenant_id,  # type: ignore[arg-type]
            case_id=case_id,
        )
        assert "赵合成" in decrypted.values()


async def test_dispatch_parse_deduplicates_and_requeues_on_real_redis(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Real Redis check: dispatch_parse deduplicates parse:{doc_id} and retries clear stale keys."""

    class _ProdSettings:
        app_env = "production"
        redis_url = get_settings().redis_url

    monkeypatch.setattr(document_helpers, "get_settings", lambda: _ProdSettings())

    pool = await create_pool(RedisSettings.from_dsn(get_settings().redis_url))
    doc_id = uuid.uuid4()
    job_id = f"parse:{doc_id}"
    try:
        await document_helpers.dispatch_parse(doc_id, BackgroundTasks(), sync=False)
        await document_helpers.dispatch_parse(doc_id, BackgroundTasks(), sync=False)
        assert await pool.exists(f"arq:job:{job_id}") == 1

        await pool.delete(f"arq:job:{job_id}")
        await pool.zrem("arq:queue", job_id)
        await pool.set(f"arq:result:{job_id}", b"failed", ex=300)

        # Lingering result with no arq:job must NOT silently drop; it raises 503
        with pytest.raises(HTTPException) as exc_info:
            await document_helpers.dispatch_parse(doc_id, BackgroundTasks(), sync=False)
        assert exc_info.value.status_code == 503
        assert await pool.exists(f"arq:job:{job_id}") == 0

        await document_helpers.dispatch_parse(
            doc_id, BackgroundTasks(), sync=False, force_requeue=True
        )
        assert await pool.exists(f"arq:job:{job_id}") == 1
    finally:
        await pool.delete(
            f"arq:job:{job_id}",
            f"arq:result:{job_id}",
            f"arq:in-progress:{job_id}",
            f"arq:retry:{job_id}",
        )
        await pool.zrem("arq:queue", job_id)
        await pool.aclose()


async def test_concurrent_execute_assessment_run_and_zombie_exception_suppresses_sse(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Concurrent execute_assessment_run claims once; zombie error after reap emits no SSE."""
    ctx = await setup_p1a_case()
    case_id = uuid.UUID(str(ctx["case_id"]))
    tokens: dict[str, str] = ctx["tokens"]  # type: ignore[assignment]

    # Seed one completed run for criteria_version_id, then create a queued run for concurrent claim
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        r1 = await client.post(
            f"/api/v1/cases/{case_id}/runs?sync=true",
            headers={"Authorization": f"Bearer {tokens['cra']}"},
            json={},
        )
        assert r1.status_code == 201
        cv_id = uuid.UUID(r1.json()["criteria_version_id"])

    async with AsyncSessionLocal() as db:
        case = await db.get(ScreeningCase, case_id)
        assert case is not None
        queued_run = AssessmentRun(
            tenant_id=case.tenant_id,
            study_id=case.study_id,
            site_id=case.site_id,
            case_id=case.id,
            run_number=2,
            criteria_version_id=cv_id,
            criteria_version_label="V1.0",
            frozen_document_ids_jsonb=[str(ctx["baseline_doc_id"])],
            status=AssessmentRunStatus.QUEUED.value,
        )
        db.add(queued_run)
        await db.commit()
        queued_run_id = queued_run.id

    r_a, r_b = await asyncio.gather(
        execute_assessment_run(queued_run_id),
        execute_assessment_run(queued_run_id),
    )
    results = sorted([r_a, r_b])
    assert results[0] == "completed"
    assert results[1].startswith("skipped:")

    # Zombie worker raises after reaper failed the run -> must NOT emit run_failed or overwrite err
    async with AsyncSessionLocal() as db:
        case = await db.get(ScreeningCase, case_id)
        assert case is not None
        zombie_run = AssessmentRun(
            tenant_id=case.tenant_id,
            study_id=case.study_id,
            site_id=case.site_id,
            case_id=case.id,
            run_number=3,
            criteria_version_id=cv_id,
            criteria_version_label="V1.0",
            frozen_document_ids_jsonb=[str(ctx["baseline_doc_id"])],
            status=AssessmentRunStatus.QUEUED.value,
        )
        db.add(zombie_run)
        await db.commit()
        zombie_run_id = zombie_run.id

    published: list[tuple[str, dict[str, object]]] = []

    async def _capture_sse(_case_id: uuid.UUID, event: str, data: dict[str, object]) -> str:
        published.append((event, data))
        return "evt-1"

    async def _reap_then_crash(*args: object, **kwargs: object) -> object:
        async with AsyncSessionLocal() as db:
            row = await db.get(AssessmentRun, zombie_run_id)
            assert row is not None
            row.status = AssessmentRunStatus.FAILED.value
            row.error_message = "任务超时被系统回收，可重试"
            await db.commit()
        raise RuntimeError("late LLM error after reap")

    monkeypatch.setattr(orchestrator, "publish_case_event", _capture_sse)
    monkeypatch.setattr(orchestrator, "extract_clinical_facts", _reap_then_crash)

    zombie_res = await execute_assessment_run(zombie_run_id)
    assert zombie_res == "skipped:failed"
    assert not any(ev == "run_failed" for ev, _ in published)
    async with AsyncSessionLocal() as db:
        row = await db.get(AssessmentRun, zombie_run_id)
        assert row is not None
        assert row.error_message == "任务超时被系统回收，可重试"
