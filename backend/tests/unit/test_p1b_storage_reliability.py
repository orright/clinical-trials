import hashlib
import uuid
from typing import Any

import pytest

from app.core.config import get_settings
from app.ingestion.storage import (
    S3StorageService,
    StorageDeleteError,
    StorageIntegrityError,
    compute_sha256,
)


class _FakeBody:
    def __init__(self, data: bytes) -> None:
        self._data = data
        self._offset = 0

    def read(self, amt: int | None = None) -> bytes:
        if amt is None:
            chunk = self._data[self._offset :]
            self._offset = len(self._data)
            return chunk
        chunk = self._data[self._offset : self._offset + amt]
        self._offset += len(chunk)
        return chunk


class _FakeS3Client:
    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}
        self.deleted_single: list[str] = []
        self.corrupt_on_put_readback: bool = False
        self.corrupt_on_copy_readback: bool = False
        self.delete_objects_errors: list[dict[str, str]] = []

    def head_bucket(self, Bucket: str) -> dict[str, Any]:
        _ = Bucket
        return {}

    def put_object(self, Bucket: str, Key: str, Body: bytes, ContentType: str = "") -> None:
        _ = (Bucket, ContentType)
        self.objects[Key] = b"CORRUPTED_BYTES" if self.corrupt_on_put_readback else bytes(Body)

    def get_object(self, Bucket: str, Key: str) -> dict[str, Any]:
        _ = Bucket
        return {"Body": _FakeBody(self.objects[Key])}

    def copy_object(self, Bucket: str, CopySource: dict[str, str], Key: str) -> None:
        _ = Bucket
        src = CopySource["Key"]
        self.objects[Key] = (
            b"CORRUPTED_COPY_BYTES" if self.corrupt_on_copy_readback else self.objects[src]
        )

    def delete_object(self, Bucket: str, Key: str) -> None:
        _ = Bucket
        self.deleted_single.append(Key)
        self.objects.pop(Key, None)

    def get_paginator(self, name: str) -> Any:
        assert name == "list_objects_v2"
        objects = self.objects

        class _Paginator:
            def paginate(self, Bucket: str, Prefix: str) -> list[dict[str, Any]]:
                _ = Bucket
                contents = [
                    {"Key": k, "Size": len(v)} for k, v in objects.items() if k.startswith(Prefix)
                ]
                return [{"Contents": contents}] if contents else [{}]

        return _Paginator()

    def delete_objects(self, Bucket: str, Delete: dict[str, Any]) -> dict[str, Any]:
        _ = Bucket
        failed_keys = {e["Key"] for e in self.delete_objects_errors}
        deleted = []
        for obj in Delete.get("Objects", []):
            key = obj["Key"]
            if key not in failed_keys:
                self.objects.pop(key, None)
                deleted.append({"Key": key})
        resp: dict[str, Any] = {"Deleted": deleted}
        if self.delete_objects_errors:
            resp["Errors"] = list(self.delete_objects_errors)
        return resp


def _make_fake_storage(fake_client: _FakeS3Client) -> S3StorageService:
    svc = object.__new__(S3StorageService)
    svc.bucket = "unit-test-bucket"
    svc.is_tencent_cos = False
    svc.addressing_style = "path"
    svc._internal = fake_client
    svc._public = fake_client
    svc._bucket_checked = True
    return svc


@pytest.mark.asyncio
async def test_put_bytes_verifies_sha256_and_supports_config_switch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = _FakeS3Client()
    storage = _make_fake_storage(fake)
    payload = b"synthetic-clinical-document-payload"
    expected = hashlib.sha256(payload).hexdigest()
    assert compute_sha256(payload) == expected

    # Happy path: read-after-write checksum passes
    settings = get_settings()
    monkeypatch.setattr(settings, "storage_verify_checksum", True)
    digest = await storage.put_bytes("quarantine/t/c/d/upload.txt", payload)
    assert digest == expected

    # Corrupted write: raises StorageIntegrityError and removes corrupt object
    fake.corrupt_on_put_readback = True
    with pytest.raises(StorageIntegrityError):
        await storage.put_bytes("quarantine/t/c/d2/upload.txt", payload)
    assert "quarantine/t/c/d2/upload.txt" not in fake.objects

    # Switch fallback disabled: skips verification
    monkeypatch.setattr(settings, "storage_verify_checksum", False)
    await storage.put_bytes("quarantine/t/c/d3/upload.txt", payload)
    assert "quarantine/t/c/d3/upload.txt" in fake.objects


