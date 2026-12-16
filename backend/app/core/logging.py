import json
import logging
import re
import sys
import time
import uuid
from contextvars import ContextVar, Token
from datetime import UTC, datetime
from typing import Any

from starlette.types import ASGIApp, Message, Receive, Scope, Send

request_id_var: ContextVar[str | None] = ContextVar("request_id", default=None)

_VALID_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,128}$")
_URL_CREDENTIALS_RE = re.compile(
    r"((?:postgres(?:ql)?(?:\+\w+)?|redis(?:s)?|https?)://)([^/\s:@]*):([^@\s/]+)@",
    re.IGNORECASE,
)
_AUTH_HEADER_RE = re.compile(r"\b(Bearer|Basic)\s+[A-Za-z0-9._\-+/=]+", re.IGNORECASE)
_SECRET_KV_RE = re.compile(
    r"(?i)(?<![A-Za-z0-9_-])("
    r"password|passwd|secret|token|api[_-]?key|access[_-]?key|secret[_-]?key|"
    r"x-amz-signature|x-amz-credential|x-amz-security-token|"
    r"q-signature|q-ak|q-key-time|signature"
    r")(\s*=\s*)([^\s&;,'\"\)\]}]+)"
)
_JWT_RE = re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b")
_CN_ID_CARD_RE = re.compile(r"(?<!\d)\d{17}[\dXx](?!\d)")
_CN_PHONE_RE = re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)")

_SENSITIVE_KEY_MARKERS = (
    "password",
    "secret",
    "token",
    "api_key",
    "apikey",
    "authorization",
    "cookie",
    "dsn",
    "database_url",
    "redis_url",
    "pii_encryption",
    "patient_name",
    "id_card",
    "phone",
    "raw_text",
    "plaintext",
    "ciphertext",
)

_STANDARD_LOG_RECORD_ATTRS = frozenset(
    {
        "name",
        "msg",
        "args",
        "levelname",
        "levelno",
        "pathname",
        "filename",
        "module",
        "exc_info",
        "exc_text",
        "stack_info",
        "lineno",
        "funcName",
        "created",
        "msecs",
        "relativeCreated",
        "thread",
        "threadName",
        "processName",
        "process",
        "message",
        "asctime",
        "taskName",
    }
)


def get_request_id() -> str | None:
    return request_id_var.get()


def set_request_id(value: str | None) -> Token[str | None]:
    return request_id_var.set(value)


def reset_request_id(token: Token[str | None]) -> None:
    request_id_var.reset(token)


def normalize_request_id(raw_value: str | None) -> str:
    if raw_value:
        candidate = raw_value.strip()
        if _VALID_REQUEST_ID_RE.match(candidate):
            return candidate
    return uuid.uuid4().hex


def _is_sensitive_key(key: str) -> bool:
    lowered = key.lower()
    return any(marker in lowered for marker in _SENSITIVE_KEY_MARKERS)


def sanitize_log_text(text: str) -> str:
    """Mask DSN passwords, Bearer/Basic auth, signed URL/kv secrets, JWTs, and Chinese ID/phone."""
    masked = _URL_CREDENTIALS_RE.sub(r"\1\2:***@", text)
    masked = _AUTH_HEADER_RE.sub(r"\1 [REDACTED_TOKEN]", masked)
    masked = _SECRET_KV_RE.sub(r"\1\2[REDACTED]", masked)
    masked = _JWT_RE.sub("[REDACTED_TOKEN]", masked)
    masked = _CN_ID_CARD_RE.sub("[REDACTED_ID]", masked)
    masked = _CN_PHONE_RE.sub("[REDACTED_PHONE]", masked)
    return masked


