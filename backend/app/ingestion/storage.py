import asyncio
import base64
import hashlib
import logging
import os
import time
from dataclasses import dataclass
from datetime import datetime
from functools import lru_cache
from typing import Any
from urllib.parse import urlparse

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from app.core.config import get_settings

logger = logging.getLogger(__name__)

_VERIFY_STREAM_CHUNK_BYTES = 64 * 1024
_DELETE_RETRYABLE_CODES = frozenset(
    {"SlowDown", "InternalError", "ServiceUnavailable", "RequestTimeout"}
)
_DELETE_RETRY_DELAYS: tuple[float, ...] = (0.2, 0.5)


class StorageError(RuntimeError):
    """Raised when an S3/COS object storage operation fails."""


class StorageIntegrityError(StorageError):
    """Raised when an object's SHA-256 digest does not match the expected value."""

    def __init__(
        self,
        message: str,
        *,
        key: str = "",
        expected_sha256: str = "",
        actual_sha256: str = "",
    ) -> None:
        super().__init__(message)
        self.key = key
        self.expected_sha256 = expected_sha256
        self.actual_sha256 = actual_sha256


class StorageDeleteError(StorageError):
    """Raised when S3/COS DeleteObjects reports partial or total key deletion failures."""

    def __init__(
        self,
        message: str,
        *,
        failed_keys: list[dict[str, str]],
        deleted_count: int = 0,
    ) -> None:
        super().__init__(message)
        self.failed_keys = failed_keys
        self.deleted_count = deleted_count


@dataclass(slots=True)
class StorageObjectInfo:
    key: str
    size_bytes: int
    last_modified: datetime | None = None


def compute_sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _attach_delete_objects_md5(client: Any) -> None:
    """Ensure Content-MD5 header is set on S3 DeleteObjects (required by Tencent Cloud COS)."""

    def _add_md5(request: Any, **_: Any) -> None:
        body = request.body
        if isinstance(body, str):
            body = body.encode("utf-8")
        if body and "Content-MD5" not in request.headers:
            digest = base64.b64encode(hashlib.md5(body).digest()).decode("ascii")
            request.headers["Content-MD5"] = digest

    client.meta.events.register("before-sign.s3.DeleteObjects", _add_md5)


