import asyncio
import hashlib
import json
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

import httpx

from app.core.config import get_settings
from app.privacy.endpoints import assert_endpoint_allowed
from app.projects.models import Criterion
from app.schemas.criteria import (
    ConditionMatch,
    CriterionType,
    EvidencePolicy,
    resolve_eligibility_impact,
)
from app.workflow_engine.deterministic_rules import evaluate_criterion_deterministic
from app.workflow_engine.stage1_extractor import RedactedDocInput

logger = logging.getLogger(__name__)

BATCH_SIZE = 6
MAX_CONCURRENT_BATCHES = 4
_RETRYABLE_STATUS = {408, 429, 500, 502, 503, 504}
_LLM_TIMEOUT = httpx.Timeout(90.0, connect=15.0)


@dataclass(slots=True)
class EvaluatedCriterion:
    criterion_id: str
    criterion_code: str
    criterion_type: str
    sort_order: int
    criterion_text: str
    evidence_policy: str
    condition_match: str
    eligibility_impact: str
    impact_label_zh: str
    deterministic_check: dict[str, Any] | None
    evidences: list[dict[str, Any]]
    evidence_hash: str
    reasoning: str


def compute_evidence_hash(condition_match: str, evidences: list[dict[str, Any]]) -> str:
    canonical = {
        "condition_match": condition_match,
        "evidences": sorted(
            [
                {
                    "document_id": str(e.get("document_id", "")),
                    "page": int(e.get("page", 0)),
                    "quote": str(e.get("quote", "")).strip(),
                }
                for e in evidences
            ],
            key=lambda x: (x["document_id"], x["page"], x["quote"]),
        ),
    }
    blob = json.dumps(canonical, ensure_ascii=False, sort_keys=True).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()


def post_validate_assessment(
    *,
    criterion: Criterion,
    raw_match: ConditionMatch,
    raw_evidences: list[dict[str, Any]],
    reasoning: str,
    deterministic_check: dict[str, Any] | None,
    doc_bounds: dict[str, tuple[str, int]],
) -> EvaluatedCriterion:
    """Enforce evidence bounds, deterministic polarity mapping, and zero-evidence downgrade."""
    valid_evidences: list[dict[str, Any]] = []
    for ev in raw_evidences:
        doc_id = str(ev.get("document_id", ""))
        page = ev.get("page")
        quote = str(ev.get("quote", "")).strip()
        if doc_id not in doc_bounds or not isinstance(page, int) or not quote:
            continue
        file_name, max_pages = doc_bounds[doc_id]
        if 1 <= page <= max(max_pages, 1):
            valid_evidences.append(
                {
                    "document_id": doc_id,
                    "file_name": str(ev.get("file_name") or file_name),
                    "page": page,
                    "quote": quote[:240],
                    "bbox": ev.get("bbox"),
                }
            )

    c_type = CriterionType(criterion.criterion_type)
    policy = EvidencePolicy(criterion.evidence_policy)
    impact, label_zh = resolve_eligibility_impact(
        c_type,
        raw_match,
        evidence_policy=policy,
        has_valid_evidence=bool(valid_evidences),
    )

    final_reasoning = reasoning.strip()
    if (
        policy == EvidencePolicy.MUST_HAVE_OBJECTIVE_RECORD
        and raw_match in {ConditionMatch.MATCHED, ConditionMatch.NOT_MATCHED}
        and not valid_evidences
    ):
        final_reasoning = (
            f"{final_reasoning}（后端校验：缺少有效原文页码定位，已自动降级为待人工确认）"
        )

    ev_hash = compute_evidence_hash(raw_match.value, valid_evidences)
    return EvaluatedCriterion(
        criterion_id=str(criterion.id),
        criterion_code=criterion.code,
        criterion_type=c_type.value,
        sort_order=criterion.sort_order,
        criterion_text=criterion.text,
        evidence_policy=policy.value,
        condition_match=raw_match.value,
        eligibility_impact=impact.value,
        impact_label_zh=label_zh,
        deterministic_check=deterministic_check,
        evidences=valid_evidences,
        evidence_hash=ev_hash,
        reasoning=final_reasoning,
    )


