"""Agent and experiment state machines, intent journal and session mapping.

* Every state change goes through one function that checks a transition table and writes the
  new state plus its event in a single writer transaction (Req 5.7, 5.8). An illegal request
  raises :class:`IllegalTransitionError` and changes nothing.
* A launch writes an ``intent_journal`` row (and the ``integration_sessions`` mapping
  ``cas_agent_id -> external_session_id``) before the upstream call (Req 5.4, 5.5). The unique key
  ``(attempt_id, action)`` guarantees at most one launch per attempt.
* Upstream sessions are closed in ``finally`` (Req 5.10, 1.11).
"""
from __future__ import annotations

import json
import sqlite3
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from cli_agentic_society.ids import new_id, parse_iso, utc_now_iso
from cli_agentic_society.storage import Store

LAUNCH_ACTION = "launch"


class AgentState(StrEnum):
    PENDING = "pending"
    RESERVED = "reserved"
    LAUNCHED = "launched"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    TIMED_OUT = "timed_out"
    CANCELLED = "cancelled"


class ExperimentState(StrEnum):
    DRAFT = "draft"
    VALIDATED = "validated"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"
    BLOCKED = "blocked"


_A = AgentState
_E = ExperimentState
_AGENT_END = frozenset({_A.COMPLETED, _A.FAILED, _A.TIMED_OUT, _A.CANCELLED})
_ABORT = frozenset({_A.FAILED, _A.CANCELLED, _A.TIMED_OUT})

AGENT_TRANSITIONS: dict[AgentState, frozenset[AgentState]] = {
    _A.PENDING: frozenset({_A.RESERVED, _A.FAILED, _A.CANCELLED}),
    _A.RESERVED: frozenset({_A.LAUNCHED}) | _ABORT,
    _A.LAUNCHED: frozenset({_A.RUNNING}) | _ABORT,
    _A.RUNNING: _AGENT_END,
    **{s: frozenset[AgentState]() for s in _AGENT_END},
}

EXPERIMENT_TRANSITIONS: dict[ExperimentState, frozenset[ExperimentState]] = {
    _E.DRAFT: frozenset({_E.VALIDATED, _E.BLOCKED, _E.CANCELLED}),
    _E.VALIDATED: frozenset({_E.RUNNING, _E.BLOCKED, _E.CANCELLED}),
    _E.RUNNING: frozenset({_E.COMPLETED, _E.FAILED, _E.CANCELLED, _E.BLOCKED}),
    _E.COMPLETED: frozenset(),
    _E.FAILED: frozenset(),
    _E.CANCELLED: frozenset(),
    _E.BLOCKED: frozenset(),
}


class LifecycleError(Exception):
    """Base class for lifecycle errors."""


class IllegalTransitionError(LifecycleError):
    def __init__(self, kind: str, entity_id: str, current: str, requested: str) -> None:
        super().__init__(f"illegal {kind} transition for {entity_id}: {current} -> {requested}")
        self.current = current
        self.requested = requested


class UnknownEntityError(LifecycleError):
    """The agent run or experiment does not exist."""


class LaunchRefusedError(LifecycleError):
    """A launch for this attempt was already journaled; it will not be repeated."""


@dataclass(frozen=True)
class Session:
    cas_agent_id: str
    backend: str
    external_session_id: str | None


def _event(
    *, event_type: str, experiment_id: str, run_id: str | None = None,
    agent_id: str | None = None, node_id: str | None = None, attempt: int | None = None,
    payload: dict[str, Any], now: str,
) -> dict[str, Any]:
    ev: dict[str, Any] = {
        "event_id": new_id("evt"), "schema_version": 1, "event_type": event_type,
        "timestamp": now, "experiment_id": experiment_id, "source": "cas", "payload": payload,
    }
    for key, val in (("run_id", run_id), ("agent_id", agent_id), ("node_id", node_id),
                     ("attempt", attempt)):
        if val is not None:
            ev[key] = val
    return ev


