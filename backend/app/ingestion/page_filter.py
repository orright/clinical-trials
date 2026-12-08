import math
from dataclasses import dataclass

from PIL import Image

from app.cases.models import PageQualityStatus

DUPLICATE_HAMMING_THRESHOLD = 6


@dataclass(slots=True)
class PageQualityReport:
    quality_status: PageQualityStatus
    phash: str
    mean_luma: float
    std_luma: float
    reason: str = ""


def compute_dhash(img: Image.Image) -> str:
    """Compute a 64-bit difference perceptual hash (16 hex chars) for fast duplicate detection."""
    small = img.convert("L").resize((9, 8), Image.Resampling.BILINEAR)
    pixels = small.tobytes()
    bits = 0
    for row in range(8):
        offset = row * 9
        for col in range(8):
            bits = (bits << 1) | (1 if pixels[offset + col] > pixels[offset + col + 1] else 0)
    return f"{bits:016x}"


def hamming_distance_hex(hash_a: str, hash_b: str) -> int:
    if not hash_a or not hash_b or len(hash_a) != len(hash_b):
        return 64
    return (int(hash_a, 16) ^ int(hash_b, 16)).bit_count()


def evaluate_page_image(
    img: Image.Image,
    *,
    prev_valid_phash: str | None = None,
) -> PageQualityReport:
    """Detect overexposed blank shots, dark lens frames, and consecutive duplicate captures."""
    gray = img.convert("L")
    sample = gray.resize((128, 128), Image.Resampling.BILINEAR)
    pixels = sample.tobytes()
    count = len(pixels)
    mean_luma = sum(pixels) / count
    variance = sum((p - mean_luma) ** 2 for p in pixels) / count
    std_luma = math.sqrt(variance)
    phash = compute_dhash(gray)

    # 1. Overexposed white wall / blank desk / completely blank page
    if mean_luma >= 246.0 and std_luma <= 8.0:
        return PageQualityReport(
            quality_status=PageQualityStatus.ACCIDENTAL_PHOTO,
            phash=phash,
            mean_luma=mean_luma,
            std_luma=std_luma,
            reason="检测到过曝白页或空白废片",
        )

    # 2. Covered lens / black frame / extreme low-contrast waste
    if (mean_luma <= 18.0 and std_luma <= 10.0) or std_luma <= 4.0:
        return PageQualityReport(
            quality_status=PageQualityStatus.ACCIDENTAL_PHOTO,
            phash=phash,
            mean_luma=mean_luma,
            std_luma=std_luma,
            reason="检测到暗场遮挡或无有效信息画面",
        )

    # 3. Consecutive duplicate photo (repeated capture of same screen/page)
    if prev_valid_phash is not None:
        dist = hamming_distance_hex(phash, prev_valid_phash)
        if dist <= DUPLICATE_HAMMING_THRESHOLD:
            return PageQualityReport(
                quality_status=PageQualityStatus.DUPLICATE_PAGE,
                phash=phash,
                mean_luma=mean_luma,
                std_luma=std_luma,
                reason=f"与上一有效页高度重复（感知哈希汉明距离 {dist}）",
            )

    return PageQualityReport(
        quality_status=PageQualityStatus.VALID,
        phash=phash,
        mean_luma=mean_luma,
        std_luma=std_luma,
    )
