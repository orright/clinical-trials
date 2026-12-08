import re
from dataclasses import dataclass

_RE_NORM = re.compile(r"[\s\u3000·•\-_:：,;；，。|]+")


@dataclass(slots=True)
class DeduplicatedPage:
    page_number: int
    original_text: str
    deduplicated_text: str
    overlap_trimmed_chars: int


def _norm_line(line: str) -> str:
    return _RE_NORM.sub("", line).lower()


def _find_overlap_cut(prev_lines: list[str], curr_lines: list[str]) -> tuple[int, int]:
    """Find rolling-screen overlap between tail of prev_lines and head of curr_lines.

    Tolerates up to 2 short header lines (e.g. EMR window banner) at the top of curr_lines.
    Returns (start_index_in_curr_to_skip, end_index_in_curr_to_skip) or (0, 0) if no overlap.
    """
    prev_norm = [_norm_line(line) for line in prev_lines]
    curr_norm = [_norm_line(line) for line in curr_lines]

    prev_tail = prev_norm[-35:]
    max_head_scan = min(len(curr_norm), 25)

    for header_offset in range(0, min(3, max_head_scan)):
        remaining_curr = curr_norm[header_offset:max_head_scan]
        max_k = min(len(prev_tail), len(remaining_curr))
        for k in range(max_k, 0, -1):
            suffix = prev_tail[-k:]
            prefix = remaining_curr[:k]
            if suffix == prefix:
                non_empty = [s for s in prefix if len(s) >= 4]
                total_norm_chars = sum(len(s) for s in prefix)
                if len(non_empty) >= 2 or total_norm_chars >= 24:
                    return header_offset, header_offset + k

    return 0, 0


def deduplicate_rolling_pages(pages: list[tuple[int, str]]) -> list[DeduplicatedPage]:
    """Trim rolling-screen duplicate lines across consecutive pages while keeping page indexes."""
    results: list[DeduplicatedPage] = []
    prev_lines: list[str] = []

    for page_num, text in pages:
        raw_lines = text.splitlines()
        if not prev_lines or not raw_lines:
            results.append(
                DeduplicatedPage(
                    page_number=page_num,
                    original_text=text,
                    deduplicated_text=text,
                    overlap_trimmed_chars=0,
                )
            )
            prev_lines = [ln for ln in raw_lines if _norm_line(ln)]
            continue

        skip_start, skip_end = _find_overlap_cut(prev_lines, raw_lines)
        if skip_end > skip_start:
            skipped_lines = raw_lines[skip_start:skip_end]
            trimmed_chars = sum(len(ln) for ln in skipped_lines)
            kept_lines = raw_lines[:skip_start] + raw_lines[skip_end:]
            dedup_text = "\n".join(kept_lines).strip()
        else:
            trimmed_chars = 0
            dedup_text = text

        results.append(
            DeduplicatedPage(
                page_number=page_num,
                original_text=text,
                deduplicated_text=dedup_text,
                overlap_trimmed_chars=trimmed_chars,
            )
        )
        non_empty_raw = [ln for ln in raw_lines if _norm_line(ln)]
        if non_empty_raw:
            prev_lines = non_empty_raw

    return results


def assemble_paged_markdown(pages: list[DeduplicatedPage]) -> str:
    """Join deduplicated pages with explicit [Page N] markers for downstream LLM citation."""
    chunks: list[str] = []
    for item in pages:
        body = item.deduplicated_text.strip()
        if not body:
            continue
        chunks.append(f"### [Page {item.page_number}]\n{body}")
    return "\n\n".join(chunks)