class Lifecycle:
    """State machines, intent journal and session mapping over one :class:`Store`."""

    def __init__(self, store: Store) -> None:
        self.store = store

    # ---- agent runs --------------------------------------------------------------------
    def create_agent_run(
        self, run_id: str, node_id: str, *, attempt: int = 1, role: str | None = None,
        attempt_id: str | None = None,
    ) -> str:
        """Insert a ``pending`` agent run and return its ``cas_agent_id``."""
        agent_id = new_id("agent")
        attempt_id = attempt_id or new_id("att")

        def work(conn: sqlite3.Connection) -> None:
            row = conn.execute(
                "SELECT experiment_id FROM runs WHERE run_id = ?", (run_id,)).fetchone()
            if row is None:
                raise UnknownEntityError(f"unknown run {run_id}")
            conn.execute(
                "INSERT INTO agent_runs (cas_agent_id, run_id, node_id, attempt_id, attempt, "
                "role, state) VALUES (?,?,?,?,?,?,?)",
                (agent_id, run_id, node_id, attempt_id, attempt, role, AgentState.PENDING.value))

        self.store.writer.run(work)
        return agent_id

    def agent_state(self, cas_agent_id: str) -> AgentState:
        rows = self.store.query(
            "SELECT state FROM agent_runs WHERE cas_agent_id = ?", (cas_agent_id,))
        if not rows:
            raise UnknownEntityError(f"unknown agent {cas_agent_id}")
        return AgentState(rows[0]["state"])

    def transition_agent(
        self, cas_agent_id: str, new_state: AgentState, *,
        error: dict[str, Any] | None = None, payload: dict[str, Any] | None = None,
    ) -> None:
        self.store.writer.run(
            lambda c: self._transition_agent_tx(c, cas_agent_id, new_state, error, payload))

    async def transition_agent_async(
        self, cas_agent_id: str, new_state: AgentState, *,
        error: dict[str, Any] | None = None, payload: dict[str, Any] | None = None,
    ) -> None:
        await self.store.writer.run_async(
            lambda c: self._transition_agent_tx(c, cas_agent_id, new_state, error, payload))

    def _transition_agent_tx(
        self, conn: sqlite3.Connection, cas_agent_id: str, new_state: AgentState,
        error: dict[str, Any] | None, payload: dict[str, Any] | None,
    ) -> None:
        new_state = AgentState(new_state)
        row = conn.execute(
            "SELECT a.state, a.run_id, a.node_id, a.attempt, a.started_at, r.experiment_id "
            "FROM agent_runs a JOIN runs r ON r.run_id = a.run_id WHERE a.cas_agent_id = ?",
            (cas_agent_id,)).fetchone()
        if row is None:
            raise UnknownEntityError(f"unknown agent {cas_agent_id}")
        current = AgentState(row["state"])
        if new_state not in AGENT_TRANSITIONS[current]:
            raise IllegalTransitionError("agent", cas_agent_id, current.value, new_state.value)
        now = utc_now_iso()
        started = row["started_at"]
        sets: list[str] = ["state = ?"]
        params: list[Any] = [new_state.value]
        if new_state is AgentState.RUNNING:
            started = now
            sets.append("started_at = ?")
            params.append(now)
        if new_state in _AGENT_END:
            sets.append("finished_at = ?")
            params.append(now)
            if started:
                ms = int((parse_iso(now) - parse_iso(started)).total_seconds() * 1000)
                sets.append("duration_ms = ?")
                params.append(max(ms, 0))
            if error is not None:
                sets.append("error_json = ?")
                params.append(json.dumps(error, sort_keys=True, separators=(",", ":")))
        conn.execute(f"UPDATE agent_runs SET {', '.join(sets)} WHERE cas_agent_id = ?",
                     (*params, cas_agent_id))
        # Event last: a failed JSONL write rolls the state change back.
        self.store.append_event_tx(conn, _event(
            event_type=f"agent.{new_state.value}", experiment_id=row["experiment_id"],
            run_id=row["run_id"], agent_id=cas_agent_id, node_id=row["node_id"],
            attempt=row["attempt"], now=now,
            payload={"from": current.value, "to": new_state.value, **(payload or {})}))

    # ---- experiments -------------------------------------------------------------------
    def experiment_state(self, experiment_id: str) -> ExperimentState:
        rows = self.store.query(
            "SELECT state FROM experiments WHERE experiment_id = ?", (experiment_id,))
        if not rows:
            raise UnknownEntityError(f"unknown experiment {experiment_id}")
        return ExperimentState(rows[0]["state"])

    def transition_experiment(
        self, experiment_id: str, new_state: ExperimentState, *,
        payload: dict[str, Any] | None = None,
    ) -> None:
        new_state = ExperimentState(new_state)

        def work(conn: sqlite3.Connection) -> None:
            row = conn.execute("SELECT state FROM experiments WHERE experiment_id = ?",
                               (experiment_id,)).fetchone()
            if row is None:
                raise UnknownEntityError(f"unknown experiment {experiment_id}")
            current = ExperimentState(row["state"])
            if new_state not in EXPERIMENT_TRANSITIONS[current]:
                raise IllegalTransitionError(
                    "experiment", experiment_id, current.value, new_state.value)
            now = utc_now_iso()
            conn.execute("UPDATE experiments SET state = ?, updated_at = ? WHERE experiment_id = ?",
                         (new_state.value, now, experiment_id))
            self.store.append_event_tx(conn, _event(
                event_type=f"experiment.{new_state.value}", experiment_id=experiment_id, now=now,
                payload={"from": current.value, "to": new_state.value, **(payload or {})}))

        self.store.writer.run(work)

    # ---- intent journal ----------------------------------------------------------------
    def journal_intent(
        self, *, attempt_id: str, experiment_id: str, action: str, run_id: str | None = None,
        cas_agent_id: str | None = None, detail: dict[str, Any] | None = None,
    ) -> bool:
        """Record an intent. Returns False if ``(attempt_id, action)`` already exists."""
        return self.store.writer.run(lambda c: self._journal_tx(
            c, attempt_id, experiment_id, action, run_id, cas_agent_id, detail))

    @staticmethod
    def _journal_tx(
        conn: sqlite3.Connection, attempt_id: str, experiment_id: str, action: str,
        run_id: str | None, cas_agent_id: str | None, detail: dict[str, Any] | None,
    ) -> bool:
        now = utc_now_iso()
        cur = conn.execute(
            "INSERT OR IGNORE INTO intent_journal (attempt_id, experiment_id, run_id, "
            "cas_agent_id, action, status, detail_json, created_at, updated_at) "
            "VALUES (?,?,?,?,?,'intended',?,?,?)",
            (attempt_id, experiment_id, run_id, cas_agent_id, action,
             json.dumps(detail or {}, sort_keys=True, separators=(",", ":")), now, now))
        return cur.rowcount == 1

    def set_intent_status(self, attempt_id: str, action: str, status: str) -> None:
        def work(conn: sqlite3.Connection) -> None:
            cur = conn.execute(
                "UPDATE intent_journal SET status = ?, updated_at = ? "
                "WHERE attempt_id = ? AND action = ?",
                (status, utc_now_iso(), attempt_id, action))
            if cur.rowcount == 0:
                raise UnknownEntityError(f"no intent for {attempt_id}/{action}")

        self.store.writer.run(work)

    def intent_status(self, attempt_id: str, action: str) -> str | None:
        rows = self.store.query(
            "SELECT status FROM intent_journal WHERE attempt_id = ? AND action = ?",
            (attempt_id, action))
        return rows[0]["status"] if rows else None

    def uncertain_intents(self, experiment_id: str) -> list[sqlite3.Row]:
        """Intents that may have reached upstream; reconcile these before any retry."""
        return self.store.query(
            "SELECT * FROM intent_journal WHERE experiment_id = ? "
            "AND status IN ('intended', 'uncertain')", (experiment_id,))

    # ---- session mapping ---------------------------------------------------------------
    def session(self, cas_agent_id: str) -> Session | None:
        rows = self.store.query(
            "SELECT backend, external_session_id FROM integration_sessions "
            "WHERE cas_agent_id = ?", (cas_agent_id,))
        if not rows:
            return None
        return Session(cas_agent_id, rows[0]["backend"], rows[0]["external_session_id"])

    def _set_session_state(self, cas_agent_id: str, state: str) -> None:
        self.store.writer.run(lambda c: c.execute(
            "UPDATE integration_sessions SET state = ?, updated_at = ? WHERE cas_agent_id = ?",
            (state, utc_now_iso(), cas_agent_id)))

    # ---- launch ------------------------------------------------------------------------
    async def launch(
        self, cas_agent_id: str, backend: str,
        launch_fn: Callable[[], Awaitable[str]],
    ) -> Session:
        """Journal the intent, call ``launch_fn`` once, record the session, mark ``launched``.

        ``launch_fn`` returns the external session id. The agent must be ``reserved``. If the
        intent for this attempt already exists, nothing is launched.
        """
        info = await self.store.writer.run_async(lambda c: self._prepare_launch(
            c, cas_agent_id, backend))
        attempt_id = info[0]
        try:
            external_id = await launch_fn()
        except Exception:
            self.set_intent_status(attempt_id, LAUNCH_ACTION, "failed")
            self._set_session_state(cas_agent_id, "failed")
            await self.transition_agent_async(
                cas_agent_id, AgentState.FAILED, error={"stage": "launch"})
            raise
        except BaseException:
            # Cancelled or interrupted mid-call: the session may exist upstream.
            self.set_intent_status(attempt_id, LAUNCH_ACTION, "uncertain")
            self._set_session_state(cas_agent_id, "uncertain")
            raise

        def record(conn: sqlite3.Connection) -> None:
            now = utc_now_iso()
            conn.execute(
                "UPDATE integration_sessions SET external_session_id = ?, state = 'launched', "
                "updated_at = ? WHERE cas_agent_id = ?", (external_id, now, cas_agent_id))
            conn.execute("UPDATE agent_runs SET external_session_id = ? WHERE cas_agent_id = ?",
                         (external_id, cas_agent_id))
            conn.execute(
                "UPDATE intent_journal SET status = 'launched', updated_at = ? "
                "WHERE attempt_id = ? AND action = ?", (now, attempt_id, LAUNCH_ACTION))
            self._transition_agent_tx(conn, cas_agent_id, AgentState.LAUNCHED, None,
                                      {"external_session_id": external_id, "backend": backend})

        await self.store.writer.run_async(record)
        return Session(cas_agent_id, backend, external_id)

    def _prepare_launch(
        self, conn: sqlite3.Connection, cas_agent_id: str, backend: str,
    ) -> tuple[str, str]:
        row = conn.execute(
            "SELECT a.state, a.attempt_id, a.run_id, r.experiment_id FROM agent_runs a "
            "JOIN runs r ON r.run_id = a.run_id WHERE a.cas_agent_id = ?",
            (cas_agent_id,)).fetchone()
        if row is None:
            raise UnknownEntityError(f"unknown agent {cas_agent_id}")
        if row["state"] != AgentState.RESERVED.value:
            raise IllegalTransitionError(
                "agent", cas_agent_id, row["state"], AgentState.LAUNCHED.value)
        if not self._journal_tx(conn, row["attempt_id"], row["experiment_id"], LAUNCH_ACTION,
                                row["run_id"], cas_agent_id, {"backend": backend}):
            raise LaunchRefusedError(f"launch already journaled for {row['attempt_id']}")
        now = utc_now_iso()
        conn.execute(
            "INSERT INTO integration_sessions (cas_agent_id, backend, attempt_id, state, "
            "created_at, updated_at) VALUES (?,?,?,'intended',?,?)",
            (cas_agent_id, backend, row["attempt_id"], now, now))
        return row["attempt_id"], row["experiment_id"]

    async def run_session(
        self, cas_agent_id: str, backend: str,
        launch_fn: Callable[[], Awaitable[str]],
        body: Callable[[Session], Awaitable[Any]],
        cleanup_fn: Callable[[Session], Awaitable[None]],
    ) -> Any:
        """Launch, run ``body`` and always call ``cleanup_fn`` for a launched session."""
        session = await self.launch(cas_agent_id, backend, launch_fn)
        try:
            await self.transition_agent_async(cas_agent_id, AgentState.RUNNING)
            return await body(session)
        finally:
            try:
                await cleanup_fn(session)
            finally:
                self._set_session_state(cas_agent_id, "closed")
