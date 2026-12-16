import json
from functools import lru_cache
from typing import Literal

from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


def parse_pii_key_map(raw: str) -> dict[int, str]:
    """Parse multi-version PII_ENCRYPTION_KEYS ('1:secret1,2:secret2' or JSON object).

    Never includes secret values in error messages.
    """
    text = raw.strip()
    if not text:
        return {}

    parsed: dict[int, str] = {}
    if text.startswith("{"):
        try:
            obj = json.loads(text)
        except json.JSONDecodeError as exc:
            raise ValueError(
                "PII_ENCRYPTION_KEYS must be valid JSON or 'v:key,...' format"
            ) from exc
        if not isinstance(obj, dict):
            raise ValueError("PII_ENCRYPTION_KEYS JSON must be an object mapping version to key")
        items = list(obj.items())
    else:
        items = []
        for entry in text.split(","):
            part = entry.strip()
            if not part:
                continue
            if ":" not in part:
                raise ValueError("Invalid PII_ENCRYPTION_KEYS entry; expected '<version>:<secret>'")
            ver_raw, secret_raw = part.split(":", 1)
            items.append((ver_raw, secret_raw))

    for ver_raw, secret_raw in items:
        ver_str = str(ver_raw).strip()
        if ver_str.lower().startswith("v"):
            ver_str = ver_str[1:]
        try:
            version = int(ver_str)
        except ValueError as exc:
            raise ValueError(f"Invalid PII key version identifier: {ver_raw!r}") from exc
        if version < 1:
            raise ValueError(f"PII key version must be >= 1, got {version}")
        if version in parsed:
            raise ValueError(f"Duplicate PII key version: {version}")
        secret = str(secret_raw).strip()
        if not secret:
            raise ValueError(f"PII key version {version} has an empty secret")
        parsed[version] = secret

    return parsed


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
    log_level: str = "INFO"
    log_format: Literal["json", "text"] = "json"

    jwt_secret_key: str = "dev-only-change-me-32-chars-minimum-secret"
    jwt_access_token_expire_minutes: int = 30
    jwt_refresh_token_expire_days: int = 7
    pii_encryption_key: str = "dev-only-replace-with-32-byte-base64-key"
    # Multi-version PII keyring: "1:<b64_v1>,2:<b64_v2>" (precedes PII_ENCRYPTION_KEY)
    pii_encryption_keys: str = ""
    pii_encryption_active_key_version: int | None = None
    # Optional Key Check Values ("1:<16hex>,2:<16hex>") verified on startup
    pii_key_check_values: str = ""
    pii_key_startup_check_mode: Literal["auto", "strict", "warn", "off"] = "auto"

    database_url: str = (
        "postgresql+asyncpg://crassistant:crassistant_dev_pw@localhost:5432/crassistant"
    )
    # Optional direct (non-pooled) Neon Postgres URL used by Alembic migrations.
    # Falls back to DATABASE_URL when unset.
    database_url_unpooled: str = ""
    db_pool_size: int = 5
    db_max_overflow: int = 10
    db_pool_timeout: float = 30.0
    db_pool_recycle: int = 300
    db_connect_timeout: float = 10.0
    db_command_timeout: float = 35.0
    db_statement_timeout_ms: int = 30000
    db_idle_in_transaction_timeout_ms: int = 60000
    db_application_name: str = "cra-ssistant"
    db_retry_max_attempts: int = 3
    db_retry_base_delay_seconds: float = 0.2
    db_retry_max_delay_seconds: float = 2.0

    redis_url: str = "redis://localhost:6379/0"

    readiness_check_timeout_seconds: float = 3.0
    readiness_cache_ttl_seconds: float = 5.0
    readiness_queue_max_depth: int = 500
    worker_heartbeat_interval_seconds: float = 10.0
    worker_heartbeat_ttl_seconds: float = 35.0
    worker_id_file: str = "/tmp/cra_worker_id"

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
        parsed_keys = parse_pii_key_map(self.pii_encryption_keys)
        if self.pii_encryption_active_key_version is not None:
            available_versions = set(parsed_keys.keys()) if parsed_keys else {1}
            if self.pii_encryption_active_key_version not in available_versions:
                raise ValueError(
                    "PII_ENCRYPTION_ACTIVE_KEY_VERSION must reference a configured key version"
                )

        if self.app_env == "production":
            if self.jwt_secret_key.startswith("dev-only") or len(self.jwt_secret_key) < 32:
                raise ValueError("JWT_SECRET_KEY must be a strong 32+ char secret in production")
            if parsed_keys:
                for ver, secret in parsed_keys.items():
                    if (
                        secret.startswith("dev-only")
                        or secret.startswith("REPLACE_WITH_")
                        or len(secret) < 32
                    ):
                        raise ValueError(
                            f"PII_ENCRYPTION_KEYS version {ver} must be a strong 32+ char secret "
                            "and not a placeholder in production"
                        )
            elif (
                not self.pii_encryption_key.strip()
                or self.pii_encryption_key.startswith("dev-only")
                or self.pii_encryption_key.startswith("REPLACE_WITH_")
                or len(self.pii_encryption_key.strip()) < 32
            ):
                raise ValueError(
                    "PII_ENCRYPTION_KEY or PII_ENCRYPTION_KEYS must be explicitly configured "
                    "with a strong 32+ char secret in production"
                )
            if self.storage_provider == "cos" and not (
                self.cos_bucket and self.cos_secret_id and self.cos_secret_key
            ):
                raise ValueError(
                    "COS_BUCKET, COS_SECRET_ID, and COS_SECRET_KEY are required when "
                    "STORAGE_PROVIDER=cos in production"
                )
        return self

    @property
    def resolved_pii_key_startup_check_mode(self) -> Literal["strict", "warn", "off"]:
        if self.pii_key_startup_check_mode != "auto":
            return self.pii_key_startup_check_mode
        if self.app_env in {"production", "staging"}:
            return "strict"
        if self.app_env == "development":
            return "warn"
        return "off"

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
