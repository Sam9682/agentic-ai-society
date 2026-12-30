"""Guided launch wizard API (web-ui task 3.3): steps, exit-code meaning, stop at first failure."""
from __future__ import annotations

import shutil
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from cli_agentic_society import guide
from cli_agentic_society.data import data_path
from cli_agentic_society.web import launch
from cli_agentic_society.web import schemas as m
from cli_agentic_society.web.app import create_app
from cli_agentic_society.web.services import WebContext

SRC = Path(__file__).resolve().parents[2]
TOKEN = "t0ken-launch"
SAME = {"X-CAS-Token": TOKEN, "Origin": "http://testserver"}
MANIFEST = "experiments/smoke.yaml"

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


def _post(c: TestClient, path: str, **over: Any) -> Any:
    body = {"manifest": MANIFEST, "runtime": "mock", **over}
    return c.post(f"/api/launch/{path}", json=body, headers=SAME)


def _wait(c: TestClient, job_id: str) -> dict[str, Any]:
    deadline = time.monotonic() + 90
    while time.monotonic() < deadline:
        job: dict[str, Any] = c.get(f"/api/jobs/{job_id}", headers=SAME).json()
        if job["state"] != "running":
            return job
        time.sleep(0.05)
    raise AssertionError("job did not finish")


def test_wizard_steps_extend_the_cli_guide() -> None:
    assert launch.WIZARD_STEPS == (
        "prerequisites", "configuration", "environment", "preflight",
        "plan", "approval", "run", "post-run",
    )  # fmt: skip
    assert set(guide.STEP_NAMES) <= set(launch.WIZARD_STEPS)


def test_steps_route(client: TestClient) -> None:
    body = client.get("/api/launch/steps", headers=SAME).json()
    assert body["steps"][0] == "prerequisites" and body["spends_budget"] == ["run"]


def test_mock_wizard_end_to_end(client: TestClient) -> None:
    chk = _post(client, "check").json()
    assert chk["ok"] is True and chk["exit_code"] == 0 and chk["stopped_at"] is None
    names = [s["name"] for s in chk["steps"]]
    assert names == list(launch.CHECK_STEPS)
    assert chk["steps"][0]["outcome"] == "skipped" and chk["steps"][0]["fictitious"] is True
    plan = chk["steps"][-1]["data"]["plan"]
    assert chk["steps"][-1]["outcome"] == "passed" and plan["executed"] is False
    plan_hash = plan["plan_hash"]

    declined = _post(client, "approval", plan_hash=plan_hash).json()
    assert declined["outcome"] == "failed" and declined["cancelled"] is True
    assert declined["exit_code"] == 0  # the CLI exits 0 when the operator declines

    bad = _post(client, "approval", plan_hash="0" * 64, acknowledged=True).json()
    assert bad["outcome"] == "failed" and bad["exit_code"] == 4

    ok = _post(client, "approval", plan_hash=plan_hash, acknowledged=True).json()
    assert ok["outcome"] == "passed" and ok["step"] == 6

    r = _post(client, "run", plan_hash=plan_hash)
    assert r.status_code == 202, r.text
    step = r.json()
    assert step["name"] == "run" and step["spends_budget"] is True and step["job"]
    job = _wait(client, step["job"]["job_id"])
    assert job["state"] == "succeeded"
    exp_id = job["experiment_id"]

    post = client.post(
        "/api/launch/post-run",
        json={"experiment_id": exp_id, "runtime": "mock"},
        headers=SAME,
    ).json()
    assert post["outcome"] == "passed" and post["step"] == 8
    assert post["data"]["links"]["status"] == f"/api/experiments/{exp_id}/status"


def test_run_refused_without_matching_hash(client: TestClient) -> None:
    missing = _post(client, "run")
    assert missing.status_code == 200
    assert missing.json()["outcome"] == "failed" and missing.json()["exit_code"] == 4
    wrong = _post(client, "run", plan_hash="f" * 64)
    assert wrong.status_code == 200 and wrong.json()["exit_code"] == 4
    assert wrong.json()["job"] is None


