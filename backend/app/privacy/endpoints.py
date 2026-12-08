from urllib.parse import urlparse

from app.core.config import get_settings


class EndpointNotAllowedError(ValueError):
    """Raised when an outbound AI/OCR request targets a host outside the compliant allowlist."""


def assert_endpoint_allowed(url: str, *, allow_hosts: set[str] | None = None) -> str:
    """Validate that an outbound cloud OCR/VLM/LLM URL uses HTTPS and an allowlisted hostname.

    Prevents SSRF and accidental PHI egress to non-zero-retention third-party endpoints.
    """
    settings = get_settings()
    parsed = urlparse(url.strip())
    scheme = (parsed.scheme or "").lower()
    host = (parsed.hostname or "").lower()

    if not host:
        raise EndpointNotAllowedError("外发端点缺少有效主机名")

    is_local_dev = settings.app_env in {"development", "test"} and host in {
        "localhost",
        "127.0.0.1",
    }
    if scheme != "https" and not (is_local_dev and scheme == "http"):
        raise EndpointNotAllowedError(f"合规外发端点仅允许 HTTPS 协议：{scheme or 'unknown'}")

    allowed = {
        h.lower() for h in (allow_hosts if allow_hosts is not None else settings.allowed_ai_hosts)
    }
    if host not in allowed:
        raise EndpointNotAllowedError(f"目标端点 {host} 不在零留存合规白名单内，已拦截外发请求")

    return url
