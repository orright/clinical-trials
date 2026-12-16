import asyncio
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock

import pytest
from arq import create_pool
from arq.connections import RedisSettings
from cryptography.exceptions import InvalidTag
from fastapi import BackgroundTasks, HTTPException
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select, update

from app.cases import document_helpers
from app.cases.models import (
    CaseDocument,
    DocumentPage,
    DocumentParseStatus,
    PageQualityStatus,
    ScreeningCase,
)
from app.core.config import get_settings
from app.core.database import AsyncSessionLocal, engine
from app.ingestion import pipeline
from app.ingestion.storage import get_storage_service
from app.main import app
from app.privacy.models import PiiVaultEntry
from app.privacy.vault import decrypt_pii_mapping
from app.worker_recovery import mark_document_enqueue_failed
from tests.integration._p1a_helpers import setup_p1a_case


@pytest.fixture(autouse=True)
async def dispose_engine_per_test() -> AsyncIterator[None]:
    await engine.dispose()
    yield
    await engine.dispose()


async def test_document_ingestion_refreshes_updated_at_and_blocks_resurrection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Starting parse must refresh updated_at; stale/reaped failed docs must NOT be resurrected."""
    ctx = await setup_p1a_case()
    case_id = uuid.UUID(str(ctx["case_id"]))
    tenant_id = ctx["tenant_id"]

    storage = get_storage_service()
    doc_id = uuid.uuid4()
    verified_key = f"cases/{tenant_id}/{case_id}/{doc_id}/source.txt"
    sha = await storage.put_bytes(
        verified_key,
        "补充化验单\n2026-07-15 血尿酸：430 μmol/L\n".encode(),
        content_type="text/plain",
    )

    queued_at = datetime.now(UTC) - timedelta(minutes=25)
    async with AsyncSessionLocal() as db:
        case = await db.get(ScreeningCase, case_id)
        assert case is not None
        db.add(
            CaseDocument(
                id=doc_id,
                tenant_id=case.tenant_id,
                study_id=case.study_id,
                site_id=case.site_id,
                case_id=case.id,
                original_filename="queued_long_time.txt",
                mime_type="text/plain",
                detected_extension="txt",
                file_size_bytes=64,
                sha256_hash=sha,
                quarantine_key=f"quarantine/{case.tenant_id}/{case.id}/{doc_id}/u.txt",
                storage_key=verified_key,
                parse_status=DocumentParseStatus.PARSING.value,
            )
        )
        await db.flush()
        await db.execute(
            update(CaseDocument).where(CaseDocument.id == doc_id).values(updated_at=queued_at)
        )
        await db.commit()

    observed_updated_at: list[datetime] = []
    orig_get_bytes = storage.get_bytes

    async def _spy_get_bytes(key: str, **kwargs: object) -> bytes:
        async with AsyncSessionLocal() as check_db:
            row = await check_db.get(CaseDocument, doc_id)
            assert row is not None
            observed_updated_at.append(row.updated_at)
        return await orig_get_bytes(key, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(storage, "get_bytes", _spy_get_bytes)
    res = await pipeline.process_document_ingestion(doc_id)
    assert res == "parsed"
    assert observed_updated_at, "Expected storage.get_bytes to be called"
    assert observed_updated_at[0] > queued_at + timedelta(minutes=20)

    # A failed (reaped) document MUST NOT be resurrected by a leftover queued task
    published: list[tuple[str, dict[str, object]]] = []

    async def _capture_sse(_case_id: uuid.UUID, event: str, data: dict[str, object]) -> str:
        published.append((event, data))
        return "evt-1"

    monkeypatch.setattr(pipeline, "publish_case_event", _capture_sse)
    async with AsyncSessionLocal() as db:
        row = await db.get(CaseDocument, doc_id)
        assert row is not None
        row.parse_status = DocumentParseStatus.FAILED.value
        row.error_message = "任务超时被系统回收，可重试"
        await db.commit()

    res_failed = await pipeline.process_document_ingestion(doc_id)
    assert res_failed == "skipped:failed"
    assert published == []
    async with AsyncSessionLocal() as db:
        row = await db.get(CaseDocument, doc_id)
        assert row is not None
        assert row.parse_status == DocumentParseStatus.FAILED.value


async def test_zombie_document_worker_does_not_overwrite_reaped_or_retried_state(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Zombie worker completing or raising after reap/retry must skip DB write and SSE."""
    ctx = await setup_p1a_case()
    case_id = uuid.UUID(str(ctx["case_id"]))
    tenant_id = ctx["tenant_id"]

    storage = get_storage_service()
    doc_ok_id = uuid.uuid4()
    doc_err_id = uuid.uuid4()
    key_ok = f"cases/{tenant_id}/{case_id}/{doc_ok_id}/source.txt"
    key_err = f"cases/{tenant_id}/{case_id}/{doc_err_id}/source.txt"
    sha_ok = await storage.put_bytes(
        key_ok, "检验单A\n2026-07-15 ALT 20 U/L\n".encode(), content_type="text/plain"
    )
    sha_err = await storage.put_bytes(
        key_err, "检验单B\n2026-07-15 ALT 22 U/L\n".encode(), content_type="text/plain"
    )

    async with AsyncSessionLocal() as db:
        case = await db.get(ScreeningCase, case_id)
        assert case is not None
        for did, fname, skey, ssha in [
            (doc_ok_id, "zombie_ok.txt", key_ok, sha_ok),
            (doc_err_id, "zombie_err.txt", key_err, sha_err),
        ]:
            db.add(
                CaseDocument(
                    id=did,
                    tenant_id=case.tenant_id,
                    study_id=case.study_id,
                    site_id=case.site_id,
                    case_id=case.id,
                    original_filename=fname,
                    mime_type="text/plain",
                    detected_extension="txt",
                    file_size_bytes=64,
                    sha256_hash=ssha,
                    quarantine_key=f"quarantine/{case.tenant_id}/{case.id}/{did}/u.txt",
                    storage_key=skey,
                    parse_status=DocumentParseStatus.PARSING.value,
                )
            )
        await db.commit()

    published: list[tuple[str, dict[str, object]]] = []

    async def _capture_sse(_case_id: uuid.UUID, event: str, data: dict[str, object]) -> str:
        published.append((event, data))
        return "evt-1"

    monkeypatch.setattr(pipeline, "publish_case_event", _capture_sse)
    orig_get_bytes = storage.get_bytes

    async def _simulate_reap_mid_flight(key: str, **kwargs: object) -> bytes:
        data = await orig_get_bytes(key, **kwargs)  # type: ignore[arg-type]
        if key == key_ok:
            # Mid-flight: reaper marks failed and a new retry starts with a newer updated_at
            async with AsyncSessionLocal() as db:
                row = await db.get(CaseDocument, doc_ok_id)
                assert row is not None
                row.parse_status = DocumentParseStatus.PARSING.value
                row.updated_at = row.updated_at + timedelta(seconds=5)
                await db.commit()
            return data
        if key == key_err:
            # Mid-flight: another retry already completed to PARSED, then zombie throws!
            async with AsyncSessionLocal() as db:
                row = await db.get(CaseDocument, doc_err_id)
                assert row is not None
                row.parse_status = DocumentParseStatus.PARSED.value
                row.updated_at = row.updated_at + timedelta(seconds=5)
                await db.commit()
            raise RuntimeError("zombie OCR timeout")
        return data

    monkeypatch.setattr(storage, "get_bytes", _simulate_reap_mid_flight)

    # 1. Zombie finishes parsing after retry took over -> skip commit and document_parsed SSE
    res_ok = await pipeline.process_document_ingestion(doc_ok_id)
    assert res_ok == "skipped:parsing"
    assert not any(ev == "document_parsed" for ev, _ in published)
    async with AsyncSessionLocal() as db:
        row_ok = await db.get(CaseDocument, doc_ok_id)
        assert row_ok is not None
        assert row_ok.parse_status == DocumentParseStatus.PARSING.value

    # 2. Zombie raises after retry already PARSED -> skip FAILED overwrite and document_failed SSE
    published.clear()
    res_err = await pipeline.process_document_ingestion(doc_err_id)
    assert res_err == "skipped:parsed"
    assert not any(ev == "document_failed" for ev, _ in published)
    async with AsyncSessionLocal() as db:
        row_err = await db.get(CaseDocument, doc_err_id)
        assert row_err is not None
        assert row_err.parse_status == DocumentParseStatus.PARSED.value


