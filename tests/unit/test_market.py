from __future__ import annotations

from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from cli_agentic_society.coordination.market import (
    EVENT_CREDITS_ALLOCATED,
    Bid,
    MarketParams,
    MarketPolicy,
)
from cli_agentic_society.registry.loader import load

MANIFEST = Path(__file__).resolve().parents[2] / "architectures" / "a7_market.yaml"


def test_manifest_loads() -> None:
    arch = load(MANIFEST)
    assert arch.family == "A7" and arch.coordination.kind == "market"
    params = MarketParams.from_mapping(arch.coordination.params)
    assert params.pool == 30000 and params.per_bid_cap == 12000


def test_allocation_follows_marginal_value_and_caps() -> None:
    policy = MarketPolicy(MarketParams(pool=100, per_bid_cap=60, total_cap=100))
    res = policy.run_round([
        {"bidder": "a", "request": 80, "estimated_benefit": 8.0, "evidence": ["e1"]},
        {"bidder": "b", "request": 50, "estimated_benefit": 10.0},
        {"bidder": "c", "request": 10, "estimated_benefit": 0.0},
    ])
    assert res.allocations == {"b": 50, "a": 50, "c": 0}
    assert res.report["allocated_total"] == 100 and res.report["fictitious"] is True
    assert res.events[-1]["event_type"] == EVENT_CREDITS_ALLOCATED


def test_malformed_and_duplicate_bids_are_rejected_and_audited() -> None:
    res = MarketPolicy(MarketParams(pool=10, per_bid_cap=10, total_cap=10)).run_round([
        {"bidder": "a", "request": 5, "estimated_benefit": 1.0},
        {"bidder": "a", "request": 5, "estimated_benefit": 1.0},
        {"bidder": "x", "request": -1, "estimated_benefit": 1.0},
        {"bidder": "y", "request": 1, "estimated_benefit": float("nan")},
    ])
    assert set(res.rejected) == {"a", "x", "y"}
    assert res.allocations == {"a": 5}


def test_negative_params_rejected() -> None:
    with pytest.raises(ValueError):
        MarketParams(pool=-1)


@given(
    pool=st.integers(0, 5000),
    per_bid=st.integers(0, 3000),
    total=st.integers(0, 5000),
    bids=st.lists(
        st.tuples(st.integers(1, 4000), st.floats(0, 100, allow_nan=False)), max_size=12),
)
def test_allocation_never_exceeds_pool_or_caps(
    pool: int, per_bid: int, total: int, bids: list[tuple[int, float]]
) -> None:
    params = MarketParams(pool=pool, per_bid_cap=per_bid, total_cap=total)
    alloc = MarketPolicy(params).run_round(
        [Bid(f"b{i}", r, v) for i, (r, v) in enumerate(bids)]).allocations
    assert sum(alloc.values()) <= min(pool, total)
    assert all(0 <= a <= per_bid for a in alloc.values())
