"""In-process asyncio job registry for long web operations (runs, builds, syncs).

- A job has a state, bounded progress lines, a result or an error, and can be cancelled.
- At most one active job per experiment id (``ActiveRunError`` otherwise).
- History is bounded: the oldest finished jobs are dropped beyond ``max_history``.
- Jobs live in the server process only; they are not persisted.
"""

from __future__ import annotations

import asyncio
import threading
import uuid
from collections import deque
from collections.abc import Callable, Coroutine
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, TypeVar

_T = TypeVar("_T")


class JobState(StrEnum):
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


ACTIVE_STATES = frozenset({JobState.RUNNING})


class ActiveRunError(Exception):
    """Raised when an experiment already has an active job."""

    def __init__(self, experiment_id: str, job_id: str) -> None:
        super().__init__(f"experiment {experiment_id} already has an active job ({job_id})")
        self.experiment_id = experiment_id
        self.job_id = job_id


def _now() -> str:
    return datetime.now(UTC).isoformat()


@dataclass
class Job:
    id: str
    kind: str
    experiment_id: str | None
    max_lines: int
    state: JobState = JobState.RUNNING
    created_at: str = field(default_factory=_now)
    finished_at: str | None = None
    result: dict[str, Any] | None = None
    error: str | None = None
    #: Set when a worker thread of this job should stop at its next checkpoint.
    stop_event: threading.Event = field(default_factory=threading.Event, repr=False)
    lines: deque[str] = field(default_factory=deque)
    dropped_lines: int = 0
    task: asyncio.Task[Any] | None = field(default=None, repr=False)

    def log(self, line: str) -> None:
        """Append a progress line, dropping the oldest beyond ``max_lines``."""
        if len(self.lines) >= self.max_lines:
            self.lines.popleft()
            self.dropped_lines += 1
        self.lines.append(line)

    @property
    def active(self) -> bool:
        return self.state in ACTIVE_STATES

    def snapshot(self, *, tail: int | None = None) -> dict[str, Any]:
        lines = list(self.lines)
        if tail is not None:
            lines = lines[-tail:] if tail > 0 else []
        return {
            "id": self.id,
            "kind": self.kind,
            "experiment_id": self.experiment_id,
            "state": self.state.value,
            "created_at": self.created_at,
            "finished_at": self.finished_at,
            "result": self.result,
            "error": self.error,
            "lines": lines,
            "dropped_lines": self.dropped_lines,
        }


JobFn = Callable[[Job], Coroutine[Any, Any, dict[str, Any] | None]]


async def run_in_thread(job: Job, fn: Callable[[], _T]) -> _T:
    """Run blocking ``fn`` in a worker thread, with cooperative cancellation.

    A thread cannot be pre-empted. When the job is cancelled, ``job.stop_event`` is set, the
    worker is expected to poll it and stop at its next checkpoint, and this coroutine waits for
    the worker to finish before the cancellation is re-raised.
    """
    fut = asyncio.ensure_future(asyncio.to_thread(fn))
    try:
        return await asyncio.shield(fut)
    except asyncio.CancelledError:
        job.stop_event.set()
        await asyncio.wait({fut})
        if not fut.cancelled():
            fut.exception()  # mark as retrieved
        raise


class JobRegistry:
    """Create, track and cancel jobs. Must be used from inside a running event loop."""

    def __init__(self, max_history: int = 50, max_lines: int = 500) -> None:
        if max_history < 1 or max_lines < 1:
            raise ValueError("max_history and max_lines must be >= 1")
        self.max_history = max_history
        self.max_lines = max_lines
        self._jobs: dict[str, Job] = {}

    def start(self, kind: str, fn: JobFn, experiment_id: str | None = None) -> Job:
        """Start ``fn(job)`` as a task; ``fn`` logs with ``job.log`` and returns a result."""
        if experiment_id is not None:
            for other in self._jobs.values():
                if other.active and other.experiment_id == experiment_id:
                    raise ActiveRunError(experiment_id, other.id)
        job = Job(
            id=uuid.uuid4().hex[:12],
            kind=kind,
            experiment_id=experiment_id,
            max_lines=self.max_lines,
        )
        self._jobs[job.id] = job
        task = asyncio.get_running_loop().create_task(fn(job), name=f"cas-job-{job.id}")
        job.task = task
        task.add_done_callback(lambda t: self._finish(job, t))
        self._evict()
        return job

    def _finish(self, job: Job, task: asyncio.Task[Any]) -> None:
        if task.cancelled():
            job.state = JobState.CANCELLED
        elif (exc := task.exception()) is not None:
            job.state = JobState.FAILED
            job.error = f"{type(exc).__name__}: {exc}"
        else:
            job.state = JobState.SUCCEEDED
            job.result = task.result()
        job.finished_at = _now()
        self._evict()

    def _evict(self) -> None:
        """Drop the oldest finished jobs while history exceeds the bound."""
        excess = len(self._jobs) - self.max_history
        if excess <= 0:
            return
        for job_id in [j.id for j in self._jobs.values() if not j.active][:excess]:
            del self._jobs[job_id]

    def get(self, job_id: str) -> Job | None:
        return self._jobs.get(job_id)

    def list(self) -> list[Job]:
        """Jobs, newest first."""
        return list(reversed(self._jobs.values()))

    async def cancel(self, job_id: str) -> Job | None:
        """Cancel a job and wait until it has stopped. Returns None for an unknown id."""
        job = self._jobs.get(job_id)
        if job is None:
            return None
        if job.active and job.task is not None:
            job.task.cancel()
            await asyncio.wait({job.task})
        return job

    async def shutdown(self) -> None:
        """Cancel every active job (server stop)."""
        tasks = [j.task for j in self._jobs.values() if j.active and j.task is not None]
        for t in tasks:
            t.cancel()
        if tasks:
            await asyncio.wait(tasks)
