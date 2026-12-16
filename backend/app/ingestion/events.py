import json
import logging
import uuid
from datetime import UTC, datetime
from typing import Any

from app.core.redis_client import get_redis

logger = logging.getLogger(__name__)


def cancel_doc_key(case_id: uuid.UUID, doc_id: uuid.UUID) -> str:
    return f"cancel:doc:{case_id}:{doc_id}"


def cancel_case_key(case_id: uuid.UUID) -> str:
    return f"cancel:case:{case_id}"


def sse_channel(case_id: uuid.UUID) -> str:
    return f"sse:case:{case_id}"


def sse_log_key(case_id: uuid.UUID) -> str:
    return f"sse_log:case:{case_id}"


async def publish_case_event(
    case_id: uuid.UUID,
    event_type: str,
    payload: dict[str, Any],
) -> None:
    """Publish a structured SSE event via Redis Pub/Sub and bounded history list."""
    redis = get_redis()
    event_id = f"{int(datetime.now(UTC).timestamp() * 1000)}-{uuid.uuid4().hex[:6]}"
    envelope = json.dumps(
        {
            "id": event_id,
            "event": event_type,
            "timestamp": datetime.now(UTC).isoformat(),
            "data": payload,
        },
        ensure_ascii=False,
    )
    try:
        await redis.rpush(sse_log_key(case_id), envelope)  # type: ignore[misc]
        await redis.ltrim(sse_log_key(case_id), -100, -1)  # type: ignore[misc]
        await redis.expire(sse_log_key(case_id), 86400)
        await redis.publish(sse_channel(case_id), envelope)
    except Exception as exc:
        # Progress notification must never break ingestion persistence
        logger.warning(
            "Failed to publish case SSE event",
            extra={
                "case_id": str(case_id),
                "event_type": event_type,
                "error_type": type(exc).__name__,
            },
        )


async def mark_document_cancelled(case_id: uuid.UUID, doc_id: uuid.UUID) -> None:
    redis = get_redis()
    await redis.set(cancel_doc_key(case_id, doc_id), "1", ex=3600)


async def clear_document_cancelled(case_id: uuid.UUID, doc_id: uuid.UUID) -> None:
    redis = get_redis()
    await redis.delete(cancel_doc_key(case_id, doc_id))


async def mark_case_cancelled(case_id: uuid.UUID) -> None:
    redis = get_redis()
    await redis.set(cancel_case_key(case_id), "1", ex=3600)


async def clear_case_cancelled(case_id: uuid.UUID) -> None:
    redis = get_redis()
    await redis.delete(cancel_case_key(case_id))


async def is_cancelled(case_id: uuid.UUID, doc_id: uuid.UUID) -> bool:
    redis = get_redis()
    vals = await redis.mget(cancel_doc_key(case_id, doc_id), cancel_case_key(case_id))
    return any(v is not None for v in vals)
