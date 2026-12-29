"""Cancel, resume, emergency stop and retention (Req 10.9, 14.8)."""
from __future__ import annotations

import asyncio
import json
import re
from collections.abc import Iterator
from datetime import timedelta
from pathlib import Path

import pytest
from typer.testing import CliRunner

from cli_agentic_society.cli import app
from cli_agentic_society.data import data_path
from cli_agentic_society.domain.runtime import AgentHandle, AgentResult, ExternalState
from cli_agentic_society.engine.lifecycle import AgentState, ExperimentState, Lifecycle
from cli_agentic_society.engine.recovery import (
    Recovery,
    RecoveryError,
    apply_retention,
    retention_candidates,
)
from cli_agentic_society.enums import ExitCode
from cli_agentic_society.ids import to_iso, utc_now
from cli_agentic_society.storage.store import Store

ROOT = Path(__file__).resolve().parents[2]
runner = CliRunner()
SMOKE = ROOT / "experiments/smoke.yaml"


class FakeUpstream:
    """Upstream sessions with a scripted state; records cancels."""

    def __init__(self, states: dict[str, ExternalState]) -> None:
        self.states = states
        self.cancelled: list[str] = []

    async def reconcile(self, handle: AgentHandle) -> ExternalState:
        return self.states.get(
            handle.external_session_id, ExternalState(exists=False, status="unknown"))

    async def cancel(self, handle: AgentHandle, reason: str) -> None:
        self.cancelled.append(handle.external_session_id)


@pytest.fixture
def store(tmp_path: Path) -> Iterator[Store]:
    with Store(tmp_path / "runs/cas.sqlite", tmp_path / "runs", tmp_path / "hidden") as s:
        yield s


def _seed(store: Store, state: str = "running") -> Lifecycle:
    def work(c):
        c.execute("INSERT INTO experiments (experiment_id, name, runtime_mode, state, "
                  "created_at, updated_at) VALUES ('exp1','n','real',?,'t','t')", (state,))
        c.execute("INSERT INTO runs (run_id, experiment_id, architecture_hash, task_id, seed, "
                  "replicate, state) VALUES ('run1','exp1','h','t',1,0,'running')")

    store.writer.run(work)
    return Lifecycle(store)


def _launched(lc: Lifecycle, ext: str, attempt: str = "att1") -> str:
    agent = lc.create_agent_run("run1", "n1", attempt_id=attempt)
    lc.transition_agent(agent, AgentState.RESERVED)

    async def launch() -> str:
        return ext

    asyncio.run(lc.launch(agent, "cao", launch))
    return agent


def _cancel(store: Store, up: FakeUpstream | None, eid: str = "exp1"):
    return asyncio.run(Recovery(store, up).cancel(eid))  # type: ignore[arg-type]


def test_cancel_cancels_live_session_settles_budget_and_ends_cancelled(store: Store) -> None:
    lc = _seed(store)
    agent = _launched(lc, "ext-1")
    store.writer.run(lambda c: c.execute(
        "INSERT INTO budget_ledger (reservation_id, experiment_id, run_id, scope, dimension, "
        "reserved, created_at, updated_at) VALUES ('r1','exp1','run1','task','tokens',50,'t','t')"))
    up = FakeUpstream({"ext-1": ExternalState(external_session_id="ext-1", exists=True,
                                             status="running")})
    report = _cancel(store, up)
    assert up.cancelled == ["ext-1"] and report.cancelled == [agent] and report.clean
    assert lc.agent_state(agent) is AgentState.CANCELLED
    assert lc.experiment_state("exp1") is ExperimentState.CANCELLED
    assert lc.session(agent) is not None
    sess = store.query("SELECT state FROM integration_sessions")[0]["state"]
    assert sess == "closed"
    assert store.query("SELECT state FROM runs")[0]["state"] == "cancelled"
    led = store.query("SELECT consumed, released FROM budget_ledger")[0]
    assert (led["consumed"], led["released"]) == (50, 0)  # unknown usage: bound consumed


def test_cancel_adopts_finished_session_without_cancelling(store: Store) -> None:
    lc = _seed(store)
    agent = _launched(lc, "ext-1")
    done = AgentResult(status="completed", output={"answer": "x"}, external_session_id="ext-1",
                       provenance="test")
    up = FakeUpstream({"ext-1": ExternalState(external_session_id="ext-1", exists=True,
                                             status="completed", result=done)})
    report = _cancel(store, up)
    assert report.adopted == [agent] and up.cancelled == []
    assert lc.agent_state(agent) is AgentState.COMPLETED


