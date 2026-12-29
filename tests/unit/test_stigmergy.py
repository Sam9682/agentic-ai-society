"""Tests for the A5 stigmergy policy (Requirements 8.1-8.8, 3.11)."""
from __future__ import annotations

from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from cli_agentic_society.coordination.stigmergy import (
    Ablation,
    StigmergyParams,
    StigmergyPolicy,
    allocate,
    public_reward,
    update_strength,
)
from cli_agentic_society.data import data_path
from cli_agentic_society.domain.architecture import Limits
from cli_agentic_society.registry.loader import load
from cli_agentic_society.registry.skills import SkillRegistry
from cli_agentic_society.registry.validation import Catalog, validate

ROOT = Path(__file__).resolve().parents[2]


def test_update_strength_formula_defaults() -> None:
    assert update_strength(0.5, 1.0, 0.15, 1.0, 1.0) == 1.0  # clipped
    assert update_strength(0.4, 0.0, 0.15, 1.0, 1.0) == pytest.approx(0.34)
    assert update_strength(0.0, 0.0, 0.15, 1.0, 1.0) == 0.0


def test_public_reward_ignores_hidden_and_confidence() -> None:
    assert public_reward({"hidden_score": 1.0, "confidence": 1.0}) is None
    assert public_reward({"public_score": 0.5, "hidden_score": 1.0}) == 0.5
    assert public_reward({"verifier_pass": True, "public_score": 0.0}) == 0.5
    assert public_reward(None) is None


def test_allocate_cap_and_redistribution() -> None:
    out = allocate(100, {"a": 10.0, "b": 1.0, "c": 1.0}, per_trail_cap=50, explore_share=0.0)
    assert out["a"] == 50
    assert sum(out.values()) == 100
    # Cap binds everywhere: leftover stays unallocated.
    out = allocate(100, {"a": 1.0, "b": 1.0}, per_trail_cap=10, explore_share=0.2)
    assert out == {"a": 10, "b": 10}


def test_uniform_fallback_reports() -> None:
    pol = StigmergyPolicy(StigmergyParams(per_trail_cap=100))
    pol.create_trail("a", "h1")
    pol.create_trail("b", "h2")
    res = pol.end_epoch(1, {"a": {"hidden_score": 1.0}}, 10)
    assert res.uniform_fallback is True
    assert res.allocations == {"a": 5, "b": 5}
    assert res.report["reason"] == "no_reliable_public_signal"
    assert res.events[-1]["event_type"] == "credits.allocated"
    assert res.events[-1]["payload"]["uniform_fallback"] is True


def test_epoch_events_and_pruning() -> None:
    pol = StigmergyPolicy(StigmergyParams(per_trail_cap=100, prune_threshold=0.0))
    assert pol.create_trail("a", "h1")["event_type"] == "trail.created"
    pol.create_trail("b", "h2")
    res = pol.end_epoch(1, {"a": {"public_score": 1.0}, "b": {"public_score": 0.0}}, 100)
    types = [e["event_type"] for e in res.events]
    assert "trail.reinforced" in types and "pheromone.decayed" in types
    assert "trail.pruned" in types
    assert pol.trails["b"].status.value == "pruned"
    assert res.allocations["a"] > 0 and "b" not in res.allocations


def test_ablations() -> None:
    def run(ab: Ablation) -> StigmergyPolicy:
        pol = StigmergyPolicy(StigmergyParams(ablation=ab, per_trail_cap=100))
        pol.create_trail("a", "h", strength=0.8)
        pol.create_trail("b", "h2", strength=0.2)
        pol.end_epoch(1, {"a": {"public_score": 0.0}, "b": {"public_score": 0.0}}, 50)
        return pol

    assert run(Ablation.NO_EVAPORATION).trails["a"].strength == pytest.approx(0.8)
    assert run(Ablation.NONE).trails["a"].strength == pytest.approx(0.68)
    assert run(Ablation.NO_SHARED_MEMORY).trails["a"].strength == 0.0
    pol = StigmergyPolicy(StigmergyParams(ablation=Ablation.UNIFORM, per_trail_cap=100))
    pol.create_trail("a", "h", strength=0.9)
    pol.create_trail("b", "h2")
    res = pol.end_epoch(1, {"a": {"public_score": 1.0}, "b": {"public_score": 0.1}}, 40)
    assert res.allocations == {"a": 20, "b": 20}


def test_manifest_a5_valid() -> None:
    arch = load(data_path("architectures") / "a5_swarm.yaml")
    reg = SkillRegistry(data_path("skills"), commit_resolver=lambda _p: None).load()
    catalog = Catalog(
        skills={s.name: [s] for s in reg.all()},
        roles=frozenset(r for s in reg.all() for r in s.roles),
        models=frozenset({"mock-small"}),
    )
    assert validate(arch, catalog, arch.limits) == []
    assert arch.coordination.kind == "stigmergy"
    StigmergyParams.from_mapping(arch.coordination.params)
    assert isinstance(arch.limits, Limits)


# ---- properties (Properties 14, 15)
unit = st.floats(0, 1, allow_nan=False)


@settings(max_examples=100)
@given(
    s=st.floats(0, 5, allow_nan=False),
    r=unit,
    rho=unit,
    alpha=st.floats(0, 3, allow_nan=False),
    mx=st.floats(0.1, 5, allow_nan=False),
)
def test_property_update_formula_and_bounds(
    s: float, r: float, rho: float, alpha: float, mx: float
) -> None:
    """**Validates: Requirements 8.2**"""
    s = min(s, mx)
    new = update_strength(s, r, rho, alpha, mx)
    assert 0 <= new <= mx
    assert new == pytest.approx(min(max((1 - rho) * s + alpha * r, 0), mx))
    assert update_strength(s, 0.0, rho, alpha, mx) <= s + 1e-12


@settings(max_examples=100)
@given(
    strengths=st.lists(unit, min_size=1, max_size=8),
    remaining=st.integers(0, 1000),
    cap=st.integers(1, 300),
    explore=st.floats(0, 0.5, allow_nan=False),
    hidden=st.floats(0, 1, allow_nan=False),
)
def test_property_allocation_conserves_and_ignores_hidden(
    strengths: list[float], remaining: int, cap: int, explore: float, hidden: float
) -> None:
    """**Validates: Requirements 8.3, 8.4, 8.5**"""
    weights = {f"t{i}": 0.1 + s for i, s in enumerate(strengths)}
    out = allocate(remaining, weights, cap, explore)
    assert sum(out.values()) <= remaining
    assert all(0 <= v <= cap for v in out.values())
    floor = min(cap, int(remaining * explore) // len(weights))
    assert all(v >= floor for v in out.values())
    ids = sorted(weights, key=lambda k: weights[k])
    for lo, hi in zip(ids, ids[1:], strict=False):
        if weights[lo] < weights[hi]:
            assert out[lo] <= out[hi]

    def run(h: float) -> dict[str, int]:
        pol = StigmergyPolicy(StigmergyParams(per_trail_cap=cap, explore_share=explore))
        for i, s in enumerate(strengths):
            pol.create_trail(f"t{i}", f"h{i}", strength=s)
        sig = {f"t{i}": {"public_score": 0.5, "hidden_score": h} for i in range(len(strengths))}
        return pol.end_epoch(1, sig, remaining).allocations

    assert run(hidden) == run(1.0 - hidden)
