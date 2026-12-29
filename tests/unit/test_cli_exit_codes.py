"""CLI exit codes 0/2/3/4/5/6 and refusal paths (Req 5.3, 9.6, 14.4, 14.6, 14.7). Offline only."""
from __future__ import annotations

from pathlib import Path

import pytest
from typer.testing import CliRunner

from cli_agentic_society import cli
from cli_agentic_society.cli import app
from cli_agentic_society.data import data_path
from cli_agentic_society.engine.experiment import ExperimentInterrupted
from cli_agentic_society.enums import ExitCode

ROOT = Path(__file__).resolve().parents[2]
SMOKE = ROOT / "experiments/smoke.yaml"
runner = CliRunner()


@pytest.fixture(autouse=True)
def _in_root(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(ROOT)


def _cfg(tmp_path: Path, runtime: str = "mock", db: Path | None = None) -> Path:
    p = tmp_path / "cfg.yaml"
    p.write_text(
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
  db_path: {db or tmp_path / "runs/cas.sqlite"}
  architectures_dir: {data_path("architectures")}
  skills_dir: {data_path("skills")}
  hidden_tests_dir: {tmp_path / "hidden"}
""",
        encoding="utf-8",
    )
    return p


def _run(cfg: Path, manifest: Path, *extra: str):
    return runner.invoke(app, ["experiment", "run", str(manifest), "--config", str(cfg), *extra])


def test_exit_codes_have_documented_values() -> None:
    assert [int(c) for c in ExitCode] == [0, 2, 3, 4, 5, 6]


def test_exit_0_low_score_completed_experiment(tmp_path: Path) -> None:
    res = _run(_cfg(tmp_path), SMOKE)
    assert res.exit_code == 0, res.output
    assert "(completed)" in res.output
    # The mock runtime gives low scores; a low score is a result, not a failure.
    assert "score:" in res.output


def test_exit_2_invalid_config_and_missing_manifest(tmp_path: Path) -> None:
    assert runner.invoke(
        app, ["doctor", "--config", str(tmp_path / "none.yaml")]
    ).exit_code == ExitCode.INVALID_CONFIG
    res = _run(_cfg(tmp_path), tmp_path / "missing.yaml")
    assert res.exit_code == ExitCode.INVALID_CONFIG


def test_exit_2_unknown_runtime(tmp_path: Path) -> None:
    res = runner.invoke(
        app, ["experiment", "plan", str(SMOKE), "--config", str(_cfg(tmp_path)),
              "--runtime", "bogus"]
    )
    assert res.exit_code == ExitCode.INVALID_CONFIG


def test_exit_3_preflight_blocked_before_any_experiment(tmp_path: Path) -> None:
    res = _run(_cfg(tmp_path), ROOT / "experiments/ablations.yaml")
    assert res.exit_code == ExitCode.PREFLIGHT_BLOCKED
    assert "exp_" not in res.output


def test_exit_4_real_without_confirm(tmp_path: Path) -> None:
    res = _run(_cfg(tmp_path, "real"), SMOKE)
    assert res.exit_code == ExitCode.BUDGET_OR_SECURITY_BLOCK
    assert "--confirm" in res.output
    assert not (tmp_path / "runs/cas.sqlite").exists()


def test_resume_real_without_confirm_exit_4(tmp_path: Path) -> None:
    res = runner.invoke(
        app, ["experiment", "resume", "exp_x", "--config", str(_cfg(tmp_path, "real"))]
    )
    assert res.exit_code == ExitCode.BUDGET_OR_SECURITY_BLOCK


def test_exit_4_plan_hash_mismatch(tmp_path: Path) -> None:
    res = _run(_cfg(tmp_path), SMOKE, "--plan-hash", "sha256:" + "0" * 64)
    assert res.exit_code == ExitCode.BUDGET_OR_SECURITY_BLOCK


def test_strict_mode_real_refusal_without_backend_is_not_mock(tmp_path: Path) -> None:
    """Real + --confirm in strict mode without a usable backend refuses; no silent mock."""
    cfg = _cfg(tmp_path, "real")
    res = _run(cfg, SMOKE, "--confirm")
    assert res.exit_code in (ExitCode.BUDGET_OR_SECURITY_BLOCK, ExitCode.PREFLIGHT_BLOCKED)
    assert res.exit_code != ExitCode.OK
    assert "exp_" not in res.output
    assert "fictitious" not in res.output
    assert "mock runtime" not in res.output


def test_exit_5_runtime_error_when_store_cannot_open(tmp_path: Path) -> None:
    blocker = tmp_path / "blocker"
    blocker.write_text("a file, not a directory", encoding="utf-8")
    cfg = _cfg(tmp_path, db=blocker / "cas.sqlite")
    res = _run(cfg, SMOKE)
    assert res.exit_code == ExitCode.RUNTIME_ERROR


def test_exit_6_interrupted(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def _interrupt(self, *args, **kwargs):  # noqa: ANN001, ANN002, ANN003
        raise ExperimentInterrupted("exp_abc")

    monkeypatch.setattr(cli.ExperimentManager, "run", _interrupt)
    res = _run(_cfg(tmp_path), SMOKE)
    assert res.exit_code == ExitCode.INTERRUPTED
