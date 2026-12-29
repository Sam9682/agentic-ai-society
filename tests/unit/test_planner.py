"""Run_Plan: pilot arithmetic, immutability, hash and CLI wiring (Req 14.2, 14.10, 14.11)."""
from __future__ import annotations

from pathlib import Path

import pytest
from typer.testing import CliRunner

from cli_agentic_society.cli import app
from cli_agentic_society.config import load_config
from cli_agentic_society.data import data_path
from cli_agentic_society.engine.planner import PlanError, build_plan, verify_plan_hash, write_plan
from cli_agentic_society.enums import ExitCode

ROOT = Path(__file__).resolve().parents[2]
runner = CliRunner()


@pytest.fixture(autouse=True)
def _in_root(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(ROOT)


@pytest.fixture
def cfg_path(tmp_path: Path) -> Path:
    p = tmp_path / "cfg.yaml"
    p.write_text(
        f"""schema_version: 1
runtime: mock
policy: {ROOT / "config/policies/strict.yaml"}
default_model: mock-small
models:
  mock-small: {{backend: mock, name: mock-small}}
store:
  runs_dir: {tmp_path / "runs"}
  db_path: {tmp_path / "runs/cas.sqlite"}
  architectures_dir: {data_path("architectures")}
  skills_dir: {data_path("skills")}
  hidden_tests_dir: {tmp_path / "hidden"}
""",
        encoding="utf-8",
    )
    return p


def test_pilot_plan_is_5175_runs_and_41_4m_tokens(cfg_path: Path) -> None:
    plan = build_plan(Path("experiments/cas_pilot.yaml"), load_config(cfg_path))
    assert [p.runs for p in plan.phases] == [3600, 1125, 450]
    assert plan.total_runs == 5175
    assert plan.token_ceiling == 41_400_000
    assert len(plan.tasks) == 300  # disjoint slices
    assert plan.estimated_cost is None
    assert verify_plan_hash(plan)


def test_smoke_and_calibration_task_counts(cfg_path: Path) -> None:
    cfg = load_config(cfg_path)
    assert len(build_plan(Path("experiments/smoke.yaml"), cfg).tasks) == 3
    assert len(build_plan(Path("experiments/calibration.yaml"), cfg).tasks) == 30
    assert build_plan(Path("experiments/ablations.yaml"), cfg).total_runs == 900


def test_plan_is_deterministic_and_write_is_immutable(cfg_path: Path) -> None:
    cfg = load_config(cfg_path)
    a = build_plan(Path("experiments/smoke.yaml"), cfg)
    b = build_plan(Path("experiments/smoke.yaml"), cfg)
    assert a.plan_hash == b.plan_hash
    path = write_plan(a)
    assert write_plan(b) == path
    path.write_text(path.read_text().replace(a.plan_hash, "sha256:" + "0" * 64))
    with pytest.raises(PlanError):
        write_plan(a)


def test_too_many_tasks_is_rejected(cfg_path: Path, tmp_path: Path) -> None:
    m = tmp_path / "m.yaml"
    m.write_text(
        "schema_version: 1\nname: big\nkind: smoke\n"
        f"dataset: {ROOT / 'benchmarks/manifests/cas-benchmark-v1.yaml'}\n"
        "tokens_per_run: 8000\nphases:\n  - {name: p, candidates: 1, task_count: 100000}\n",
        encoding="utf-8",
    )
    with pytest.raises(PlanError):
        build_plan(m, load_config(cfg_path))


def test_cli_plan_prints_summary(cfg_path: Path) -> None:
    args = ["experiment", "plan", "experiments/cas_pilot.yaml", "--config", str(cfg_path)]
    res = runner.invoke(app, args)
    assert res.exit_code == 0, res.output
    assert "runs: 5175" in res.output
    assert "token ceiling: 41400000" in res.output
    assert "plan hash: sha256:" in res.output


def test_cli_plan_over_policy_ceiling_exits_4(cfg_path: Path, tmp_path: Path) -> None:
    m = tmp_path / "m.yaml"
    m.write_text(
        "schema_version: 1\nname: big\nkind: smoke\n"
        f"dataset: {ROOT / 'benchmarks/manifests/cas-benchmark-v1.yaml'}\n"
        "tokens_per_run: 999999\nphases:\n  - {name: p, candidates: 1, task_count: 3}\n",
        encoding="utf-8",
    )
    res = runner.invoke(app, ["experiment", "plan", str(m), "--config", str(cfg_path)])
    assert res.exit_code == int(ExitCode.BUDGET_OR_SECURITY_BLOCK)