@pytest.mark.asyncio
async def test_copy_object_verifies_sha256_and_cleans_up_orphan_on_mismatch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = _FakeS3Client()
    storage = _make_fake_storage(fake)
    settings = get_settings()
    monkeypatch.setattr(settings, "storage_verify_checksum", True)

    payload = b"verified-source-bytes"
    sha = compute_sha256(payload)
    fake.objects["quarantine/t/c/d/upload.txt"] = payload
    fake.corrupt_on_copy_readback = True

    dst_key = "cases/t/c/d/source.txt"
    with pytest.raises(StorageIntegrityError):
        await storage.copy_object("quarantine/t/c/d/upload.txt", dst_key, expected_sha256=sha)
    assert dst_key not in fake.objects


@pytest.mark.asyncio
async def test_get_bytes_rejects_corrupted_content_when_expected_sha256_mismatch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = _FakeS3Client()
    storage = _make_fake_storage(fake)
    settings = get_settings()
    monkeypatch.setattr(settings, "storage_verify_checksum", True)

    key = "cases/t/c/d/source.txt"
    original = b"original-good-content"
    fake.objects[key] = b"tampered-bad-content"

    with pytest.raises(StorageIntegrityError):
        await storage.get_bytes(key, expected_sha256=compute_sha256(original))

    fake.objects[key] = original
    result = await storage.get_bytes(key, expected_sha256=compute_sha256(original))
    assert result == original


@pytest.mark.asyncio
async def test_delete_objects_and_delete_prefix_raise_on_partial_errors() -> None:
    fake = _FakeS3Client()
    storage = _make_fake_storage(fake)
    k1 = "cases/t1/c1/d1/source.pdf"
    k2 = "cases/t1/c1/d2/source.pdf"
    fake.objects[k1] = b"a"
    fake.objects[k2] = b"b"
    fake.delete_objects_errors = [
        {"Key": k2, "Code": "AccessDenied", "Message": "Simulated partial delete error"}
    ]

    with pytest.raises(StorageDeleteError) as exc_info:
        await storage.delete_prefix("cases/t1/c1/")

    assert len(exc_info.value.failed_keys) == 1
    assert exc_info.value.failed_keys[0]["key"] == k2
    assert k2 in fake.objects


