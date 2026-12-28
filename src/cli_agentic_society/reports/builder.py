"""ReportBuilder: JSON and CSV reports plus the data model behind them (Requirement 15).

The builder only reads the store. Everything it shows is derived from stored rows and events:

* success is counted over *expected* tasks (one expected slot per planned run); failures,
  timeouts and missing runs stay visible and are never dropped (15.2);
* costs are never summed across currencies and a total is ``None`` when any usage is missing
  (15.3, 15.4); the missing share is reported next to every cost;
* mock experiments carry ``fictitious = True`` and a banner text (15.9).
"""
from __future__ import annotations

import json
import math
import random
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from cli_agentic_society.evaluator.kpis import (
    cost_per_success,
    costs_by_currency,
    latency_p50_p95,
    measurement_coverage,
    success_rate,
)
from cli_agentic_society.ids import to_iso, utc_now
from cli_agentic_society.storage.store import Store
from cli_agentic_society.telemetry.export import AAP_STATE_FILE, _atomic_write, _write_csv

REPORT_SCHEMA_VERSION = 1
FICTITIOUS_BANNER = "FICTITIOUS DATA: mock runtime results, not real measurements"
BOOTSTRAP_RESAMPLES = 2000
_TIMEOUT_STATES = frozenset({"timed_out", "timeout"})
_MISSING_STATES = frozenset({"", "pending", "running", "launched", "reserved", "uncertain"})
_SCORE_KEYS = ("score", "mean_score", "success_rate", "quality")


class ReportError(ValueError):
    """The report cannot be produced."""


@dataclass(frozen=True)
class ReportFilters:
    """Filters by experiment, family, domain, model and status (15.1). ``None`` means all."""

    experiments: tuple[str, ...] | None = None
    families: tuple[str, ...] | None = None
    domains: tuple[str, ...] | None = None
    models: tuple[str, ...] | None = None
    statuses: tuple[str, ...] | None = None

    def as_dict(self) -> dict[str, list[str] | None]:
        return {
            k: (list(v) if v is not None else None)
            for k, v in (
                ("experiments", self.experiments), ("families", self.families),
                ("domains", self.domains), ("models", self.models), ("statuses", self.statuses),
            )
        }


# ---- small helpers ----------------------------------------------------------------------


def _loads(text: str | None, default: Any) -> Any:
    if not text:
        return default
    try:
        return json.loads(text)
    except (TypeError, ValueError):
        return default


