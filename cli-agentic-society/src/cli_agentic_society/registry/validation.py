"""Architecture validation (Requirements 3.6, 3.7, 3.8, 3.9).

`validate` is pure: it returns every problem found instead of stopping at the first one.
`ensure_valid` raises `ArchitectureInvalid` when the list is not empty.

Skill references in `Node.skills` are `name` or `name@version`.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field

from cli_agentic_society.domain.architecture import Architecture, Edge, Limits, NodeKind
from cli_agentic_society.domain.skill import SkillSpec
from cli_agentic_society.registry.conditions import ConditionError, parse_condition
from cli_agentic_society.registry.functions import allowed_functions

DEFAULT_MAX_DEPTH = 16
DEFAULT_MESSAGE_TYPES = frozenset({"task", "result", "critique", "verdict", "plan", "status"})


@dataclass(frozen=True)
class ArchitectureValidationError:
    """One validation finding. `code` is stable and machine readable."""

    code: str
    message: str
    path: str = ""

    def __str__(self) -> str:
        where = f" at {self.path}" if self.path else ""
        return f"[{self.code}]{where}: {self.message}"


class ArchitectureInvalid(ValueError):
    def __init__(self, errors: list[ArchitectureValidationError]) -> None:
        super().__init__("; ".join(str(e) for e in errors))
        self.errors = errors


@dataclass(frozen=True)
class Catalog:
    """Everything an architecture may refer to."""

    skills: Mapping[str, Iterable[SkillSpec]] = field(default_factory=dict)
    roles: frozenset[str] = frozenset()
    models: frozenset[str] = frozenset()
    tools: frozenset[str] = frozenset()
    # Tools the active security policy permits. None means the policy does not restrict tools.
    allowed_tools: frozenset[str] | None = None
    message_types: frozenset[str] = DEFAULT_MESSAGE_TYPES
    max_depth: int = DEFAULT_MAX_DEPTH


def _split_skill_ref(ref: str) -> tuple[str, str | None]:
    name, sep, version = ref.partition("@")
    return name, (version if sep else None)


def _edge_label(edge: Edge, index: int) -> str:
    return edge.id or f"{edge.from_}->{edge.to}#{index}"


def _reachable(start: Iterable[str], adj: Mapping[str, list[str]]) -> set[str]:
    seen: set[str] = set()
    stack = list(start)
    while stack:
        n = stack.pop()
        if n in seen:
            continue
        seen.add(n)
        stack.extend(adj.get(n, ()))
    return seen


def _sccs(nodes: Iterable[str], adj: Mapping[str, list[str]]) -> list[list[str]]:
    """Iterative Tarjan strongly connected components."""
    index: dict[str, int] = {}
    low: dict[str, int] = {}
    on_stack: set[str] = set()
    stack: list[str] = []
    out: list[list[str]] = []
    counter = 0
    for root in nodes:
        if root in index:
            continue
        work: list[tuple[str, int]] = [(root, 0)]
        while work:
            v, i = work.pop()
            if i == 0:
                index[v] = low[v] = counter
                counter += 1
                stack.append(v)
                on_stack.add(v)
            succ = adj.get(v, [])
            recursed = False
            while i < len(succ):
                w = succ[i]
                i += 1
                if w not in index:
                    work.append((v, i))
                    work.append((w, 0))
                    recursed = True
                    break
                if w in on_stack:
                    low[v] = min(low[v], index[w])
            if recursed:
                continue
            if low[v] == index[v]:
                comp: list[str] = []
                while True:
                    w = stack.pop()
                    on_stack.discard(w)
                    comp.append(w)
                    if w == v:
                        break
                out.append(comp)
            if work:
                parent = work[-1][0]
                low[parent] = min(low[parent], low[v])
    return out


def _has_cycle(nodes: set[str], adj: Mapping[str, list[str]]) -> bool:
    """Cycle detection restricted to `nodes` (iterative three-colour DFS)."""
    color: dict[str, int] = {}
    for root in nodes:
        if color.get(root):
            continue
        color[root] = 1
        work: list[tuple[str, int]] = [(root, 0)]
        while work:
            v, i = work.pop()
            succ = [w for w in adj.get(v, []) if w in nodes]
            if i < len(succ):
                work.append((v, i + 1))
                w = succ[i]
                c = color.get(w, 0)
                if c == 1:
                    return True
                if c == 0:
                    color[w] = 1
                    work.append((w, 0))
            else:
                color[v] = 2
    return False


def _longest_path_nodes(
    entry: Iterable[str], adj: Mapping[str, list[str]], back: set[tuple[str, str]]
) -> int:
    """Longest path (in nodes) from the entrypoints, ignoring cycle-closing edges."""
    memo: dict[str, int] = {}
    entries = list(entry)
    for root in entries:
        work: list[tuple[str, int]] = [(root, 0)]
        while work:
            v, i = work.pop()
            succ = [w for w in adj.get(v, []) if (v, w) not in back]
            if i < len(succ):
                work.append((v, i + 1))
                if succ[i] not in memo:
                    work.append((succ[i], 0))
            else:
                memo[v] = 1 + max((memo[w] for w in succ if w in memo), default=0)
    return max((memo.get(r, 0) for r in entries), default=0)


def _check_limits(
    limits: Limits, ceiling: Limits, errors: list[ArchitectureValidationError]
) -> None:
    for name in Limits.model_fields:
        if name == "schema_version":
            continue
        value, cap = getattr(limits, name), getattr(ceiling, name)
        floor = 0 if name == "max_revision_rounds" else 1
        if value < floor:
            errors.append(
                ArchitectureValidationError(
                    "non_positive_budget", f"{name}={value} must be >= {floor}", f"limits.{name}"
                )
            )
        if value > cap:
            errors.append(
                ArchitectureValidationError(
                    "limit_exceeds_experiment",
                    f"{name}={value} exceeds experiment limit {cap}",
                    f"limits.{name}",
                )
            )


def validate(
    arch: Architecture, catalog: Catalog, experiment_limits: Limits
) -> list[ArchitectureValidationError]:
    errors: list[ArchitectureValidationError] = []

    def err(code: str, message: str, path: str = "") -> None:
        errors.append(ArchitectureValidationError(code, message, path))

    # --- unique ids
    node_ids = [n.id for n in arch.nodes]
    for nid, count in Counter(node_ids).items():
        if count > 1:
            err("duplicate_node_id", f"node id {nid!r} appears {count} times", "nodes")
    edge_ids = [e.id for e in arch.edges if e.id is not None]
    for eid, count in Counter(edge_ids).items():
        if count > 1:
            err("duplicate_edge_id", f"edge id {eid!r} appears {count} times", "edges")
    known = set(node_ids)

    # --- budgets and limits
    _check_limits(arch.limits, experiment_limits, errors)
    if len(arch.nodes) > arch.limits.max_nodes:
        err(
            "too_many_nodes",
            f"{len(arch.nodes)} nodes exceed max_nodes={arch.limits.max_nodes}",
            "limits.max_nodes",
        )

    # --- model reference
    if arch.model_ref not in catalog.models:
        err(
            "unknown_model",
            f"model_ref {arch.model_ref!r} is not in the model catalog",
            "model_ref",
        )

    # --- entrypoints and outputs
    for label, refs in (("entrypoints", arch.entrypoints), ("outputs", arch.outputs)):
        for i, ref in enumerate(refs):
            if ref not in known:
                err("unknown_node", f"{label} references unknown node {ref!r}", f"{label}[{i}]")

    # --- nodes: kind, role, skills, tools, functions
    for i, node in enumerate(arch.nodes):
        p = f"nodes[{i}]({node.id})"
        if node.kind is NodeKind.AGENT:
            if node.function is not None:
                err("function_on_agent", "agent nodes cannot name an internal function", p)
            if not node.role:
                err("missing_role", "agent node requires a role", p)
            elif catalog.roles and node.role not in catalog.roles:
                err("unknown_role", f"unknown role {node.role!r}", p)
            if (
                node.max_output_tokens is not None
                and node.max_output_tokens > arch.limits.total_tokens
            ):
                err("budget_exceeds_total", "max_output_tokens exceeds limits.total_tokens", p)
        else:
            if node.skills or node.tools or node.role:
                err(
                    "agent_fields_on_internal_node",
                    f"{node.kind.value} node cannot carry role, skills or tools",
                    p,
                )
            if not node.function:
                err(
                    "missing_function",
                    f"{node.kind.value} node requires an allowlisted function",
                    p,
                )
            elif node.function not in allowed_functions(node.kind):
                err(
                    "unknown_function",
                    f"function {node.function!r} is not allowlisted for {node.kind.value}",
                    p,
                )
        for ref in node.skills:
            name, version = _split_skill_ref(ref)
            specs = list(catalog.skills.get(name, ()))
            if not specs:
                err("unknown_skill", f"skill {name!r} is not in the catalog", p)
                continue
            if version is not None:
                specs = [s for s in specs if s.version == version]
                if not specs:
                    err("unknown_skill_version", f"skill {name!r} has no version {version!r}", p)
                    continue
            if node.role and not any(not s.roles or node.role in s.roles for s in specs):
                err(
                    "skill_role_mismatch",
                    f"skill {name!r} is not compatible with role {node.role!r}",
                    p,
                )
        for tool in node.tools:
            if tool not in catalog.tools:
                err("unknown_tool", f"tool {tool!r} is not in the tool catalog", p)
            elif catalog.allowed_tools is not None and tool not in catalog.allowed_tools:
                err(
                    "tool_policy_violation", f"tool {tool!r} is not permitted by the tool policy", p
                )

    # --- edges
    adj: dict[str, list[str]] = {n: [] for n in known}
    for i, edge in enumerate(arch.edges):
        p = f"edges[{i}]({_edge_label(edge, i)})"
        ok = True
        for end, ref in (("from", edge.from_), ("to", edge.to)):
            if ref not in known:
                err("unknown_node", f"edge {end} references unknown node {ref!r}", p)
                ok = False
        if ok:
            adj[edge.from_].append(edge.to)
        if edge.message_type is not None and edge.message_type not in catalog.message_types:
            err("unknown_message_type", f"message type {edge.message_type!r} is not allowed", p)
        if edge.condition is not None:
            try:
                parse_condition(edge.condition)
            except ConditionError as exc:
                err("invalid_condition", str(exc), p)

    # --- reachability
    entries = [e for e in arch.entrypoints if e in known]
    from_entries = _reachable(entries, adj)
    for ref in arch.outputs:
        if ref in known and ref not in from_entries:
            err(
                "unreachable_output",
                f"output {ref!r} is not reachable from any entrypoint",
                "outputs",
            )
    rev: dict[str, list[str]] = {n: [] for n in known}
    for src, dsts in adj.items():
        for dst in dsts:
            rev[dst].append(src)
    reaches_output = _reachable([o for o in arch.outputs if o in known], rev)
    for ref in entries:
        if ref not in reaches_output:
            err(
                "unreachable_entrypoint",
                f"entrypoint {ref!r} cannot reach any output",
                "entrypoints",
            )

    # --- bounded cycles: every cycle must contain an edge with max_iterations
    uncapped_adj: dict[str, list[str]] = {n: [] for n in known}
    for e in arch.edges:
        if e.from_ in known and e.to in known and e.max_iterations is None:
            uncapped_adj[e.from_].append(e.to)
    back: set[tuple[str, str]] = set()
    for comp in _sccs(sorted(known), adj):
        members = set(comp)
        in_cycle = len(comp) > 1 or comp[0] in adj.get(comp[0], [])
        if not in_cycle:
            continue
        if _has_cycle(members, uncapped_adj):
            err(
                "unbounded_cycle",
                f"cycle through {sorted(members)} has no edge with max_iterations",
                "edges",
            )
        # Edges inside a cycle component are ignored for depth so the walk terminates.
        back.update((a, b) for a in members for b in adj[a] if b in members)

    # --- depth (longest acyclic path from the entrypoints, counted in nodes)
    depth = _longest_path_nodes(entries, adj, back)
    if depth > catalog.max_depth:
        err("depth_exceeded", f"graph depth {depth} exceeds limit {catalog.max_depth}", "edges")

    return errors


def ensure_valid(arch: Architecture, catalog: Catalog, experiment_limits: Limits) -> None:
    errors = validate(arch, catalog, experiment_limits)
    if errors:
        raise ArchitectureInvalid(errors)
