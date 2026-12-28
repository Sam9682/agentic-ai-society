"""Mutation operators and deterministic repair (Requirements 13.1, 13.3, 13.4, 3.8).

Operators work on the plain dict form of an Architecture and draw every random choice from the
caller's seeded `random.Random`, so the same seed gives the same mutation. They only use catalog
roles, skills and policies, and never produce code.

Documented repair rules (`repair`), applied in this fixed order:
  R1  drop edges whose endpoints are not nodes;
  R2  drop duplicate edges (same from, to, event, message type, condition);
  R3  drop entrypoint/output references to missing nodes, and missing nodes from
      `coordination.params.specialists` and `coordination.params.credits`;
  R4  drop skills that are incompatible with their node's role;
  R5  clamp `limits.max_revision_rounds` and edge `max_iterations` into their allowed domain;
  R6  cap the last uncapped edge inside each unbounded cycle with `REPAIR_MAX_ITERATIONS`.
After repair the result must pass `validate`. Otherwise the mutation is rejected with the
validation codes. Nothing else is ever repaired.
"""
from __future__ import annotations

import copy
import random
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from pydantic import ValidationError

from cli_agentic_society.domain.architecture import Architecture, Limits, NodeKind
from cli_agentic_society.domain.lineage import MutationRecord
from cli_agentic_society.registry.validation import Catalog, _sccs, validate

REPAIR_MAX_ITERATIONS = 2
DEFAULT_POLICIES = ("fixed", "hierarchy", "stigmergy")


@dataclass(frozen=True)
class MutationSpace:
    """Allowed domains for mutated values."""

    policies: tuple[str, ...] = DEFAULT_POLICIES
    # Numeric coordination.params that `change_threshold` may move, with inclusive domains.
    threshold_domains: dict[str, tuple[float, float]] = field(
        default_factory=lambda: {"max_subtasks": (1, 8), "prune_threshold": (0.0, 1.0)}
    )
    max_iterations_domain: tuple[int, int] = (1, 5)
    # Parameters installed when `change_policy` switches to a policy (hierarchy gets a default).
    policy_params: dict[str, dict[str, Any]] = field(default_factory=dict)


@dataclass(frozen=True)
class MutationResult:
    architecture: Architecture | None
    record: MutationRecord
    rejection: str | None = None
    repairs: tuple[str, ...] = ()

    @property
    def accepted(self) -> bool:
        return self.architecture is not None


class Inapplicable(Exception):
    """The operator has no valid target on this parent."""


Doc = dict[str, Any]


# --- helpers -------------------------------------------------------------------------------------


def _agents(doc: Doc) -> list[Doc]:
    return [n for n in doc["nodes"] if n["kind"] == NodeKind.AGENT.value]


def _fresh_id(doc: Doc) -> str:
    used = {n["id"] for n in doc["nodes"]}
    i = 1
    while f"n{i}" in used:
        i += 1
    return f"n{i}"


def _skill_name(ref: str) -> str:
    return ref.partition("@")[0]


def _skill_ok(ref: str, role: str | None, catalog: Catalog) -> bool:
    name, _, version = ref.partition("@")
    specs = [s for s in catalog.skills.get(name, ()) if not version or s.version == version]
    return bool(specs) and (role is None or any(not s.roles or role in s.roles for s in specs))


def _compatible_skills(role: str, catalog: Catalog) -> list[str]:
    return sorted(n for n in catalog.skills if _skill_ok(n, role, catalog))


def _edge_key(e: Doc) -> tuple[Any, ...]:
    return (e["from"], e["to"], e.get("event"), e.get("message_type"), repr(e.get("condition")))


def _even_split(total: int, ids: list[str]) -> dict[str, int]:
    base, extra = divmod(total, len(ids))
    return {nid: base + (1 if i < extra else 0) for i, nid in enumerate(ids)}


# --- operators (doc, rng, ctx) -> params ---------------------------------------------------------


@dataclass(frozen=True)
class _Ctx:
    catalog: Catalog
    limits: Limits
    space: MutationSpace