def test_real_run_needs_typed_hash(client: TestClient) -> None:
    # The config has no real backend, so the runtime is real only for this request.
    for typed in (None, "b" * 64):
        r = _post(client, "run", runtime="real", plan_hash="a" * 64, confirm_hash=typed)
        assert r.status_code == 200, r.text  # a refused run is a failed step, not an HTTP error
        step = r.json()
        assert step["outcome"] == "failed" and step["job"] is None
        assert step["exit_code"] == 4 and step["fictitious"] is False
        assert "typed plan hash" in step["message"]
    assert client.get("/api/jobs", headers=SAME).json()["jobs"] == []


def test_wizard_run_refuses_a_stale_hash_and_starts_no_job(
    client: TestClient, ws: Path
) -> None:
    h = _post(client, "check").json()["steps"][-1]["data"]["plan"]["plan_hash"]
    path = ws / MANIFEST
    path.write_text(
        path.read_text(encoding="utf-8").replace("tokens_per_run: 8000", "tokens_per_run: 7000"),
        encoding="utf-8",
    )
    r = _post(client, "run", plan_hash=h)
    assert r.status_code == 200 and r.json()["exit_code"] == 4 and r.json()["job"] is None
    assert "plan hash mismatch" in r.json()["message"]
    approval = _post(client, "approval", plan_hash=h, acknowledged=True).json()
    assert approval["outcome"] == "failed" and approval["exit_code"] == 4
    assert client.get("/api/jobs", headers=SAME).json()["jobs"] == []


def test_check_route_stops_at_the_failing_step(client: TestClient, ws: Path) -> None:
    shutil.rmtree(ws / "skills")  # preflight cannot pass
    body = _post(client, "check").json()
    assert body["ok"] is False and body["stopped_at"] == "preflight"
    names = [s["name"] for s in body["steps"]]
    assert names == list(launch.CHECK_STEPS)[: len(names)]
    assert names[-1] == "preflight" and "plan" not in names  # later steps never ran
    assert [s["outcome"] for s in body["steps"]][-1] == "failed"
    assert body["exit_code"] == body["steps"][-1]["exit_code"] != 0
    assert client.get("/api/experiments", headers=SAME).json()["experiments"] == []


def test_check_route_stops_at_a_blocked_plan(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    original = launch.build_and_write_plan

    def with_blocker(*args: Any, **kwargs: Any) -> Any:
        plan, path = original(*args, **kwargs)
        return plan.model_copy(update={"blockers": ["test blocker"]}), path

    monkeypatch.setattr(launch, "build_and_write_plan", with_blocker)
    body = _post(client, "check").json()
    assert body["ok"] is False and body["stopped_at"] == "plan" and body["exit_code"] == 4
    assert body["steps"][-1]["data"]["plan"]["blockers"] == ["test blocker"]


def test_check_stops_at_first_failed_step(
    ws: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx = WebContext(ws, ws / "config/e2e.yaml", None)
    req = m.LaunchRequest(manifest=MANIFEST, runtime="mock")
    # preflight fails: no skills directory
    shutil.rmtree(ws / "skills")
    out = launch.check(ctx, req)
    assert out.ok is False and out.stopped_at == "preflight"
    assert [s.name for s in out.steps][-1] == "preflight"
    assert out.steps[-1].outcome == "failed" and out.exit_code == out.steps[-1].exit_code != 0


def test_environment_step_reports_token_presence_only(
    ws: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx = WebContext(ws, ws / "config/e2e.yaml", None)
    req = m.LaunchRequest(manifest=MANIFEST, runtime="mock")
    w = launch._Wizard(ctx, req)
    w.real = True  # exercise the real-mode branch without a real backend
    res = w.environment({"CAO_API_TOKEN": "s3cret-value"})
    assert res.outcome is guide.StepOutcome.FAILED and res.exit_code == 2
    assert w.data["token"] == "CAO_API_TOKEN: set" and "s3cret-value" not in str(w.data)
    ok = w.environment({"CAO_BASE_URL": "http://localhost:9889"})
    assert ok.outcome is guide.StepOutcome.PASSED


def test_unknown_step_is_404(client: TestClient) -> None:
    assert _post(client, "nope").status_code == 404
