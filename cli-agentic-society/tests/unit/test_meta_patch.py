"""Unit tests for the meta-designer patch validator (Requirements 10.7, 13.12)."""
from __future__ import annotations

from typing import Any

import pytest
from test_registry_validation import CATALOG, EXPERIMENT, make

from cli_agentic_society.search.meta_patch import (
    MetaBudget,
    PatchRejected,
    meta_context,
    path_allowed,
    validate_patch,
)


def run(patch: Any, budget: MetaBudget | None = None):  # noqa: ANN201
    return validate_patch(make(), patch, CATALOG, EXPERIMENT, budget)


def test_accepts_valid_edge_and_coordination_patch() -> None:
    res = run(
        [
            {"op": "add", "path": "/edges/-", "value": {"from": "solve", "to": "final"}},
            {"op": "replace", "path": "/coordination/termination", "value": "verdict"},
        ]
    )
    assert res.accepted and res.architecture is not None
    assert len(res.architecture.edges) == 3
    assert res.architecture.coordination.termination == "verdict"


@pytest.mark.parametrize(
    "op",
    [
        {"op": "replace", "path": "/limits/total_tokens", "value": 10**9},
        {"op": "replace", "path": "/limits", "value": {}},
        {"op": "replace", "path": "/model_ref", "value": "x"},
        {"op": "replace", "path": "/memory/scope", "value": "global"},
        {"op": "replace", "path": "", "value": {}},
        {"op": "copy", "from": "/limits", "path": "/coordination/params/l"},
        {"op": "move", "from": "/nodes/0", "path": "/id"},
        {"op": "replace", "path": "/nodesX", "value": 1},
    ],
)
def test_protected_paths_rejected(op: dict[str, Any]) -> None:
    res = run([op])
    assert not res.accepted and res.architecture is None


def test_patched_architecture_is_revalidated() -> None:
    res = run([{"op": "add", "path": "/edges/-", "value": {"from": "solve", "to": "ghost"}}])
    assert not res.accepted
    assert any(e.code == "unknown_node" for e in res.errors)


def test_malformed_and_failed_ops_rejected() -> None:
    assert not run([]).accepted
    assert not run({"op": "add"}).accepted
    assert not run([{"op": "remove", "path": "/edges/9"}]).accepted
    assert not run([{"op": "test", "path": "/coordination/kind", "value": "nope"}]).accepted


def test_base_architecture_not_mutated() -> None:
    base = make()
    validate_patch(
        base,
        [{"op": "remove", "path": "/edges/0"}],
        CATALOG,
        EXPERIMENT,
    )
    assert len(base.edges) == 2


def test_separate_budget_enforced() -> None:
    budget = MetaBudget(max_proposals=1, token_ceiling=100)
    bad = [{"op": "remove", "path": "/edges/9"}]
    assert not run(bad, budget).accepted
    res = run([{"op": "remove", "path": "/edges/0"}], budget)
    assert not res.accepted and res.errors[0].code == "meta_budget_exhausted"


def test_path_allowed() -> None:
    assert path_allowed("/nodes/0/role") and path_allowed("/coordination")
    assert not path_allowed("/limits") and not path_allowed("") and not path_allowed(3)


def test_meta_context_blocks_hidden_material() -> None:
    assert meta_context({"architecture": {}, "other": 1}) == {"architecture": {}}
    with pytest.raises(PatchRejected):
        meta_context({"architecture": {}, "hidden_tests": []})
