"""Mutating web routes (web-ui task 3.2): init, skills sync, benchmark, plan, run, resume,
cancel and cleanup. Backend-wide enforcement tests are task 3.4; these cover each route's rules.
"""
from __future__ import annotations

import re
import shutil
import sqlite3
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from cli_agentic_society.cli import app as cli_app
from cli_agentic_society.data import data_path
from cli_agentic_society.engine.experiment import CANCEL_REQUESTED, ExperimentManager
from cli_agentic_society.enums import ExitCode
from cli_agentic_society.storage.store import Store, get_experiment_details
from cli_agentic_society.web import actions
from cli_agentic_society.web.app import create_app
from cli_agentic_society.web.services import WebContext

SRC = Path(__file__).resolve().parents[2]
TOKEN = "t0ken-actions"
SAME = {"X-CAS-Token": TOKEN, "Origin": "http://testserver"}
MANIFEST = "experiments/smoke.yaml"
runner = CliRunner()
CONFIG = """schema_version: 1
runtime: mock
policy: policies/strict.yaml
default_model: mock-small
models:
  mock-small: {backend: mock, name: mock-small}
  baseline-model: {backend: mock, name: baseline-model}
  default: {backend: mock, name: default}
store:
  runs_dir: runs
  db_path: runs/cas.sqlite
  architectures_dir: architectures
  skills_dir: skills
  hidden_tests_dir: hidden-zq9-marker
  retention_days: 1
"""


