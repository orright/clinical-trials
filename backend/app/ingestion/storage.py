import asyncio
import base64
import hashlib
import os
from functools import lru_cache
from typing import Any
from urllib.parse import urlparse

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from app.core.config import get_settings


class StorageError(RuntimeError):
    """Raised when an S3/COS object storage operation fails."""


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
        self._bucket_checked = False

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

    async def put_bytes(
        self,
        key: str,
        data: bytes,
        *,
        content_type: str = "application/octet-stream",
    ) -> None:
        await self.ensure_bucket()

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

    async def get_bytes(self, key: str) -> bytes:
        await self.ensure_bucket()

        def _get() -> bytes:
            try:
                obj = self._internal.get_object(Bucket=self.bucket, Key=key)
                return bytes(obj["Body"].read())
            except ClientError as exc:
                code = exc.response.get("Error", {}).get("Code", "")
                raise StorageError(f"读取对象失败 ({code})") from exc
            except BotoCoreError as exc:
                raise StorageError(f"读取对象存储失败 ({type(exc).__name__}): {exc}") from exc

        return await asyncio.to_thread(_get)

    async def copy_object(self, src_key: str, dst_key: str) -> None:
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

    async def delete_object(self, key: str) -> None:
        await self.ensure_bucket()

        def _del() -> None:
            try:
                self._internal.delete_object(Bucket=self.bucket, Key=key)
            except (ClientError, BotoCoreError) as exc:
                raise StorageError(f"删除对象失败 ({type(exc).__name__}): {exc}") from exc

        await asyncio.to_thread(_del)

    async def list_keys(self, prefix: str) -> list[str]:
        await self.ensure_bucket()

        def _list() -> list[str]:
            keys: list[str] = []
            paginator = self._internal.get_paginator("list_objects_v2")
            for page in paginator.paginate(Bucket=self.bucket, Prefix=prefix):
                for item in page.get("Contents", []):
                    key = item.get("Key")
                    if isinstance(key, str):
                        keys.append(key)
            return keys

        return await asyncio.to_thread(_list)

    async def delete_prefix(self, prefix: str) -> int:
        keys = await self.list_keys(prefix)
        if not keys:
            return 0

        def _batch_delete() -> int:
            deleted = 0
            for i in range(0, len(keys), 1000):
                chunk = keys[i : i + 1000]
                self._internal.delete_objects(
                    Bucket=self.bucket,
                    Delete={"Objects": [{"Key": k} for k in chunk], "Quiet": True},
                )
                deleted += len(chunk)
            return deleted

        return await asyncio.to_thread(_batch_delete)


@lru_cache(maxsize=1)
def get_storage_service() -> S3StorageService:
    return S3StorageService()
