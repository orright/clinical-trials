import asyncio
import base64
import io
import logging
from dataclasses import dataclass
from typing import Any

import httpx
from PIL import Image

from app.core.config import get_settings
from app.privacy.endpoints import assert_endpoint_allowed

logger = logging.getLogger(__name__)

TEXTIN_PDF_ENDPOINT = "https://api.textin.com/ai/service/v1/pdf_to_markdown"
_VLM_FALLBACK_HINTS = ("心电图", "ECG", "导联", "流式", "散点图", "CDSS")
_RETRYABLE_HTTP_STATUS = {408, 429, 500, 502, 503, 504}
_RETRYABLE_TEXTIN_CODES = {40003, 40004, 40008, 50000, 50001}
_DEFAULT_HTTP_TIMEOUT = httpx.Timeout(90.0, connect=15.0)


def format_exc(exc: Exception) -> str:
    msg = str(exc).strip()
    return f"{type(exc).__name__}: {msg}" if msg else type(exc).__name__


def _compress_for_vlm(clean_image_bytes: bytes, *, max_dim: int = 1600) -> bytes:
    """Downscale and JPEG-encode a page image for VLM fallback (shrinks 4MB PNG -> ~200KB)."""
    with Image.open(io.BytesIO(clean_image_bytes)) as img:
        rgb = img.convert("RGB")
        if max(rgb.size) > max_dim:
            rgb.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        rgb.save(buf, format="JPEG", quality=85, optimize=True)
        return buf.getvalue()


async def _post_with_retry(
    http: httpx.AsyncClient,
    url: str,
    *,
    max_attempts: int = 3,
    **kwargs: Any,
) -> httpx.Response:
    last_exc: Exception | None = None
    for attempt in range(1, max_attempts + 1):
        try:
            resp = await http.post(url, **kwargs)
            if resp.status_code in _RETRYABLE_HTTP_STATUS and attempt < max_attempts:
                await asyncio.sleep(1.5 * attempt)
                continue
            resp.raise_for_status()
            return resp
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            last_exc = exc
            if attempt >= max_attempts:
                raise
            await asyncio.sleep(1.5 * attempt)
        except httpx.HTTPStatusError as exc:
            last_exc = exc
            if exc.response.status_code in _RETRYABLE_HTTP_STATUS and attempt < max_attempts:
                await asyncio.sleep(1.5 * attempt)
                continue
            raise
    assert last_exc is not None
    raise last_exc


@dataclass(slots=True)
class OcrPageResult:
    text: str
    confidence: float
    provider: str
    needs_vlm_fallback: bool = False


def classify_document_category(filename: str, sample_text: str) -> str:
    combined = f"{filename}\n{sample_text[:1200]}".lower()
    if any(k in combined for k in ("知情同意", "icf", "informed consent")):
        return "icf"
    if any(k in combined for k in ("医嘱", "长期医嘱", "临时医嘱", "用药记录")):
        return "medication_order"
    if any(k in combined for k in ("心电图", "ecg", "ct报告", "mri", "超声", "流式")):
        return "ecg_imaging"
    if any(k in combined for k in ("化验", "检验", "血常规", "生化", "尿常规", "肝功能", "尿酸")):
        return "lab_report"
    if any(k in combined for k in ("病历", "病程记录", "出院小结", "入院记录", "诊断")):
        return "medical_record"
    return "unknown"


def _should_trigger_vlm_fallback(text: str, confidence: float) -> bool:
    clean = text.strip()
    if confidence < 0.72 or len(clean) < 25:
        return True
    return any(hint.lower() in clean.lower() for hint in _VLM_FALLBACK_HINTS)


class TextInOcrProvider:
    """Zero-retention TextIn cloud OCR adapter (enforces endpoint allowlist)."""

    def __init__(self, *, endpoint: str = TEXTIN_PDF_ENDPOINT) -> None:
        self.endpoint = endpoint

    async def parse_page_image(
        self,
        clean_image_bytes: bytes,
        *,
        client: httpx.AsyncClient | None = None,
    ) -> OcrPageResult:
        settings = get_settings()
        assert_endpoint_allowed(self.endpoint)
        headers = {
            "x-ti-app-id": settings.textin_app_id,
            "x-ti-secret-code": settings.textin_secret_code,
            "Content-Type": "application/octet-stream",
        }
        own_client = client is None
        http = client or httpx.AsyncClient(timeout=_DEFAULT_HTTP_TIMEOUT)
        try:
            payload: dict[str, Any] = {}
            for attempt in range(1, 4):
                resp = await _post_with_retry(
                    http,
                    self.endpoint,
                    max_attempts=3,
                    content=clean_image_bytes,
                    headers=headers,
                )
                raw_json = resp.json()
                payload = raw_json if isinstance(raw_json, dict) else {}
                code = payload.get("code")
                if code in (None, 200):
                    break
                if code in _RETRYABLE_TEXTIN_CODES and attempt < 3:
                    await asyncio.sleep(1.5 * attempt)
                    continue
                raise RuntimeError(f"TextIn 返回异常 code={code}: {payload.get('message', '')}")
            result = payload.get("result", {})
            if not isinstance(result, dict):
                result = {}
            markdown = str(result.get("markdown") or result.get("text") or "").strip()
            confidence = float(result.get("confidence", 0.92))
            return OcrPageResult(
                text=markdown,
                confidence=confidence,
                provider="textin",
                needs_vlm_fallback=_should_trigger_vlm_fallback(markdown, confidence),
            )
        finally:
            if own_client:
                await http.aclose()


