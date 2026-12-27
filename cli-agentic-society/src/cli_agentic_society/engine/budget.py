"""Budget controller and ledger (Requirement 9).

Reservations run in one ``BEGIN IMMEDIATE`` transaction on the store's single writer, so
concurrent requests serialize and the limit check cannot be raced.

Ledger conventions (table ``budget_ledger``, one row per ``(reservation_id, dimension)``):

* Limited dimensions (``tokens``, ``llm_calls``, ``wall_ms``, ``concurrency``, ``tool_calls``,
  ``gpu_ms``) hold ``reserved``, ``consumed`` and ``released``. Usage against a limit is
  ``sum(reserved - released)``. On reconcile ``released = reserved - consumed``; an overrun
  raises ``reserved`` to ``consumed`` so the overrun still counts. ``concurrency`` is released
  in full on reconcile or release.
* Informational dimensions (``input_tokens``, ``output_tokens``, ``cached_tokens``,
  ``reasoning_tokens``, ``tool_calls``, ``gpu_ms``, ``cost_real_micro``,
  ``cost_estimated_micro``) are stored separately with ``reserved = 0``, so they never count
  against a limit and are never summed with each other. Unknown values get no row.
* ``total_billable_tokens = input_tokens + output_tokens``. ``cached_tokens`` is a subset of
  input and ``reasoning_tokens`` a subset of output (as providers report them), so neither
  is added.
* If a request's usage is unavailable, the reserved bound is consumed (Req 9.1).
"""
from __future__ import annotations

import sqlite3
from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum

from cli_agentic_society.domain.usage import Usage, UsageProvenance
from cli_agentic_society.enums import EnforcementMode, ExitCode
from cli_agentic_society.ids import new_id, to_iso, utc_now
from cli_agentic_society.storage import Store

COST_SCALE = 1_000_000  # cost stored as integer micro-units
CONCURRENCY = "concurrency"
LIMIT_DIMENSIONS = ("tokens", "llm_calls", "wall_ms", CONCURRENCY, "tool_calls", "gpu_ms")


class Scope(StrEnum):
    TASK = "task"
    SEARCH = "search"


class Comparability(StrEnum):
    STRICT = "strict"
    OBSERVATIONAL = "observational"


class BudgetError(Exception):
    """Misuse of the ledger (unknown reservation, request_id reused)."""


class PreflightError(Exception):
    """Strict mode cannot start because limits are not verified as enforced."""

    exit_code = ExitCode.BUDGET_OR_SECURITY_BLOCK


def total_billable_tokens(usage: Usage) -> int | None:
    """Input + output; ``cached`` and ``reasoning`` are subsets and not added.

    Returns None when input or output is unknown.
    """
    if usage.input_tokens is None or usage.output_tokens is None:
        return None
    return usage.input_tokens + usage.output_tokens


@dataclass(frozen=True)
class ReserveResult:
    granted: bool
    reservation_id: str | None
    scope: Scope
    comparability: Comparability
    reason: str | None = None
    dimension: str | None = None  # dimension that caused the refusal


@dataclass(frozen=True)
class ReconcileResult:
    reservation_id: str
    request_id: str
    consumed: dict[str, int] = field(default_factory=dict)
    duplicate: bool = False
    comparability: Comparability = Comparability.STRICT


