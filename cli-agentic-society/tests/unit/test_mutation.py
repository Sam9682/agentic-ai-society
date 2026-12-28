"""Unit tests for mutation operators and repair (Requirements 13.1, 13.3, 13.4)."""
from __future__ import annotations

import random

import pytest
from test_registry_validation import CATALOG, EXPERIMENT, make

from cli_agentic_society.registry.validation import validate
from cli_agentic_society.search.mutation import OPERATORS, MutationSpace, mutate, repair

SPACE = MutationSpace()


def test_every_operator_is_valid_or_rejected_over_seeds() -> None:
    parent = make(
        coordination={"kind": "stigmergy", "params": {"prune_threshold": 0.2}},
        edges=[
            {"from": "solve", "to": "review", "message_type": "result"},
            {"from": "review", "to": "solve", "max_iterations": 2},
            {"from": "review", "to": "final"},
        ],
    )
    outcomes = set()
    for op in OPERATORS:
        for seed in range(40):
            res = mutate(parent, random.Random(seed), CATALOG, EXPERIMENT, operator=op)
            if res.accepted:
                assert validate(res.architecture, CATALOG, EXPERIMENT) == []  # type: ignore[arg-type]
                assert res.architecture != parent
                outcomes.add(op)
            else:
                assert res.rejection
    assert outcomes == set(OPERATORS)


def test_same_seed_same_mutation() -> None:
    a = mutate(make(), random.Random(7), CATALOG, EXPERIMENT)
    b = mutate(make(), random.Random(7), CATALOG, EXPERIMENT)
    assert a == b


def test_parent_not_modified() -> None:
    parent = make()
    before = parent.model_dump()
    mutate(parent, random.Random(1), CATALOG, EXPERIMENT, operator="add_node")
    assert parent.model_dump() == before


def test_remove_node_bridges_and_repairs() -> None:
    res = mutate(make(), random.Random(0), CATALOG, EXPERIMENT, operator="remove_node")
    assert res.accepted
    assert [n.id for n in res.architecture.nodes] == ["solve", "final"]  # type: ignore[union-attr]
    assert [(e.from_, e.to) for e in res.architecture.edges] == [("solve", "final")]  # type: ignore[union-attr]


def test_remove_edge_disconnecting_graph_is_rejected() -> None:
    res = mutate(
        make(edges=[{"from": "solve", "to": "final"}]),
        random.Random(0), CATALOG, EXPERIMENT, operator="remove_edge",
    )
    assert not res.accepted and "invalid_after_repair" in (res.rejection or "")


def test_add_node_over_max_nodes_is_rejected() -> None:
    lim = {**make().limits.model_dump(), "max_nodes": 3}
    res = mutate(make(limits=lim), random.Random(0), CATALOG, EXPERIMENT, operator="add_node")
    assert not res.accepted and "too_many_nodes" in (res.rejection or "")


def test_redistribute_credits_conserves_total() -> None:
    res = mutate(make(), random.Random(3), CATALOG, EXPERIMENT, operator="redistribute_credits")
    assert res.accepted
    credits = res.architecture.coordination.params["credits"]  # type: ignore[union-attr]
    assert sum(credits.values()) == make().limits.total_tokens


def test_repair_caps_unbounded_cycle_and_drops_dangling() -> None:
    doc = make().model_dump(by_alias=True, mode="json")
    doc["edges"] += [{"from": "review", "to": "solve", "event": "completed"},
                     {"from": "review", "to": "ghost", "event": "completed"}]
    applied = repair(doc, CATALOG, EXPERIMENT, SPACE)
    assert "R1_drop_dangling_edges" in applied and "R6_cap_unbounded_cycles" in applied


def test_add_edge_creating_cycle_is_repaired() -> None:
    accepted = [
        mutate(make(), random.Random(s), CATALOG, EXPERIMENT, operator="add_edge")
        for s in range(30)
    ]
    assert any("R6_cap_unbounded_cycles" in r.repairs for r in accepted if r.accepted)


def test_unknown_operator_raises() -> None:
    with pytest.raises(ValueError):
        mutate(make(), random.Random(0), CATALOG, EXPERIMENT, operator="nope")
