"""Job registry and /api/jobs routes."""
import asyncio
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from hypothesis import given, settings
from hypothesis import strategies as st

from cli_agentic_society.web.app import create_app
from cli_agentic_society.web.jobs import ActiveRunError, Job, JobRegistry, JobState

TOKEN = "t0ken"
H = {"X-CAS-Token": TOKEN}
SAME = {**H, "Origin": "http://testserver"}


async def _ok(job: Job) -> dict[str, Any]:
    job.log("working")
    return {"done": True}


async def _boom(job: Job) -> dict[str, Any]:
    raise RuntimeError("bad")


def _blocker(event: asyncio.Event) -> Any:
    async def run(job: Job) -> None:
        job.log("started")
        await event.wait()

    return run


def test_job_success_and_failure() -> None:
    async def main() -> None:
        reg = JobRegistry()
        ok = reg.start("build", _ok)
        bad = reg.start("build", _boom)
        await asyncio.gather(ok.task, bad.task, return_exceptions=True)  # type: ignore[arg-type]
        assert ok.state is JobState.SUCCEEDED and ok.result == {"done": True}
        assert list(ok.lines) == ["working"] and ok.finished_at
        assert bad.state is JobState.FAILED and bad.error == "RuntimeError: bad"

    asyncio.run(main())


def test_one_active_job_per_experiment_then_cancel_frees_it() -> None:
    async def main() -> None:
        reg = JobRegistry()
        ev = asyncio.Event()
        first = reg.start("run", _blocker(ev), experiment_id="exp1")
        with pytest.raises(ActiveRunError):
            reg.start("run", _blocker(ev), experiment_id="exp1")
        reg.start("run", _blocker(ev), experiment_id="exp2")  # other experiment is fine
        await reg.cancel(first.id)
        assert first.state is JobState.CANCELLED
        reg.start("run", _ok, experiment_id="exp1")
        await reg.shutdown()

    asyncio.run(main())


def test_history_bounded_keeps_active_jobs() -> None:
    async def main() -> None:
        reg = JobRegistry(max_history=3)
        ev = asyncio.Event()
        active = reg.start("run", _blocker(ev))
        for _ in range(6):
            job = reg.start("build", _ok)
            await asyncio.wait({job.task})  # type: ignore[arg-type]
        assert len(reg.list()) <= 3
        assert reg.get(active.id) is active
        await reg.shutdown()

    asyncio.run(main())


@settings(max_examples=100)
@given(n=st.integers(0, 60), cap=st.integers(1, 10))
def test_progress_lines_bounded(n: int, cap: int) -> None:
    job = Job(id="x", kind="k", experiment_id=None, max_lines=cap)
    for i in range(n):
        job.log(str(i))
    assert len(job.lines) == min(n, cap)
    assert job.dropped_lines == max(0, n - cap)
    if n:
        assert job.lines[-1] == str(n - 1)


def test_routes_list_read_cancel(tmp_path: Path) -> None:
    app = create_app(workspace=tmp_path, token=TOKEN, runtime_override="mock")
    with TestClient(app) as c:
        reg: JobRegistry = app.state.jobs
        ev = asyncio.Event()

        async def start() -> tuple[str, str]:
            return reg.start("run", _blocker(ev), "e1").id, reg.start("build", _ok).id

        running, done = c.portal.call(start)  # type: ignore[union-attr]
        c.portal.call(asyncio.sleep, 0.05)  # type: ignore[union-attr]

        listing = c.get("/api/jobs", headers=H).json()["jobs"]
        assert [j["id"] for j in listing] == [done, running]
        assert all(j["lines"] == [] for j in listing)

        body = c.get(f"/api/jobs/{done}", headers=H).json()
        assert body["state"] == "succeeded" and body["result"] == {"done": True}
        assert body["lines"] == ["working"]
        assert c.get(f"/api/jobs/{done}?tail=0", headers=H).json()["lines"] == []
        assert c.get("/api/jobs/nope", headers=H).status_code == 404

        r = c.post(f"/api/jobs/{running}/cancel", headers=SAME)
        assert r.status_code == 200 and r.json()["state"] == "cancelled"
        assert c.post("/api/jobs/nope/cancel", headers=SAME).status_code == 404


def test_job_routes_enforce_token_and_origin(tmp_path: Path) -> None:
    app = create_app(workspace=tmp_path, token=TOKEN, runtime_override="mock")
    c = TestClient(app)
    assert c.get("/api/jobs").status_code == 401
    assert c.post("/api/jobs/x/cancel", headers={"X-CAS-Token": "bad"}).status_code == 401
    assert c.post("/api/jobs/x/cancel", headers=H).status_code == 403  # no Origin
    evil = {**H, "Origin": "http://evil.example"}
    assert c.post("/api/jobs/x/cancel", headers=evil).status_code == 403
