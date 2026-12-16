import asyncio
import re
import signal
import uuid
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
from arq.connections import ArqRedis
from arq.worker import create_worker
from fastapi import BackgroundTasks

from app.core.config import Settings, get_settings
from app.worker import WorkerSettings


def _parse_compose_duration_seconds(raw: str) -> int:
    """Parse Docker Compose duration string (e.g. '660s', '11m', '11m30s') into seconds."""
    text = raw.strip().strip("\"'")
    total = 0
    matched = False
    for value, unit in re.findall(r"(\d+)\s*([hms])", text):
        matched = True
        num = int(value)
        if unit == "h":
            total += num * 3600
        elif unit == "m":
            total += num * 60
        elif unit == "s":
            total += num
    if not matched:
        return int(text)
    return total


def _extract_worker_stop_grace_period(compose_path: Path) -> str | None:
    content = compose_path.read_text(encoding="utf-8")
    match = re.search(
        r"^  worker:\n(.*?)(?=^  [a-zA-Z0-9_-]+:|\Z)",
        content,
        flags=re.MULTILINE | re.DOTALL,
    )
    assert match is not None, f"worker service not found in {compose_path}"
    worker_block = match.group(1)
    grace_match = re.search(
        r"^\s+stop_grace_period:\s*([^\s#]+)",
        worker_block,
        flags=re.MULTILINE,
    )
    return grace_match.group(1) if grace_match else None


def test_reaper_timeout_config_defaults_and_overrides() -> None:
    defaults = Settings()
    assert defaults.reaper_document_parse_timeout_minutes == 30
    assert defaults.reaper_assessment_run_timeout_minutes == 30
    assert defaults.reaper_document_upload_timeout_hours == 24

    custom = Settings(
        reaper_document_parse_timeout_minutes=45,
        reaper_assessment_run_timeout_minutes=60,
        reaper_document_upload_timeout_hours=12,
    )
    assert custom.reaper_document_parse_timeout_minutes == 45
    assert custom.reaper_assessment_run_timeout_minutes == 60
    assert custom.reaper_document_upload_timeout_hours == 12

    with pytest.raises(ValueError, match=">= 1"):
        Settings(reaper_document_parse_timeout_minutes=0)
    with pytest.raises(ValueError, match=">= 1"):
        Settings(reaper_assessment_run_timeout_minutes=0)
    with pytest.raises(ValueError, match=">= 1"):
        Settings(reaper_document_upload_timeout_hours=0)


def test_worker_settings_has_reaper_cron_and_graceful_shutdown() -> None:
    cron_jobs = getattr(WorkerSettings, "cron_jobs", None)
    assert cron_jobs, "WorkerSettings.cron_jobs must register the stale-task reaper"
    reaper_jobs = [cj for cj in cron_jobs if "reap" in cj.name]
    assert len(reaper_jobs) == 1

    reaper_cron = reaper_jobs[0]
    # Every 1-2 minutes: minute is either None (every minute) or a set stepping by 1-2 minutes
    if reaper_cron.minute is not None:
        minutes = (
            sorted(reaper_cron.minute)
            if isinstance(reaper_cron.minute, set)
            else [reaper_cron.minute]
        )
        assert len(minutes) >= 30, f"Expected 1-2 min cadence, got minutes={minutes}"
        gaps = [b - a for a, b in zip(minutes, minutes[1:], strict=False)]
        assert all(1 <= g <= 2 for g in gaps), f"Expected 1-2 min gaps, got {gaps}"

    assert getattr(WorkerSettings, "handle_signals", True) is True
    job_completion_wait = getattr(WorkerSettings, "job_completion_wait", 0)
    assert job_completion_wait == 620
    assert job_completion_wait > WorkerSettings.job_timeout


def test_compose_worker_stop_grace_period_exceeds_job_timeout() -> None:
    repo_root = Path(__file__).resolve().parents[3]
    for rel_path in ("infra/docker-compose.yml", "infra/docker-compose.prod.yml"):
        compose_path = repo_root / rel_path
        raw_grace = _extract_worker_stop_grace_period(compose_path)
        assert raw_grace is not None, f"Missing stop_grace_period for worker in {rel_path}"
        grace_seconds = _parse_compose_duration_seconds(raw_grace)
        assert grace_seconds > WorkerSettings.job_timeout, (
            f"{rel_path} worker stop_grace_period ({grace_seconds}s) must exceed "
            f"WorkerSettings.job_timeout ({WorkerSettings.job_timeout}s)"
        )


