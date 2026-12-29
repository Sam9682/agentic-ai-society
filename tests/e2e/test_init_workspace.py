"""Initialised workspace runs offline outside the repository (packaged-defaults-and-init 3.3)."""
from __future__ import annotations

import re
import shutil
import sys
from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner

from cli_agentic_society.cli import app

REPO = Path(__file__).resolve().parents[2]
runner = CliRunner()


@pytest.fixture
def workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    ws = tmp_path / "ws"
    assert runner.invoke(app, ["init", str(ws)]).exit_code == 0
    shutil.copy(ws / "config/local.example.yaml", ws / "config/local.yaml")
    monkeypatch.chdir(ws)
    # The repository root must not be reachable through cwd or sys.path.
    monkeypatch.setattr(
        sys, "path", [p for p in sys.path if Path(p or ".").resolve() != REPO]
    )
    assert not Path.cwd().is_relative_to(REPO)
    return ws


def test_doctor_mock_from_workspace(workspace: Path) -> None:
    res = runner.invoke(app, ["doctor", "--runtime", "mock"])
    assert res.exit_code == 0, res.output


def test_skills_list_from_workspace(workspace: Path) -> None:
    res = runner.invoke(app, ["skills", "list"])
    assert res.exit_code == 0, res.output
    assert len([d for d in (workspace / "skills").iterdir() if d.is_dir()]) == 8
    for name in ("solver", "planner", "critic", "aggregator"):
        assert name in res.output
    assert len([ln for ln in res.output.splitlines() if ln.strip()]) >= 8


def test_workspace_config_uses_workspace_dirs(workspace: Path) -> None:
    cfg = yaml.safe_load((workspace / "config/local.yaml").read_text(encoding="utf-8"))
    assert cfg["store"]["skills_dir"] == "skills"
    assert cfg["store"]["schemas_dir"] == "schemas"


def test_smoke_experiment_from_workspace(workspace: Path) -> None:
    res = runner.invoke(
        app, ["experiment", "run", "experiments/smoke.yaml", "--runtime", "mock"]
    )
    assert res.exit_code == 0, res.output
    assert re.search(r"experiment: exp_[0-9a-f]+ \(completed\)", res.output)
    assert (workspace / "runs").is_dir()
