"""Smoke tests for the read-only web API (web-ui task 2.1). Full coverage is task 2.2."""
from __future__ import annotations

import re
import shutil
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from cli_agentic_society.cli import app as cli_app
from cli_agentic_society.data import data_path
from cli_agentic_society.enums import ExitCode
from cli_agentic_society.web.app import create_app

SRC = Path(__file__).resolve().parents[2]
TOKEN = "t0ken-for-tests"
H = {"X-CAS-Token": TOKEN}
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
  hidden_tests_dir: hidden
"""


def _workspace(root: Path) -> Path:
    root.mkdir()
    for name in ("experiments", "benchmarks", "config", "docs"):
        shutil.copytree(SRC / name, root / name, ignore=shutil.ignore_patterns("local.yaml"))
    for name in ("architectures", "skills"):
        shutil.copytree(data_path(name), root / name)
    (root / "config/e2e.yaml").write_text(CONFIG, encoding="utf-8")
    return root


@pytest.fixture(scope="module")
def smoke(tmp_path_factory: pytest.TempPathFactory) -> Iterator[tuple[Path, str]]:
    root = _workspace(tmp_path_factory.mktemp("web") / "ws")
    mp = pytest.MonkeyPatch()
    mp.chdir(root)
    try:
        res = runner.invoke(
            cli_app,
            ["experiment", "run", "experiments/smoke.yaml", "--config", "config/e2e.yaml"],
        )
        assert res.exit_code == ExitCode.OK, res.output
        found = re.search(r"experiment: (exp_[0-9a-f]+) \(completed\)", res.output)
        assert found, res.output
        yield root, found.group(1)
    finally:
        mp.undo()


def _client(root: Path) -> TestClient:
    app = create_app(config_path=root / "config/e2e.yaml", workspace=root, token=TOKEN)
    return TestClient(app)


def test_read_routes_populated(smoke: tuple[Path, str]) -> None:
    root, eid = smoke
    c = _client(root)
    doctor = c.get("/api/doctor", headers=H).json()
    assert doctor["ok"] is True and doctor["fictitious"] is True
    assert [x["check"] for x in doctor["checks"]][:3] == ["config", "audit", "backend"]
    skills = c.get("/api/skills", headers=H).json()["skills"]
    assert skills
    detail = c.get(f"/api/skills/{skills[0]['name']}", headers=H).json()
    assert detail["body"] and detail["content_hash"] == skills[0]["content_hash"]
    archs = c.get("/api/architectures", headers=H).json()["architectures"]
    assert archs and all(a["status"] == "ok" for a in archs)
    shown = c.get(f"/api/architectures/{archs[0]['file']}", headers=H).json()
    assert shown["hash"].startswith("sha256:") or shown["hash"]
    val = c.post(
        "/api/architectures/validate", headers={**H, "Origin": "http://testserver"}, json={}
    ).json()
    assert val["all_valid"] is True
    listing = c.get("/api/experiments", headers=H).json()["experiments"]
    assert [e["experiment_id"] for e in listing] == [eid]
    assert listing[0]["fictitious"] is True
    exp = c.get(f"/api/experiments/{eid}", headers=H).json()
    assert exp["fictitious"] is True and exp["note"] and exp["runs_stored"] > 0
    assert "manifest_json" not in exp
    status = c.get(f"/api/experiments/{eid}/status", headers=H).json()
    assert status["state"] == "completed" and status["fictitious"] is True
    assert c.get(f"/api/search/{eid}/status", headers=H).json()["experiment_id"] == eid
    assert c.get(f"/api/experiments/{eid}/report", headers=H).status_code == 404
    built = c.post(
        f"/api/experiments/{eid}/report", headers={**H, "Origin": "http://testserver"}
    ).json()
    assert built["built"] and built["fictitious"] is True and built["banner"]
    assert c.get(f"/api/experiments/{eid}/report", headers=H).json()["built"] is True
    exported = c.get(f"/api/experiments/{eid}/export", headers=H).json()
    assert exported["files"] and Path(exported["dir"]).is_dir()
    manifests = c.get("/api/manifests", headers=H).json()["manifests"]
    assert any(x["file"] == "smoke.yaml" and x["valid"] for x in manifests)


def test_unknown_ids_use_cli_text(smoke: tuple[Path, str]) -> None:
    root, _ = smoke
    c = _client(root)
    r = c.get("/api/experiments/exp_nope", headers=H)
    assert r.status_code == 404 and r.json()["detail"].startswith("unknown experiment: exp_nope")
    r = c.get("/api/experiments/exp_nope/status", headers=H)
    assert r.status_code == 404 and r.json()["detail"] == "unknown experiment: exp_nope"
    r = c.get("/api/skills/nope", headers=H)
    assert r.status_code == 404
    assert r.json()["detail"].startswith("unknown skill: 'nope'; available:")
    assert c.get("/api/architectures/..%2Fconfig.yaml", headers=H).status_code == 404
    assert c.get("/api/architectures/missing.yaml", headers=H).status_code == 404


def test_config_is_redacted(smoke: tuple[Path, str], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CAO_API_TOKEN", "super-secret-value")
    monkeypatch.setenv("CAO_BASE_URL", "http://secret-host:9999")
    body = _client(smoke[0]).get("/api/config", headers=H)
    assert "super-secret-value" not in body.text and "secret-host" not in body.text
    env = body.json()["environment"]
    assert env["cao_api_token_set"] is True and env["cao_base_url_valid"] is True
    monkeypatch.delenv("CAO_BASE_URL")
    env = _client(smoke[0]).get("/api/config", headers=H).json()["environment"]
    assert env["cao_base_url_valid"] is False and env["cao_base_url_error"]


def test_empty_store_lists_nothing(tmp_path: Path) -> None:
    root = _workspace(tmp_path / "empty")
    c = _client(root)
    body = c.get("/api/experiments", headers=H).json()
    assert body["experiments"] == [] and body["message"].startswith("no experiments found")
    assert not (root / "runs").exists()
    assert c.get("/api/experiments/x/status", headers=H).status_code == 404


def test_session_reports_example_fallback(tmp_path: Path) -> None:
    root = _workspace(tmp_path / "ws")
    assert not (root / "config/local.yaml").exists()
    app = create_app(config_path=Path("config/local.yaml"), workspace=root, token=TOKEN)
    rt = TestClient(app).get("/api/session", headers=H).json()["runtime"]
    assert rt["source"] == "example_config" and rt["config_is_example"] is True
    assert rt["mode"] in {"mock", "real"} and "example config" in rt["note"]
    (root / "config/local.yaml").write_text(CONFIG, encoding="utf-8")
    rt = TestClient(app).get("/api/session", headers=H).json()["runtime"]
    assert rt["source"] == "config" and rt["config_is_example"] is False
