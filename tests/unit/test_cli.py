"""CLI smoke tests: subcommand wiring, exit codes and refusal paths (offline, mock only)."""
from __future__ import annotations

from pathlib import Path

import pytest
from typer.testing import CliRunner

from cli_agentic_society.cli import app
from cli_agentic_society.data import data_path
from cli_agentic_society.enums import ExitCode

ROOT = Path(__file__).resolve().parents[2]
runner = CliRunner()


@pytest.fixture(autouse=True)
def _in_root(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(ROOT)


def _write_cfg(tmp_path: Path, runtime: str) -> Path:
    cfg = tmp_path / "cfg.yaml"
    cfg.write_text(
        f"""schema_version: 1
runtime: {runtime}
policy: {ROOT / "config/policies/strict.yaml"}
default_model: mock-small
models:
  mock-small: {{backend: mock, name: mock-small}}
  baseline-model: {{backend: mock, name: baseline-model}}
  default: {{backend: mock, name: default}}
store:
  runs_dir: {tmp_path / "runs"}
  db_path: {tmp_path / "runs/cas.sqlite"}
  architectures_dir: {data_path("architectures")}
  skills_dir: {data_path("skills")}
  hidden_tests_dir: {tmp_path / "hidden"}
""",
        encoding="utf-8",
    )
    return cfg


def test_skills_list_and_dry_run() -> None:
    res = runner.invoke(app, ["skills", "list"])
    assert res.exit_code == ExitCode.OK
    assert "planner" in res.output
    res = runner.invoke(app, ["skills", "sync", "--dry-run"])
    assert res.exit_code == ExitCode.OK
    assert "nothing written" in res.output


def test_architectures_validate_and_show(tmp_path: Path) -> None:
    cfg = _write_cfg(tmp_path, "mock")
    res = runner.invoke(
        app, ["architectures", "validate", str(data_path("architectures") / "a0_single.yaml"),
              "--config", str(cfg)]
    )
    assert res.exit_code == ExitCode.OK, res.output
    a0 = str(data_path("architectures") / "a0_single.yaml")
    res = runner.invoke(app, ["architectures", "show", a0])
    assert res.exit_code == ExitCode.OK
    assert "sha256:" in res.output


def test_invalid_architecture_exit_2(tmp_path: Path) -> None:
    bad = tmp_path / "bad.yaml"
    bad.write_text("not: an architecture\n", encoding="utf-8")
    res = runner.invoke(app, ["architectures", "show", str(bad)])
    assert res.exit_code == ExitCode.INVALID_CONFIG


def test_missing_config_exit_2(tmp_path: Path) -> None:
    res = runner.invoke(app, ["doctor", "--config", str(tmp_path / "none.yaml")])
    assert res.exit_code == ExitCode.INVALID_CONFIG


def test_real_run_without_confirm_is_refused(tmp_path: Path) -> None:
    cfg = _write_cfg(tmp_path, "real")
    manifest = tmp_path / "m.yaml"
    manifest.write_text("x: 1\n", encoding="utf-8")
    res = runner.invoke(app, ["experiment", "run", str(manifest), "--config", str(cfg)])
    assert res.exit_code == ExitCode.BUDGET_OR_SECURITY_BLOCK


def test_status_without_database_exit_2(tmp_path: Path) -> None:
    cfg = _write_cfg(tmp_path, "mock")
    res = runner.invoke(app, ["experiment", "status", "exp1", "--config", str(cfg)])
    assert res.exit_code == ExitCode.INVALID_CONFIG


def test_benchmark_build(tmp_path: Path) -> None:
    out = tmp_path / "m.yaml"
    res = runner.invoke(app, ["benchmark", "build", "--per-cell", "1", "--out", str(out)])
    assert res.exit_code == ExitCode.OK, res.output
    assert out.exists()
