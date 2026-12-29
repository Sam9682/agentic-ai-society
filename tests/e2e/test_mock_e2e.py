"""End-to-end mock tests (Requirements 2.4, 17.1, 17.4).

Everything runs offline on the mock runtime from a copy of the tracked project files in a
temporary directory (a stand-in for a clean clone). Sockets are blocked, and all data are
fictitious and must be labeled as such.
"""
from __future__ import annotations

import json
import random
import re
import shutil
import socket
from pathlib import Path

import pytest
from typer.testing import CliRunner

from cli_agentic_society.cli import _catalog, _experiment_limits, _registry, app
from cli_agentic_society.config import load_config
from cli_agentic_society.data import data_path
from cli_agentic_society.enums import ExitCode
from cli_agentic_society.registry.loader import canonical_hash, load
from cli_agentic_society.registry.validation import validate
from cli_agentic_society.search.mutation import mutate

SRC = Path(__file__).resolve().parents[2]
runner = CliRunner()
COPIED = ("experiments", "benchmarks", "config", "docs")
PACKAGED = ("architectures", "skills")


@pytest.fixture
def clone(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "clone"
    root.mkdir()
    for name in COPIED:
        shutil.copytree(SRC / name, root / name, ignore=shutil.ignore_patterns("local.yaml"))
    for name in PACKAGED:
        shutil.copytree(data_path(name), root / name)
    (root / "config/e2e.yaml").write_text(
        """schema_version: 1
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
""",
        encoding="utf-8",
    )
    monkeypatch.chdir(root)

    def no_network(*_a: object, **_k: object) -> None:
        raise AssertionError("network access attempted")

    monkeypatch.setattr(socket.socket, "connect", no_network)
    monkeypatch.setattr(socket, "create_connection", no_network)
    return root


def _invoke(*args: str):
    return runner.invoke(app, [*args, "--config", "config/e2e.yaml"])


def _smoke(clone: Path) -> str:
    res = runner.invoke(
        app, ["experiment", "run", "experiments/smoke.yaml", "--config", "config/e2e.yaml"]
    )
    assert res.exit_code == ExitCode.OK, res.output
    assert "mock runtime, data are fictitious" in res.output
    m = re.search(r"experiment: (exp_[0-9a-f]+) \(completed\)", res.output)
    assert m, res.output
    return m.group(1)


def test_smoke_a0_vs_a3_report_and_export(clone: Path) -> None:
    exp = _smoke(clone)

    status = _invoke("experiment", "status", exp)
    assert status.exit_code == ExitCode.OK, status.output
    data = json.loads(status.output)
    assert data["fictitious"] is True and data["runtime_mode"] == "mock"
    assert data["runs"] == {"completed": 6}  # A0 and A3 x 3 tasks

    comparison = json.loads((clone / "runs" / exp / "comparison.json").read_text("utf-8"))
    pair = comparison[0]["architectures"]
    assert set(pair) == {
        canonical_hash(load(clone / "architectures" / n))
        for n in ("a0_single.yaml", "a3_pipeline.yaml")
    }
    assert comparison[0]["phase"] == "smoke"

    rep = _invoke("experiment", "report", exp)
    assert rep.exit_code == ExitCode.OK, rep.output
    report = json.loads((clone / "runs" / exp / "report" / "report.json").read_text("utf-8"))
    assert "fictitious" in json.dumps(report).lower()
    html = (clone / "runs" / exp / "report" / "dashboard.html").read_text("utf-8")
    assert "fictitious" in html.lower()

    dest = clone / "out"
    exp_res = runner.invoke(
        app,
        ["experiment", "export", exp, "--dest", str(dest), "--config", "config/e2e.yaml"],
    )
    assert exp_res.exit_code == ExitCode.OK, exp_res.output
    for name in ("events.jsonl", "manifest.json", "lineage.json"):
        assert (dest / name).is_file()
    manifest = json.loads((dest / "manifest.json").read_text("utf-8"))
    assert "fictitious" in json.dumps(manifest).lower()
    assert list(dest.glob("*.csv"))
    assert (dest / "events.jsonl").read_text("utf-8").strip()


def test_mutation_of_a0_and_a3_yields_valid_children(clone: Path) -> None:
    cfg = load_config(Path("config/e2e.yaml"))
    catalog = _catalog(cfg, _registry(cfg.store.skills_dir))
    accepted = 0
    for name in ("a0_single.yaml", "a3_pipeline.yaml"):
        parent = load(clone / "architectures" / name)
        limits = _experiment_limits(cfg, parent)
        before = canonical_hash(parent)
        for seed in range(25):
            res = mutate(parent, random.Random(seed), catalog, limits)
            if res.accepted:
                accepted += 1
                assert res.architecture is not None
                assert validate(res.architecture, catalog, limits) == []
                assert canonical_hash(res.architecture) != before
                assert res.record.operator
            else:
                assert res.rejection
        assert canonical_hash(parent) == before
    assert accepted > 0