async def test_concurrent_retry_allows_strictly_one_and_compensation_guards_updated_at() -> None:
    """Concurrent /retry serializes via FOR UPDATE; stale compensation must not clobber."""
    ctx = await setup_p1a_case()
    case_id = uuid.UUID(str(ctx["case_id"]))
    doc_id = uuid.UUID(str(ctx["baseline_doc_id"]))
    tokens: dict[str, str] = ctx["tokens"]  # type: ignore[assignment]

    async with AsyncSessionLocal() as db:
        doc = await db.get(CaseDocument, doc_id)
        assert doc is not None
        doc.parse_status = DocumentParseStatus.FAILED.value
        doc.error_message = "timeout"
        await db.commit()

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:

        async def _retry() -> int:
            r = await client.post(
                f"/api/v1/cases/{case_id}/documents/{doc_id}/retry?sync=false",
                headers={"Authorization": f"Bearer {tokens['crc']}"},
            )
            return r.status_code

        statuses = await asyncio.gather(_retry(), _retry(), _retry())
        assert statuses.count(200) == 1
        assert statuses.count(409) == 2

    # Stale expected_updated_at compensation MUST NOT clobber a newer parsing attempt
    async with AsyncSessionLocal() as db:
        doc = await db.get(CaseDocument, doc_id)
        assert doc is not None
        doc.parse_status = DocumentParseStatus.PARSING.value
        current_ts = datetime.now(UTC) + timedelta(seconds=10)
        doc.updated_at = current_ts
        await db.commit()

    stale_ts = current_ts - timedelta(seconds=5)
    await mark_document_enqueue_failed(
        doc_id, ConnectionError("late timeout"), expected_updated_at=stale_ts
    )
    async with AsyncSessionLocal() as db:
        doc = await db.get(CaseDocument, doc_id)
        assert doc is not None
        assert doc.parse_status == DocumentParseStatus.PARSING.value

    # Matching expected_updated_at DOES compensate back to FAILED
    await mark_document_enqueue_failed(
        doc_id, ConnectionError("real failure"), expected_updated_at=current_ts
    )
    async with AsyncSessionLocal() as db:
        doc = await db.get(CaseDocument, doc_id)
        assert doc is not None
        assert doc.parse_status == DocumentParseStatus.FAILED.value


