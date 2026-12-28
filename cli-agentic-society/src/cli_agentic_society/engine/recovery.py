"""Cancel, resume reconciliation, emergency stop and retention (Requirements 10.9, 14.8).

* Reconciliation correlates every non-terminal agent run with its upstream session through
  ``RuntimeAdapter.reconcile``. A session that already finished is *adopted* (its outcome is
  recorded). A live session is *cancelled*. A session that upstream does not know is closed as
  missing. Nothing here launches a session.
* A launch whose result is unknown (intent journaled, no external session id) cannot be
  correlated. Resume refuses while such launches exist, so a duplicate is never started
  silently. Cancel still completes and lists them as needing manual cleanup.
* Reservations left open by a crash are settled at their reserved bound, like a call with
  unavailable usage (Req 9.1), so the budget is never under-counted.
* Cancel and emergency stop end in a terminal experiment state. Sessions that could not be
  released (no runtime available, upstream error) are reported, never assumed released.
* Retention removes only regenerable artifact directories of finished experiments, and only
  when the caller asks to apply it.
"""
from __future__ import annotations

import shutil
import sqlite3
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path
from typing import Any

from cli_agentic_society.domain.runtime import AgentHandle
from cli_agentic_society.engine.lifecycle import (
    AgentState,
    ExperimentState,
    Lifecycle,
    LifecycleError,
)
from cli_agentic_society.ids import parse_iso, utc_now, utc_now_iso
from cli_agentic_society.runtime.base import RuntimeAdapter
from cli_agentic_society.storage.store import Store

RUN_TERMINAL = frozenset({"completed", "failed", "timed_out", "cancelled"})
EXPERIMENT_ACTIVE = frozenset({
    ExperimentState.DRAFT, ExperimentState.VALIDATED, ExperimentState.RUNNING})
_AGENT_OPEN = (AgentState.PENDING, AgentState.RESERVED, AgentState.LAUNCHED, AgentState.RUNNING)
# Artifact directories under runs/<experiment_id> that can be regenerated from the database.
RETENTION_DIRS = ("report", "export")
RETENTION_PREFIXES = ("run_", "agent_")


class RecoveryError(Exception):
    """Recovery cannot proceed safely."""


@dataclass
class RecoveryReport:
    experiment_id: str
    adopted: list[str] = field(default_factory=list)
    cancelled: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    unreleased: list[str] = field(default_factory=list)  # needs operator cleanup
    unresolved: list[str] = field(default_factory=list)  # launch outcome unknown
    runs_reset: list[str] = field(default_factory=list)
    runs_cancelled: list[str] = field(default_factory=list)
    reservations_settled: int = 0
    state: str | None = None

    @property
    def clean(self) -> bool:
        return not self.unreleased and not self.unresolved


