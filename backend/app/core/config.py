from functools import lru_cache
from typing import Literal

from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file="../.env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_env: Literal["development", "test", "staging", "production"] = "development"
    app_name: str = "CRA-ssistant"
    api_prefix: str = "/api/v1"
    cors_origins: str = "http://localhost:3000"

    jwt_secret_key: str = "dev-only-change-me-32-chars-minimum-secret"
    jwt_access_token_expire_minutes: int = 30
    jwt_refresh_token_expire_days: int = 7
    pii_encryption_key: str = "dev-only-replace-with-32-byte-base64-key"

    database_url: str = (
        "postgresql+asyncpg://crassistant:crassistant_dev_pw@localhost:5432/crassistant"
    )
    # Optional direct (non-pooled) Neon Postgres URL used by Alembic migrations.
    # Falls back to DATABASE_URL when unset.
    database_url_unpooled: str = ""
    redis_url: str = "redis://localhost:6379/0"

    storage_provider: Literal["cos", "s3"] = "cos"
    # Tencent Cloud COS (Primary production storage; S3v4 virtual-hosted style)
    cos_region: str = "ap-nanjing"
    cos_bucket: str = ""
    cos_secret_id: str = ""
    cos_secret_key: str = ""
    cos_endpoint_url: str = ""
    cos_public_endpoint_url: str = ""

    # Local dev / test fallback S3-compatible storage (RustFS / MinIO)
    s3_endpoint_url: str = "http://localhost:9000"
    s3_public_endpoint_url: str = "http://localhost:9000"
    s3_region: str = "ap-nanjing"
    s3_bucket: str = "crassistant-files"
    s3_access_key_id: str = "minioadmin"
    s3_secret_access_key: str = "minioadmin123"
    s3_addressing_style: Literal["auto", "virtual", "path"] = "auto"
    storage_verify_checksum: bool = True
    case_soft_delete_retention_days: int = 30
    reconcile_uploading_stale_hours: int = 24

    ocr_provider: str = "textin"
    textin_app_id: str = ""
    textin_secret_code: str = ""
    llm_base_url: str = "https://dashscope.aliyuncs.com/compatible-mode/v1"
    llm_api_key: str = ""
    llm_model: str = "qwen3.6-plus"
    vlm_base_url: str = "https://dashscope.aliyuncs.com/compatible-mode/v1"
    vlm_api_key: str = ""
    vlm_model: str = "qwen-vl-max"
    allowed_cloud_ai_endpoints: str = "api.textin.com,dashscope.aliyuncs.com"

    # Background worker stale-task reaper thresholds
    reaper_document_parse_timeout_minutes: int = 30
    reaper_assessment_run_timeout_minutes: int = 30
    reaper_document_upload_timeout_hours: int = 24

    @field_validator(
        "reaper_document_parse_timeout_minutes",
        "reaper_assessment_run_timeout_minutes",
        "reaper_document_upload_timeout_hours",
    )
    @classmethod
    def ensure_positive_reaper_threshold(cls, value: int) -> int:
        if value < 1:
            raise ValueError("Reaper timeout thresholds must be >= 1")
        return value

    @field_validator("api_prefix")
    @classmethod
    def ensure_leading_slash(cls, value: str) -> str:
        return value if value.startswith("/") else f"/{value}"

    @field_validator("case_soft_delete_retention_days", "reconcile_uploading_stale_hours")
    @classmethod
    def ensure_positive_int(cls, value: int) -> int:
        if value < 1:
            raise ValueError("Retention and reconciliation thresholds must be >= 1")
        return value

    @model_validator(mode="after")
    def reject_weak_secrets_in_production(self) -> "Settings":
        if self.app_env == "production":
            if self.jwt_secret_key.startswith("dev-only") or len(self.jwt_secret_key) < 32:
                raise ValueError("JWT_SECRET_KEY must be a strong 32+ char secret in production")
            if not self.pii_encryption_key.strip() or self.pii_encryption_key.startswith(
                "dev-only"
            ):
                raise ValueError("PII_ENCRYPTION_KEY must be explicitly configured in production")
            if self.storage_provider == "cos" and not (
                self.cos_bucket and self.cos_secret_id and self.cos_secret_key
            ):
                raise ValueError(
                    "COS_BUCKET, COS_SECRET_ID, and COS_SECRET_KEY are required when "
                    "STORAGE_PROVIDER=cos in production"
                )
        return self

    @property
    def use_tencent_cos(self) -> bool:
        return self.storage_provider == "cos" and bool(
            self.cos_bucket.strip() and self.cos_secret_id.strip() and self.cos_secret_key.strip()
        )

    @property
    def resolved_storage_endpoint(self) -> str:
        if self.use_tencent_cos:
            return self.cos_endpoint_url.strip() or f"https://cos.{self.cos_region}.myqcloud.com"
        return self.s3_endpoint_url

    @property
    def resolved_storage_public_endpoint(self) -> str:
        if self.use_tencent_cos:
            return (
                self.cos_public_endpoint_url.strip()
                or self.cos_endpoint_url.strip()
                or f"https://cos.{self.cos_region}.myqcloud.com"
            )
        return self.s3_public_endpoint_url

    @property
    def resolved_storage_region(self) -> str:
        return self.cos_region if self.use_tencent_cos else self.s3_region

    @property
    def resolved_storage_bucket(self) -> str:
        return self.cos_bucket.strip() if self.use_tencent_cos else self.s3_bucket

    @property
    def resolved_storage_access_key(self) -> str:
        return self.cos_secret_id.strip() if self.use_tencent_cos else self.s3_access_key_id

    @property
    def resolved_storage_secret_key(self) -> str:
        return self.cos_secret_key.strip() if self.use_tencent_cos else self.s3_secret_access_key

    @property
    def resolved_addressing_style(self) -> Literal["virtual", "path"]:
        if self.s3_addressing_style != "auto":
            return self.s3_addressing_style
        endpoint = self.resolved_storage_endpoint.lower()
        if self.use_tencent_cos or "myqcloud.com" in endpoint:
            return "virtual"
        return "path"

    @property
    def cors_origin_list(self) -> list[str]:
        return [item.strip() for item in self.cors_origins.split(",") if item.strip()]

    @property
    def migration_database_url(self) -> str:
        return self.database_url_unpooled.strip() or self.database_url

    @property
    def allowed_ai_hosts(self) -> set[str]:
        return {
            item.strip().lower()
            for item in self.allowed_cloud_ai_endpoints.split(",")
            if item.strip()
        }


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
