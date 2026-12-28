from __future__ import annotations

from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from cli_agentic_society.coordination.recursive import (
    RecursionRefused,
    RecursivePolicy,
    policy_of,
    run_recursive,
)
from cli_agentic_society.registry.loader import load

MANIFEST = Path(__file__).resolve().parents[2] / "architectures" / "a8_recursive.yaml"


def test_manifest_loads_with_bounds() -> None:
    arch = load(MANIFEST)
    pol = policy_of(arch)
    assert arch.family == "A8" and (pol.max_depth, pol.max_width, pol.max_nodes) == (2, 2, 6)


def test_recomposition_sums_leaves() -> None:
    pol = RecursivePolicy(3, 2, 20)
    node = run_recursive(
        4, pol,
        decompose=lambda t, d: [t // 2, t - t // 2] if t > 1 else [],
        solve=lambda t, d: t,
        recompose=lambda t, rs: sum(rs),
    )
    assert node.result == 4 and pol.depth == 2 and pol.executed_nodes == 7


def test_width_violation_is_refused() -> None:
    with pytest.raises(RecursionRefused, match="width"):
        run_recursive(1, RecursivePolicy(2, 2, 10), lambda t, d: [1, 2, 3],
                      lambda t, d: t, lambda t, rs: rs)


def test_node_budget_is_enforced() -> None:
    pol = RecursivePolicy(5, 3, 3)
    with pytest.raises(RecursionRefused):
        pol.enter(0), pol.enter(1), pol.enter(1), pol.enter(1)


@given(st.integers(1, 4), st.integers(1, 3), st.integers(1, 15), st.integers(1, 3))
def test_bounds_never_exceeded(depth: int, width: int, nodes: int, fan: int) -> None:
    pol = RecursivePolicy(depth, width, nodes)
    try:
        run_recursive(0, pol, lambda t, d: [0] * fan, lambda t, d: 1, lambda t, rs: sum(rs))
    except RecursionRefused:
        pass
    assert pol.depth <= depth and pol.width <= width and pol.executed_nodes <= nodes
