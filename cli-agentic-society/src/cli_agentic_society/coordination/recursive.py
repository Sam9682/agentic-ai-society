"""A8 recursive decomposition policy (Requirements 3.11, 7.4).

``RecursivePolicy`` keeps a global executed-node counter and enforces maximum depth and width.
A bound violation raises ``RecursionRefused``; nothing is truncated silently. ``run_recursive``
drives a decomposition tree and recomposes child results bottom-up.
"""
from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

from cli_agentic_society.domain.architecture import Architecture

RECURSIVE_KIND = "recursive"


class RecursionRefused(RuntimeError):
    """A depth, width or node bound was hit."""


class RecursivePolicy:
    """Global counters ``executed_nodes``, ``depth`` (max reached) and ``width`` (max reached)."""

    def __init__(self, max_depth: int, max_width: int, max_nodes: int) -> None:
        for name, v in (("max_depth", max_depth), ("max_width", max_width),
                        ("max_nodes", max_nodes)):
            if not isinstance(v, int) or isinstance(v, bool) or v < 1:
                raise ValueError(f"{name} must be a positive integer")
        self.max_depth, self.max_width, self.max_nodes = max_depth, max_width, max_nodes
        self.executed_nodes = 0
        self.depth = 0
        self.width = 0

    def enter(self, depth: int) -> None:
        """Register one node execution at ``depth`` (root is depth 0)."""
        if depth >= self.max_depth + 1:
            raise RecursionRefused(f"depth {depth} exceeds max_depth {self.max_depth}")
        if self.executed_nodes >= self.max_nodes:
            raise RecursionRefused(f"node budget {self.max_nodes} exhausted")
        self.executed_nodes += 1
        self.depth = max(self.depth, depth)

    def check_width(self, n_children: int) -> None:
        if n_children > self.max_width:
            raise RecursionRefused(f"width {n_children} exceeds max_width {self.max_width}")
        self.width = max(self.width, n_children)

    def can_split(self, depth: int, n_children: int) -> bool:
        """Whether ``n_children`` children at ``depth + 1`` would respect every bound."""
        return (depth + 1 <= self.max_depth and n_children <= self.max_width
                and self.executed_nodes + n_children <= self.max_nodes)


def policy_of(arch: Architecture) -> RecursivePolicy:
    if arch.coordination.kind != RECURSIVE_KIND:
        raise ValueError(f"architecture {arch.id!r} is not recursive")
    p = arch.coordination.params
    nodes = min(int(p.get("max_executed_nodes", arch.limits.max_nodes)), arch.limits.max_nodes)
    return RecursivePolicy(p["max_depth"], p["max_width"], nodes)


@dataclass
class ResultNode:
    task: Any
    result: Any
    depth: int
    children: list[ResultNode] = field(default_factory=list)


def run_recursive(
    task: Any,
    policy: RecursivePolicy,
    decompose: Callable[[Any, int], Sequence[Any]],
    solve: Callable[[Any, int], Any],
    recompose: Callable[[Any, Sequence[Any]], Any],
    *,
    depth: int = 0,
) -> ResultNode:
    """Solve ``task``; split when ``decompose`` returns subtasks and bounds allow it.

    An over-wide split raises ``RecursionRefused``. A split that would breach the depth or the
    node budget falls back to ``solve`` for that node, which is an explicit, counted execution.
    """
    policy.enter(depth)
    subtasks = list(decompose(task, depth))
    if not subtasks:
        return ResultNode(task, solve(task, depth), depth)
    policy.check_width(len(subtasks))
    if not policy.can_split(depth, len(subtasks)):
        return ResultNode(task, solve(task, depth), depth)
    children = [run_recursive(s, policy, decompose, solve, recompose, depth=depth + 1)
                for s in subtasks]
    return ResultNode(task, recompose(task, [c.result for c in children]), depth, children)