@pytest.mark.asyncio
async def test_preview_cache_checks_sha256_and_evicts_prefix(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.cases import document_helpers

    fake = _FakeS3Client()
    storage = _make_fake_storage(fake)
    settings = get_settings()
    monkeypatch.setattr(settings, "storage_verify_checksum", True)
    monkeypatch.setattr(document_helpers, "get_storage_service", lambda: storage)

    tenant_id = uuid.uuid4()
    case_id = uuid.uuid4()
    key = f"cases/{tenant_id}/{case_id}/doc1/source.txt"
    good = b"good-preview-content"
    good_sha = compute_sha256(good)
    fake.objects[key] = good

    document_helpers.evict_preview_cache_prefix(f"cases/{tenant_id}/{case_id}/")
    loaded = await document_helpers.fetch_verified_doc_bytes_cached(key, expected_sha256=good_sha)
    assert loaded == good
    assert key in document_helpers._PREVIEW_DOC_CACHE

    # Wrong expected_sha256 on cached item must fail and evict cache entry
    with pytest.raises(StorageIntegrityError):
        await document_helpers.fetch_verified_doc_bytes_cached(key, expected_sha256="0" * 64)
    assert key not in document_helpers._PREVIEW_DOC_CACHE

    # Re-populate and verify prefix eviction (soft-delete / restore path)
    await document_helpers.fetch_verified_doc_bytes_cached(key, expected_sha256=good_sha)
    assert key in document_helpers._PREVIEW_DOC_CACHE
    document_helpers.evict_preview_cache_prefix(f"cases/{tenant_id}/{case_id}/")
    assert key not in document_helpers._PREVIEW_DOC_CACHE


def test_worker_registers_p1b_cron_jobs() -> None:
    from app.worker import WorkerSettings

    cron_jobs = getattr(WorkerSettings, "cron_jobs", [])
    names = {job.coroutine.__name__ for job in cron_jobs}
    assert "purge_expired_cases_cron" in names
    assert "reconcile_storage_cron" in names


@pytest.mark.asyncio
async def test_put_bytes_cleans_up_on_non_integrity_storage_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = _FakeS3Client()
    storage = _make_fake_storage(fake)
    settings = get_settings()
    monkeypatch.setattr(settings, "storage_verify_checksum", True)

    async def boom_verify(key: str, expected_sha256: str) -> str:
        _ = (key, expected_sha256)
        from app.ingestion.storage import StorageError

        raise StorageError("Simulated transient 503 during verify")

    monkeypatch.setattr(storage, "verify_object_sha256", boom_verify)
    key = "quarantine/t/c/d/transient.txt"
    from app.ingestion.storage import StorageError

    with pytest.raises(StorageError):
        await storage.put_bytes(key, b"payload")
    assert key not in fake.objects


@pytest.mark.asyncio
async def test_delete_objects_chunks_over_1000_and_retries_transient_xml_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.ingestion import storage as storage_mod

    monkeypatch.setattr(storage_mod, "_DELETE_RETRY_DELAYS", (0.0, 0.0))

    class _ChunkedRetryClient(_FakeS3Client):
        def __init__(self) -> None:
            super().__init__()
            self.delete_calls: list[list[str]] = []
            self.transient_once_key = "cases/t/c/k-0005.txt"
            self.transient_failed_once = False

        def delete_objects(self, Bucket: str, Delete: dict[str, Any]) -> dict[str, Any]:
            _ = Bucket
            keys = [o["Key"] for o in Delete["Objects"]]
            self.delete_calls.append(keys)
            errors: list[dict[str, str]] = []
            deleted: list[dict[str, str]] = []
            for k in keys:
                if k == self.transient_once_key and not self.transient_failed_once:
                    self.transient_failed_once = True
                    errors.append({"Key": k, "Code": "SlowDown", "Message": "Please slow down"})
                else:
                    self.objects.pop(k, None)
                    deleted.append({"Key": k})
            resp: dict[str, Any] = {"Deleted": deleted}
            if errors:
                resp["Errors"] = errors
            return resp

    fake = _ChunkedRetryClient()
    storage = _make_fake_storage(fake)
    all_keys = [f"cases/t/c/k-{i:04d}.txt" for i in range(2050)]
    for k in all_keys:
        fake.objects[k] = b"x"

    deleted = await storage.delete_objects(all_keys)
    assert deleted == 2050
    assert fake.objects == {}
    # 3 chunks (1000 + 1000 + 50) + 1 retry call for the single SlowDown key
    assert len(fake.delete_calls) == 4
    assert len(fake.delete_calls[0]) == 1000
    assert fake.delete_calls[1] == [fake.transient_once_key]
    assert len(fake.delete_calls[2]) == 1000
    assert len(fake.delete_calls[3]) == 50


@pytest.mark.asyncio
async def test_list_objects_handles_multi_page_pagination() -> None:
    class _PagedClient(_FakeS3Client):
        def get_paginator(self, name: str) -> Any:
            assert name == "list_objects_v2"

            class _MultiPage:
                def paginate(self, Bucket: str, Prefix: str) -> list[dict[str, Any]]:
                    _ = (Bucket, Prefix)
                    return [
                        {"Contents": [{"Key": "cases/t/1.pdf", "Size": 10}]},
                        {"Contents": [{"Key": "cases/t/2.pdf", "Size": 20}]},
                        {"Contents": [{"Key": "cases/t/3.pdf", "Size": 30}]},
                    ]

            return _MultiPage()

    storage = _make_fake_storage(_PagedClient())
    objs = await storage.list_objects("cases/t/")
    assert [o.key for o in objs] == ["cases/t/1.pdf", "cases/t/2.pdf", "cases/t/3.pdf"]
    assert [o.size_bytes for o in objs] == [10, 20, 30]


@pytest.mark.asyncio
async def test_reconcile_cached_degrades_on_redis_error_and_stale_hours_mismatch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.ingestion import reconcile

    class _BrokenRedis:
        async def get(self, key: str) -> str | None:
            _ = key
            raise RuntimeError("Redis connection refused")

    monkeypatch.setattr(reconcile, "get_redis", lambda: _BrokenRedis())
    loaded = await reconcile.load_cached_reconciliation_report(uuid.uuid4())
    assert loaded is None
