from __future__ import annotations

import asyncio
import json
import threading
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, AsyncIterator, Callable

from .models import (
    JobLogEntry,
    JobProgress,
    JobSnapshot,
    LogLevel,
    ToolResult,
)


@dataclass
class _JobRecord:
    snapshot: JobSnapshot
    events: list[tuple[str, dict[str, Any]]] = field(default_factory=list)
    subscribers: list[
        tuple[asyncio.AbstractEventLoop, asyncio.Queue[tuple[str, dict[str, Any]] | None]]
    ] = field(default_factory=list)
    lock: threading.Lock = field(default_factory=threading.Lock)
    done: bool = False


class JobContext:
    """Thread-safe progress & logging handle passed to every tool runner."""

    def __init__(self, job_id: str, manager: "JobManager") -> None:
        self.job_id = job_id
        self._manager = manager

    def log(self, message: str, level: LogLevel = "info") -> None:
        self._manager._emit_log(self.job_id, message, level)

    def progress(
        self,
        current: int,
        total: int,
        message: str = "",
        percent: float | None = None,
    ) -> None:
        self._manager._emit_progress(self.job_id, current, total, message, percent)


class JobManager:
    """Runs tool jobs in background worker threads and fans out SSE events."""

    def __init__(self) -> None:
        self._jobs: dict[str, _JobRecord] = {}
        self._lock = threading.Lock()

    def start_job(
        self,
        tool_id: str,
        params: dict[str, Any],
        runner: Callable[[dict[str, Any], JobContext], ToolResult],
    ) -> str:
        job_id = uuid.uuid4().hex[:12]
        snapshot = JobSnapshot(
            job_id=job_id,
            tool_id=tool_id,
            status="pending",
        )
        record = _JobRecord(snapshot=snapshot)
        with self._lock:
            self._jobs[job_id] = record

        ctx = JobContext(job_id=job_id, manager=self)

        def _worker() -> None:
            self._set_running(job_id)
            try:
                result = runner(params, ctx)
            except Exception as exc:  # noqa: BLE001
                self._fail(job_id, str(exc) or exc.__class__.__name__)
                return
            self._complete(job_id, result)

        thread = threading.Thread(
            target=_worker, name=f"pyhacks-job-{job_id}", daemon=True
        )
        thread.start()
        return job_id

    def get_snapshot(self, job_id: str) -> JobSnapshot | None:
        with self._lock:
            record = self._jobs.get(job_id)
        if record is None:
            return None
        with record.lock:
            return record.snapshot.model_copy(deep=True)

    def _get_record(self, job_id: str) -> _JobRecord:
        with self._lock:
            return self._jobs[job_id]

    def _push_event(
        self,
        record: _JobRecord,
        event_type: str,
        payload: dict[str, Any],
        terminal: bool = False,
    ) -> None:
        record.events.append((event_type, payload))
        if terminal:
            record.done = True
        for loop, queue in list(record.subscribers):
            if loop.is_closed():
                continue
            loop.call_soon_threadsafe(queue.put_nowait, (event_type, payload))
            if terminal:
                loop.call_soon_threadsafe(queue.put_nowait, None)

    def _set_running(self, job_id: str) -> None:
        record = self._get_record(job_id)
        with record.lock:
            record.snapshot.status = "running"
            self._push_event(
                record,
                "status",
                {"job_id": job_id, "status": "running"},
            )

    def _emit_log(self, job_id: str, message: str, level: LogLevel = "info") -> None:
        record = self._get_record(job_id)
        entry = JobLogEntry(level=level, message=message)
        with record.lock:
            record.snapshot.logs.append(entry)
            self._push_event(record, "log", entry.model_dump())

    def _emit_progress(
        self,
        job_id: str,
        current: int,
        total: int,
        message: str = "",
        percent: float | None = None,
    ) -> None:
        record = self._get_record(job_id)
        computed = (
            percent
            if percent is not None
            else (
                100.0
                if total <= 0
                else max(0.0, min(100.0, (current / total) * 100.0))
            )
        )
        prog = JobProgress(
            current=current,
            total=total,
            percent=round(computed, 1),
            message=message,
        )
        with record.lock:
            record.snapshot.progress = prog
            self._push_event(record, "progress", prog.model_dump())

    def _complete(self, job_id: str, result: ToolResult) -> None:
        record = self._get_record(job_id)
        with record.lock:
            record.snapshot.status = "succeeded"
            record.snapshot.result = result
            record.snapshot.finished_at = datetime.now(timezone.utc).isoformat()
            record.snapshot.progress = JobProgress(
                current=100,
                total=100,
                percent=100.0,
                message="Completed",
            )
            self._push_event(
                record,
                "progress",
                record.snapshot.progress.model_dump(),
            )
            self._push_event(
                record,
                "complete",
                {
                    "job_id": job_id,
                    "status": "succeeded",
                    "result": result.model_dump(),
                },
                terminal=True,
            )

    def _fail(self, job_id: str, error_message: str) -> None:
        record = self._get_record(job_id)
        entry = JobLogEntry(level="error", message=error_message)
        with record.lock:
            record.snapshot.status = "failed"
            record.snapshot.error = error_message
            record.snapshot.finished_at = datetime.now(timezone.utc).isoformat()
            record.snapshot.logs.append(entry)
            self._push_event(record, "log", entry.model_dump())
            self._push_event(
                record,
                "error",
                {
                    "job_id": job_id,
                    "status": "failed",
                    "error": error_message,
                },
                terminal=True,
            )

    async def subscribe_sse(self, job_id: str) -> AsyncIterator[str]:
        with self._lock:
            record = self._jobs.get(job_id)
        if record is None:
            yield f"event: error\ndata: {json.dumps({'error': f'Job not found: {job_id}'})}\n\n"
            return

        loop = asyncio.get_running_loop()
        queue: asyncio.Queue[tuple[str, dict[str, Any]] | None] = asyncio.Queue()

        with record.lock:
            backlog = list(record.events)
            already_done = record.done
            if not already_done:
                record.subscribers.append((loop, queue))

        try:
            for event_type, payload in backlog:
                yield f"event: {event_type}\ndata: {json.dumps(payload)}\n\n"

            if already_done:
                return

            while True:
                try:
                    item = await asyncio.wait_for(queue.get(), timeout=15.0)
                except asyncio.TimeoutError:
                    yield ": keep-alive\n\n"
                    continue
                if item is None:
                    break
                event_type, payload = item
                yield f"event: {event_type}\ndata: {json.dumps(payload)}\n\n"
        finally:
            with record.lock:
                record.subscribers = [
                    sub for sub in record.subscribers if sub[1] is not queue
                ]