def test_cancel_without_runtime_reports_unreleased_but_still_terminal(store: Store) -> None:
    lc = _seed(store)
    _launched(lc, "ext-1")
    report = _cancel(store, None)
    assert not report.clean and "ext-1" in report.unreleased[0]
    assert lc.experiment_state("exp1") is ExperimentState.CANCELLED


def test_cancel_finished_experiment_is_refused(store: Store) -> None:
    _seed(store, state="completed")
    with pytest.raises(RecoveryError):
        _cancel(store, None)


def test_uncertain_launch_blocks_resume_and_is_listed_on_cancel(store: Store) -> None:
    lc = _seed(store)
    agent = lc.create_agent_run("run1", "n1", attempt_id="att1")
    lc.transition_agent(agent, AgentState.RESERVED)
    lc.journal_intent(attempt_id="att1", experiment_id="exp1", action="launch", run_id="run1",
                      cas_agent_id=agent)
    up = FakeUpstream({})
    with pytest.raises(RecoveryError, match="duplicate"):
        asyncio.run(Recovery(store, up).prepare_resume("exp1"))  # type: ignore[arg-type]
    assert lc.agent_state(agent) is AgentState.RESERVED  # nothing was launched or changed
    report = _cancel(store, up)
    assert "att1" in report.unresolved[0] and lc.intent_status("att1", "launch") == "uncertain"


def test_resume_reconciles_missing_session_and_resets_interrupted_run(store: Store) -> None:
    lc = _seed(store)
    agent = _launched(lc, "ext-gone")
    report = asyncio.run(Recovery(store, FakeUpstream({})).prepare_resume("exp1"))  # type: ignore[arg-type]
    assert report.missing == [agent] and report.runs_reset == ["run1"]
    assert lc.agent_state(agent) is AgentState.FAILED
    assert store.query("SELECT state FROM runs")[0]["state"] == "pending"
    assert lc.experiment_state("exp1") is ExperimentState.RUNNING


def test_emergency_stop_cancels_every_active_experiment(store: Store) -> None:
    lc = _seed(store)
    store.writer.run(lambda c: c.execute(
        "INSERT INTO experiments (experiment_id, name, runtime_mode, state, created_at, "
        "updated_at) VALUES ('exp2','n','mock','validated','t','t')"))
    reports = asyncio.run(Recovery(store, None).emergency_stop())
    assert sorted(r.experiment_id for r in reports) == ["exp1", "exp2"]
    assert lc.experiment_state("exp1") is ExperimentState.CANCELLED
    assert lc.experiment_state("exp2") is ExperimentState.CANCELLED


def test_retention_selects_only_old_finished_regenerable_dirs(store: Store) -> None:
    _seed(store, state="completed")
    old = to_iso(utc_now() - timedelta(days=40))
    store.writer.run(lambda c: c.execute("UPDATE experiments SET updated_at = ?", (old,)))
    base = store.runs_dir / "exp1"
    for name in ("report", "export", "run_a", "keep"):
        (base / name).mkdir(parents=True)
        (base / name / "f.txt").write_text("x")
    (base / "events.jsonl").write_text("{}")
    found = retention_candidates(store, 30)
    assert sorted(p.name for p in found) == ["export", "report", "run_a"]
    assert retention_candidates(store, 60) == []
    assert apply_retention(found) == 3
    assert (base / "keep").exists() and (base / "events.jsonl").exists()


def test_retention_skips_active_experiments(store: Store) -> None:
    _seed(store, state="running")
    old = to_iso(utc_now() - timedelta(days=400))
    store.writer.run(lambda c: c.execute("UPDATE experiments SET updated_at = ?", (old,)))
    (store.runs_dir / "exp1/report").mkdir(parents=True)
    assert retention_candidates(store, 1) == []


# ---- CLI end to end on the mock runtime -------------------------------------------------


def _cfg(tmp_path: Path) -> Path:
    p = tmp_path / "cfg.yaml"
    p.write_text(
        f"""schema_version: 1
runtime: mock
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
  retention_days: 30
""",
        encoding="utf-8",
    )
    return p


@pytest.fixture
def smoke(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, str]:
    monkeypatch.chdir(ROOT)
    cfg = _cfg(tmp_path)
    res = runner.invoke(app, ["experiment", "run", str(SMOKE), "--config", str(cfg)])
    assert res.exit_code == 0, res.output
    m = re.search(r"experiment: (exp_[0-9a-f]+)", res.output)
    assert m
    return cfg, m.group(1)


