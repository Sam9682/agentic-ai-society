from __future__ import annotations

from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from cli_agentic_society.coordination.hierarchy import (
    PlanError,
    catalogue_of,
    max_subtasks_of,
    parse_subtask_plan,
    plan_for,
)
from cli_agentic_society.registry.loader import load

MANIFEST = Path(__file__).resolve().parents[2] / "architectures" / "a4_hierarchy.yaml"


def _plan(*specs: str) -> dict[str, object]:
    return {"subtasks": [
        {"id": f"s{i}", "specialist": s, "instruction": "do it"} for i, s in enumerate(specs)]}


def test_manifest_loads_with_bounded_catalogue() -> None:
    arch = load(MANIFEST)
    assert arch.family == "A4" and arch.coordination.kind == "hierarchy"
    assert len(catalogue_of(arch)) == 3 and max_subtasks_of(arch) == 3
    assert len(arch.nodes) <= arch.limits.max_nodes


def test_valid_plan_is_accepted() -> None:
    arch = load(MANIFEST)
    plan = plan_for(arch, _plan("specialist_solver", "specialist_verifier"))
    assert [s.specialist for s in plan.subtasks] == ["specialist_solver", "specialist_verifier"]


def test_specialist_outside_catalogue_is_rejected() -> None:
    with pytest.raises(PlanError, match="catalogue"):
        plan_for(load(MANIFEST), _plan("rogue"))


def test_too_many_subtasks_and_malformed_plans_are_rejected() -> None:
    arch = load(MANIFEST)
    with pytest.raises(PlanError, match="bound"):
        plan_for(arch, _plan(*(["specialist_solver"] * 4)))
    with pytest.raises(PlanError, match="malformed"):
        plan_for(arch, {"subtasks": []})
    dup = _plan("specialist_solver", "specialist_solver")
    dup["subtasks"][1]["id"] = "s0"  # type: ignore[index]
    with pytest.raises(PlanError, match="duplicate"):
        plan_for(arch, dup)


@given(st.lists(st.sampled_from(["a", "b", "x"]), min_size=1, max_size=6))
def test_plan_accepted_iff_within_catalogue_and_bound(specs: list[str]) -> None:
    ok = len(specs) <= 3 and all(s in {"a", "b"} for s in specs)
    try:
        parse_subtask_plan(_plan(*specs), ["a", "b"], 3)
        accepted = True
    except PlanError:
        accepted = False
    assert accepted == ok