async def test_force_requeue_preserves_in_progress_and_none_enqueue_compensates(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """force_requeue preserves arq:in-progress; enqueue_job returning None compensates + 503."""
    ctx = await setup_p1a_case()
    doc_id = uuid.UUID(str(ctx["baseline_doc_id"]))

    class _ProdSettings:
        app_env = "production"
        redis_url = get_settings().redis_url

    monkeypatch.setattr(document_helpers, "get_settings", lambda: _ProdSettings())

    pool = await create_pool(RedisSettings.from_dsn(get_settings().redis_url))
    job_id = f"parse:{doc_id}"
    try:
        # 1. Set stale result and active arq:in-progress lock -> force_requeue preserves in-progress
        await pool.set(f"arq:result:{job_id}", b"failed", ex=300)
        await pool.set(f"arq:in-progress:{job_id}", b"1", ex=300)

        await document_helpers.dispatch_parse(
            doc_id, BackgroundTasks(), sync=False, force_requeue=True
        )
        assert await pool.exists(f"arq:in-progress:{job_id}") == 1
        assert await pool.exists(f"arq:job:{job_id}") == 1

        # 2. If enqueue_job returns None (WatchError / zombie race), compensate & raise 503
        async with AsyncSessionLocal() as db:
            doc = await db.get(CaseDocument, doc_id)
            assert doc is not None
            expected_ts = datetime.now(UTC) + timedelta(seconds=1)
            doc.parse_status = DocumentParseStatus.PARSING.value
            doc.updated_at = expected_ts
            await db.commit()

        fake_pool = AsyncMock()
        fake_pipe = MagicMock()
        fake_pipe.__aenter__ = AsyncMock(return_value=fake_pipe)
        fake_pipe.__aexit__ = AsyncMock(return_value=None)
        fake_pipe.execute = AsyncMock(return_value=[1, 1])
        fake_pool.pipeline = lambda transaction=True: fake_pipe
        fake_pool.enqueue_job = AsyncMock(return_value=None)
        fake_pool.exists = AsyncMock(return_value=0)
        fake_pool.aclose = AsyncMock(return_value=None)
        monkeypatch.setattr(document_helpers, "create_pool", AsyncMock(return_value=fake_pool))

        with pytest.raises(HTTPException) as exc_info:
            await document_helpers.dispatch_parse(
                doc_id,
                BackgroundTasks(),
                sync=False,
                force_requeue=True,
                expected_updated_at=expected_ts,
            )
        assert exc_info.value.status_code == 503

        async with AsyncSessionLocal() as db:
            doc = await db.get(CaseDocument, doc_id)
            assert doc is not None
            assert doc.parse_status == DocumentParseStatus.FAILED.value
    finally:
        await pool.delete(
            f"arq:job:{job_id}",
            f"arq:result:{job_id}",
            f"arq:in-progress:{job_id}",
            f"arq:retry:{job_id}",
        )
        await pool.zrem("arq:queue", job_id)
        await pool.aclose()


async def test_restore_filtered_page_vault_decrypt_failure_rolls_back(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """restore_filtered_page must abort and preserve PiiVaultEntry if decryption fails."""
    ctx = await setup_p1a_case()
    case_id = uuid.UUID(str(ctx["case_id"]))
    tenant_id = ctx["tenant_id"]
    doc_id = uuid.UUID(str(ctx["baseline_doc_id"]))
    tokens: dict[str, str] = ctx["tokens"]  # type: ignore[assignment]

    # Add a filtered page to the existing baseline document
    async with AsyncSessionLocal() as db:
        vault_before = (
            await db.execute(select(PiiVaultEntry).where(PiiVaultEntry.case_id == case_id))
        ).scalar_one()
        orig_ct = vault_before.ciphertext_b64
        orig_nonce = vault_before.nonce_b64
        orig_count = vault_before.entity_count

        db.add(
            DocumentPage(
                document_id=doc_id,
                case_id=case_id,
                page_number=2,
                quality_status=PageQualityStatus.LOW_QUALITY.value,
                restored_by_human=False,
                raw_text="补充页 患者姓名：赵合成 ALT: 28 U/L",
                redacted_text="",
            )
        )
        await db.commit()

    def _fail_decrypt(*args: object, **kwargs: object) -> dict[str, str]:
        raise InvalidTag("key mismatch")

    monkeypatch.setattr(pipeline, "decrypt_pii_mapping", _fail_decrypt)

    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.post(
            f"/api/v1/cases/{case_id}/documents/{doc_id}/pages/2/restore",
            headers={"Authorization": f"Bearer {tokens['crc']}"},
        )
        assert resp.status_code == 500

    async with AsyncSessionLocal() as db:
        page2 = (
            await db.execute(
                select(DocumentPage).where(
                    DocumentPage.document_id == doc_id,
                    DocumentPage.page_number == 2,
                )
            )
        ).scalar_one()
        assert page2.restored_by_human is False

        vault_after = (
            await db.execute(select(PiiVaultEntry).where(PiiVaultEntry.case_id == case_id))
        ).scalar_one()
        assert vault_after.ciphertext_b64 == orig_ct
        assert vault_after.nonce_b64 == orig_nonce
        assert vault_after.entity_count == orig_count
        decrypted = decrypt_pii_mapping(
            vault_after.ciphertext_b64,
            vault_after.nonce_b64,
            tenant_id=tenant_id,  # type: ignore[arg-type]
            case_id=case_id,
        )
        assert "赵合成" in decrypted.values()


async def test_force_requeue_generation_job_id_survives_old_worker_finish_job(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Old worker finish_job for parse:{doc_id} must NOT wipe a newly retried generation job."""
    from arq.worker import create_worker

    from app.worker import WorkerSettings

    class _ProdSettings:
        app_env = "production"
        redis_url = get_settings().redis_url

    monkeypatch.setattr(document_helpers, "get_settings", lambda: _ProdSettings())

    pool = await create_pool(RedisSettings.from_dsn(get_settings().redis_url))
    doc_id = uuid.uuid4()
    old_job_id = f"parse:{doc_id}"
    retry_ts = datetime.now(UTC)
    retry_job_id = f"parse:{doc_id}:{int(retry_ts.timestamp() * 1_000_000)}"
    try:
        # 1. Worker 1 has claimed old_job_id and holds arq:in-progress
        await document_helpers.dispatch_parse(doc_id, BackgroundTasks(), sync=False)
        await pool.set(f"arq:in-progress:{old_job_id}", b"1", ex=300)

        # 2. User cancels + retries immediately with a new expected_updated_at generation
        await document_helpers.dispatch_parse(
            doc_id,
            BackgroundTasks(),
            sync=False,
            force_requeue=True,
            expected_updated_at=retry_ts,
        )
        assert await pool.exists(f"arq:job:{retry_job_id}") == 1
        assert await pool.zscore("arq:queue", retry_job_id) is not None

        # 3. Worker 1 exits and runs real ARQ Worker.finish_job on old_job_id
        worker = create_worker(dict(WorkerSettings.__dict__), handle_signals=False, redis_pool=pool)
        await worker.finish_job(
            old_job_id,
            finish=True,
            result_data=b"skipped:parsing",
            result_timeout_s=3600,
            keep_result_forever=False,
            incr_score=None,
            keep_in_progress=None,
        )

        # 4. Retry generation job MUST remain intact in Redis & arq:queue for Worker 2
        assert await pool.exists(f"arq:job:{retry_job_id}") == 1
        assert await pool.zscore("arq:queue", retry_job_id) is not None
    finally:
        for jid in (old_job_id, retry_job_id):
            await pool.delete(
                f"arq:job:{jid}",
                f"arq:result:{jid}",
                f"arq:in-progress:{jid}",
                f"arq:retry:{jid}",
            )
            await pool.zrem("arq:queue", jid)
        await pool.aclose()