def _interrupt(tmp_path: Path, eid: str, keep: int) -> None:
    """Make the finished experiment look like a crash that left only ``keep`` runs done."""
    with Store(tmp_path / "runs/cas.sqlite", tmp_path / "runs", tmp_path / "hidden") as s:
        ids = [r["run_id"] for r in s.query(
            "SELECT run_id FROM runs WHERE experiment_id = ? ORDER BY run_id", (eid,))]

        def work(c):
            for rid in ids[keep:]:
                c.execute("DELETE FROM evaluations WHERE run_id = ?", (rid,))
                c.execute("UPDATE runs SET state = 'running', finished_at = NULL WHERE run_id = ?",
                          (rid,))
            c.execute("UPDATE experiments SET state = 'running' WHERE experiment_id = ?", (eid,))

        s.writer.run(work)


def test_cli_resume_completes_interrupted_runs_without_new_run_rows(
    smoke: tuple[Path, str], tmp_path: Path
) -> None:
    cfg, eid = smoke
    with Store(tmp_path / "runs/cas.sqlite", tmp_path / "runs", tmp_path / "hidden") as s:
        before = {r["run_id"] for r in s.query("SELECT run_id FROM runs")}
    _interrupt(tmp_path, eid, keep=2)
    res = runner.invoke(app, ["experiment", "resume", eid, "--manifest", str(SMOKE),
                              "--config", str(cfg)])
    assert res.exit_code == ExitCode.OK, res.output
    assert f"{eid} (completed)" in res.output
    with Store(tmp_path / "runs/cas.sqlite", tmp_path / "runs", tmp_path / "hidden") as s:
        runs = s.query("SELECT run_id, state FROM runs")
        assert {r["run_id"] for r in runs} == before
        assert {r["state"] for r in runs} == {"completed"}
        assert s.query("SELECT COUNT(*) AS n FROM evaluations")[0]["n"] == len(before)


def test_cli_resume_refuses_completed_and_changed_manifest(
    smoke: tuple[Path, str], tmp_path: Path
) -> None:
    cfg, eid = smoke
    args = ["experiment", "resume", eid, "--manifest", str(SMOKE), "--config", str(cfg)]
    assert runner.invoke(app, args).exit_code == ExitCode.INVALID_CONFIG
    _interrupt(tmp_path, eid, keep=1)
    other = tmp_path / "other.yaml"
    other.write_text(SMOKE.read_text(encoding="utf-8").replace("seed: 42", "seed: 43"),
                     encoding="utf-8")
    res = runner.invoke(app, ["experiment", "resume", eid, "--manifest", str(other),
                              "--config", str(cfg)])
    assert res.exit_code == ExitCode.BUDGET_OR_SECURITY_BLOCK, res.output
    assert "changed" in res.output


def test_cli_cancel_status_and_emergency(smoke: tuple[Path, str], tmp_path: Path) -> None:
    cfg, eid = smoke
    res = runner.invoke(app, ["experiment", "cancel", eid, "--config", str(cfg)])
    assert res.exit_code == ExitCode.INVALID_CONFIG  # completed: nothing to cancel
    _interrupt(tmp_path, eid, keep=1)
    res = runner.invoke(app, ["experiment", "cancel", eid, "--config", str(cfg)])
    assert res.exit_code == ExitCode.OK, res.output
    status = runner.invoke(app, ["experiment", "status", eid, "--config", str(cfg)])
    data = json.loads(status.output)
    assert data["state"] == "cancelled" and "running" not in data["runs"]
    assert runner.invoke(app, ["experiment", "cancel", "--config", str(cfg)]).exit_code == 2
    res = runner.invoke(app, ["experiment", "cancel", "--emergency", "--config", str(cfg)])
    assert res.exit_code == ExitCode.OK and "0 experiment" in res.output


def test_cli_cleanup_lists_then_applies(smoke: tuple[Path, str], tmp_path: Path) -> None:
    cfg, eid = smoke
    old = to_iso(utc_now() - timedelta(days=90))
    with Store(tmp_path / "runs/cas.sqlite", tmp_path / "runs", tmp_path / "hidden") as s:
        s.writer.run(lambda c: c.execute("UPDATE experiments SET updated_at = ?", (old,)))
    target = tmp_path / "runs" / eid / "report"
    target.mkdir(parents=True, exist_ok=True)
    listing = runner.invoke(app, ["experiment", "cleanup", "--config", str(cfg)])
    assert "would delete" in listing.output and target.exists()
    runner.invoke(app, ["experiment", "cleanup", "--apply", "--config", str(cfg)])
    assert not target.exists()