async def test_worker_graceful_signal_stops_picking_and_waits_for_inflight_task(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    registered: dict[signal.Signals, tuple[object, tuple[object, ...]]] = {}
    loop = asyncio.get_running_loop()

    def _capture_handler(sig: signal.Signals, callback: object, *args: object) -> None:
        registered[sig] = (callback, args)

    monkeypatch.setattr(loop, "add_signal_handler", _capture_handler)
    worker = create_worker(dict(WorkerSettings.__dict__), handle_signals=True)
    assert worker._job_completion_wait == 620
    assert signal.SIGTERM in registered
    assert signal.SIGINT in registered
    term_cb = registered[signal.SIGTERM][0]
    assert getattr(term_cb, "func", None) == worker.handle_sig_wait_for_completion

    finished = asyncio.Event()
    started = asyncio.Event()

    async def _inflight() -> None:
        started.set()
        await asyncio.sleep(0.05)
        finished.set()

    task = asyncio.create_task(_inflight())
    worker.tasks["inflight-1"] = task
    await started.wait()

    wait_done = asyncio.Event()
    worker.on_stop = lambda _sig: wait_done.set()

    worker.handle_sig_wait_for_completion(signal.SIGTERM)
    assert worker.allow_pick_jobs is False

    await asyncio.wait_for(finished.wait(), timeout=2.0)
    assert finished.is_set()
    assert not task.cancelled()
    # Remove completed task so _wait_for_tasks_to_complete exits cleanly without dangling wait
    worker.tasks.pop("inflight-1", None)
    await asyncio.wait_for(wait_done.wait(), timeout=2.0)


async def test_dispatch_parse_uses_stable_job_id_and_retry_clears_stale_keys(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.cases import document_helpers

    fake_pool = AsyncMock(spec=ArqRedis)
    fake_pool.enqueue_job = AsyncMock(return_value=object())
    fake_pipe = AsyncMock()
    fake_pipe.__aenter__ = AsyncMock(return_value=fake_pipe)
    fake_pipe.__aexit__ = AsyncMock(return_value=None)
    fake_pipe.delete = lambda *args: fake_pipe
    fake_pipe.zrem = lambda *args: fake_pipe
    fake_pipe.execute = AsyncMock(return_value=[1, 1])
    deleted_keys: list[tuple[object, ...]] = []

    def _record_delete(*keys: object) -> object:
        deleted_keys.append(keys)
        return fake_pipe

    fake_pipe.delete = _record_delete
    fake_pool.pipeline = lambda transaction=True: fake_pipe
    fake_pool.aclose = AsyncMock(return_value=None)

    class _ProdSettings:
        app_env = "production"
        redis_url = get_settings().redis_url

    monkeypatch.setattr(document_helpers, "get_settings", lambda: _ProdSettings())
    monkeypatch.setattr(document_helpers, "create_pool", AsyncMock(return_value=fake_pool))

    doc_id = uuid.uuid4()
    await document_helpers.dispatch_parse(doc_id, BackgroundTasks(), sync=False)
    fake_pool.enqueue_job.assert_awaited_once_with(
        "parse_document_task",
        str(doc_id),
        _job_id=f"parse:{doc_id}",
    )
    assert deleted_keys == []

    # Explicit retry must atomically clear stale ARQ keys (NEVER arq:in-progress) before re-enqueue
    fake_pool.enqueue_job.reset_mock()
    await document_helpers.dispatch_parse(doc_id, BackgroundTasks(), sync=False, force_requeue=True)
    fake_pipe.execute.assert_awaited_once()
    assert deleted_keys, "Expected atomic pipeline delete on force_requeue"
    flat_deleted = {str(k) for group in deleted_keys for k in group}
    assert f"arq:result:parse:{doc_id}" in flat_deleted
    assert f"arq:job:parse:{doc_id}" in flat_deleted
    assert f"arq:in-progress:parse:{doc_id}" not in flat_deleted
    fake_pool.enqueue_job.assert_awaited_once_with(
        "parse_document_task",
        str(doc_id),
        _job_id=f"parse:{doc_id}",
    )