class S3StorageService:
    """Tencent Cloud COS (primary, virtual-hosted S3v4) & local S3-compatible storage wrapper."""

    def __init__(self) -> None:
        settings = get_settings()
        self.bucket = settings.resolved_storage_bucket
        self.is_tencent_cos = settings.use_tencent_cos
        self.addressing_style = settings.resolved_addressing_style
        endpoint_host = (urlparse(settings.resolved_storage_endpoint).hostname or "").lower()
        if endpoint_host in {"localhost", "127.0.0.1"}:
            existing_no_proxy = os.environ.get("NO_PROXY", "")
            hosts = {h.strip() for h in existing_no_proxy.split(",") if h.strip()}
            hosts.update({"localhost", "127.0.0.1"})
            os.environ["NO_PROXY"] = ",".join(sorted(hosts))
        cfg = Config(
            signature_version="s3v4",
            s3={"addressing_style": self.addressing_style},
            request_checksum_calculation="when_required",
            response_checksum_validation="when_required",
            connect_timeout=15,
            read_timeout=120,
            max_pool_connections=16,
            retries={"max_attempts": 3, "mode": "standard"},
        )
        self._internal: Any = boto3.client(
            "s3",
            endpoint_url=settings.resolved_storage_endpoint,
            region_name=settings.resolved_storage_region,
            aws_access_key_id=settings.resolved_storage_access_key,
            aws_secret_access_key=settings.resolved_storage_secret_key,
            config=cfg,
        )
        _attach_delete_objects_md5(self._internal)
        self._public: Any = boto3.client(
            "s3",
            endpoint_url=settings.resolved_storage_public_endpoint,
            region_name=settings.resolved_storage_region,
            aws_access_key_id=settings.resolved_storage_access_key,
            aws_secret_access_key=settings.resolved_storage_secret_key,
            config=cfg,
        )
        probe_timeout = max(1.0, float(settings.readiness_check_timeout_seconds))
        probe_cfg = Config(
            signature_version="s3v4",
            s3={"addressing_style": self.addressing_style},
            request_checksum_calculation="when_required",
            response_checksum_validation="when_required",
            connect_timeout=min(probe_timeout, 3.0),
            read_timeout=probe_timeout,
            retries={"max_attempts": 1},
        )
        self._probe: Any = boto3.client(
            "s3",
            endpoint_url=settings.resolved_storage_endpoint,
            region_name=settings.resolved_storage_region,
            aws_access_key_id=settings.resolved_storage_access_key,
            aws_secret_access_key=settings.resolved_storage_secret_key,
            config=probe_cfg,
        )
        self._bucket_checked = False

    def _should_verify(self, verify: bool | None) -> bool:
        if verify is not None:
            return verify
        return get_settings().storage_verify_checksum

    def _ensure_bucket_sync(self) -> None:
        if self._bucket_checked:
            return
        if self.is_tencent_cos:
            # Tencent COS buckets are pre-provisioned; CAM sub-accounts often lack CreateBucket
            self._bucket_checked = True
            return
        try:
            self._internal.head_bucket(Bucket=self.bucket)
        except ClientError:
            try:
                self._internal.create_bucket(Bucket=self.bucket)
            except ClientError as exc:
                code = exc.response.get("Error", {}).get("Code", "")
                if code not in {"BucketAlreadyOwnedByYou", "BucketAlreadyExists"}:
                    raise StorageError(f"初始化存储桶失败: {code}") from exc
        self._bucket_checked = True

    async def ensure_bucket(self) -> None:
        await asyncio.to_thread(self._ensure_bucket_sync)

    async def create_presigned_put(
        self,
        key: str,
        *,
        content_type: str = "application/octet-stream",
        expires_in: int = 600,
    ) -> str:
        await self.ensure_bucket()

        def _sign() -> str:
            return str(
                self._public.generate_presigned_url(
                    "put_object",
                    Params={
                        "Bucket": self.bucket,
                        "Key": key,
                        "ContentType": content_type,
                    },
                    ExpiresIn=expires_in,
                )
            )

        return await asyncio.to_thread(_sign)

    async def create_presigned_get(self, key: str, *, expires_in: int = 300) -> str:
        await self.ensure_bucket()

        def _sign() -> str:
            return str(
                self._public.generate_presigned_url(
                    "get_object",
                    Params={"Bucket": self.bucket, "Key": key},
                    ExpiresIn=expires_in,
                )
            )

        return await asyncio.to_thread(_sign)

    def _stream_object_sha256_sync(self, key: str) -> str:
        try:
            obj = self._internal.get_object(Bucket=self.bucket, Key=key)
            body = obj["Body"]
            hasher = hashlib.sha256()
            try:
                while True:
                    chunk = body.read(_VERIFY_STREAM_CHUNK_BYTES)
                    if not chunk:
                        break
                    hasher.update(chunk)
            finally:
                close_fn = getattr(body, "close", None)
                if callable(close_fn):
                    close_fn()
            return hasher.hexdigest()
        except ClientError as exc:
            code = exc.response.get("Error", {}).get("Code", "")
            raise StorageError(f"校验读取对象失败 ({code})") from exc
        except BotoCoreError as exc:
            raise StorageError(f"校验读取对象存储失败 ({type(exc).__name__}): {exc}") from exc

    async def verify_object_sha256(self, key: str, expected_sha256: str) -> str:
        """COS-compatible read-after-write SHA-256 verification via streaming get_object."""
        await self.ensure_bucket()
        expected = expected_sha256.strip().lower()
        actual = await asyncio.to_thread(self._stream_object_sha256_sync, key)
        if actual != expected:
            raise StorageIntegrityError(
                f"对象 SHA-256 校验不一致 (expected={expected[:12]}, actual={actual[:12]})",
                key=key,
                expected_sha256=expected,
                actual_sha256=actual,
            )
        return actual

    async def put_bytes(
        self,
        key: str,
        data: bytes,
        *,
        content_type: str = "application/octet-stream",
        expected_sha256: str | None = None,
        verify: bool | None = None,
    ) -> str:
        await self.ensure_bucket()
        actual_sha256 = compute_sha256(data)
        if expected_sha256:
            expected = expected_sha256.strip().lower()
            if actual_sha256 != expected:
                raise StorageIntegrityError(
                    f"上传数据 SHA-256 与预期不一致 (expected={expected[:12]}, "
                    f"actual={actual_sha256[:12]})",
                    key=key,
                    expected_sha256=expected,
                    actual_sha256=actual_sha256,
                )

        def _put() -> None:
            try:
                self._internal.put_object(
                    Bucket=self.bucket,
                    Key=key,
                    Body=data,
                    ContentType=content_type,
                )
            except (ClientError, BotoCoreError) as exc:
                raise StorageError(f"上传对象存储失败 ({type(exc).__name__}): {exc}") from exc

        await asyncio.to_thread(_put)
        if self._should_verify(verify):
            try:
                await self.verify_object_sha256(key, actual_sha256)
            except StorageError:
                try:
                    await self.delete_object(key)
                except StorageError:
                    logger.warning("Failed to clean up uploaded object after verify error: %s", key)
                raise
        return actual_sha256

    async def get_bytes(
        self,
        key: str,
        *,
        expected_sha256: str | None = None,
        verify: bool | None = None,
    ) -> bytes:
        await self.ensure_bucket()

        def _get() -> bytes:
            try:
                obj = self._internal.get_object(Bucket=self.bucket, Key=key)
                body = obj["Body"]
                try:
                    return bytes(body.read())
                finally:
                    close_fn = getattr(body, "close", None)
                    if callable(close_fn):
                        close_fn()
            except ClientError as exc:
                code = exc.response.get("Error", {}).get("Code", "")
                raise StorageError(f"读取对象失败 ({code})") from exc
            except BotoCoreError as exc:
                raise StorageError(f"读取对象存储失败 ({type(exc).__name__}): {exc}") from exc

        raw = await asyncio.to_thread(_get)
        if expected_sha256 and self._should_verify(verify):
            expected = expected_sha256.strip().lower()
            actual = compute_sha256(raw)
            if actual != expected:
                raise StorageIntegrityError(
                    f"读取对象 SHA-256 校验失败 (expected={expected[:12]}, actual={actual[:12]})",
                    key=key,
                    expected_sha256=expected,
                    actual_sha256=actual,
                )
        return raw

    async def copy_object(
        self,
        src_key: str,
        dst_key: str,
        *,
        expected_sha256: str | None = None,
        verify: bool | None = None,
    ) -> None:
        await self.ensure_bucket()

        def _copy() -> None:
            try:
                self._internal.copy_object(
                    Bucket=self.bucket,
                    CopySource={"Bucket": self.bucket, "Key": src_key},
                    Key=dst_key,
                )
            except (ClientError, BotoCoreError) as exc:
                raise StorageError(f"复制对象失败 ({type(exc).__name__}): {exc}") from exc

        await asyncio.to_thread(_copy)
        if expected_sha256 and self._should_verify(verify):
            try:
                await self.verify_object_sha256(dst_key, expected_sha256)
            except StorageError:
                try:
                    await self.delete_object(dst_key)
                except StorageError:
                    logger.warning("Failed to clean up target object after copy error: %s", dst_key)
                raise

    async def delete_object(self, key: str) -> None:
        await self.ensure_bucket()

        def _del() -> None:
            try:
                self._internal.delete_object(Bucket=self.bucket, Key=key)
            except (ClientError, BotoCoreError) as exc:
                raise StorageError(f"删除对象失败 ({type(exc).__name__}): {exc}") from exc

        await asyncio.to_thread(_del)

    async def list_objects(self, prefix: str) -> list[StorageObjectInfo]:
        await self.ensure_bucket()

        def _list() -> list[StorageObjectInfo]:
            items: list[StorageObjectInfo] = []
            try:
                paginator = self._internal.get_paginator("list_objects_v2")
                for page in paginator.paginate(Bucket=self.bucket, Prefix=prefix):
                    for item in page.get("Contents", []):
                        key = item.get("Key")
                        if isinstance(key, str):
                            size = int(item.get("Size") or 0)
                            last_mod = item.get("LastModified")
                            items.append(
                                StorageObjectInfo(
                                    key=key,
                                    size_bytes=size,
                                    last_modified=last_mod
                                    if isinstance(last_mod, datetime)
                                    else None,
                                )
                            )
            except (ClientError, BotoCoreError) as exc:
                raise StorageError(f"列举对象失败 ({type(exc).__name__}): {exc}") from exc
            return items

        return await asyncio.to_thread(_list)

    async def list_keys(self, prefix: str) -> list[str]:
        objects = await self.list_objects(prefix)
        return [obj.key for obj in objects]

    async def delete_objects(self, keys: list[str]) -> int:
        unique_keys = [k for k in dict.fromkeys(keys) if k]
        if not unique_keys:
            return 0
        await self.ensure_bucket()

        def _delete_chunk(chunk: list[str]) -> tuple[int, list[dict[str, str]]]:
            try:
                resp = self._internal.delete_objects(
                    Bucket=self.bucket,
                    Delete={"Objects": [{"Key": k} for k in chunk], "Quiet": True},
                )
            except (ClientError, BotoCoreError) as exc:
                raise StorageError(f"批量删除对象失败 ({type(exc).__name__}): {exc}") from exc

            raw_errors = resp.get("Errors", []) if isinstance(resp, dict) else []
            chunk_errors: list[dict[str, str]] = []
            for err in raw_errors:
                if isinstance(err, dict):
                    chunk_errors.append(
                        {
                            "key": str(err.get("Key", "")),
                            "code": str(err.get("Code", "")),
                            "message": str(err.get("Message", "")),
                        }
                    )
            return max(0, len(chunk) - len(chunk_errors)), chunk_errors

        def _batch_delete() -> int:
            deleted = 0
            all_errors: list[dict[str, str]] = []
            for i in range(0, len(unique_keys), 1000):
                chunk = unique_keys[i : i + 1000]
                chunk_deleted, chunk_errors = _delete_chunk(chunk)
                deleted += chunk_deleted

                for delay in _DELETE_RETRY_DELAYS:
                    retryable = [
                        e for e in chunk_errors if e["code"] in _DELETE_RETRYABLE_CODES and e["key"]
                    ]
                    if not retryable:
                        break
                    non_retryable = [e for e in chunk_errors if e not in retryable]
                    if delay > 0:
                        time.sleep(delay)
                    retry_keys = [e["key"] for e in retryable]
                    retry_deleted, retry_errors = _delete_chunk(retry_keys)
                    deleted += retry_deleted
                    chunk_errors = non_retryable + retry_errors

                if chunk_errors:
                    all_errors.extend(chunk_errors)

            if all_errors:
                sample = ", ".join(f"{e['key']}({e['code']})" for e in all_errors[:5])
                logger.error(
                    "S3 DeleteObjects reported %d error(s), deleted=%d: %s",
                    len(all_errors),
                    deleted,
                    sample,
                )
                raise StorageDeleteError(
                    f"对象存储批量删除存在 {len(all_errors)} 项失败: {sample}",
                    failed_keys=all_errors,
                    deleted_count=deleted,
                )
            return deleted

        return await asyncio.to_thread(_batch_delete)

    async def delete_prefix(self, prefix: str) -> int:
        keys = await self.list_keys(prefix)
        if not keys:
            return 0
        return await self.delete_objects(keys)

    def _probe_sync(self) -> None:
        if not self.bucket:
            raise StorageError("Storage bucket is not configured")
        client = getattr(self, "_probe", None) or self._internal
        try:
            client.head_bucket(Bucket=self.bucket)
            return
        except ClientError as exc:
            code = str(exc.response.get("Error", {}).get("Code", ""))
            if code in {"403", "AccessDenied"}:
                # Some COS CAM sub-accounts permit ListObjects without HeadBucket
                client.list_objects_v2(Bucket=self.bucket, MaxKeys=1)
                return
            raise

    async def check_connection(
        self,
        *,
        timeout_seconds: float | None = None,
    ) -> tuple[bool, str | None]:
        """Lightweight bounded-timeout object storage probe (never leaks credentials)."""
        settings = get_settings()
        eff_timeout = (
            timeout_seconds
            if timeout_seconds is not None
            else settings.readiness_check_timeout_seconds
        )
        try:
            await asyncio.wait_for(asyncio.to_thread(self._probe_sync), timeout=eff_timeout)
            return True, None
        except TimeoutError:
            logger.warning(
                "Object storage readiness check timed out",
                extra={"provider": "cos" if self.is_tencent_cos else "s3"},
            )
            return False, "TimeoutError"
        except ClientError as exc:
            code = str(exc.response.get("Error", {}).get("Code", "") or "Unknown")
            err_label = f"ClientError:{code}"
            logger.warning(
                "Object storage readiness check failed",
                extra={
                    "provider": "cos" if self.is_tencent_cos else "s3",
                    "error_type": err_label,
                },
            )
            return False, err_label
        except Exception as exc:
            err_label = type(exc).__name__
            logger.warning(
                "Object storage readiness check failed",
                extra={
                    "provider": "cos" if self.is_tencent_cos else "s3",
                    "error_type": err_label,
                },
            )
            return False, err_label


@lru_cache(maxsize=1)
def get_storage_service() -> S3StorageService:
    return S3StorageService()


async def check_storage_connection(
    *,
    timeout_seconds: float | None = None,
) -> tuple[bool, str | None]:
    return await get_storage_service().check_connection(timeout_seconds=timeout_seconds)