def _add_node(doc: Doc, rng: random.Random, ctx: _Ctx) -> Doc:
    roles = sorted(ctx.catalog.roles)
    if not roles or not doc["edges"]:
        raise Inapplicable("no roles or no edge to split")
    idx = rng.randrange(len(doc["edges"]))
    role = rng.choice(roles)
    compat = _compatible_skills(role, ctx.catalog)
    skills = [rng.choice(compat)] if compat else []
    nid = _fresh_id(doc)
    doc["nodes"].append({"id": nid, "kind": "agent", "role": role, "skills": skills})
    old = doc["edges"][idx]
    # Split the edge: the first half keeps its attributes (including any iteration cap).
    second = {"from": nid, "to": old["to"], "event": "completed"}
    old["to"] = nid
    doc["edges"].insert(idx + 1, second)
    return {"node": nid, "role": role, "split_edge": idx}


def _remove_node(doc: Doc, rng: random.Random, ctx: _Ctx) -> Doc:
    protected = set(doc["entrypoints"]) | set(doc["outputs"])
    cands = sorted(n["id"] for n in doc["nodes"] if n["id"] not in protected)
    if not cands:
        raise Inapplicable("only entrypoint and output nodes")
    nid = rng.choice(cands)
    preds = [e for e in doc["edges"] if e["to"] == nid and e["from"] != nid]
    succs = [e for e in doc["edges"] if e["from"] == nid and e["to"] != nid]
    doc["nodes"] = [n for n in doc["nodes"] if n["id"] != nid]
    doc["edges"] = [e for e in doc["edges"] if nid not in (e["from"], e["to"])]
    # Bridge predecessors to successors so connectivity is preserved where it existed.
    have = {_edge_key(e) for e in doc["edges"]}
    for p in preds:
        for s in succs:
            bridge = {"from": p["from"], "to": s["to"], "event": "completed"}
            if p["from"] != s["to"] and _edge_key(bridge) not in have:
                have.add(_edge_key(bridge))
                doc["edges"].append(bridge)
    return {"node": nid}


def _add_edge(doc: Doc, rng: random.Random, ctx: _Ctx) -> Doc:
    ids = sorted(n["id"] for n in doc["nodes"])
    have = {(e["from"], e["to"]) for e in doc["edges"]}
    pairs = [(a, b) for a in ids for b in ids if a != b and (a, b) not in have]
    if not pairs:
        raise Inapplicable("graph is complete")
    a, b = rng.choice(pairs)
    doc["edges"].append({"from": a, "to": b, "event": "completed"})
    return {"from": a, "to": b}


def _remove_edge(doc: Doc, rng: random.Random, ctx: _Ctx) -> Doc:
    if not doc["edges"]:
        raise Inapplicable("no edges")
    i = rng.randrange(len(doc["edges"]))
    e = doc["edges"].pop(i)
    return {"from": e["from"], "to": e["to"]}


def _change_role(doc: Doc, rng: random.Random, ctx: _Ctx) -> Doc:
    agents = [n for n in _agents(doc) if len(ctx.catalog.roles - {n.get("role")}) > 0]
    if not agents:
        raise Inapplicable("no agent with an alternative role")
    node = rng.choice(sorted(agents, key=lambda n: n["id"]))
    old = node.get("role")
    node["role"] = rng.choice(sorted(ctx.catalog.roles - {old}))
    return {"node": node["id"], "from_role": old, "to_role": node["role"]}


def _default_policy_params(kind: str, doc: Doc, ctx: _Ctx) -> Doc:
    if kind in ctx.space.policy_params:
        return copy.deepcopy(ctx.space.policy_params[kind])
    if kind == "hierarchy":
        ids = sorted(n["id"] for n in _agents(doc))
        return {"specialists": ids, "max_subtasks": max(1, min(len(ids), 4))}
    return {}


def _change_policy(doc: Doc, rng: random.Random, ctx: _Ctx) -> Doc:
    others = sorted(set(ctx.space.policies) - {doc["coordination"]["kind"]})
    if not others:
        raise Inapplicable("no alternative policy")
    kind = rng.choice(others)
    old = doc["coordination"]["kind"]
    doc["coordination"]["kind"] = kind
    doc["coordination"]["params"] = _default_policy_params(kind, doc, ctx)
    return {"from_policy": old, "to_policy": kind}


def _redistribute_credits(doc: Doc, rng: random.Random, ctx: _Ctx) -> Doc:
    params = doc["coordination"].setdefault("params", {})
    agents = sorted(n["id"] for n in _agents(doc))
    if len(agents) < 2:
        raise Inapplicable("fewer than two agent nodes")
    credits = params.get("credits")
    if not isinstance(credits, dict) or not credits:
        credits = _even_split(doc["limits"]["total_tokens"], agents)
    credits = {k: int(v) for k, v in credits.items() if k in agents}
    for a in agents:
        credits.setdefault(a, 0)
    donors = sorted(k for k, v in credits.items() if v > 0)
    if not donors:
        raise Inapplicable("no credits to move")
    src = rng.choice(donors)
    dst = rng.choice(sorted(set(agents) - {src}))
    amount = rng.randint(1, credits[src])
    credits[src] -= amount
    credits[dst] += amount
    params["credits"] = dict(sorted(credits.items()))
    return {"from": src, "to": dst, "amount": amount}