def _num(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _mean(values: Sequence[float]) -> float | None:
    return math.fsum(values) / len(values) if values else None


def wilson_interval(successes: int, n: int, z: float = 1.959964) -> tuple[float, float] | None:
    """95% Wilson interval for a proportion; ``None`` when there is no expected task."""
    if n <= 0:
        return None
    p = min(successes, n) / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return (max(0.0, centre - half), min(1.0, centre + half))


def bootstrap_mean_ci(
    values: Sequence[float], seed: int = 0, n_resamples: int = BOOTSTRAP_RESAMPLES
) -> tuple[float, float] | None:
    """Seeded percentile bootstrap 95% interval of the mean; ``None`` without values."""
    if not values:
        return None
    if len(values) == 1:
        return (values[0], values[0])
    rng = random.Random(seed)
    n = len(values)
    means = sorted(
        math.fsum(values[rng.randrange(n)] for _ in range(n)) / n for _ in range(n_resamples)
    )

    def pct(q: float) -> float:
        pos = q * (len(means) - 1)
        lo, hi = math.floor(pos), math.ceil(pos)
        return means[lo] + (means[hi] - means[lo]) * (pos - lo)

    return (pct(0.025), pct(0.975))


def classify_run(state: str | None, success: int | None, has_evaluation: bool) -> str:
    """One of ``success``, ``failure``, ``timeout``, ``missing``."""
    s = (state or "").lower()
    if success == 1:
        return "success"
    if s in _TIMEOUT_STATES:
        return "timeout"
    if s in _MISSING_STATES:
        return "missing"
    if s == "completed" and not has_evaluation:
        return "missing"
    return "failure"


def _model_of(spec: Mapping[str, Any]) -> str | None:
    ref = spec.get("model_ref")
    if isinstance(ref, str):
        return ref
    if isinstance(ref, Mapping):
        for k in ("id", "name", "model", "model_id"):
            if isinstance(ref.get(k), str):
                return str(ref[k])
        return json.dumps(ref, sort_keys=True)
    return None


def _pareto_front(points: Sequence[tuple[str, float, float]]) -> set[str]:
    """Keys not dominated when maximizing quality (idx 1) and minimizing cost (idx 2)."""
    front: set[str] = set()
    for key, q, c in points:
        dominated = any(
            (q2 >= q and c2 <= c) and (q2 > q or c2 < c)
            for k2, q2, c2 in points if k2 != key
        )
        if not dominated:
            front.add(key)
    return front


# ---- builder ----------------------------------------------------------------------------


class ReportBuilder:
    """Builds the report data model from a :class:`Store` and writes JSON and CSV outputs."""

    def __init__(self, store: Store, *, bootstrap_seed: int = 0) -> None:
        self.store = store
        self.bootstrap_seed = bootstrap_seed

    # -- public API ----------------------------------------------------------------------

    def build(
        self,
        experiment_ids: Iterable[str] | None = None,
        filters: ReportFilters | None = None,
        *,
        aap_status: str | None = None,
    ) -> dict[str, Any]:
        """Return the full report data model as a JSON-serializable dict."""
        filters = filters or ReportFilters()
        wanted = tuple(experiment_ids) if experiment_ids is not None else filters.experiments
        exps = self._experiments(wanted)
        if wanted:
            missing = sorted(set(wanted) - {e["experiment_id"] for e in exps})
            if missing:
                raise ReportError(f"unknown experiment: {missing[0]}")
        if filters.experiments is not None:
            exps = [e for e in exps if e["experiment_id"] in filters.experiments]
        exp_ids = [e["experiment_id"] for e in exps]
        runs = self._runs(exp_ids, filters)
        run_ids = {r["run_id"] for r in runs}
        by_arch = self._group_by_arch(runs)

        usage = self._usage(run_ids)
        agents = self._agent_runs(run_ids)
        messages = self._messages(run_ids)
        fictitious = bool(exps) and all(
            e["fictitious"] or e["runtime_mode"] == "mock" for e in exps
        )
        any_fictitious = any(e["fictitious"] or e["runtime_mode"] == "mock" for e in exps)
        perf = self._performance(runs, by_arch)
        costs = self._costs(runs, by_arch, usage, exp_ids)
        latency = self._latency(runs, by_arch)
        return {
            "schema_version": REPORT_SCHEMA_VERSION,
            "generated_at": to_iso(utc_now()),
            "filters": filters.as_dict(),
            "experiments": [
                {k: e[k] for k in (
                    "experiment_id", "name", "runtime_mode", "comparability", "state",
                    "manifest_hash", "plan_hash")} | {"fictitious": bool(e["fictitious"])}
                for e in exps
            ],
            "fictitious": any_fictitious,
            "banner": FICTITIOUS_BANNER if any_fictitious else None,
            "all_fictitious": fictitious,
            "performance": perf,
            "costs": costs,
            "agent_activity": self._agent_activity(agents, usage),
            "communication_graph": self._communication(messages),
            "gantt": self._gantt(agents),
            "traces": self._traces(run_ids),
            "latency": latency,
            "pareto": self._pareto(perf, costs),
            "topology": self._topology(perf, by_arch),
            "swarm_evolution": self._swarm(exp_ids, run_ids),
            "search": self._search(exp_ids),
            "governance": self._governance(exp_ids, run_ids, runs, usage, aap_status),
        }

    def write_json(self, report: Mapping[str, Any], dest: Path) -> Path:
        dest = Path(dest)
        text = json.dumps(report, sort_keys=True, indent=2, ensure_ascii=False) + "\n"
        _atomic_write(dest, text.encode("utf-8"))
        return dest

    def write_csv(self, report: Mapping[str, Any], dest_dir: Path) -> dict[str, Path]:
        """Write one flat CSV per report section into ``dest_dir``."""
        dest_dir = Path(dest_dir)
        out: dict[str, Path] = {}
        for name, (cols, rows) in _csv_tables(report).items():
            path = dest_dir / f"{name}.csv"
            _write_csv(path, cols, rows)
            out[name] = path
        return out

    def dashboard_rows(
        self,
        experiment_ids: Iterable[str] | None = None,
        filters: ReportFilters | None = None,
    ) -> list[dict[str, Any]]:
        """One row per expected run, used by the dashboard filters (15.1)."""
        filters = filters or ReportFilters()
        wanted = tuple(experiment_ids) if experiment_ids is not None else filters.experiments
        exps = self._experiments(wanted)
        if filters.experiments is not None:
            exps = [e for e in exps if e["experiment_id"] in filters.experiments]
        fict = {
            e["experiment_id"]: bool(e["fictitious"] or e["runtime_mode"] == "mock")
            for e in exps
        }
        return [
            {
                "run_id": r["run_id"], "experiment_id": r["experiment_id"],
                "family": r["family"], "domain": r["domain"], "model": r["model"],
                "state": r["state"], "status": r["class"], "class": r["class"],
                "score": r["score"], "duration_ms": r["duration_ms"],
                "fictitious": fict.get(r["experiment_id"], False),
            }
            for r in self._runs(list(fict), filters)
        ]

    def write_html(
        self,
        report: Mapping[str, Any],
        dest: Path,
        rows: Sequence[Mapping[str, Any]],
    ) -> Path:
        """Write the static self-contained dashboard (15.9, 15.10)."""
        from cli_agentic_society.reports.dashboard import render_dashboard

        dest = Path(dest)
        _atomic_write(dest, render_dashboard(report, rows).encode("utf-8"))
        return dest

    def build_and_write(
        self,
        dest_dir: Path,
        experiment_ids: Iterable[str] | None = None,
        filters: ReportFilters | None = None,
        *,
        aap_status: str | None = None,
    ) -> dict[str, Any]:
        report = self.build(experiment_ids, filters, aap_status=aap_status)
        dest_dir = Path(dest_dir)
        rows = self.dashboard_rows(experiment_ids, filters)
        return {
            "report": report,
            "json": self.write_json(report, dest_dir / "report.json"),
            "csv": self.write_csv(report, dest_dir),
            "html": self.write_html(report, dest_dir / "dashboard.html", rows),
        }

    # -- loading -------------------------------------------------------------------------

    def _experiments(self, wanted: Sequence[str] | None) -> list[dict[str, Any]]:
        rows = self.store.query("SELECT * FROM experiments ORDER BY experiment_id")
        out = [dict(r) for r in rows]
        if wanted:
            out = [e for e in out if e["experiment_id"] in set(wanted)]
        return out

    def _runs(self, exp_ids: Sequence[str], f: ReportFilters) -> list[dict[str, Any]]:
        if not exp_ids:
            return []
        marks = ",".join("?" * len(exp_ids))
        rows = self.store.query(
            "SELECT r.*, a.family AS family, a.architecture_id AS architecture_id, "
            "a.version AS arch_version, a.spec_json AS spec_json, "
            "(SELECT t.domain FROM tasks t WHERE t.task_id = r.task_id LIMIT 1) AS domain, "
            "(SELECT MAX(e.success) FROM evaluations e WHERE e.run_id = r.run_id) AS success, "
            "(SELECT AVG(e.score) FROM evaluations e WHERE e.run_id = r.run_id) AS score, "
            "(SELECT COUNT(*) FROM evaluations e WHERE e.run_id = r.run_id) AS n_eval "
            f"FROM runs r LEFT JOIN architecture_versions a "
            f"ON a.architecture_hash = r.architecture_hash "
            f"WHERE r.experiment_id IN ({marks}) ORDER BY r.run_id",
            tuple(exp_ids),
        )
        out: list[dict[str, Any]] = []
        for row in rows:
            r = dict(row)
            spec = _loads(r.pop("spec_json", None), {})
            r["model"] = _model_of(spec) if isinstance(spec, dict) else None
            r["spec"] = spec if isinstance(spec, dict) else {}
            r["class"] = classify_run(r["state"], r["success"], bool(r["n_eval"]))
            if f.families is not None and r["family"] not in f.families:
                continue
            if f.domains is not None and r["domain"] not in f.domains:
                continue
            if f.models is not None and r["model"] not in f.models:
                continue
            if f.statuses is not None and r["state"] not in f.statuses \
                    and r["class"] not in f.statuses:
                continue
            out.append(r)
        return out

    @staticmethod
    def _group_by_arch(
        runs: Sequence[dict[str, Any]],
    ) -> dict[tuple[str, str], list[dict[str, Any]]]:
        groups: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
        for r in runs:
            groups[(r["experiment_id"], r["architecture_hash"])].append(r)
        return dict(sorted(groups.items()))

    def _in_runs(
        self, sql_prefix: str, run_ids: set[str], key: str = "run_id"
    ) -> list[dict[str, Any]]:
        rows = self.store.query(sql_prefix)
        return [dict(r) for r in rows if r[key] in run_ids]

    def _usage(self, run_ids: set[str]) -> list[dict[str, Any]]:
        return self._in_runs("SELECT * FROM usage_records ORDER BY request_id", run_ids)

    def _agent_runs(self, run_ids: set[str]) -> list[dict[str, Any]]:
        return self._in_runs("SELECT * FROM agent_runs ORDER BY run_id, cas_agent_id", run_ids)

    def _messages(self, run_ids: set[str]) -> list[dict[str, Any]]:
        return self._in_runs("SELECT * FROM messages ORDER BY run_id, sequence", run_ids)

    def _events(
        self, exp_ids: Sequence[str], types: Iterable[str] | None = None
    ) -> list[dict[str, Any]]:
        wanted = set(types) if types is not None else None
        out: list[dict[str, Any]] = []
        for exp in exp_ids:
            rows = self.store.query(
                "SELECT event_type, timestamp, experiment_id, run_id, agent_id, node_id, "
                "source, duration_ms, payload_json, seq FROM events "
                "WHERE experiment_id = ? ORDER BY seq", (exp,))
            for r in rows:
                if wanted is None or r["event_type"] in wanted:
                    d = dict(r)
                    ev = _loads(d.pop("payload_json"), {})
                    d["payload"] = ev.get("payload", {}) if isinstance(ev, dict) else {}
                    out.append(d)
        return out

    # -- performance (15.2) --------------------------------------------------------------

    def _perf_block(self, runs: Sequence[dict[str, Any]]) -> dict[str, Any]:
        expected = len(runs)
        counts = Counter(r["class"] for r in runs)
        successes = counts["success"]
        scores = [float(r["score"]) for r in runs if r["score"] is not None]
        sr = success_rate(successes, expected)
        ci = wilson_interval(successes, expected)
        score_ci = bootstrap_mean_ci(scores, self.bootstrap_seed)
        return {
            "expected_tasks": expected,
            "successes": successes,
            "failures": counts["failure"],
            "timeouts": counts["timeout"],
            "missing": counts["missing"],
            "success_rate": sr,
            "success_rate_ic95": list(ci) if ci else None,
            "mean_score": _mean(scores),
            "mean_score_ic95": list(score_ci) if score_ci else None,
            "scored_runs": len(scores),
        }

    def _performance(
        self, runs: Sequence[dict[str, Any]],
        by_arch: Mapping[tuple[str, str], list[dict[str, Any]]],
    ) -> dict[str, Any]:
        archs = []
        for (exp, h), rs in by_arch.items():
            first = rs[0]
            by_domain: dict[str, list[dict[str, Any]]] = defaultdict(list)
            by_seed: dict[int, list[dict[str, Any]]] = defaultdict(list)
            for r in rs:
                by_domain[r["domain"] or "unknown"].append(r)
                by_seed[r["seed"]].append(r)
            archs.append({
                "experiment_id": exp,
                "architecture_hash": h,
                "architecture_id": first["architecture_id"],
                "family": first["family"],
                "model": first["model"],
                **self._perf_block(rs),
                "per_domain": {d: self._perf_block(v) for d, v in sorted(by_domain.items())},
                "per_seed": {str(s): self._perf_block(v) for s, v in sorted(by_seed.items())},
            })
        return {"overall": self._perf_block(list(runs)), "by_architecture": archs}

    # -- costs (15.3, 15.4) --------------------------------------------------------------

    def _cost_block(
        self, runs: Sequence[dict[str, Any]], usage: Sequence[dict[str, Any]]
    ) -> dict[str, Any]:
        n_runs = len(runs)
        successes = sum(1 for r in runs if r["class"] == "success")
        by_run: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for u in usage:
            by_run[u["run_id"]].append(u)
        runs_without_usage = sum(1 for r in runs if r["run_id"] not in by_run)
        observed = sum(
            1 for u in usage
            if u["usage_provenance"] != "unavailable"
            and u["input_tokens"] is not None and u["output_tokens"] is not None
        )
        expected_usage = len(usage) + runs_without_usage
        cov = measurement_coverage(observed, expected_usage)
        costs = [(u["cost_real"], u["currency"]) for u in usage]
        unknown_cost = sum(1 for c, cur in costs if c is None or cur is None) + runs_without_usage
        per_currency = costs_by_currency(costs)
        complete = unknown_cost == 0 and bool(usage)
        in_tok = [u["input_tokens"] for u in usage if u["input_tokens"] is not None]
        out_tok = [u["output_tokens"] for u in usage if u["output_tokens"] is not None]
        # Cost per run only for single-currency data; never mix currencies (15.4).
        single = len(per_currency) == 1
        total = next(iter(per_currency.values())) if single else None
        currency = next(iter(per_currency)) if single else None
        est = costs_by_currency((u["cost_estimated"], u["currency"]) for u in usage)
        return {
            "runs": n_runs,
            "usage_records": len(usage),
            "runs_without_usage": runs_without_usage,
            "input_tokens": sum(in_tok) if in_tok else None,
            "output_tokens": sum(out_tok) if out_tok else None,
            "input_tokens_missing": sum(1 for u in usage if u["input_tokens"] is None),
            "output_tokens_missing": sum(1 for u in usage if u["output_tokens"] is None),
            "cost_by_currency": per_currency,
            "estimated_cost_by_currency": est,
            "currency": currency,
            "total_cost": total if complete else None,
            "partial_cost": total,
            "cost_is_complete": complete,
            "cost_per_run": (
                total / n_runs if (complete and total is not None and n_runs) else None),
            "cost_per_success": cost_per_success(total if complete else None, successes),
            "measurement_coverage": cov,
            "missing_share": (1.0 - cov) if cov is not None else None,
            "provenance": dict(Counter(u["usage_provenance"] for u in usage)),
        }

    def _search_cost(self, exp_ids: Sequence[str]) -> dict[str, Any]:
        out: dict[str, dict[str, dict[str, int]]] = {"search": {}, "task": {}}
        for exp in exp_ids:
            for r in self.store.query(
                "SELECT scope, dimension, SUM(reserved) AS reserved, SUM(consumed) AS consumed, "
                "SUM(released) AS released FROM budget_ledger WHERE experiment_id = ? "
                "GROUP BY scope, dimension", (exp,)
            ):
                d = out[r["scope"]].setdefault(
                    r["dimension"], {"reserved": 0, "consumed": 0, "released": 0})
                for k in d:
                    d[k] += int(r[k] or 0)
        return out

    def _costs(
        self, runs: Sequence[dict[str, Any]],
        by_arch: Mapping[tuple[str, str], list[dict[str, Any]]],
        usage: Sequence[dict[str, Any]], exp_ids: Sequence[str],
    ) -> dict[str, Any]:
        arch_run_ids = {k: {r["run_id"] for r in v} for k, v in by_arch.items()}
        archs = []
        for key, rs in by_arch.items():
            u = [x for x in usage if x["run_id"] in arch_run_ids[key]]
            archs.append({
                "experiment_id": key[0], "architecture_hash": key[1],
                **self._cost_block(rs, u),
            })
        return {
            "overall": self._cost_block(list(runs), usage),
            "by_architecture": archs,
            "budget": self._search_cost(exp_ids),
        }

    # -- agent activity, communication, Gantt, traces (15.5) -----------------------------

    def _agent_activity(
        self, agents: Sequence[dict[str, Any]], usage: Sequence[dict[str, Any]]
    ) -> dict[str, Any]:
        by_agent: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for u in usage:
            if u["cas_agent_id"]:
                by_agent[u["cas_agent_id"]].append(u)
        rows = []
        roles: dict[str, dict[str, Any]] = {}
        for a in agents:
            us = by_agent.get(a["cas_agent_id"], [])
            calls = len(us)
            tools = sum(u["tool_calls"] or 0 for u in us)
            tin = sum(u["input_tokens"] or 0 for u in us)
            tout = sum(u["output_tokens"] or 0 for u in us)
            rows.append({
                "cas_agent_id": a["cas_agent_id"], "run_id": a["run_id"],
                "node_id": a["node_id"], "role": a["role"], "state": a["state"],
                "attempt": a["attempt"], "duration_ms": a["duration_ms"],
                "llm_calls": calls, "tool_calls": tools,
                "input_tokens": tin, "output_tokens": tout,
            })
            role = a["role"] or "unknown"
            b = roles.setdefault(role, {
                "role": role, "agents": 0, "durations_ms": [], "llm_calls": 0, "tool_calls": 0})
            b["agents"] += 1
            b["llm_calls"] += calls
            b["tool_calls"] += tools
            if a["duration_ms"] is not None:
                b["durations_ms"].append(a["duration_ms"])
        per_role = []
        for role in sorted(roles):
            b = roles[role]
            d = b.pop("durations_ms")
            per_role.append({
                **b, "total_duration_ms": sum(d), "mean_duration_ms": _mean(d),
                "duration_missing": b["agents"] - len(d),
            })
        return {"agents": rows, "per_role": per_role}

    def _communication(self, messages: Sequence[dict[str, Any]]) -> dict[str, Any]:
        edges: dict[tuple[str, str], dict[str, Any]] = {}
        nodes: set[str] = set()
        for m in messages:
            s, r = m["sender_id"], m["receiver_id"] or ""
            nodes.add(s)
            if r:
                nodes.add(r)
            e = edges.setdefault((s, r), {
                "source": s, "target": r or None, "messages": 0, "bytes": 0,
                "rejected": 0, "reject_reasons": Counter(),
            })
            e["messages"] += 1
            e["bytes"] += int(m["size_bytes"] or 0)
            if m["status"] != "accepted":
                e["rejected"] += 1
                e["reject_reasons"][m["reject_reason"] or "unspecified"] += 1
        out_edges = []
        for k in sorted(edges):
            e = edges[k]
            e["reject_reasons"] = dict(sorted(e["reject_reasons"].items()))
            out_edges.append(e)
        return {"nodes": sorted(nodes), "edges": out_edges, "total_messages": len(messages)}

    def _gantt(self, agents: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
        return [
            {"run_id": a["run_id"], "cas_agent_id": a["cas_agent_id"], "node_id": a["node_id"],
             "role": a["role"], "state": a["state"], "started_at": a["started_at"],
             "finished_at": a["finished_at"], "duration_ms": a["duration_ms"]}
            for a in sorted(
                agents, key=lambda x: (x["run_id"], x["started_at"] or "", x["cas_agent_id"]))
        ]

    def _traces(self, run_ids: set[str]) -> dict[str, list[dict[str, Any]]]:
        traces: dict[str, list[dict[str, Any]]] = defaultdict(list)
        rows = self.store.query(
            "SELECT run_id, seq, event_type, timestamp, agent_id, node_id, duration_ms "
            "FROM events WHERE run_id IS NOT NULL ORDER BY experiment_id, seq")
        for r in rows:
            if r["run_id"] in run_ids:
                traces[r["run_id"]].append({k: r[k] for k in (
                    "seq", "event_type", "timestamp", "agent_id", "node_id", "duration_ms")})
        return dict(sorted(traces.items()))

    # -- latency, Pareto, topology (15.6) ------------------------------------------------

    def _latency(
        self, runs: Sequence[dict[str, Any]],
        by_arch: Mapping[tuple[str, str], list[dict[str, Any]]],
    ) -> dict[str, Any]:
        def block(rs: Sequence[dict[str, Any]]) -> dict[str, Any]:
            d = [r["duration_ms"] / 1000 for r in rs if r["duration_ms"] is not None]
            return {
                "runs": len(rs), "with_duration": len(d), "timeouts": sum(
                    1 for r in rs if r["class"] == "timeout"),
                "duration_missing": len(rs) - len(d), **latency_p50_p95(d),
            }
        return {
            "unit": "seconds",
            "includes_timeouts": True,
            "overall": block(list(runs)),
            "by_architecture": [
                {"experiment_id": k[0], "architecture_hash": k[1], **block(v)}
                for k, v in by_arch.items()
            ],
        }

    def _pareto(self, perf: Mapping[str, Any], costs: Mapping[str, Any]) -> dict[str, Any]:
        cost_by = {
            (c["experiment_id"], c["architecture_hash"]): c for c in costs["by_architecture"]}
        points = []
        for a in perf["by_architecture"]:
            key = (a["experiment_id"], a["architecture_hash"])
            c = cost_by[key]
            cost = c["cost_per_run"]
            points.append({
                "experiment_id": key[0], "architecture_hash": key[1], "family": a["family"],
                "quality": a["success_rate"], "cost_per_run": cost, "currency": c["currency"],
                "missing_share": c["missing_share"],
            })
        # Dominance is only defined between points with known quality, cost and one currency.
        comparable = [
            p for p in points
            if p["quality"] is not None and p["cost_per_run"] is not None
        ]
        currencies = {p["currency"] for p in comparable}
        front: set[str] = set()
        if len(currencies) == 1:
            front = _pareto_front([
                (f"{p['experiment_id']}|{p['architecture_hash']}", p["quality"], p["cost_per_run"])
                for p in comparable
            ])
        for p in points:
            p["on_front"] = f"{p['experiment_id']}|{p['architecture_hash']}" in front
        return {
            "points": points,
            "front_defined": len(currencies) == 1,
            "excluded_unknown_cost": sum(1 for p in points if p["cost_per_run"] is None),
        }

    def _topology(
        self, perf: Mapping[str, Any],
        by_arch: Mapping[tuple[str, str], list[dict[str, Any]]],
    ) -> dict[str, Any]:
        def edge_key(e: Any) -> str:
            if isinstance(e, Mapping):
                return f"{e.get('from', e.get('from_'))}->{e.get('to')}:{e.get('event', '')}"
            return str(e)

        summaries = []
        for a in perf["by_architecture"]:
            spec = by_arch[(a["experiment_id"], a["architecture_hash"])][0]["spec"]
            nodes = [
                n.get("id") if isinstance(n, Mapping) else str(n) for n in spec.get("nodes", [])]
            edges = sorted(edge_key(e) for e in spec.get("edges", []))
            coord = spec.get("coordination")
            summaries.append({
                "experiment_id": a["experiment_id"],
                "architecture_hash": a["architecture_hash"], "family": a["family"],
                "nodes": sorted(str(n) for n in nodes), "edges": edges,
                "n_nodes": len(nodes), "n_edges": len(edges),
                "coordination": coord if isinstance(coord, (str, dict)) else None,
            })
        diffs = []
        ref = None
        scored = [(a["success_rate"] if a["success_rate"] is not None else -1.0,
                   a["architecture_hash"]) for a in perf["by_architecture"]]
        if scored:
            ref = max(scored)[1]
        ref_s = next((s for s in summaries if s["architecture_hash"] == ref), None)
        if ref_s is not None:
            for s in summaries:
                if s is ref_s:
                    continue
                diffs.append({
                    "architecture_hash": s["architecture_hash"], "reference": ref,
                    "nodes_added": sorted(set(s["nodes"]) - set(ref_s["nodes"])),
                    "nodes_removed": sorted(set(ref_s["nodes"]) - set(s["nodes"])),
                    "edges_added": sorted(set(s["edges"]) - set(ref_s["edges"])),
                    "edges_removed": sorted(set(ref_s["edges"]) - set(s["edges"])),
                })
        return {"architectures": summaries, "reference": ref, "differences": diffs}

    # -- swarm evolution, search (15.7) --------------------------------------------------

    def _swarm(self, exp_ids: Sequence[str], run_ids: set[str]) -> dict[str, Any]:
        types = {
            "trail.created", "trail.reinforced", "trail.pruned", "pheromone.decayed",
            "credits.allocated", "market.credits_allocated", "market.bid_submitted",
            "market.bid_rejected",
        }
        trails: list[dict[str, Any]] = []
        allocations: list[dict[str, Any]] = []
        market: list[dict[str, Any]] = []
        for e in self._events(exp_ids, types):
            if e["run_id"] is not None and e["run_id"] not in run_ids:
                continue
            p = e["payload"]
            if e["event_type"].startswith("trail.") or e["event_type"] == "pheromone.decayed":
                trails.append({
                    "experiment_id": e["experiment_id"], "event": e["event_type"],
                    "trail_id": p.get("trail_id"), "epoch": p.get("epoch"),
                    "strength": p.get("strength"), "previous": p.get("previous"),
                    "reward": p.get("reward"),
                })
            elif e["event_type"] == "credits.allocated":
                allocations.append({
                    "experiment_id": e["experiment_id"], "epoch": p.get("epoch"),
                    "uniform": p.get("uniform"), "reason": p.get("reason"),
                    "remaining_credits": p.get("remaining_credits"),
                    "allocated_total": p.get("allocated_total"),
                    "unallocated": p.get("unallocated"),
                    "allocations": p.get("allocations", {}),
                })
            else:
                market.append({
                    "experiment_id": e["experiment_id"], "event": e["event_type"], **{
                        k: v for k, v in p.items() if isinstance(v, (str, int, float, bool))
                        or v is None}})
        return {"trails": trails, "allocations": allocations, "market": market}

    @staticmethod
    def _score_of(score_json: str | None) -> float | None:
        data = _loads(score_json, None)
        if isinstance(data, Mapping):
            for k in _SCORE_KEYS:
                v = _num(data.get(k))
                if v is not None:
                    return v
            return None
        return _num(data)

    def _search(self, exp_ids: Sequence[str]) -> dict[str, Any]:
        cands: list[dict[str, Any]] = []
        for exp in exp_ids:
            for r in self.store.query(
                "SELECT * FROM search_candidates WHERE experiment_id = ? "
                "ORDER BY generation, candidate_id", (exp,)):
                d = dict(r)
                d["score"] = self._score_of(d.get("score_json"))
                d["score_detail"] = _loads(d.pop("score_json", None), None)
                cands.append(d)
        gens: dict[tuple[str, int], list[dict[str, Any]]] = defaultdict(list)
        for c in cands:
            gens[(c["experiment_id"], c["generation"])].append(c)
        generations = []
        for (exp, g), cs in sorted(gens.items()):
            hashes = {c["architecture_hash"] for c in cs}
            scores = [c["score"] for c in cs if c["score"] is not None]
            generations.append({
                "experiment_id": exp, "generation": g, "candidates": len(cs),
                "distinct_hashes": len(hashes),
                "hash_diversity": len(hashes) / len(cs) if cs else None,
                "rejected": sum(1 for c in cs if c["status"] == "rejected" or c["reject_reason"]),
                "best_score": max(scores) if scores else None,
                "mean_score": _mean(scores),
            })
        ranked = sorted(
            (c for c in cands if c["score"] is not None and not c["reject_reason"]),
            key=lambda c: (-c["score"], c["candidate_id"]))
        best = [
            {k: c[k] for k in (
                "experiment_id", "candidate_id", "method", "architecture_hash", "generation",
                "status", "score")} for c in ranked[:10]
        ]
        rejections = Counter(c["reject_reason"] for c in cands if c["reject_reason"])
        lineage = [
            {k: c[k] for k in (
                "experiment_id", "candidate_id", "method", "architecture_hash", "parent_hash",
                "operator", "generation", "status", "reject_reason")} for c in cands
        ]
        return {
            "generations": generations,
            "best_candidates": best,
            "lineage": lineage,
            "rejection_reasons": dict(sorted(rejections.items())),
            "candidates": len(cands),
        }

    # -- governance (15.8) ---------------------------------------------------------------

    def _governance(
        self, exp_ids: Sequence[str], run_ids: set[str], runs: Sequence[dict[str, Any]],
        usage: Sequence[dict[str, Any]], aap_status: str | None,
    ) -> dict[str, Any]:
        events = [e for e in self._events(exp_ids)
                  if e["run_id"] is None or e["run_id"] in run_ids]
        by_type = Counter(e["event_type"] for e in events)
        violations = Counter(
            str(e["payload"].get("policy", "unspecified"))
            for e in events if e["event_type"] == "policy.violation")
        cancelled_runs = sorted({e["run_id"] for e in events
                                 if e["event_type"] == "agent.cancelled" and e["run_id"]})
        limits = {
            k: by_type.get(k, 0)
            for k in ("budget.refused", "budget.exhausted", "budget.overrun")
        }
        stop_reasons = Counter(
            str(e["payload"].get("reason")) for e in events
            if e["event_type"] == "budget.refused" and e["payload"].get("reason"))
        cov = measurement_coverage(
            sum(1 for u in usage if u["usage_provenance"] != "unavailable"
                and u["input_tokens"] is not None and u["output_tokens"] is not None),
            len(usage))
        aap_events = [e for e in events if str(e["source"]).startswith("aap")
                      or e["event_type"].startswith("aap.")]
        denied = sum(
            1 for e in aap_events
            if e["event_type"] == "aap.governance"
            and str(e["payload"].get("decision", e["payload"].get("allowed", ""))).lower()
            in {"deny", "denied", "false"})
        exported = 0
        for exp in exp_ids:
            state = self.store.runs_dir / exp / AAP_STATE_FILE
            if state.exists():
                exported += len(_loads(state.read_text(encoding="utf-8"), []))
        return {
            "agents_cancelled": by_type.get("agent.cancelled", 0),
            "runs_with_cancellations": cancelled_runs,
            "policy_violations": {"total": sum(violations.values()),
                                  "by_policy": dict(sorted(violations.items()))},
            "limits": limits,
            "budget_refusal_reasons": dict(sorted(stop_reasons.items())),
            "run_states": dict(sorted(Counter(r["state"] for r in runs).items())),
            "excluded_from_ranking": sum(1 for r in runs if r["excluded_from_ranking"]),
            "measurement_quality": {
                "usage_records": len(usage),
                "coverage": cov,
                "missing_share": (1.0 - cov) if cov is not None else None,
                "provenance": dict(Counter(u["usage_provenance"] for u in usage)),
            },
            "aap_sync": {
                "status": aap_status or "unknown",
                "aap_events": len(aap_events),
                "governance_decisions": sum(
                    1 for e in aap_events if e["event_type"] == "aap.governance"),
                "governance_denied": denied,
                "events_exported": exported,
            },
        }


# ---- CSV layout -------------------------------------------------------------------------

_PERF_COLS = (
    "experiment_id", "architecture_hash", "family", "model", "scope", "scope_value",
    "expected_tasks", "successes", "failures", "timeouts", "missing", "success_rate",
    "success_rate_ic95_low", "success_rate_ic95_high", "mean_score",
    "mean_score_ic95_low", "mean_score_ic95_high",
)
_COST_COLS = (
    "experiment_id", "architecture_hash", "runs", "usage_records", "input_tokens",
    "output_tokens", "currency", "total_cost", "partial_cost", "cost_is_complete",
    "cost_per_run", "cost_per_success", "measurement_coverage", "missing_share",
    "cost_by_currency_json",
)


def _perf_row(
    base: Mapping[str, Any], scope: str, value: str, b: Mapping[str, Any]
) -> dict[str, Any]:
    sr = b["success_rate_ic95"] or (None, None)
    ms = b["mean_score_ic95"] or (None, None)
    return {
        **{k: base.get(k) for k in ("experiment_id", "architecture_hash", "family", "model")},
        "scope": scope, "scope_value": value,
        **{k: b[k] for k in (
            "expected_tasks", "successes", "failures", "timeouts", "missing", "success_rate",
            "mean_score")},
        "success_rate_ic95_low": sr[0], "success_rate_ic95_high": sr[1],
        "mean_score_ic95_low": ms[0], "mean_score_ic95_high": ms[1],
    }


def _csv_tables(
    report: Mapping[str, Any]
) -> dict[str, tuple[tuple[str, ...], list[dict[str, Any]]]]:
    perf_rows: list[dict[str, Any]] = []
    for a in report["performance"]["by_architecture"]:
        perf_rows.append(_perf_row(a, "overall", "", a))
        for d, b in a["per_domain"].items():
            perf_rows.append(_perf_row(a, "domain", d, b))
        for s, b in a["per_seed"].items():
            perf_rows.append(_perf_row(a, "seed", s, b))

    cost_rows = [
        {**c, "cost_by_currency_json": json.dumps(c["cost_by_currency"], sort_keys=True)}
        for c in report["costs"]["by_architecture"]
    ]
    lat_cols = ("experiment_id", "architecture_hash", "runs", "with_duration", "timeouts",
                "duration_missing", "p50", "p95")
    sw = report["swarm_evolution"]
    swarm_rows = [{"kind": "trail", **t} for t in sw["trails"]] + [
        {"kind": "allocation", **{k: v for k, v in a.items() if k != "allocations"},
         "allocations_json": json.dumps(a["allocations"], sort_keys=True)}
        for a in sw["allocations"]
    ]
    swarm_cols = ("kind", "experiment_id", "event", "trail_id", "epoch", "strength", "previous",
                  "reward", "uniform", "reason", "remaining_credits", "allocated_total",
                  "unallocated", "allocations_json")
    gov = report["governance"]
    gov_rows: list[dict[str, Any]] = []

    def add(section: str, key: str, value: Any) -> None:
        gov_rows.append({"section": section, "key": key, "value": value})

    add("cancellations", "agents_cancelled", gov["agents_cancelled"])
    for k, v in gov["policy_violations"]["by_policy"].items():
        add("policy_violations", k, v)
    for k, v in gov["limits"].items():
        add("limits", k, v)
    add("measurement_quality", "coverage", gov["measurement_quality"]["coverage"])
    add("measurement_quality", "missing_share", gov["measurement_quality"]["missing_share"])
    for k, v in gov["aap_sync"].items():
        add("aap_sync", k, v)
    return {
        "performance": (_PERF_COLS, perf_rows),
        "costs": (_COST_COLS, cost_rows),
        "agent_activity": (
            ("cas_agent_id", "run_id", "node_id", "role", "state", "attempt", "duration_ms",
             "llm_calls", "tool_calls", "input_tokens", "output_tokens"),
            list(report["agent_activity"]["agents"])),
        "role_durations": (
            ("role", "agents", "llm_calls", "tool_calls", "total_duration_ms",
             "mean_duration_ms", "duration_missing"),
            list(report["agent_activity"]["per_role"])),
        "communication": (
            ("source", "target", "messages", "bytes", "rejected", "reject_reasons"),
            [{**e, "reject_reasons": json.dumps(e["reject_reasons"], sort_keys=True)}
             for e in report["communication_graph"]["edges"]]),
        "gantt": (
            ("run_id", "cas_agent_id", "node_id", "role", "state", "started_at", "finished_at",
             "duration_ms"), list(report["gantt"])),
        "pareto": (
            ("experiment_id", "architecture_hash", "family", "quality", "cost_per_run",
             "currency", "missing_share", "on_front"), list(report["pareto"]["points"])),
        "latency": (lat_cols, list(report["latency"]["by_architecture"])),
        "swarm_evolution": (swarm_cols, swarm_rows),
        "search_generations": (
            ("experiment_id", "generation", "candidates", "distinct_hashes", "hash_diversity",
             "rejected", "best_score", "mean_score"), list(report["search"]["generations"])),
        "search_lineage": (
            ("experiment_id", "candidate_id", "method", "architecture_hash", "parent_hash",
             "operator", "generation", "status", "reject_reason"),
            list(report["search"]["lineage"])),
        "rejections": (
            ("reason", "count"),
            [{"reason": k, "count": v} for k, v in report["search"]["rejection_reasons"].items()]),
        "governance": (("section", "key", "value"), gov_rows),
    }