class BudgetController:
    """Ledger-backed budget with separate task and search scopes.

    ``limits`` maps scope to ``{dimension: limit}``. A missing dimension is unlimited.
    The task scope is enforced per run (``run_id``), except ``concurrency`` which is counted
    across the experiment. The search scope is counted across the experiment.
    """

    def __init__(
        self,
        store: Store,
        experiment_id: str,
        limits: Mapping[Scope | str, Mapping[str, int]],
        *,
        mode: EnforcementMode = EnforcementMode.STRICT,
    ) -> None:
        self.store = store
        self.experiment_id = experiment_id
        self.limits: dict[Scope, dict[str, int]] = {Scope(k): dict(v) for k, v in limits.items()}
        for scope_limits in self.limits.values():
            for dim, value in scope_limits.items():
                if dim not in LIMIT_DIMENSIONS:
                    raise ValueError(f"unknown limit dimension: {dim}")
                if value < 0:
                    raise ValueError(f"negative limit for {dim}")
        self.mode = EnforcementMode(mode)
        self.comparability = (
            Comparability.STRICT if self.mode is EnforcementMode.STRICT
            else Comparability.OBSERVATIONAL
        )

    # ---- preflight ---------------------------------------------------------------------
    def preflight(self, *, enforced_token_limit_verified: bool) -> Comparability:
        """Strict: refuse (exit code 4) if a token limit is set but enforcement is unverified.

        Observational: allow it and tag the experiment ``observational``.
        """
        has_token_limit = any("tokens" in v for v in self.limits.values())
        if self.mode is EnforcementMode.STRICT:
            if has_token_limit and not enforced_token_limit_verified:
                raise PreflightError(
                    "strict mode: enforced_token_limit is not verified; refusing to start"
                )
            return self.comparability
        if has_token_limit and not enforced_token_limit_verified:
            self._tag_experiment()
        return self.comparability

    def _tag_experiment(self) -> None:
        now = to_iso(utc_now())
        self.store.writer.run(lambda c: c.execute(
            "UPDATE experiments SET comparability = 'observational', updated_at = ? "
            "WHERE experiment_id = ?", (now, self.experiment_id)))

    # ---- reserve -----------------------------------------------------------------------
    def reserve(
        self,
        scope: Scope | str,
        amounts: Mapping[str, int],
        *,
        run_id: str | None = None,
    ) -> ReserveResult:
        """Atomically reserve ``amounts`` or refuse. Refusal writes nothing."""
        scope = Scope(scope)
        amounts = dict(amounts)
        for dim, value in amounts.items():
            if dim not in LIMIT_DIMENSIONS:
                raise ValueError(f"unknown dimension: {dim}")
            if value < 0:
                raise ValueError(f"negative amount for {dim}")
        if scope is Scope.TASK and run_id is None:
            raise ValueError("task scope requires run_id")
        scope_limits = self.limits.get(scope, {})
        if CONCURRENCY in scope_limits:
            amounts.setdefault(CONCURRENCY, 1)

        def work(conn: sqlite3.Connection) -> ReserveResult:
            for dim, amount in amounts.items():
                limit = scope_limits.get(dim)
                if limit is None:
                    continue
                used = self._used(conn, scope, dim, run_id)
                if used + amount > limit:
                    return ReserveResult(
                        False, None, scope, self.comparability,
                        f"{dim}: {used} used + {amount} requested exceeds limit {limit}", dim)
            rid = new_id("rsv")
            now = to_iso(utc_now())
            for dim, amount in amounts.items():
                conn.execute(
                    "INSERT INTO budget_ledger (reservation_id, experiment_id, run_id, scope, "
                    "dimension, reserved, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?)",
                    (rid, self.experiment_id, run_id, scope.value, dim, amount, now, now))
            return ReserveResult(True, rid, scope, self.comparability)

        return self.store.writer.run(work)

    def _used(self, conn: sqlite3.Connection, scope: Scope, dim: str, run_id: str | None) -> int:
        sql = (
            "SELECT COALESCE(SUM(reserved - released), 0) FROM budget_ledger "
            "WHERE experiment_id = ? AND scope = ? AND dimension = ?"
        )
        params: list[object] = [self.experiment_id, scope.value, dim]
        if scope is Scope.TASK and dim != CONCURRENCY:
            sql += " AND run_id = ?"
            params.append(run_id)
        return int(conn.execute(sql, params).fetchone()[0])

    # ---- reconcile / release -----------------------------------------------------------
    def reconcile(
        self,
        reservation_id: str,
        request_id: str,
        usage: Usage | None = None,
        *,
        tool_calls: int | None = None,
        gpu_ms: int | None = None,
        wall_ms: int | None = None,
    ) -> ReconcileResult:
        """Settle a reservation with observed usage, once per ``request_id``.

        Repeating the same ``(reservation_id, request_id)`` returns the stored result and
        changes nothing. A ``request_id`` already used by another reservation is an error.
        """
        def work(conn: sqlite3.Connection) -> ReconcileResult:
            rows = conn.execute(
                "SELECT dimension, reserved, consumed, request_id FROM budget_ledger "
                "WHERE reservation_id = ?", (reservation_id,)).fetchall()
            if not rows:
                raise BudgetError(f"unknown reservation: {reservation_id}")
            other = conn.execute(
                "SELECT 1 FROM budget_ledger WHERE request_id = ? AND reservation_id != ?",
                (request_id, reservation_id)).fetchone()
            if other:
                raise BudgetError(f"request_id {request_id!r} already counted elsewhere")
            settled = {r["request_id"] for r in rows if r["request_id"] is not None}
            if settled:
                if settled != {request_id}:
                    raise BudgetError(f"reservation {reservation_id} already reconciled")
                return ReconcileResult(
                    reservation_id, request_id,
                    {r["dimension"]: r["consumed"] for r in rows},
                    duplicate=True, comparability=self.comparability)

            reserved = {r["dimension"]: r["reserved"] for r in rows}
            observed = self._observed(usage, tool_calls, gpu_ms, wall_ms)
            now = to_iso(utc_now())
            consumed: dict[str, int] = {}
            for dim, bound in reserved.items():
                if dim == CONCURRENCY:
                    used, new_reserved = 0, bound
                else:
                    used = observed.get(dim, bound)  # unavailable: consume the reserved bound
                    new_reserved = max(bound, used)
                consumed[dim] = used
                conn.execute(
                    "UPDATE budget_ledger SET reserved = ?, consumed = ?, released = ?, "
                    "request_id = ?, updated_at = ? WHERE reservation_id = ? AND dimension = ?",
                    (new_reserved, used, new_reserved - used if dim != CONCURRENCY else bound,
                     request_id, now, reservation_id, dim))
            head = conn.execute(
                "SELECT run_id, scope FROM budget_ledger WHERE reservation_id = ? LIMIT 1",
                (reservation_id,)).fetchone()
            for dim, value in self._informational(usage, observed).items():
                if dim in reserved:
                    continue
                consumed[dim] = value
                conn.execute(
                    "INSERT INTO budget_ledger (reservation_id, experiment_id, run_id, scope, "
                    "dimension, reserved, consumed, released, request_id, created_at, "
                    "updated_at) VALUES (?,?,?,?,?,0,?,0,?,?,?)",
                    (reservation_id, self.experiment_id, head["run_id"], head["scope"], dim,
                     value, request_id, now, now))
            return ReconcileResult(reservation_id, request_id, consumed,
                                   comparability=self.comparability)

        return self.store.writer.run(work)

    @staticmethod
    def _observed(
        usage: Usage | None, tool_calls: int | None, gpu_ms: int | None, wall_ms: int | None,
    ) -> dict[str, int]:
        """Observed values for limited dimensions; absent keys mean unknown."""
        out: dict[str, int] = {"llm_calls": 1}
        if usage is not None:
            total = total_billable_tokens(usage)
            if total is not None:
                out["tokens"] = total
        for key, value in (("tool_calls", tool_calls), ("gpu_ms", gpu_ms), ("wall_ms", wall_ms)):
            if value is not None:
                out[key] = value
        return out

    @staticmethod
    def _informational(usage: Usage | None, observed: Mapping[str, int]) -> dict[str, int]:
        info: dict[str, int] = {}
        if usage is not None:
            for name in ("input_tokens", "output_tokens", "cached_tokens", "reasoning_tokens"):
                value = getattr(usage, name)
                if value is not None:
                    info[name] = value
            if usage.cost is not None:
                key = ("cost_estimated_micro"
                       if usage.usage_provenance is UsageProvenance.ESTIMATED
                       else "cost_real_micro")
                info[key] = round(usage.cost * COST_SCALE)
        for key in ("tool_calls", "gpu_ms", "wall_ms"):
            if key in observed:
                info[key] = observed[key]
        return info

    def release(self, reservation_id: str) -> None:
        """Release an unused reservation in full (for example after a cancelled call)."""
        now = to_iso(utc_now())

        def work(conn: sqlite3.Connection) -> None:
            cur = conn.execute(
                "UPDATE budget_ledger SET released = reserved, updated_at = ? "
                "WHERE reservation_id = ? AND request_id IS NULL", (now, reservation_id))
            if cur.rowcount == 0:
                raise BudgetError(f"unknown or already settled reservation: {reservation_id}")

        self.store.writer.run(work)

    # ---- queries -----------------------------------------------------------------------
    def used(self, scope: Scope | str, dimension: str, *, run_id: str | None = None) -> int:
        scope = Scope(scope)
        return self.store.read(lambda c: self._used(c, scope, dimension, run_id))

    def is_exhausted(self, scope: Scope | str, *, run_id: str | None = None) -> bool:
        """True when any non-concurrency limit of ``scope`` is fully used.

        The stop policy uses this for the search scope to cancel remaining sessions (Req 9.9).
        """
        scope = Scope(scope)
        for dim, limit in self.limits.get(scope, {}).items():
            if dim != CONCURRENCY and self.used(scope, dim, run_id=run_id) >= limit:
                return True
        return False

    def totals(self, scope: Scope | str, *, run_id: str | None = None) -> dict[str, int]:
        """Consumed per dimension, kept separate (never summed across dimensions)."""
        sql = ("SELECT dimension, COALESCE(SUM(consumed), 0) AS n FROM budget_ledger "
               "WHERE experiment_id = ? AND scope = ?")
        params: list[object] = [self.experiment_id, Scope(scope).value]
        if run_id is not None:
            sql += " AND run_id = ?"
            params.append(run_id)
        rows = self.store.query(sql + " GROUP BY dimension", tuple(params))
        return {r["dimension"]: int(r["n"]) for r in rows}
