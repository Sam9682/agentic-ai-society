from __future__ import annotations

import csv
import json
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from cli_agentic_society.reports import FICTITIOUS_BANNER, ReportBuilder, ReportError, ReportFilters
from cli_agentic_society.reports.builder import wilson_interval
from cli_agentic_society.storage import Store

NOW = "2025-01-01T00:00:00Z"
SPEC = {"model_ref": "m1", "nodes": [{"id": "a"}, {"id": "b"}],
        "edges": [{"from": "a", "to": "b", "event": "completed"}]}


def ev(i: int, etype: str, **kw):
    e = {"event_id": f"e{i}", "event_type": etype, "timestamp": NOW,
         "experiment_id": "exp1", "source": "cas"}
    e.update(kw)
    return e


@pytest.fixture
def store(tmp_path: Path):
    s = Store(tmp_path / "cas.sqlite", tmp_path / "runs", tmp_path / "hidden")

    def seed(c):
        c.execute("INSERT INTO experiments (experiment_id, name, runtime_mode, fictitious, "
                  "created_at, updated_at) VALUES ('exp1','n','mock',1,?,?)", (NOW, NOW))
        c.execute("INSERT INTO architecture_versions VALUES ('h1','a','1','A0',NULL,?,?)",
                  (json.dumps(SPEC), NOW))
        c.execute("INSERT INTO tasks VALUES ('t1','v1','logic','dev','s1','{}',?)", (NOW,))
        c.execute("INSERT INTO tasks VALUES ('t2','v1','code','dev','s2','{}',?)", (NOW,))
        for rid, task, state, dur in (
            ("r1", "t1", "completed", 1000), ("r2", "t2", "failed", 2000),
            ("r3", "t1", "timed_out", 9000), ("r4", "t2", "pending", None),
        ):
            c.execute("INSERT INTO runs (run_id, experiment_id, architecture_hash, task_id, "
                      "seed, replicate, state, duration_ms) VALUES (?,?,?,?,?,?,?,?)",
                      (rid, "exp1", "h1", task, 1, int(rid[1:]), state, dur))
        c.execute("INSERT INTO evaluations VALUES ('ev1','r1','x','dev',1,1.0,'{}',?)", (NOW,))
        c.execute("INSERT INTO agent_runs (cas_agent_id, run_id, node_id, attempt_id, role, "
                  "state, started_at, finished_at, duration_ms) VALUES "
                  "('ag1','r1','a','at1','worker','completed',?,?,500)", (NOW, NOW))
        c.execute("INSERT INTO messages VALUES ('m1','r1','e','a','b','output',1,10,'h','accepted',"
                  "NULL,?)", (NOW,))
        c.execute("INSERT INTO messages VALUES ('m2','r1','e','a','b','output',2,10,'h','rejected',"
                  "'oversize',?)", (NOW,))
        c.execute("INSERT INTO usage_records VALUES ('q1','r1','ag1',10,5,NULL,NULL,2,NULL,0.5,"
                  "NULL,'USD','measured','{}',?)", (NOW,))
        c.execute("INSERT INTO usage_records VALUES ('q2','r2',NULL,NULL,NULL,NULL,NULL,NULL,NULL,"
                  "NULL,NULL,NULL,'unavailable','{}',?)", (NOW,))
        c.execute("INSERT INTO search_candidates (candidate_id, experiment_id, method, "
                  "architecture_hash, generation, status, reject_reason, score_json, created_at) "
                  "VALUES ('c1','exp1','evo','h1',0,'scored',NULL,'{\"score\":0.7}',?)", (NOW,))
        c.execute("INSERT INTO search_candidates (candidate_id, experiment_id, method, "
                  "architecture_hash, generation, status, reject_reason, created_at) "
                  "VALUES ('c2','exp1','evo','h2',0,'rejected','invalid_graph',?)", (NOW,))

    s.writer.run(seed)
    s.append_event(ev(1, "policy.violation", run_id="r1", payload={"policy": "mailbox"}))
    s.append_event(ev(2, "agent.cancelled", run_id="r3"))
    s.append_event(ev(3, "credits.allocated", payload={"epoch": 1, "allocations": {"t": 3}}))
    yield s
    s.close()


def test_performance_counts_every_expected_task(store: Store) -> None:
    rep = ReportBuilder(store).build()
    p = rep["performance"]["overall"]
    assert (p["expected_tasks"], p["successes"], p["failures"], p["timeouts"], p["missing"]) == (
        4, 1, 1, 1, 1)
    assert p["success_rate"] == 0.25
    lo, hi = p["success_rate_ic95"]
    assert lo < 0.25 < hi
    arch = rep["performance"]["by_architecture"][0]
    assert set(arch["per_domain"]) == {"logic", "code"} and "1" in arch["per_seed"]


def test_costs_missing_share_and_no_exact_total_when_incomplete(store: Store) -> None:
    c = ReportBuilder(store).build()["costs"]["overall"]
    assert c["missing_share"] > 0
    assert c["total_cost"] is None and c["partial_cost"] == 0.5
    assert c["cost_per_success"] is None and c["cost_is_complete"] is False


def test_sections_and_fictitious_banner(store: Store) -> None:
    rep = ReportBuilder(store).build()
    assert rep["fictitious"] and rep["banner"] == FICTITIOUS_BANNER
    assert rep["communication_graph"]["edges"][0]["rejected"] == 1
    assert rep["agent_activity"]["agents"][0]["llm_calls"] == 1
    assert rep["latency"]["overall"]["p95"] is not None
    assert rep["governance"]["policy_violations"]["by_policy"] == {"mailbox": 1}
    assert rep["governance"]["agents_cancelled"] == 1
    assert rep["search"]["rejection_reasons"] == {"invalid_graph": 1}
    assert rep["search"]["best_candidates"][0]["candidate_id"] == "c1"
    assert rep["swarm_evolution"]["allocations"][0]["epoch"] == 1
    assert rep["traces"]["r1"]


def test_filters_and_unknown_experiment(store: Store) -> None:
    rep = ReportBuilder(store).build(filters=ReportFilters(domains=("logic",)))
    assert rep["performance"]["overall"]["expected_tasks"] == 2
    rep = ReportBuilder(store).build(filters=ReportFilters(statuses=("timeout",)))
    assert rep["performance"]["overall"]["expected_tasks"] == 1
    with pytest.raises(ReportError):
        ReportBuilder(store).build(["nope"])


def test_json_and_csv_written(store: Store, tmp_path: Path) -> None:
    out = ReportBuilder(store).build_and_write(tmp_path / "out")
    assert json.loads(out["json"].read_text(encoding="utf-8"))["schema_version"] == 1
    with open(out["csv"]["performance"], encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    assert rows[0]["expected_tasks"] == "4"
    assert {"costs", "gantt", "pareto", "governance", "rejections"} <= set(out["csv"])


@settings(max_examples=100)
@given(st.integers(0, 500), st.integers(1, 500))
def test_wilson_interval_contains_proportion(k: int, n: int) -> None:
    k = min(k, n)
    lo, hi = wilson_interval(k, n)  # type: ignore[misc]
    eps = 1e-9
    assert -eps <= lo <= k / n + eps and k / n - eps <= hi <= 1 + eps