def sanitize_log_value(value: Any, *, key_name: str | None = None) -> Any:
    """Recursively sanitize structured log values so secrets/PHI cannot leak into JSON logs."""
    if key_name is not None and _is_sensitive_key(key_name):
        return "[REDACTED]"
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str):
        return sanitize_log_text(value)
    if isinstance(value, dict):
        return {str(k): sanitize_log_value(v, key_name=str(k)) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [sanitize_log_value(item) for item in value]
    return sanitize_log_text(str(value))


class JsonLogFormatter(logging.Formatter):
    """Structured single-line JSON log formatter with request_id and secret/PHI scrubbing."""

    def __init__(self, *, service: str = "CRA-ssistant", env: str = "development") -> None:
        super().__init__()
        self._service = service
        self._env = env

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.fromtimestamp(record.created, tz=UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": sanitize_log_text(record.getMessage()),
            "request_id": getattr(record, "request_id", None) or get_request_id(),
            "service": self._service,
            "env": self._env,
        }

        for key, value in record.__dict__.items():
            if key in _STANDARD_LOG_RECORD_ATTRS or key.startswith("_") or key in payload:
                continue
            payload[key] = sanitize_log_value(value, key_name=key)

        if record.exc_info and record.exc_info[0] is not None:
            payload["exception_type"] = record.exc_info[0].__name__
            if record.exc_info[1] is not None:
                payload["exception_message"] = sanitize_log_text(str(record.exc_info[1]))

        return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))


def configure_logging(
    *,
    level: str = "INFO",
    log_format: str = "json",
    service: str = "CRA-ssistant",
    env: str = "development",
) -> None:
    """Configure root structured logging idempotently without duplicating handlers."""
    resolved_level = getattr(logging, level.upper(), logging.INFO)
    root = logging.getLogger()
    root.setLevel(resolved_level)

    handler: logging.Handler | None = None
    for existing in root.handlers:
        if getattr(existing, "_cra_managed", False):
            handler = existing
            break

    if handler is None:
        # Remove default StreamHandlers to avoid duplicate stdout lines in containers
        root.handlers = [h for h in root.handlers if not isinstance(h, logging.StreamHandler)]
        handler = logging.StreamHandler(sys.stdout)
        handler._cra_managed = True  # type: ignore[attr-defined]
        root.addHandler(handler)

    if log_format == "json":
        handler.setFormatter(JsonLogFormatter(service=service, env=env))
    else:
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s [%(name)s] %(message)s"))

    # Unify uvicorn loggers onto the root handler so container stdout is consistently formatted
    for uv_name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        uv_logger = logging.getLogger(uv_name)
        uv_logger.handlers.clear()
        uv_logger.propagate = True

    # Reduce noisy third-party loggers while keeping app logs crisp
    for noisy in ("botocore", "urllib3", "httpx", "httpcore"):
        logging.getLogger(noisy).setLevel(max(resolved_level, logging.WARNING))


class RequestIdMiddleware:
    """Pure ASGI middleware that propagates X-Request-ID without buffering SSE streams."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app
        self._logger = logging.getLogger("app.http")

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        incoming_id: str | None = None
        for raw_key, raw_val in scope.get("headers", []):
            if raw_key.lower() == b"x-request-id":
                incoming_id = raw_val.decode("latin-1", errors="ignore")
                break

        req_id = normalize_request_id(incoming_id)
        token = set_request_id(req_id)
        start = time.perf_counter()
        status_code = 500
        method = str(scope.get("method", ""))
        path = str(scope.get("path", ""))

        async def send_with_request_id(message: Message) -> None:
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = int(message.get("status", 500))
                headers = list(message.get("headers", []))
                has_header = any(k.lower() == b"x-request-id" for k, _ in headers)
                if not has_header:
                    headers.append((b"x-request-id", req_id.encode("ascii")))
                message["headers"] = headers
            await send(message)

        try:
            await self.app(scope, receive, send_with_request_id)
        finally:
            duration_ms = round((time.perf_counter() - start) * 1000.0, 2)
            # Keep healthy /health and /ready probes at DEBUG to avoid container log spam
            is_healthy_probe = path.endswith(("/health", "/ready")) and status_code < 400
            log_level = logging.DEBUG if is_healthy_probe else logging.INFO
            self._logger.log(
                log_level,
                "http_request_completed",
                extra={
                    "method": method,
                    "path": path,
                    "status_code": status_code,
                    "duration_ms": duration_ms,
                    "request_id": req_id,
                },
            )
            reset_request_id(token)
