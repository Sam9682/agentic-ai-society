from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from cli_agentic_society.domain.usage import Usage, UsageProvenance
from cli_agentic_society.engine.budget import (
    BudgetController,
    BudgetError,
    Comparability,
    PreflightError,
    total_billable_tokens,
)
from cli_agentic_society.enums import EnforcementMode, ExitCode
from cli_agentic_society.storage import Store


@pytest.fixture
def store(tmp_path: Path):
    with Store(tmp_path / "runs" / "cas.sqlite", tmp_path / "runs", tmp_path / "hidden") as s:
        s.writer.run(lambda c: c.execute(
            "INSERT INTO experiments (experiment_id, name, runtime_mode, created_at, updated_at) "
            "VALUES ('exp1','n','mock','t','t')"))
        yield s


def usage(i=None, o=None, c=None, r=None, cost=None, prov=UsageProvenance.REPORTED) -> Usage:
    vals = {"input_tokens": i, "output_tokens": o, "cached_tokens": c, "reasoning_tokens": r,
            "cost": cost, "currency": "USD" if cost is not None else None}
    missing = {k: "not reported" for k, v in vals.items() if v is None}
    return Usage(**vals, usage_provenance=prov, missing_reasons=missing)


def ctl(store, task=None, search=None, mode=EnforcementMode.STRICT):
    limits = {}
    if task is not None:
        limits["task"] = task
    if search is not None:
        limits["search"] = search
    return BudgetController(store, "exp1", limits, mode=mode)


def test_cached_is_subset_of_input() -> None:
    assert total_billable_tokens(usage(100, 50, c=80, r=20)) == 150
    assert total_billable_tokens(usage(100, None)) is None


def test_reserve_refuses_over_limit_and_reconcile_releases(store) -> None:
    b = ctl(store, task={"tokens": 1000})
    r1 = b.reserve("task", {"tokens": 600}, run_id="r1")
    assert r1.granted
    r2 = b.reserve("task", {"tokens": 600}, run_id="r1")
    assert not r2.granted and r2.dimension == "tokens" and r2.reservation_id is None
    # other run has its own budget
    assert b.reserve("task", {"tokens": 600}, run_id="r2").granted
    b.reconcile(r1.reservation_id, "req1", usage(100, 50, c=80))
    assert b.used("task", "tokens", run_id="r1") == 150
    assert b.reserve("task", {"tokens": 600}, run_id="r1").granted


def test_reconcile_is_idempotent_and_separate_dimensions(store) -> None:
    b = ctl(store, task={"tokens": 1000})
    r = b.reserve("task", {"tokens": 500, "llm_calls": 1}, run_id="r1")
    u = usage(100, 50, c=80, r=20, cost=0.5)
    first = b.reconcile(r.reservation_id, "req1", u, tool_calls=2)
    again = b.reconcile(r.reservation_id, "req1", u, tool_calls=2)
    assert not first.duplicate and again.duplicate
    t = b.totals("task", run_id="r1")
    assert t["tokens"] == 150 and t["input_tokens"] == 100 and t["cached_tokens"] == 80
    assert t["reasoning_tokens"] == 20 and t["cost_real_micro"] == 500_000
    assert t["llm_calls"] == 1 and t["tool_calls"] == 2
    assert "cost_estimated_micro" not in t
    with pytest.raises(BudgetError):
        b.reconcile(r.reservation_id, "req2", u)
    r2 = b.reserve("task", {"tokens": 10}, run_id="r1")
    with pytest.raises(BudgetError):
        b.reconcile(r2.reservation_id, "req1", u)


def test_unavailable_usage_consumes_reserved_bound_and_overrun_counts(store) -> None:
    b = ctl(store, task={"tokens": 1000})
    r = b.reserve("task", {"tokens": 400}, run_id="r1")
    b.reconcile(r.reservation_id, "q1", None)
    assert b.used("task", "tokens", run_id="r1") == 400
    r = b.reserve("task", {"tokens": 100}, run_id="r1")
    b.reconcile(r.reservation_id, "q2", usage(300, 100))
    assert b.used("task", "tokens", run_id="r1") == 800