def _change_threshold(doc: Doc, rng: random.Random, ctx: _Ctx) -> Doc:
    params = doc["coordination"].setdefault("params", {})
    keys = sorted(
        k for k in ctx.space.threshold_domains
        if k in params and isinstance(params[k], int | float) and not isinstance(params[k], bool)
    )
    if not keys:
        raise Inapplicable("no threshold parameter present")
    key = rng.choice(keys)
    lo, hi = ctx.space.threshold_domains[key]
    old = params[key]
    if isinstance(lo, int) and isinstance(hi, int) and isinstance(old, int):
        choices = [v for v in range(int(lo), int(hi) + 1) if v != old]
        if not choices:
            raise Inapplicable("domain has a single value")
        new: float = rng.choice(choices)
    else:
        new = round(rng.uniform(lo, hi), 3)
        if new == old:
            raise Inapplicable("sampled the current value")
    params[key] = new
    return {"param": key, "from": old, "to": new}


def _change_depth(doc: Doc, rng: random.Random, ctx: _Ctx) -> Doc:
    lo, hi = ctx.space.max_iterations_domain
    targets: list[tuple[str, int | None]] = [
        (f"edge:{i}", None) for i, e in enumerate(doc["edges"]) if e.get("max_iterations")
    ]
    rounds_cap = ctx.limits.max_revision_rounds
    targets.append(("limits.max_revision_rounds", None))
    which, _ = rng.choice(targets)
    if which == "limits.max_revision_rounds":
        old = doc["limits"]["max_revision_rounds"]
        choices = [v for v in range(0, rounds_cap + 1) if v != old]
        if not choices:
            raise Inapplicable("no alternative revision depth")
        doc["limits"]["max_revision_rounds"] = rng.choice(choices)
        return {"target": which, "from": old, "to": doc["limits"]["max_revision_rounds"]}
    edge = doc["edges"][int(which.split(":")[1])]
    old = edge["max_iterations"]
    choices = [v for v in range(lo, hi + 1) if v != old]
    if not choices:
        raise Inapplicable("no alternative iteration cap")
    edge["max_iterations"] = rng.choice(choices)
    return {"target": which, "from": old, "to": edge["max_iterations"]}


OPERATORS: dict[str, Callable[[Doc, random.Random, _Ctx], Doc]] = {
    "add_node": _add_node,
    "remove_node": _remove_node,
    "add_edge": _add_edge,
    "remove_edge": _remove_edge,
    "change_role": _change_role,
    "change_policy": _change_policy,
    "redistribute_credits": _redistribute_credits,
    "change_threshold": _change_threshold,
    "change_depth": _change_depth,
}


# --- deterministic repair ------------------------------------------------------------------------


