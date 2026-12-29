"""ExperimentManager and `cas experiment run` (Req 14.3, 14.4, 14.7, 14.9, 16.1, 16.5-16.7)."""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from typer.testing import CliRunner

from cli_agentic_society.cli import app
from cli_agentic_society.data import data_path
from cli_agentic_society.enums import ExitCode
from cli_agentic_society.storage.store import Store

ROOT = Path(__file__).resolve().parents[2]
runner = CliRunner()
DATASET = ROOT / "benchmarks/manifests/cas-benchmark-v1.yaml"


@pytest.fixture(autouse=True)
def _in_root(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(ROOT)


def _cfg(tmp_path: Path, runtime: str = "mock") -> Path:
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
  db_path: {tmp_path / "runs/cas.sqlite"}
  architectures_dir: {data_path("architectures")}
  skills_dir: {data_path("skills")}
  hidden_tests_dir: {tmp_path / "hidden"}
""",
        encoding="utf-8",
    )
    return p


def _run(cfg: Path, manifest: Path, *extra: str):
    return runner.invoke(
        app, ["experiment", "run", str(manifest), "--config", str(cfg), *extra]
    )


def _plan_hash(cfg: Path, manifest: Path) -> str:
    res = runner.invoke(app, ["experiment", "plan", str(manifest), "--config", str(cfg)])
    assert res.exit_code == 0, res.output
    m = re.search(r"plan hash: (sha256:[0-9a-f]{64})", res.output)
    assert m
    return m.group(1)


def _outcomes(tmp_path: Path, exp_id: str) -> list[tuple]:
    with Store(tmp_path / "runs/cas.sqlite", tmp_path / "runs", tmp_path / "hidden") as s:
        rows = s.query(
            "SELECT r.task_id, r.seed, r.architecture_hash, r.state, e.success, e.score "
            "FROM runs r LEFT JOIN evaluations e ON e.run_id = r.run_id "
            "WHERE r.experiment_id = ? ORDER BY r.task_id, r.seed, r.architecture_hash",
            (exp_id,),
        )
        return [tuple(r) for r in rows]


def _exp_id(output: str) -> str:
    m = re.search(r"experiment: (exp_[0-9a-f]+)", output)
    assert m, output
    return m.group(1)


def test_smoke_runs_on_mock_and_low_score_still_exits_0(tmp_path: Path) -> None:
    cfg = _cfg(tmp_path)
    res = _run(cfg, ROOT / "experiments/smoke.yaml")
    assert res.exit_code == ExitCode.OK, res.output
    assert "fictitious" in res.output
    assert "(completed)" in res.output
    rows = _outcomes(tmp_path, _exp_id(res.output))
    assert len(rows) == 6  # 2 architectures x 3 tasks
    assert all(r[3] == "completed" for r in rows)
    # Same tasks and seeds for both architectures.
    by_task: dict[str, set[int]] = {}
    for task, seed, *_ in rows:
        by_task.setdefault(task, set()).add(seed)
    assert all(len(seeds) == 1 for seeds in by_task.values())


def test_plan_hash_mismatch_is_refused(tmp_path: Path) -> None:
    cfg = _cfg(tmp_path)
    res = _run(cfg, ROOT / "experiments/smoke.yaml", "--plan-hash", "sha256:" + "0" * 64)
    assert res.exit_code == ExitCode.BUDGET_OR_SECURITY_BLOCK
    assert not (tmp_path / "runs/cas.sqlite").exists() or "exp_" not in res.output


def test_matching_plan_hash_is_accepted(tmp_path: Path) -> None:
    cfg = _cfg(tmp_path)
    manifest = ROOT / "experiments/smoke.yaml"
    res = _run(cfg, manifest, "--plan-hash", _plan_hash(cfg, manifest))
    assert res.exit_code == ExitCode.OK, res.output


def test_real_mode_needs_confirm_then_plan_hash_and_never_falls_back(tmp_path: Path) -> None:
    cfg = _cfg(tmp_path, "real")
    manifest = ROOT / "experiments/smoke.yaml"
    assert _run(cfg, manifest).exit_code == ExitCode.BUDGET_OR_SECURITY_BLOCK
    res = _run(cfg, manifest, "--confirm")
    assert res.exit_code in (ExitCode.BUDGET_OR_SECURITY_BLOCK, ExitCode.PREFLIGHT_BLOCKED)
    assert "exp_" not in res.output  # nothing was started


def test_rerun_is_deterministic_and_records_versions(tmp_path: Path) -> None:
    cfg = _cfg(tmp_path)
    manifest = ROOT / "experiments/smoke.yaml"
    first = _run(cfg, manifest)
    second = _run(cfg, manifest)
    assert first.exit_code == second.exit_code == 0
    a, b = _exp_id(first.output), _exp_id(second.output)
    assert a != b and f"rerun of: {a}" in second.output
    assert _outcomes(tmp_path, a) == _outcomes(tmp_path, b)
    rec = json.loads((tmp_path / "runs" / b / "manifest.json").read_text())
    assert rec["rerun_of"] == a
    assert rec["versions"]["python"] and rec["randomness"]["manifest_seed"] == 42
    assert (tmp_path / "runs" / b / "comparison.json").exists()


def _test_phase_manifest(tmp_path: Path) -> Path:
    m = tmp_path / "m.yaml"
    m.write_text(
        "schema_version: 1\nname: frz\nkind: pilot\n"
        f"dataset: {DATASET}\nseed: 7\ntokens_per_run: 8000\ndisjoint_tasks: true\n"
        "phases:\n"
        "  - {name: validation, architectures: [a0_single.yaml], task_count: 1}\n"
        "  - {name: final_test, candidates: 1, task_count: 1}\n",
        encoding="utf-8",
    )
    return m


def test_test_phase_blocked_until_frozen_then_runs_once(tmp_path: Path) -> None:
    cfg = _cfg(tmp_path)
    manifest = _test_phase_manifest(tmp_path)
    res = _run(cfg, manifest)
    assert res.exit_code == ExitCode.BUDGET_OR_SECURITY_BLOCK  # no freeze.json
    assert "exp_" not in res.output

    plan_dir = next((tmp_path / "runs").glob("frz-*"))
    (plan_dir / "freeze.json").write_text(
        json.dumps({"selected_configurations": ["a0_single.yaml"]}), encoding="utf-8"
    )
    ok = _run(cfg, manifest)
    assert ok.exit_code == ExitCode.OK, ok.output
    assert (plan_dir / "test_evaluation.json").exists()
    with Store(tmp_path / "runs/cas.sqlite", tmp_path / "runs", tmp_path / "hidden") as s:
        splits = [r["split"] for r in s.query("SELECT split FROM evaluations")]
    assert splits.count("test") <= 1

    again = _run(cfg, manifest)
    assert again.exit_code == ExitCode.BUDGET_OR_SECURITY_BLOCK  # final test runs once


def test_search_only_phase_is_refused_before_starting(tmp_path: Path) -> None:
    res = _run(_cfg(tmp_path), ROOT / "experiments/ablations.yaml")
    assert res.exit_code == ExitCode.PREFLIGHT_BLOCKED
    assert "exp_" not in res.output


def test_report_command_writes_dashboard(tmp_path: Path) -> None:
    cfg = _cfg(tmp_path)
    res = _run(cfg, ROOT / "experiments/smoke.yaml")
    exp = _exp_id(res.output)
    rep = runner.invoke(app, ["experiment", "report", exp, "--config", str(cfg)])
    assert rep.exit_code == 0, rep.output
    assert (tmp_path / "runs" / exp / "report" / "dashboard.html").exists()
