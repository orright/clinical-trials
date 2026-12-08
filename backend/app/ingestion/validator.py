import hashlib
import io
import zipfile
from dataclasses import dataclass

import pypdfium2 as pdfium
from PIL import Image, ImageOps

MAX_FILE_SIZE_BYTES = 50 * 1024 * 1024  # 50 MB
MAX_PDF_PAGES = 150


class FileValidationError(ValueError):
    """Raised when an uploaded file fails magic-byte, size, encryption, or page limits."""


@dataclass(slots=True)
class ValidatedFileMeta:
    detected_extension: str  # pdf | jpg | png | webp | docx | txt
    mime_type: str
    file_size_bytes: int
    sha256_hash: str
    page_count: int


def _detect_magic(data: bytes) -> tuple[str, str]:
    if data.startswith(b"%PDF-"):
        return "pdf", "application/pdf"
    if data.startswith(b"\xff\xd8\xff"):
        return "jpg", "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png", "image/png"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp", "image/webp"
    if data.startswith(b"PK\x03\x04"):
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as zf:
                names = set(zf.namelist())
                if "word/document.xml" in names:
                    return (
                        "docx",
                        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    )
        except zipfile.BadZipFile as exc:
            raise FileValidationError("ZIP/DOCX 文件已损坏，无法解析") from exc
        raise FileValidationError("不支持的 ZIP 压缩包格式，仅接受合法 DOCX 文档")

    # Allow clean UTF-8 text files (no NUL bytes)
    if b"\x00" not in data[:4096]:
        try:
            data[:8192].decode("utf-8")
            return "txt", "text/plain"
        except UnicodeDecodeError:
            pass

    raise FileValidationError(
        "不支持的文件类型或文件魔数与声明不符（仅允许 PDF/JPG/PNG/WEBP/DOCX/TXT）"
    )


def validate_uploaded_bytes(data: bytes) -> ValidatedFileMeta:
    """Validate raw file bytes via magic signature, size, PDF encryption, and page count."""
    size = len(data)
    if size == 0:
        raise FileValidationError("上传文件为空")
    if size > MAX_FILE_SIZE_BYTES:
        raise FileValidationError(
            f"单文件大小超过限制（上限 {MAX_FILE_SIZE_BYTES // (1024 * 1024)} MB）"
        )

    ext, mime = _detect_magic(data)
    sha256 = hashlib.sha256(data).hexdigest()

    if ext == "pdf":
        try:
            doc = pdfium.PdfDocument(data)
        except pdfium.PdfiumError as exc:
            msg = str(exc).lower()
            if "password" in msg or "encrypt" in msg:
                raise FileValidationError("检测到加密受保护的 PDF，请先解密后再上传") from exc
            raise FileValidationError("PDF 文件已损坏或无法打开") from exc
        try:
            page_count = len(doc)
        finally:
            doc.close()
        if page_count <= 0:
            raise FileValidationError("PDF 文件不包含有效页面")
        if page_count > MAX_PDF_PAGES:
            raise FileValidationError(f"单个 PDF 页数超过上限（{page_count} > {MAX_PDF_PAGES} 页）")
        return ValidatedFileMeta(
            detected_extension=ext,
            mime_type=mime,
            file_size_bytes=size,
            sha256_hash=sha256,
            page_count=page_count,
        )

    if ext in {"jpg", "png", "webp"}:
        try:
            with Image.open(io.BytesIO(data)) as img:
                img.verify()
        except Exception as exc:
            raise FileValidationError("图片文件已损坏或格式异常") from exc
        return ValidatedFileMeta(
            detected_extension=ext,
            mime_type=mime,
            file_size_bytes=size,
            sha256_hash=sha256,
            page_count=1,
        )

    return ValidatedFileMeta(
        detected_extension=ext,
        mime_type=mime,
        file_size_bytes=size,
        sha256_hash=sha256,
        page_count=1,
    )


def strip_image_exif(data: bytes, *, output_format: str = "PNG") -> tuple[bytes, bool]:
    """Strip all EXIF/GPS/XMP metadata from an image before any cloud OCR/VLM transmission.

    Applies EXIF orientation transposition first so rotated phone photos remain upright.
    Returns (sanitized_bytes, had_metadata).
    """
    with Image.open(io.BytesIO(data)) as img:
        raw_exif = img.getexif()
        had_metadata = bool(raw_exif) or any(
            k in img.info for k in ("exif", "icc_profile", "xmp", "XML:com.adobe.xmp")
        )
        upright = ImageOps.exif_transpose(img)
        rgb = upright.convert("RGB")
        # Rebuild clean image buffer carrying only pixel data (zero EXIF/info tags)
        clean = Image.frombytes("RGB", rgb.size, rgb.tobytes())
        buf = io.BytesIO()
        fmt = output_format.upper()
        if fmt == "JPEG":
            clean.save(buf, format="JPEG", quality=92)
        else:
            clean.save(buf, format="PNG")
        return buf.getvalue(), had_metadata