def repair(
    doc: Doc, catalog: Catalog, experiment_limits: Limits, space: MutationSpace | None = None
) -> list[str]:
    """Apply rules R1-R6 in place. Returns the names of the rules that changed something."""
    space = space or MutationSpace()
    applied: list[str] = []
    ids = {n["id"] for n in doc["nodes"]}

    edges = [e for e in doc["edges"] if e["from"] in ids and e["to"] in ids]
    if len(edges) != len(doc["edges"]):
        applied.append("R1_drop_dangling_edges")
    doc["edges"] = edges

    seen: set[tuple[Any, ...]] = set()
    unique = []
    for e in doc["edges"]:
        if _edge_key(e) not in seen:
            seen.add(_edge_key(e))
            unique.append(e)
    if len(unique) != len(doc["edges"]):
        applied.append("R2_drop_duplicate_edges")
    doc["edges"] = unique

    changed = False
    for key in ("entrypoints", "outputs"):
        kept = [x for x in doc[key] if x in ids]
        changed |= len(kept) != len(doc[key])
        doc[key] = kept
    params = doc["coordination"].get("params", {})
    if isinstance(params.get("specialists"), list):
        kept = [s for s in params["specialists"] if s in ids]
        changed |= len(kept) != len(params["specialists"])
        params["specialists"] = kept
    if isinstance(params.get("credits"), dict):
        kept_c = {k: v for k, v in params["credits"].items() if k in ids}
        if len(kept_c) != len(params["credits"]):
            changed = True
            lost = sum(v for k, v in params["credits"].items() if k not in ids)
            if kept_c and lost:
                first = sorted(kept_c)[0]
                kept_c[first] += lost  # conserve the total
        params["credits"] = kept_c
    if changed:
        applied.append("R3_drop_missing_references")

    dropped = False
    for n in doc["nodes"]:
        if n["kind"] == NodeKind.AGENT.value and n.get("skills"):
            ok = [s for s in n["skills"] if _skill_ok(s, n.get("role"), catalog)]
            dropped |= len(ok) != len(n["skills"])
            n["skills"] = ok
    if dropped:
        applied.append("R4_drop_incompatible_skills")

    clamped = False
    cap = experiment_limits.max_revision_rounds
    if doc["limits"]["max_revision_rounds"] > cap:
        doc["limits"]["max_revision_rounds"] = cap
        clamped = True
    lo, hi = space.max_iterations_domain
    for e in doc["edges"]:
        if e.get("max_iterations") is not None:
            v = min(max(e["max_iterations"], lo), hi)
            clamped |= v != e["max_iterations"]
            e["max_iterations"] = v
    if clamped:
        applied.append("R5_clamp_domains")

    capped = False
    for _ in range(len(doc["edges"]) + 1):
        adj: dict[str, list[str]] = {i: [] for i in ids}
        for e in doc["edges"]:
            adj[e["from"]].append(e["to"])
        comp_of = {}
        for comp in _sccs(sorted(ids), adj):
            cyc = len(comp) > 1 or comp[0] in adj[comp[0]]
            for m in comp:
                comp_of[m] = (frozenset(comp), cyc)
        uncapped = [
            e for e in doc["edges"]
            if e.get("max_iterations") is None
            and comp_of[e["from"]][1]
            and comp_of[e["from"]][0] == comp_of[e["to"]][0]
        ]
        # Only act when an all-uncapped cycle remains.
        sub: dict[str, list[str]] = {i: [] for i in ids}
        for e in uncapped:
            sub[e["from"]].append(e["to"])
        if not any(len(c) > 1 or c[0] in sub[c[0]] for c in _sccs(sorted(ids), sub)):
            break
        uncapped[-1]["max_iterations"] = REPAIR_MAX_ITERATIONS
        capped = True
    if capped:
        applied.append("R6_cap_unbounded_cycles")
    return applied


# --- entry point ---------------------------------------------------------------------------------


def mutate(
    parent: Architecture,
    rng: random.Random,
    catalog: Catalog,
    experiment_limits: Limits,
    *,
    operator: str | None = None,
    space: MutationSpace | None = None,
) -> MutationResult:
    """Apply one operator, repair, validate. The result is a valid Architecture or a rejection."""
    space = space or MutationSpace()
    name = operator if operator is not None else rng.choice(sorted(OPERATORS))
    if name not in OPERATORS:
        raise ValueError(f"unknown mutation operator {name!r}")
    doc = parent.model_dump(by_alias=True, mode="json")
    original = copy.deepcopy(doc)
    ctx = _Ctx(catalog, experiment_limits, space)

    def reject(
        reason: str, params: Doc | None = None, repairs: list[str] | None = None
    ) -> MutationResult:
        return MutationResult(
            None, MutationRecord(operator=name, params=params or {}), reason, tuple(repairs or ())
        )

    try:
        params = OPERATORS[name](doc, rng, ctx)
    except Inapplicable as exc:
        return reject(f"inapplicable: {exc}")
    repairs = repair(doc, catalog, experiment_limits, space)
    if doc == original:
        return reject("no_change", params, repairs)
    try:
        child = Architecture.model_validate(doc)
    except ValidationError as exc:
        return reject(f"schema_invalid: {exc.error_count()} error(s)", params, repairs)
    problems = validate(child, catalog, experiment_limits)
    if problems:
        codes = ",".join(sorted({p.code for p in problems}))
        return reject(f"invalid_after_repair: {codes}", params, repairs)
    record_params = dict(params)
    if repairs:
        record_params["repairs"] = list(repairs)
    record = MutationRecord(operator=name, params=record_params)
    return MutationResult(child, record, None, tuple(repairs))
