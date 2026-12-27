"""Unit tests for architecture validation (Requirements 3.6-3.9)."""

from __future__ import annotations

from typing import Any

import pytest

from cli_agentic_society.domain.architecture import Architecture, Limits
from cli_agentic_society.domain.skill import SkillSpec
from cli_agentic_society.registry.validation import (
    ArchitectureInvalid,
    Catalog,
    ensure_valid,
    validate,
)

LIM = {
    "max_nodes": 8,
    "max_steps": 20,
    "max_revision_rounds": 2,
    "total_tokens": 1000,
    "max_llm_calls": 10,
    "timeout_ms": 1000,
    "max_parallel_agents": 2,
}
EXPERIMENT = Limits(**LIM)
SKILL = SkillSpec(
    name="solver", version="1.0.0", content_hash="sha256:" + "0" * 64, roles=["solver", "critic"]
)
CATALOG = Catalog(
    skills={"solver": [SKILL]},
    roles=frozenset({"solver", "critic"}),
    models=frozenset({"m"}),
    tools=frozenset({"search", "shell"}),
    allowed_tools=frozenset({"search"}),
)


def make(**over: Any) -> Architecture:
    data: dict[str, Any] = {
        "id": "a",
        "version": "1",
        "family": "f",
        "model_ref": "m",
        "entrypoints": ["solve"],
        "outputs": ["final"],
        "limits": dict(LIM),
        "nodes": [
            {"id": "solve", "kind": "agent", "role": "solver", "skills": ["solver"]},
            {"id": "review", "kind": "agent", "role": "critic", "skills": ["solver@1.0.0"]},
            {"id": "final", "kind": "deterministic", "function": "passthrough"},
        ],
        "edges": [
            {"from": "solve", "to": "review", "message_type": "result"},
            {"from": "review", "to": "final"},
        ],
        "coordination": {"kind": "fixed"},
    }
    data.update(over)
    return Architecture.model_validate(data)


def codes(arch: Architecture, catalog: Catalog = CATALOG, limits: Limits = EXPERIMENT) -> set[str]:
    return {e.code for e in validate(arch, catalog, limits)}


def test_valid_architecture_has_no_errors() -> None:
    assert validate(make(), CATALOG, EXPERIMENT) == []
    ensure_valid(make(), CATALOG, EXPERIMENT)


def test_duplicate_node_id() -> None:
    nodes = make().model_dump(by_alias=True)["nodes"] + [
        {"id": "solve", "kind": "agent", "role": "solver"}
    ]
    assert "duplicate_node_id" in codes(make(nodes=nodes))


def test_unknown_edge_endpoint() -> None:
    assert "unknown_node" in codes(make(edges=[{"from": "solve", "to": "ghost"}]))


def test_unreachable_output_and_entrypoint() -> None:
    c = codes(make(edges=[{"from": "solve", "to": "review"}]))
    assert {"unreachable_output", "unreachable_entrypoint"} <= c


@pytest.mark.parametrize(
    ("node_patch", "code"),
    [
        ({"role": "wizard"}, "unknown_role"),
        ({"skills": ["nope"]}, "unknown_skill"),
        ({"skills": ["solver@9.9"]}, "unknown_skill_version"),
        ({"tools": ["ghost"]}, "unknown_tool"),
        ({"tools": ["shell"]}, "tool_policy_violation"),
    ],
)
def test_node_reference_errors(node_patch: dict[str, Any], code: str) -> None:
    nodes = make().model_dump(by_alias=True)["nodes"]
    nodes[0].update(node_patch)
    assert code in codes(make(nodes=nodes))


def test_unknown_model_ref() -> None:
    assert "unknown_model" in codes(make(model_ref="zzz"))


def test_unknown_message_type_and_bad_condition() -> None:
    edges = [
        {"from": "solve", "to": "review", "message_type": "gossip"},
        {
            "from": "review",
            "to": "final",
            "condition": {"op": "**", "left": {"field": "score"}, "right": {"literal": 1}},
        },
    ]
    assert {"unknown_message_type", "invalid_condition"} <= codes(make(edges=edges))


def test_internal_node_needs_allowlisted_function() -> None:
    nodes = make().model_dump(by_alias=True)["nodes"]
    nodes[2]["function"] = "os.system"
    assert "unknown_function" in codes(make(nodes=nodes))


def test_limits_above_experiment_rejected() -> None:
    big = make(limits={**LIM, "total_tokens": 5000})
    assert "limit_exceeds_experiment" in codes(big)


def test_non_positive_budget_rejected() -> None:
    arch = make().model_copy(update={"limits": make().limits.model_copy(update={"max_steps": 0})})
    assert "non_positive_budget" in codes(arch)


def _loop(max_iterations: int | None) -> Architecture:
    back: dict[str, Any] = {"from": "review", "to": "solve"}
    if max_iterations is not None:
        back["max_iterations"] = max_iterations
    return make(
        edges=[
            {"from": "solve", "to": "review"},
            back,
            {"from": "review", "to": "final"},
        ]
    )


def test_cycle_without_counter_rejected() -> None:
    assert "unbounded_cycle" in codes(_loop(None))


def test_cycle_with_counter_accepted() -> None:
    assert codes(_loop(3)) == set()


def test_self_loop_needs_counter() -> None:
    edges = [
        {"from": "solve", "to": "solve"},
        {"from": "solve", "to": "review"},
        {"from": "review", "to": "final"},
    ]
    assert "unbounded_cycle" in codes(make(edges=edges))


def test_depth_limit() -> None:
    shallow = Catalog(**{**CATALOG.__dict__, "max_depth": 2})
    assert "depth_exceeded" in codes(make(), shallow)


def test_ensure_valid_raises() -> None:
    with pytest.raises(ArchitectureInvalid) as info:
        ensure_valid(make(model_ref="zzz"), CATALOG, EXPERIMENT)
    assert info.value.errors[0].code == "unknown_model"