@pytest.fixture
def ws(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "ws"
    root.mkdir()
    for name in ("experiments", "benchmarks", "config", "docs"):
        shutil.copytree(SRC / name, root / name, ignore=shutil.ignore_patterns("local.yaml"))
    for name in ("architectures", "skills"):
        shutil.copytree(data_path(name), root / name)
    (root / "config/e2e.yaml").write_text(CONFIG, encoding="utf-8")
    monkeypatch.chdir(root)
    return root


@pytest.fixture
def client(ws: Path) -> Iterator[TestClient]:
    app = create_app(config_path=ws / "config/e2e.yaml", workspace=ws, token=TOKEN)
    with TestClient(app) as c:
        yield c


def _plan(c: TestClient) -> dict[str, Any]:
    r = c.post("/api/experiments/plan", json={"manifest": MANIFEST}, headers=SAME)
    assert r.status_code == 200, r.text
    body: dict[str, Any] = r.json()
    return body


def _wait(c: TestClient, job_id: str) -> dict[str, Any]:
    deadline = time.monotonic() + 90
    while time.monotonic() < deadline:
        job: dict[str, Any] = c.get(f"/api/jobs/{job_id}", headers=SAME).json()
        if job["state"] != "running":
            return job
        time.sleep(0.05)
    raise AssertionError("job did not finish")


def _run(c: TestClient, **over: Any) -> Any:
    plan_hash = over.pop("plan_hash", None) or _plan(c)["plan_hash"]
    body = {"manifest": MANIFEST, "plan_hash": plan_hash, "runtime": "mock", **over}
    return c.post("/api/experiments/run", json=body, headers=SAME)


def test_plan_returns_hash_and_blockers_and_matches_cli(client: TestClient, ws: Path) -> None:
    plan = _plan(client)
    assert plan["executed"] is False and plan["fictitious"] is True
    assert plan["blockers"] == [] and plan["runtime"] == "mock"
    res = runner.invoke(cli_app, ["experiment", "plan", MANIFEST, "--config", "config/e2e.yaml"])
    assert res.exit_code == ExitCode.OK, res.output
    assert f"plan hash: {plan['plan_hash']}" in res.output
    assert client.get("/api/experiments", headers=SAME).json()["experiments"] == []  # no run


@pytest.mark.parametrize("raw", ["../outside.yaml", "/etc/passwd", "experiments/none.yaml"])
def test_plan_refuses_bad_manifest_paths(client: TestClient, raw: str) -> None:
    r = client.post("/api/experiments/plan", json={"manifest": raw}, headers=SAME)
    assert r.status_code in (404, 422), r.text


def test_run_needs_matching_plan_hash(client: TestClient) -> None:
    body = {"manifest": MANIFEST, "runtime": "mock"}
    r = client.post("/api/experiments/run", json=body, headers=SAME)
    assert r.status_code == 422  # plan_hash missing
    r = _run(client, plan_hash="sha256:" + "0" * 64)
    assert r.status_code == 409 and "plan hash mismatch" in r.json()["detail"]
    assert client.get("/api/jobs", headers=SAME).json()["jobs"] == []


def test_run_has_no_default_runtime_and_checks_token_and_origin(client: TestClient) -> None:
    h = _plan(client)["plan_hash"]
    r = client.post("/api/experiments/run", json={"manifest": MANIFEST, "plan_hash": h},
                    headers=SAME)
    assert r.status_code == 422  # runtime is required
    body = {"manifest": MANIFEST, "plan_hash": h, "runtime": "mock"}
    assert client.post("/api/experiments/run", json=body).status_code == 401
    no_origin = {"X-CAS-Token": TOKEN}
    assert client.post("/api/experiments/run", json=body, headers=no_origin).status_code == 403


def test_real_run_refused_without_typed_hash(client: TestClient) -> None:
    h = _plan(client)["plan_hash"]
    r = _run(client, plan_hash=h, runtime="real")
    assert r.status_code == 403 and "typed plan hash" in r.json()["detail"]
    r = _run(client, plan_hash=h, runtime="real", confirm_hash="sha256:" + "1" * 64)
    assert r.status_code == 403 and "does not match" in r.json()["detail"]
    assert client.get("/api/jobs", headers=SAME).json()["jobs"] == []


def test_request_runtime_must_agree_with_server_override(ws: Path) -> None:
    app = create_app(config_path=ws / "config/e2e.yaml", workspace=ws, token=TOKEN,
                     runtime_override="mock")
    with TestClient(app) as c:
        h = c.post("/api/experiments/plan", json={"manifest": MANIFEST}, headers=SAME).json()
        r = c.post("/api/experiments/run", headers=SAME, json={
            "manifest": MANIFEST, "plan_hash": h["plan_hash"], "runtime": "real",
            "confirm_hash": h["plan_hash"]})
        assert r.status_code == 409


def test_mock_run_completes_as_job_then_resume_cancel_cleanup(client: TestClient, ws: Path) -> None:
    started = _run(client)
    assert started.status_code == 202, started.text
    s = started.json()
    assert s["fictitious"] is True and s["kind"] == "run"
    job = _wait(client, s["job_id"])
    assert job["state"] == "succeeded", job
    assert job["result"]["state"] == "completed" and job["result"]["fictitious"] is True
    eid = job["result"]["experiment_id"]
    assert job["experiment_id"] == eid
    listed = client.get("/api/experiments", headers=SAME).json()["experiments"]
    assert [e["experiment_id"] for e in listed] == [eid]

    # resume: refusals first, then the job runs to a terminal state without duplicating runs
    unknown = client.post("/api/experiments/exp_nope/resume", headers=SAME,
                          json={"manifest": MANIFEST, "runtime": "mock"})
    assert unknown.status_code == 404
    real = client.post(f"/api/experiments/{eid}/resume", headers=SAME,
                       json={"manifest": MANIFEST, "runtime": "real"})
    assert real.status_code == 403
    before = client.get(f"/api/experiments/{eid}/status", headers=SAME).json()["runs"]
    res = client.post(f"/api/experiments/{eid}/resume", headers=SAME,
                      json={"manifest": MANIFEST, "runtime": "mock"})
    assert res.status_code == 202, res.text
    resumed = _wait(client, res.json()["job_id"])
    assert resumed["state"] == "failed", resumed  # a completed experiment is not resumable
    assert "only a running (interrupted)" in resumed["error"]
    after = client.get(f"/api/experiments/{eid}/status", headers=SAME).json()["runs"]
    assert sum(after.values()) == sum(before.values())

    # cancel
    assert client.post("/api/experiments/exp_nope/cancel", headers=SAME).status_code == 404
    c = client.post(f"/api/experiments/{eid}/cancel", headers=SAME)
    assert c.status_code == 422 and "already completed" in c.json()["detail"]

    # cleanup: dry-run by default, nothing deleted until apply is explicit
    db = ws / "runs/cas.sqlite"
    with sqlite3.connect(db) as conn:
        conn.execute(
            "UPDATE experiments SET state='completed', updated_at='2000-01-01T00:00:00+00:00'")
    report = client.post(f"/api/experiments/{eid}/report", headers=SAME)
    assert report.status_code == 200
    dry = client.post("/api/experiments/cleanup", headers=SAME).json()
    assert dry["applied"] is False and dry["deleted"] is None and dry["paths"]
    assert all(Path(p).exists() for p in dry["paths"])
    explicit_dry = client.post("/api/experiments/cleanup", json={"apply": False}, headers=SAME)
    assert explicit_dry.json()["paths"] == dry["paths"]
    done = client.post("/api/experiments/cleanup", json={"apply": True}, headers=SAME).json()
    assert done["applied"] is True and done["deleted"] == len(dry["paths"])
    assert not any(Path(p).exists() for p in dry["paths"])


def test_one_active_run_per_plan(client: TestClient) -> None:
    h = _plan(client)["plan_hash"]
    first = _run(client, plan_hash=h)
    assert first.status_code == 202
    second = _run(client, plan_hash=h)
    if _wait_is_running(client, first.json()["job_id"]):
        assert second.status_code == 409
    _wait(client, first.json()["job_id"])
    if second.status_code == 202:
        _wait(client, second.json()["job_id"])


def _wait_is_running(c: TestClient, job_id: str) -> bool:
    state: str = c.get(f"/api/jobs/{job_id}", headers=SAME).json()["state"]
    return state == "running"


def test_stop_flag_ends_experiment_as_cancelled(ws: Path) -> None:
    """The hook behind job cancellation: a stop request cancels the experiment cleanly."""
    ctx = WebContext(ws, ws / "config/e2e.yaml", None)
    cfg = ctx.load_config().cfg
    seen: list[str] = []
    with Store(cfg.store.db_path, cfg.store.runs_dir, cfg.store.hidden_tests_dir) as store:
        manager = ExperimentManager(
            cfg, store, should_stop=lambda: True, on_experiment=seen.append
        )
        result = manager.run(ws / MANIFEST, plan_hash=None, confirm=False)
    assert result.stop_reason == CANCEL_REQUESTED and result.executed_runs == 0
    assert result.state == "cancelled"
    row = get_experiment_details(cfg.store.db_path, result.experiment_id)
    assert row is not None and row["state"] == "cancelled" and seen == [result.experiment_id]


MUTATING: list[tuple[str, dict[str, Any] | None]] = [
    ("/api/experiments/plan", {"manifest": MANIFEST}),
    ("/api/experiments/run", {"manifest": MANIFEST, "plan_hash": "x", "runtime": "mock"}),
    ("/api/experiments/exp_x/resume", {"manifest": MANIFEST, "runtime": "mock"}),
    ("/api/experiments/exp_x/cancel", None),
    ("/api/experiments/cleanup", {"apply": True}),
    ("/api/skills/sync", {"dry_run": False}),
    ("/api/benchmark/build", {"per_cell": 1}),
    ("/api/workspace/init", {"directory": "x"}),
    ("/api/jobs/x/cancel", None),
    ("/api/launch/check", {"manifest": MANIFEST, "runtime": "mock"}),
    ("/api/launch/run", {"manifest": MANIFEST, "runtime": "mock"}),
]


@pytest.mark.parametrize(("path", "body"), MUTATING)
def test_every_mutating_route_needs_token_then_same_origin(
    client: TestClient, ws: Path, path: str, body: dict[str, Any] | None
) -> None:
    good = {"X-CAS-Token": TOKEN, "Origin": "http://testserver"}
    cases = [
        ({}, 401),
        ({"Origin": "http://testserver"}, 401),  # Origin alone is not enough
        ({"X-CAS-Token": "wrong", "Origin": "http://testserver"}, 401),
        ({"X-CAS-Token": TOKEN}, 403),  # no Origin
        ({"X-CAS-Token": TOKEN, "Origin": "http://evil.example"}, 403),
        ({"X-CAS-Token": TOKEN, "Origin": "http://testserver:9999"}, 403),
        ({"X-CAS-Token": TOKEN, "Origin": "null"}, 403),
    ]
    for headers, expected in cases:
        r = client.post(path, json=body, headers=headers)
        assert r.status_code == expected, (path, headers, r.status_code, r.text)
    # refused requests changed nothing
    assert client.get("/api/jobs", headers=good).json()["jobs"] == []
    assert not (ws / "x").exists() and not (ws / "runs/local").exists()
    assert not (ws / "benchmarks/manifests/dataset.yaml").exists()
    # with both checks satisfied the request reaches the route (its own rules decide the rest)
    assert client.post(path, json=body, headers=good).status_code not in (401, 403)


def test_reads_need_token_but_not_origin(client: TestClient) -> None:
    assert client.get("/api/experiments").status_code == 401
    assert client.get("/api/experiments", headers={"X-CAS-Token": TOKEN}).status_code == 200


def test_mismatched_hash_refused_before_any_job_or_experiment(
    client: TestClient, ws: Path
) -> None:
    h = _plan(client)["plan_hash"]
    other = h[:-1] + ("0" if h[-1] != "0" else "1")  # one character off
    r = _run(client, plan_hash=other)
    assert r.status_code == 409
    assert h in r.json()["detail"] and other in r.json()["detail"]
    assert client.get("/api/jobs", headers=SAME).json()["jobs"] == []
    assert client.get("/api/experiments", headers=SAME).json()["experiments"] == []
    # the matching hash is accepted
    ok = _run(client, plan_hash=h)
    assert ok.status_code == 202
    assert _wait(client, ok.json()["job_id"])["state"] == "succeeded"


def test_run_refused_when_manifest_changes_after_plan(client: TestClient, ws: Path) -> None:
    h = _plan(client)["plan_hash"]
    path = ws / MANIFEST
    path.write_text(path.read_text(encoding="utf-8").replace(
        "tokens_per_run: 8000", "tokens_per_run: 7000"), encoding="utf-8")
    r = _run(client, plan_hash=h)
    assert r.status_code == 409 and "plan hash mismatch" in r.json()["detail"]
    assert client.get("/api/jobs", headers=SAME).json()["jobs"] == []


def _runs(db: Path, experiment_id: str) -> dict[str, tuple[str, str | None]]:
    with sqlite3.connect(db) as conn:
        rows = conn.execute(
            "SELECT run_id, state, finished_at FROM runs WHERE experiment_id = ? "
            "ORDER BY run_id", (experiment_id,)).fetchall()
    return {r[0]: (r[1], r[2]) for r in rows}


class _Gate:
    """Lets a test hold a run in flight (inside the worker thread) until it is cancelled."""

    def __init__(self, after: int) -> None:
        self.after = after
        self.reached = threading.Event()


def _gated_manager_class(gate: _Gate) -> type[ExperimentManager]:
    class Gated(ExperimentManager):
        def __init__(self, *args: Any, should_stop: Any = None, **kwargs: Any) -> None:
            polls = 0

            def stop() -> bool:
                nonlocal polls
                polls += 1
                if polls <= gate.after:
                    return False
                gate.reached.set()  # the job is now in flight, between two runs
                deadline = time.monotonic() + 30
                while should_stop is None or not should_stop():
                    assert time.monotonic() < deadline, "the job was never cancelled"
                    time.sleep(0.01)
                return True

            super().__init__(*args, should_stop=stop, **kwargs)

    return Gated


def test_cancel_in_flight_run_through_the_experiment_route(
    client: TestClient, ws: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    gate = _Gate(after=1)  # first run finishes, the job then waits before the second
    monkeypatch.setattr(actions, "ExperimentManager", _gated_manager_class(gate))
    started = _run(client)
    assert started.status_code == 202
    job_id = started.json()["job_id"]
    assert gate.reached.wait(60), "the run never reached the gate"
    mid = client.get(f"/api/jobs/{job_id}", headers=SAME).json()
    assert mid["state"] == "running" and mid["result"] is None
    eid = mid["experiment_id"]
    assert not eid.startswith("plan:")  # the real experiment id replaced the placeholder
    # one active job per experiment while it is in flight
    busy = client.post(f"/api/experiments/{eid}/resume", headers=SAME,
                       json={"manifest": MANIFEST, "runtime": "mock"})
    assert busy.status_code == 409 and job_id in busy.json()["detail"]

    c = client.post(f"/api/experiments/{eid}/cancel", headers=SAME)
    assert c.status_code == 200, c.text
    body = c.json()
    assert body["stopped_jobs"] == [job_id] and body["experiment_id"] == eid
    assert body["exit_code"] == 0 and body["reports"][0]["clean"] is True

    job = client.get(f"/api/jobs/{job_id}", headers=SAME).json()
    assert job["state"] == "cancelled" and job["finished_at"]
    status = client.get(f"/api/experiments/{eid}/status", headers=SAME).json()
    assert status["state"] == "cancelled"
    states = [s for s, _ in _runs(ws / "runs/cas.sqlite", eid).values()]
    assert states.count("completed") == 1  # the run before the gate finished and was kept
    assert "running" not in states
    # the experiment is free again: no active job holds it
    assert client.get("/api/jobs", headers=SAME).json()["jobs"][0]["state"] == "cancelled"


def test_cancel_in_flight_run_through_the_job_route(
    client: TestClient, ws: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    gate = _Gate(after=0)  # held before the first run
    monkeypatch.setattr(actions, "ExperimentManager", _gated_manager_class(gate))
    job_id = _run(client).json()["job_id"]
    assert gate.reached.wait(60)
    r = client.post(f"/api/jobs/{job_id}/cancel", headers=SAME)
    assert r.status_code == 200 and r.json()["state"] == "cancelled"
    eid = r.json()["experiment_id"]
    row = client.get(f"/api/experiments/{eid}/status", headers=SAME).json()
    assert row["state"] == "cancelled" and sum(row["runs"].values()) == 0


def test_resume_continues_interrupted_experiment_without_redoing_finished_runs(
    client: TestClient, ws: Path
) -> None:
    job = _wait(client, _run(client).json()["job_id"])
    eid = job["result"]["experiment_id"]
    db = ws / "runs/cas.sqlite"
    before = _runs(db, eid)
    assert len(before) >= 2 and {s for s, _ in before.values()} == {"completed"}

    # simulate a crash: the experiment is running again and one run was cut off mid-way
    victim = sorted(before)[-1]
    with sqlite3.connect(db) as conn:
        conn.execute("UPDATE experiments SET state='running' WHERE experiment_id=?", (eid,))
        conn.execute("UPDATE runs SET state='running', finished_at=NULL WHERE run_id=?", (victim,))
        conn.execute("DELETE FROM evaluations WHERE run_id=?", (victim,))  # not yet evaluated
    status = client.get(f"/api/experiments/{eid}/status", headers=SAME).json()
    assert status["runs"].get("running") == 1

    res = client.post(f"/api/experiments/{eid}/resume", headers=SAME,
                      json={"manifest": MANIFEST, "runtime": "mock"})
    assert res.status_code == 202, res.text
    assert res.json()["kind"] == "resume" and res.json()["experiment_id"] == eid
    resumed = _wait(client, res.json()["job_id"])
    assert resumed["state"] == "succeeded", resumed["error"]
    assert resumed["result"]["state"] == "completed"
    assert resumed["result"]["experiment_id"] == eid

    after = _runs(db, eid)
    assert set(after) == set(before)  # no run was added: the cut-off run kept its run id
    assert {s for s, _ in after.values()} == {"completed"}
    for run_id, (_, finished) in before.items():
        if run_id != victim:
            assert after[run_id][1] == finished  # finished runs were not executed again
    assert after[victim][1] is not None
    final = client.get(f"/api/experiments/{eid}/status", headers=SAME).json()
    assert final["state"] == "completed" and final["runs"] == {"completed": len(before)}


def test_resume_refuses_an_experiment_that_is_not_interrupted(
    client: TestClient,
) -> None:
    eid = _wait(client, _run(client).json()["job_id"])["result"]["experiment_id"]
    res = client.post(f"/api/experiments/{eid}/resume", headers=SAME,
                      json={"manifest": MANIFEST, "runtime": "mock"})
    assert res.status_code == 202  # accepted as a job, which then reports the refusal
    job = _wait(client, res.json()["job_id"])
    assert job["state"] == "failed" and "only a running (interrupted)" in job["error"]


def test_cleanup_dry_run_changes_nothing_and_apply_matches_the_preview(
    client: TestClient, ws: Path
) -> None:
    eid = _wait(client, _run(client).json()["job_id"])["result"]["experiment_id"]
    assert client.post(f"/api/experiments/{eid}/report", headers=SAME).status_code == 200
    young = client.post("/api/experiments/cleanup", headers=SAME).json()
    assert young["paths"] == [] and young["retention_days"] == 1  # too recent to be listed
    with sqlite3.connect(ws / "runs/cas.sqlite") as conn:
        conn.execute("UPDATE experiments SET updated_at='2000-01-01T00:00:00+00:00'")
    dry = client.post("/api/experiments/cleanup", headers=SAME).json()
    assert dry["applied"] is False and dry["deleted"] is None
    assert dry["paths"] and all(f"/{eid}/" in p for p in dry["paths"])
    targets = [Path(p) for p in dry["paths"]]
    assert all(t.is_dir() for t in targets)
    again = client.post("/api/experiments/cleanup", json={"apply": False}, headers=SAME).json()
    assert again["paths"] == dry["paths"] and all(t.is_dir() for t in targets)
    done = client.post("/api/experiments/cleanup", json={"apply": True}, headers=SAME).json()
    assert done["applied"] is True and done["deleted"] == len(targets)
    assert done["paths"] == dry["paths"]
    assert not any(t.exists() for t in targets)
    assert (ws / "runs/cas.sqlite").is_file()  # the store itself is never deleted


def test_init_inside_allowed_root_only(client: TestClient, ws: Path, tmp_path: Path) -> None:
    ok = client.post("/api/workspace/init", json={"directory": "new-ws"}, headers=SAME)
    assert ok.status_code == 200, ok.text
    assert (ws / "new-ws/config/local.example.yaml").is_file()
    assert "experiments/" in ok.json()["created"]
    for raw in ("../escape", str(tmp_path / "elsewhere"), "a/../../b"):
        r = client.post("/api/workspace/init", json={"directory": raw}, headers=SAME)
        assert r.status_code == 422, (raw, r.text)
    assert not (tmp_path / "escape").exists() and not (tmp_path / "elsewhere").exists()
    again = client.post("/api/workspace/init", json={"directory": "new-ws"}, headers=SAME)
    assert again.status_code == 422 and "not an empty directory" in again.json()["detail"]


def test_init_output_equals_cli(client: TestClient, ws: Path, tmp_path: Path) -> None:
    client.post("/api/workspace/init", json={"directory": "web-made"}, headers=SAME)
    res = runner.invoke(cli_app, ["init", str(tmp_path / "cli-made")])
    assert res.exit_code == ExitCode.OK, res.output

    def files(root: Path) -> dict[str, bytes]:
        return {str(p.relative_to(root)): p.read_bytes() for p in root.rglob("*") if p.is_file()}

    assert files(ws / "web-made") == files(tmp_path / "cli-made")


def test_skills_sync_dry_run_first(client: TestClient, ws: Path) -> None:
    dry = client.post("/api/skills/sync", headers=SAME)  # no body: dry-run
    assert dry.status_code == 200 and dry.json()["dry_run"] is True
    assert dry.json()["items"] and not (ws / "runs/local/local").exists()
    res = runner.invoke(cli_app, ["skills", "sync", "--dry-run", "--skills-dir", "skills"])
    assert res.exit_code == 0
    cli_actions = sorted(line.split("\t")[0] for line in res.output.splitlines() if "\t" in line)
    assert cli_actions == sorted(i["action"] for i in dry.json()["items"])
    applied = client.post("/api/skills/sync", json={"dry_run": False}, headers=SAME)
    assert applied.status_code == 200 and applied.json()["dry_run"] is False
    assert (ws / "runs/local/local").is_dir()


def test_benchmark_build_equals_cli_and_guards_overwrite(
    client: TestClient, ws: Path
) -> None:
    ok = client.post("/api/benchmark/build", json={"per_cell": 1, "seed": 3}, headers=SAME)
    assert ok.status_code == 200, ok.text
    refused = client.post("/api/benchmark/build", json={"per_cell": 1, "seed": 4}, headers=SAME)
    assert refused.status_code == 409
    again = client.post("/api/benchmark/build",
                        json={"per_cell": 1, "seed": 3, "overwrite": True}, headers=SAME)
    assert again.status_code == 200
    web_bytes = (ws / "benchmarks/manifests/dataset.yaml").read_bytes()
    res = runner.invoke(cli_app, ["benchmark", "build", "--seed", "3", "--per-cell", "1",
                                  "--out", "cli.yaml"])
    assert res.exit_code == 0, res.output
    assert (ws / "cli.yaml").read_bytes() == web_bytes
    assert re.match(r"wrote cli\.yaml: \d+ tasks", res.output)


def test_cleanup_without_retention_says_so(ws: Path) -> None:
    cfg_text = (ws / "config/e2e.yaml").read_text().replace("  retention_days: 1\n", "")
    (ws / "config/no-retention.yaml").write_text(cfg_text)
    app = create_app(config_path=ws / "config/no-retention.yaml", workspace=ws, token=TOKEN)
    with TestClient(app) as c:
        out = c.post("/api/experiments/cleanup", json={"apply": True}, headers=SAME).json()
    assert out["retention_days"] is None and out["deleted"] is None and out["applied"] is False