async def evaluate_criteria_batches(
    criteria: list[Criterion],
    facts: dict[str, Any],
    docs: list[RedactedDocInput],
    *,
    http_client: httpx.AsyncClient | None = None,
    on_batch_done: Callable[[int, int], Awaitable[None]] | None = None,
) -> list[EvaluatedCriterion]:
    """Stage 2: Evaluate locked criteria in parallel batches of 6 with strict post-validation."""
    doc_bounds = {d.document_id: (d.file_name, d.page_count) for d in docs}
    settings = get_settings()
    use_llm = bool(settings.llm_api_key.strip()) and settings.app_env != "test"

    batches = [criteria[i : i + BATCH_SIZE] for i in range(0, len(criteria), BATCH_SIZE)]
    total_batches = len(batches)
    if total_batches == 0:
        return []

    batch_outputs: list[list[EvaluatedCriterion]] = [[] for _ in range(total_batches)]
    completed_batches = 0
    sem = asyncio.Semaphore(MAX_CONCURRENT_BATCHES)

    own_client = http_client is None and use_llm
    shared_http = http_client or (httpx.AsyncClient(timeout=_LLM_TIMEOUT) if use_llm else None)
    try:

        async def _eval_batch(idx: int, batch: list[Criterion]) -> None:
            nonlocal completed_batches
            async with sem:
                llm_overrides: dict[str, dict[str, Any]] = {}
                if use_llm:
                    llm_overrides = await _call_llm_batch(batch, facts, http_client=shared_http)

                evaluated_batch: list[EvaluatedCriterion] = []
                for crit in batch:
                    det_match, det_ev, det_reason, det_check = evaluate_criterion_deterministic(
                        crit, facts, docs
                    )
                    if crit.code in llm_overrides and det_check is None:
                        item = llm_overrides[crit.code]
                        try:
                            match_val = ConditionMatch(
                                str(item.get("condition_match", det_match.value))
                            )
                        except ValueError:
                            match_val = det_match
                        raw_evs = item.get("evidences")
                        ev_list = raw_evs if isinstance(raw_evs, list) else det_ev
                        reason_str = str(item.get("reasoning") or det_reason)
                        evaluated_batch.append(
                            post_validate_assessment(
                                criterion=crit,
                                raw_match=match_val,
                                raw_evidences=ev_list,
                                reasoning=reason_str,
                                deterministic_check=det_check,
                                doc_bounds=doc_bounds,
                            )
                        )
                    else:
                        evaluated_batch.append(
                            post_validate_assessment(
                                criterion=crit,
                                raw_match=det_match,
                                raw_evidences=det_ev,
                                reasoning=det_reason,
                                deterministic_check=det_check,
                                doc_bounds=doc_bounds,
                            )
                        )
                batch_outputs[idx] = evaluated_batch
                completed_batches += 1
                if on_batch_done is not None:
                    await on_batch_done(completed_batches, total_batches)

        await asyncio.gather(*(_eval_batch(i, b) for i, b in enumerate(batches)))
    finally:
        if own_client and shared_http is not None:
            await shared_http.aclose()

    return [item for chunk in batch_outputs for item in chunk]


async def _call_llm_batch(
    batch: list[Criterion],
    facts: dict[str, Any],
    *,
    http_client: httpx.AsyncClient | None = None,
) -> dict[str, dict[str, Any]]:
    settings = get_settings()
    endpoint = f"{settings.llm_base_url.rstrip('/')}/chat/completions"
    assert_endpoint_allowed(endpoint)
    prompt_payload = {
        "clinical_facts": facts,
        "criteria": [
            {
                "code": c.code,
                "criterion_type": c.criterion_type,
                "evidence_policy": c.evidence_policy,
                "text": c.text,
            }
            for c in batch
        ],
    }
    sys_prompt = (
        "你是临床试验入排审核专家。请仅输出客观条文匹配 condition_match（可选："
        "matched/not_matched/insufficient/uncertain/not_applicable/"
        "no_positive_evidence_found），禁止自行反转排除标准极性。输出 JSON 对象："
        '{"items": [{"code", "condition_match", "evidences": [{"document_id", '
        '"file_name", "page", "quote"}], "reasoning"}]}。'
    )
    body = {
        "model": settings.llm_model,
        "temperature": 0,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": sys_prompt},
            {"role": "user", "content": json.dumps(prompt_payload, ensure_ascii=False)},
        ],
    }
    headers = {
        "Authorization": f"Bearer {settings.llm_api_key}",
        "Content-Type": "application/json",
    }
    own_client = http_client is None
    client = http_client or httpx.AsyncClient(timeout=_LLM_TIMEOUT)
    try:
        for attempt in range(1, 3):
            try:
                resp = await client.post(endpoint, json=body, headers=headers)
                if resp.status_code in _RETRYABLE_STATUS and attempt < 2:
                    await asyncio.sleep(1.5)
                    continue
                resp.raise_for_status()
                parsed = json.loads(resp.json()["choices"][0]["message"]["content"])
                items = parsed.get("items", []) if isinstance(parsed, dict) else []
                return {
                    str(it["code"]): it for it in items if isinstance(it, dict) and "code" in it
                }
            except (httpx.TimeoutException, httpx.TransportError):
                if attempt < 2:
                    await asyncio.sleep(1.5)
                    continue
                return {}
        return {}
    except Exception as exc:
        logger.warning(
            "Stage 2 LLM batch evaluation failed; returning empty batch result",
            extra={"error_type": type(exc).__name__, "model": settings.llm_model},
        )
        return {}
    finally:
        if own_client:
            await client.aclose()