class Recovery:
    def __init__(self, store: Store, runtime: RuntimeAdapter | None = None) -> None:
        self.store = store
        self.runtime = runtime
        self.lifecycle = Lifecycle(store)

    # ---- reconciliation ----------------------------------------------------------------
    def _open_agents(self, experiment_id: str) -> list[sqlite3.Row]:
        marks = ",".join("?" for _ in _AGENT_OPEN)
        return self.store.query(
            "SELECT a.cas_agent_id, a.attempt_id, a.state, a.external_session_id, "
            "s.external_session_id AS session_external, s.state AS session_state "
            "FROM agent_runs a JOIN runs r ON r.run_id = a.run_id "
            "LEFT JOIN integration_sessions s ON s.cas_agent_id = a.cas_agent_id "
            f"WHERE r.experiment_id = ? AND a.state IN ({marks}) ORDER BY a.cas_agent_id",
            (experiment_id, *(s.value for s in _AGENT_OPEN)))

    async def reconcile_sessions(
        self, experiment_id: str, report: RecoveryReport, reason: str
    ) -> None:
        for row in self._open_agents(experiment_id):
            agent_id = str(row["cas_agent_id"])
            ext = row["external_session_id"] or row["session_external"]
            if ext is None:
                await self._no_session(row, report)
                continue
            if self.runtime is None:
                report.unreleased.append(f"{agent_id}: {ext} (no runtime adapter to release it)")
                continue
            handle = AgentHandle(external_session_id=str(ext), cas_agent_id=agent_id)
            try:
                external = await self.runtime.reconcile(handle)
                if not external.exists:
                    await self._close(agent_id, AgentState.FAILED,
                                      {"stage": "recovery", "reason": "session_missing"})
                    report.missing.append(agent_id)
                elif external.result is not None:
                    final = AgentState(external.result.status.value)
                    await self._close(agent_id, final, {"stage": "recovery", "reason": "adopted"})
                    report.adopted.append(agent_id)
                else:
                    await self.runtime.cancel(handle, reason)
                    await self._close(agent_id, AgentState.CANCELLED,
                                      {"stage": "recovery", "reason": reason})
                    report.cancelled.append(agent_id)
            except Exception as exc:  # upstream or state error: report, keep going
                report.unreleased.append(f"{agent_id}: {ext} ({type(exc).__name__})")

    async def _no_session(self, row: sqlite3.Row, report: RecoveryReport) -> None:
        agent_id = str(row["cas_agent_id"])
        attempt_id = str(row["attempt_id"])
        intent = self.lifecycle.intent_status(attempt_id, "launch")
        if intent in ("intended", "uncertain"):
            # The upstream call may have created a session we cannot name.
            self.lifecycle.set_intent_status(attempt_id, "launch", "uncertain")
            report.unresolved.append(f"{agent_id}: launch outcome unknown (attempt {attempt_id})")
            return
        # Nothing reached upstream.
        if intent is not None:
            self.lifecycle.set_intent_status(attempt_id, "launch", "cancelled")
        await self._close(agent_id, AgentState.CANCELLED,
                          {"stage": "recovery", "reason": "never_launched"})
        report.cancelled.append(agent_id)

    async def _close(self, agent_id: str, final: AgentState, error: dict[str, Any]) -> None:
        state = self.lifecycle.agent_state(agent_id)
        if final in (AgentState.COMPLETED,) and state is AgentState.LAUNCHED:
            await self.lifecycle.transition_agent_async(agent_id, AgentState.RUNNING)
        elif final is AgentState.COMPLETED and state in (AgentState.PENDING, AgentState.RESERVED):
            final = AgentState.CANCELLED
        await self.lifecycle.transition_agent_async(
            agent_id, final, error=None if final is AgentState.COMPLETED else error,
            payload={"recovery": error["reason"]})
        self.store.writer.run(lambda c: c.execute(
            "UPDATE integration_sessions SET state = 'closed', updated_at = ? "
            "WHERE cas_agent_id = ?", (utc_now_iso(), agent_id)))
        intent = {AgentState.COMPLETED: "completed", AgentState.CANCELLED: "cancelled"}.get(
            final, "failed")
        row = self.store.query("SELECT attempt_id FROM agent_runs WHERE cas_agent_id = ?",
                               (agent_id,))
        if row and self.lifecycle.intent_status(str(row[0]["attempt_id"]), "launch"):
            self.lifecycle.set_intent_status(str(row[0]["attempt_id"]), "launch", intent)

    def settle_reservations(self, experiment_id: str) -> int:
        """Settle reservations a crash left open, at their bound. Returns how many."""
        def work(conn: sqlite3.Connection) -> int:
            rows = conn.execute(
                "SELECT reservation_id, dimension, reserved FROM budget_ledger "
                "WHERE experiment_id = ? AND request_id IS NULL AND released < reserved "
                "AND consumed = 0", (experiment_id,)).fetchall()
            now = utc_now_iso()
            ids: set[str] = set()
            for r in rows:
                rid = r["reservation_id"]
                ids.add(rid)
                if r["dimension"] == "concurrency":
                    consumed, released = 0, r["reserved"]
                else:
                    consumed, released = r["reserved"], 0
                conn.execute(
                    "UPDATE budget_ledger SET consumed = ?, released = ?, request_id = ?, "
                    "updated_at = ? WHERE reservation_id = ? AND dimension = ?",
                    (consumed, released, f"recovery:{rid}", now, rid, r["dimension"]))
            return len(ids)

        return self.store.writer.run(work)

    # ---- runs --------------------------------------------------------------------------
    def _open_runs(self, experiment_id: str) -> list[str]:
        marks = ",".join("?" for _ in RUN_TERMINAL)
        return [str(r["run_id"]) for r in self.store.query(
            f"SELECT run_id FROM runs WHERE experiment_id = ? AND state NOT IN ({marks}) "
            "ORDER BY run_id", (experiment_id, *sorted(RUN_TERMINAL)))]

    def _set_runs(self, run_ids: list[str], state: str, *, finished: bool) -> None:
        now = utc_now_iso()

        def work(conn: sqlite3.Connection) -> None:
            for rid in run_ids:
                if finished:
                    conn.execute("UPDATE runs SET state = ?, finished_at = ? WHERE run_id = ?",
                                 (state, now, rid))
                else:
                    conn.execute("UPDATE runs SET state = ?, started_at = NULL, "
                                 "finished_at = NULL WHERE run_id = ?", (state, rid))

        self.store.writer.run(work)

    # ---- operations --------------------------------------------------------------------
    def _experiment_state(self, experiment_id: str) -> ExperimentState:
        try:
            return self.lifecycle.experiment_state(experiment_id)
        except LifecycleError as exc:
            raise RecoveryError(str(exc)) from exc

    async def cancel(self, experiment_id: str, reason: str = "cancelled") -> RecoveryReport:
        """Release sessions and budget, cancel open runs, end in ``cancelled``.

        Repeating it on a cancelled experiment retries the release of leftovers.
        """
        state = self._experiment_state(experiment_id)
        if state not in EXPERIMENT_ACTIVE and state is not ExperimentState.CANCELLED:
            raise RecoveryError(f"experiment {experiment_id} is already {state.value}")
        report = RecoveryReport(experiment_id)
        await self.reconcile_sessions(experiment_id, report, reason)
        report.reservations_settled = self.settle_reservations(experiment_id)
        open_runs = self._open_runs(experiment_id)
        self._set_runs(open_runs, "cancelled", finished=True)
        report.runs_cancelled = open_runs
        if state is not ExperimentState.CANCELLED:
            self.lifecycle.transition_experiment(
                experiment_id, ExperimentState.CANCELLED,
                payload={"reason": reason, "unreleased": len(report.unreleased),
                         "unresolved": len(report.unresolved)})
        report.state = ExperimentState.CANCELLED.value
        return report

    async def emergency_stop(self, reason: str = "emergency_stop") -> list[RecoveryReport]:
        """Cancel every active experiment. One failing experiment does not stop the others."""
        reports: list[RecoveryReport] = []
        marks = ",".join("?" for _ in EXPERIMENT_ACTIVE)
        rows = self.store.query(
            f"SELECT experiment_id FROM experiments WHERE state IN ({marks}) "
            "ORDER BY experiment_id", tuple(s.value for s in EXPERIMENT_ACTIVE))
        for row in rows:
            eid = str(row["experiment_id"])
            try:
                reports.append(await self.cancel(eid, reason))
            except Exception as exc:
                failed = RecoveryReport(eid)
                failed.unreleased.append(f"{eid}: stop failed ({type(exc).__name__}: {exc})")
                reports.append(failed)
        return reports

    async def prepare_resume(self, experiment_id: str) -> RecoveryReport:
        """Reconcile after a crash, and reset interrupted runs so they can be re-executed.

        Raises :class:`RecoveryError` if the experiment is not ``running`` or if a session
        cannot be released or a launch cannot be correlated (relaunching could duplicate it).
        """
        state = self._experiment_state(experiment_id)
        if state is not ExperimentState.RUNNING:
            raise RecoveryError(
                f"experiment {experiment_id} is {state.value}; only a running (interrupted) "
                "experiment can be resumed")
        report = RecoveryReport(experiment_id)
        await self.reconcile_sessions(experiment_id, report, "resume_reconcile")
        report.reservations_settled = self.settle_reservations(experiment_id)
        if not report.clean:
            raise RecoveryError(
                "cannot resume without risking duplicate sessions: "
                + "; ".join(report.unresolved + report.unreleased)
                + ". Run `experiment cancel` and clean up manually.")
        open_runs = self._open_runs(experiment_id)
        self._set_runs(open_runs, "pending", finished=False)
        report.runs_reset = open_runs
        report.state = state.value
        return report


# ---- retention -----------------------------------------------------------------------------


def retention_candidates(store: Store, retention_days: int) -> list[Path]:
    """Artifact directories of finished experiments older than ``retention_days``."""
    cutoff = utc_now() - timedelta(days=retention_days)
    finished = [s.value for s in ExperimentState if s not in EXPERIMENT_ACTIVE]
    marks = ",".join("?" for _ in finished)
    rows = store.query(
        f"SELECT experiment_id, updated_at FROM experiments WHERE state IN ({marks})",
        tuple(finished))
    out: list[Path] = []
    for row in rows:
        if parse_iso(str(row["updated_at"])) > cutoff:
            continue
        base = store.runs_dir / str(row["experiment_id"])
        if not base.is_dir():
            continue
        for child in sorted(base.iterdir()):
            if child.is_dir() and not child.is_symlink() and (
                child.name in RETENTION_DIRS or child.name.startswith(RETENTION_PREFIXES)
            ):
                out.append(child)
    return out


def apply_retention(paths: list[Path]) -> int:
    """Delete the given directories. Returns the number removed."""
    for p in paths:
        shutil.rmtree(p)
    return len(paths)
