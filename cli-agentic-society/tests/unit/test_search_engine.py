"""Unit tests for random and evolutionary search (Requirements 13.2, 13.5, 13.6, 13.10, 13.11)."""
from __future__ import annotations

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from test_registry_validation import CATALOG, EXPERIMENT, make

from cli_agentic_society.domain.architecture import Architecture
from cli_agentic_society.registry.loader import canonical_hash
from cli_agentic_society.registry.validation import validate
from cli_agentic_society.search.engine import (
    METHODS,
    Evaluation,
    SearchBudget,
    SearchBudgetExceeded,
    run_methods,
    run_search,
)

COST = 10


def evaluate(arch: Architecture, allowed: int) -> Evaluation:
    n = len(arch.nodes) + len(arch.edges)
    return Evaluation(success=1.0 / n, mean_cost=float(n), p95_latency=float(n), tokens=COST)


def budget(ceiling: int = 200, proposals: int = 60) -> SearchBudget:
    return SearchBudget(ceiling, COST, proposals)


@given(seed=st.integers(0, 10_000), ceiling=st.integers(0, 150), cap=st.integers(0, 40))
@settings(max_examples=100, deadline=None)
def test_valid_unique_capped_and_within_ceiling(seed: int, ceiling: int, cap: int) -> None:
    for method in METHODS:
        r = run_search(method, seed, [make()], CATALOG, EXPERIMENT, budget(ceiling, cap), evaluate)
        hashes = [c.candidate_hash for c in r.candidates]
        assert len(hashes) == len(set(hashes))
        assert all(validate(a, CATALOG, EXPERIMENT) == [] for a in r.architectures.values())
        assert r.proposals <= cap
        assert r.tokens_spent <= ceiling
        assert r.tokens_spent == COST * r.evaluations


@given(seed=st.integers(0, 10_000))
@settings(max_examples=100, deadline=None)
def test_same_seed_same_lineage(seed: int) -> None:
    a = run_methods(seed, [make()], CATALOG, EXPERIMENT, budget(), evaluate)
    b = run_methods(seed, [make()], CATALOG, EXPERIMENT, budget(), evaluate)
    for m in METHODS:
        assert a[m].lineage == b[m].lineage
        assert a[m].rejections == b[m].rejections


def test_lineage_and_rejections_recorded() -> None:
    r = run_search("evolutionary", 3, [make()], CATALOG, EXPERIMENT, budget(), evaluate)
    root = canonical_hash(make())
    assert r.lineage[root].generation == 0 and r.lineage[root].mutation is None
    children = [h for h in r.lineage if h != root]
    assert children
    for h in children:
        lin = r.lineage[h]
        assert lin.parents and lin.parents[0] in r.lineage and lin.mutation is not None
        assert lin.seed == 3
        assert lin.generation == r.lineage[lin.parents[0]].generation + 1
    assert r.rejections and all(x.reason for x in r.rejections)
    assert r.search_cost["tokens"] == COST * r.evaluations


def test_proposal_cap_stops_without_candidates() -> None:
    r = run_search("random", 1, [make()], CATALOG, EXPERIMENT, budget(10**6, 5), evaluate)
    assert r.proposals == 5 and r.stop_reason == "proposal_cap"


def test_budget_stops_search() -> None:
    r = run_search("random", 1, [make()], CATALOG, EXPERIMENT, budget(25, 100), evaluate)
    assert r.evaluations == 2 and r.stop_reason == "budget_exhausted"


def test_evaluator_overspend_raises() -> None:
    def greedy(arch: Architecture, allowed: int) -> Evaluation:
        return Evaluation(1.0, 1.0, 1.0, tokens=allowed + 1)

    with pytest.raises(SearchBudgetExceeded):
        run_search("random", 1, [make()], CATALOG, EXPERIMENT, budget(), greedy)