def test_estimated_cost_is_kept_apart(store) -> None:
    b = ctl(store, task={})
    r = b.reserve("task", {"llm_calls": 1}, run_id="r1")
    b.reconcile(r.reservation_id, "q", usage(1, 1, cost=2.0, prov=UsageProvenance.ESTIMATED))
    t = b.totals("task")
    assert t["cost_estimated_micro"] == 2_000_000 and "cost_real_micro" not in t


def test_concurrency_limit_and_release(store) -> None:
    b = ctl(store, task={"concurrency": 2})
    a = b.reserve("task", {"llm_calls": 1}, run_id="r1")
    assert a.granted and b.reserve("task", {}, run_id="r2").granted
    assert not b.reserve("task", {}, run_id="r3").granted
    b.reconcile(a.reservation_id, "q", usage(1, 1))
    assert b.reserve("task", {}, run_id="r3").granted
    c = b.reserve("task", {}, run_id="r4")
    assert not c.granted
    r = b.reserve("task", {}, run_id="r1")  # still full
    assert not r.granted


def test_release_frees_budget(store) -> None:
    b = ctl(store, task={"tokens": 100})
    r = b.reserve("task", {"tokens": 100}, run_id="r1")
    b.release(r.reservation_id)
    assert b.reserve("task", {"tokens": 100}, run_id="r1").granted


def test_search_scope_separate_and_exhaustion(store) -> None:
    b = ctl(store, task={"tokens": 1000}, search={"tokens": 100})
    s = b.reserve("search", {"tokens": 100})
    assert s.granted and b.is_exhausted("search")
    assert not b.reserve("search", {"tokens": 1}).granted
    assert b.reserve("task", {"tokens": 1000}, run_id="r1").granted
    assert not b.is_exhausted("task", run_id="r9")


def test_concurrent_reservations_never_exceed_limit(store) -> None:
    b = ctl(store, search={"llm_calls": 5})
    with ThreadPoolExecutor(16) as ex:
        results = list(ex.map(lambda _: b.reserve("search", {"llm_calls": 1}), range(40)))
    assert sum(r.granted for r in results) == 5


def test_strict_preflight_refuses_unverified(store) -> None:
    b = ctl(store, task={"tokens": 10})
    with pytest.raises(PreflightError) as ei:
        b.preflight(enforced_token_limit_verified=False)
    assert ei.value.exit_code == ExitCode.BUDGET_OR_SECURITY_BLOCK == 4
    assert b.preflight(enforced_token_limit_verified=True) is Comparability.STRICT


def test_observational_labels_experiment(store) -> None:
    b = ctl(store, task={"tokens": 10}, mode=EnforcementMode.OBSERVATIONAL)
    assert b.preflight(enforced_token_limit_verified=False) is Comparability.OBSERVATIONAL
    assert store.query("SELECT comparability FROM experiments")[0][0] == "observational"
    r = b.reserve("task", {"tokens": 1}, run_id="r1")
    assert r.comparability is Comparability.OBSERVATIONAL
    assert b.reconcile(r.reservation_id, "q", usage(1, 1)).comparability \
        is Comparability.OBSERVATIONAL


@settings(max_examples=25, deadline=None)
@given(st.lists(st.integers(0, 50), max_size=15), st.integers(0, 200))
def test_property_used_never_exceeds_limit(tmp_path_factory, amounts, limit) -> None:
    """**Validates: Requirements 9.1, 9.4**"""
    d = tmp_path_factory.mktemp("p")
    with Store(d / "runs" / "c.sqlite", d / "runs", d / "hidden") as s:
        s.writer.run(lambda c: c.execute(
            "INSERT INTO experiments (experiment_id, name, runtime_mode, created_at, updated_at) "
            "VALUES ('exp1','n','mock','t','t')"))
        b = ctl(s, task={"tokens": limit})
        for i, a in enumerate(amounts):
            r = b.reserve("task", {"tokens": a}, run_id="r")
            if r.granted and i % 2:
                b.reconcile(r.reservation_id, f"q{i}", usage(a // 2, a // 4))
            assert b.used("task", "tokens", run_id="r") <= limit
