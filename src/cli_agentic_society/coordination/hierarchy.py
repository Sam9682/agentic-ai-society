"""A4 hierarchy policy (Requirements 3.11, 7.3).

The supervisor output is parsed into a ``SubtaskPlan``. Every subtask names a specialist, and
that specialist must belong to the bounded catalogue declared in the architecture. The number
of subtasks is bounded. Anything else is rejected, never silently dropped.
"""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from pydantic import Field, ValidationError

from cli_agentic_society.domain.architecture import Architecture, NodeKind
from cli_agentic_society.domain.base import CasModel

HIERARCHY_KIND = "hierarchy"


class PlanError(ValueError):
    """The supervisor output is not an acceptable subtask plan."""


class Subtask(CasModel):
    id: str = Field(min_length=1)
    specialist: str = Field(min_length=1)
    instruction: str = Field(min_length=1)


class SubtaskPlan(CasModel):
    subtasks: list[Subtask] = Field(min_length=1)


def parse_subtask_plan(
    output: Mapping[str, Any], catalogue: Iterable[str], max_subtasks: int
) -> SubtaskPlan:
    """Parse a supervisor output; enforce catalogue membership, unique ids and the bound."""
    allowed = frozenset(catalogue)
    try:
        plan = SubtaskPlan.model_validate(dict(output))
    except ValidationError as exc:
        raise PlanError(f"malformed subtask plan: {exc}") from exc
    if len(plan.subtasks) > max_subtasks:
        raise PlanError(f"{len(plan.subtasks)} subtasks exceed the bound {max_subtasks}")
    seen: set[str] = set()
    for st in plan.subtasks:
        if st.specialist not in allowed:
            raise PlanError(f"specialist {st.specialist!r} is not in the catalogue")
        if st.id in seen:
            raise PlanError(f"duplicate subtask id {st.id!r}")
        seen.add(st.id)
    return plan


def catalogue_of(arch: Architecture) -> tuple[str, ...]:
    """Specialist catalogue declared by an A4 architecture."""
    if arch.coordination.kind != HIERARCHY_KIND:
        raise PlanError(f"architecture {arch.id!r} is not a hierarchy")
    raw = arch.coordination.params.get("specialists", [])
    ids = {n.id for n in arch.nodes if n.kind is NodeKind.AGENT}
    catalogue = tuple(str(s) for s in raw)
    if not catalogue or len(set(catalogue)) != len(catalogue):
        raise PlanError("specialist catalogue must be non-empty and free of duplicates")
    missing = [s for s in catalogue if s not in ids]
    if missing:
        raise PlanError(f"catalogue names unknown agent nodes: {missing}")
    return catalogue


def max_subtasks_of(arch: Architecture) -> int:
    n = arch.coordination.params.get("max_subtasks")
    if not isinstance(n, int) or isinstance(n, bool) or n < 1:
        raise PlanError("coordination.params.max_subtasks must be a positive integer")
    return min(n, len(catalogue_of(arch)))


def plan_for(arch: Architecture, supervisor_output: Mapping[str, Any]) -> SubtaskPlan:
    """Parse a supervisor output against the catalogue and bound of ``arch``."""
    return parse_subtask_plan(supervisor_output, catalogue_of(arch), max_subtasks_of(arch))