class CloudVlmOcrProvider:
    """Zero-retention OpenAI-compatible VLM fallback for ECG/flow/low-confidence pages."""

    async def parse_page_image(
        self,
        clean_image_bytes: bytes,
        *,
        client: httpx.AsyncClient | None = None,
    ) -> OcrPageResult:
        settings = get_settings()
        endpoint = f"{settings.vlm_base_url.rstrip('/')}/chat/completions"
        assert_endpoint_allowed(endpoint)
        vlm_jpeg = _compress_for_vlm(clean_image_bytes)
        b64 = base64.b64encode(vlm_jpeg).decode("ascii")
        body = {
            "model": settings.vlm_model,
            "temperature": 0,
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "你是临床试验医学文档转录专家。请忠实提取图片中的全部检验数值、参考范围、"
                        "单位、日期、诊断、心电图/流式结论与医嘱条目，不得编造未出现的数值。"
                    ),
                },
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": "请提取本页临床医学文档内容（保留表格结构）："},
                        {
                            "type": "image_url",
                            "image_url": {"url": f"data:image/jpeg;base64,{b64}"},
                        },
                    ],
                },
            ],
        }
        headers = {
            "Authorization": f"Bearer {settings.vlm_api_key}",
            "Content-Type": "application/json",
        }
        own_client = client is None
        http = client or httpx.AsyncClient(timeout=_DEFAULT_HTTP_TIMEOUT)
        try:
            resp = await _post_with_retry(
                http,
                endpoint,
                max_attempts=3,
                json=body,
                headers=headers,
            )
            data = resp.json()
            text = str(data["choices"][0]["message"]["content"]).strip()
            return OcrPageResult(
                text=text,
                confidence=0.9,
                provider="vlm",
                needs_vlm_fallback=False,
            )
        finally:
            if own_client:
                await http.aclose()


async def run_page_ocr(
    clean_image_bytes: bytes,
    *,
    embedded_pdf_text: str = "",
    page_number: int = 1,
    http_client: httpx.AsyncClient | None = None,
) -> OcrPageResult:
    """Route a sanitized page image through TextIn (+ optional VLM fallback) or local fallback.

    In local dev / isolated CI tests without external API keys (or when OCR_PROVIDER=mock),
    deterministically uses embedded text without making any public internet calls.
    """
    settings = get_settings()
    use_cloud_textin = (
        settings.ocr_provider.lower() == "textin"
        and bool(settings.textin_app_id.strip())
        and bool(settings.textin_secret_code.strip())
    )
    use_cloud_vlm = bool(settings.vlm_api_key.strip())

    if use_cloud_textin:
        primary = await TextInOcrProvider().parse_page_image(clean_image_bytes, client=http_client)
        if primary.needs_vlm_fallback and use_cloud_vlm:
            try:
                vlm_res = await CloudVlmOcrProvider().parse_page_image(
                    clean_image_bytes, client=http_client
                )
            except Exception as exc:
                # Degrade gracefully to primary TextIn result instead of crashing the whole PDF
                logger.warning(
                    "VLM fallback failed on page %d (%s); keeping primary TextIn output",
                    page_number,
                    format_exc(exc),
                )
                return primary
            merged = (
                f"{primary.text}\n\n[VLM 补充识别]\n{vlm_res.text}".strip()
                if primary.text
                else vlm_res.text
            )
            return OcrPageResult(
                text=merged,
                confidence=max(primary.confidence, vlm_res.confidence),
                provider="textin+vlm",
                needs_vlm_fallback=False,
            )
        return primary

    if embedded_pdf_text.strip():
        return OcrPageResult(
            text=embedded_pdf_text.strip(),
            confidence=0.96,
            provider="local_text",
            needs_vlm_fallback=False,
        )

    return OcrPageResult(
        text=f"[第 {page_number} 页图像已通过本地模拟 OCR 解析，未配置云端 TextIn/VLM 密钥]",
        confidence=0.85,
        provider="synthetic_mock",
        needs_vlm_fallback=False,
    )
