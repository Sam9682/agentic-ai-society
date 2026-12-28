"""Random and evolutionary search (Requirements 13.2, 13.5, 13.6, 13.10, 13.11).

Both methods run the same loop under the same ``SearchBudget`` (global token ceiling) and the
same ``max_proposals`` cap. They differ only in how a parent is chosen:

* ``random``: uniform among all valid candidates found so far (no use of scores);
* ``evolutionary``: binary tournament on the ranking key among eligible candidates.

All randomness comes from one ``random.Random(seed)``, so the same seed, seeds architectures and
evaluator give the same lineage. Candidates are deduplicated by canonical hash, every rejection
(mutation rejection or duplicate) is logged, and the loop ends at the proposal cap even if every
proposal is invalid or duplicate. The evaluator only sees search-split data; this module never
reads the test split. The cost of the search itself is accounted and returned as ``search_cost``.
"""
from __future__ import annotations

import random
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

from cli_agentic_society.domain.architecture import Architecture, Limits
from cli_agentic_society.domain.lineage import Lineage
from cli_agentic_society.registry.loader import canonical_hash
from cli_agentic_society.registry.validation import Catalog, validate
from cli_agentic_society.search.mutation import MutationSpace, mutate
from cli_agentic_society.search.ranking import ScoredCandidate, build_archive, rank_key

Method = Literal["random", "evolutionary"]
METHODS: tuple[Method, ...] = ("random", "evolutionary")
TOURNAMENT_SIZE = 2


class SearchBudgetExceeded(Exception):
    """An evaluator reported more tokens than it was allowed."""


@dataclass(frozen=True)
class SearchBudget:
    """Global ceiling shared by every method. ``tokens_per_evaluation`` is reserved per call."""

    ceiling_tokens: int
    tokens_per_evaluation: int
    max_proposals: int

    def __post_init__(self) -> None:
        if self.ceiling_tokens < 0 or self.max_proposals < 0 or self.tokens_per_evaluation <= 0:
            raise ValueError("invalid search budget")


@dataclass(frozen=True)
class Evaluation:
    """Search-split measurements for one candidate and what the evaluation cost."""

    success: float
    mean_cost: float
    p95_latency: float
    tokens: int
    violations: int = 0
    measurements_compatible: bool = True


# (architecture, max_tokens allowed for this evaluation) -> Evaluation
Evaluator = Callable[[Architecture, int], Evaluation]


@dataclass(frozen=True)
class Rejection:
    proposal: int
    parent: str
    operator: str
    reason: str


@dataclass
class SearchResult:
    method: str
    seed: int
    candidates: list[ScoredCandidate] = field(default_factory=list)
    architectures: dict[str, Architecture] = field(default_factory=dict)
    lineage: dict[str, Lineage] = field(default_factory=dict)
    rejections: list[Rejection] = field(default_factory=list)
    proposals: int = 0
    evaluations: int = 0
    tokens_spent: int = 0
    ceiling_tokens: int = 0
    stop_reason: str = ""

    @property
    def archive(self) -> list[ScoredCandidate]:
        return build_archive(self.candidates)

    @property
    def search_cost(self) -> dict[str, Any]:
        return {
            "method": self.method,
            "tokens": self.tokens_spent,
            "ceiling_tokens": self.ceiling_tokens,
            "evaluations": self.evaluations,
            "proposals": self.proposals,
            "rejections": len(self.rejections),
        }


def _score(arch: Architecture, h: str, method: str, ev: Evaluation) -> ScoredCandidate:
    return ScoredCandidate(
        candidate_hash=h,
        method=method,
        success=ev.success,
        mean_cost=ev.mean_cost,
        p95_latency=ev.p95_latency,
        n_nodes=len(arch.nodes),
        n_edges=len(arch.edges),
        violations=ev.violations,
        measurements_compatible=ev.measurements_compatible,
    )


def _select_parent(
    method: str, rng: random.Random, pool: list[str], scored: dict[str, ScoredCandidate]
) -> str:
    if method == "random":
        return rng.choice(pool)
    eligible = [h for h in pool if h in scored and scored[h].violations == 0
                and scored[h].measurements_compatible]
    if not eligible:
        return rng.choice(pool)
    picks = [rng.choice(eligible) for _ in range(TOURNAMENT_SIZE)]
    return min(picks, key=lambda h: rank_key(scored[h]))


def run_search(
    method: Method,
    seed: int,
    seeds: Sequence[Architecture],
    catalog: Catalog,
    experiment_limits: Limits,
    budget: SearchBudget,
    evaluate: Evaluator,
    *,
    space: MutationSpace | None = None,
) -> SearchResult:
    """Run one search method. Deterministic for fixed inputs."""
    if method not in METHODS:
        raise ValueError(f"unknown search method {method!r}")
    if not seeds:
        raise ValueError("at least one seed architecture is required")
    rng = random.Random(seed)
    res = SearchResult(method=method, seed=seed, ceiling_tokens=budget.ceiling_tokens)
    scored: dict[str, ScoredCandidate] = {}
    pool: list[str] = []  # hashes of valid candidates, in discovery order

    def can_afford() -> bool:
        return res.tokens_spent + budget.tokens_per_evaluation <= budget.ceiling_tokens

    def admit(arch: Architecture, h: str, lineage: Lineage) -> None:
        allowed = min(budget.tokens_per_evaluation, budget.ceiling_tokens - res.tokens_spent)
        ev = evaluate(arch, allowed)
        if ev.tokens > allowed:
            raise SearchBudgetExceeded(f"evaluation used {ev.tokens} > allowed {allowed}")
        res.tokens_spent += ev.tokens
        res.evaluations += 1
        cand = _score(arch, h, method, ev)
        scored[h] = cand
        pool.append(h)
        res.candidates.append(cand)
        res.architectures[h] = arch
        res.lineage[h] = lineage

    for arch in seeds:
        h = canonical_hash(arch)
        if h in res.lineage:
            continue
        if validate(arch, catalog, experiment_limits):
            res.rejections.append(Rejection(0, h, "seed", "invalid_seed"))
            continue
        if not can_afford():
            res.stop_reason = "budget_exhausted"
            return res
        admit(arch, h, Lineage(seed=seed, generation=0))

    if not pool:
        res.stop_reason = "no_valid_seed"
        return res

    while True:
        if res.proposals >= budget.max_proposals:
            res.stop_reason = "proposal_cap"
            break
        if not can_afford():
            res.stop_reason = "budget_exhausted"
            break
        res.proposals += 1
        parent_hash = _select_parent(method, rng, pool, scored)
        parent = res.architectures[parent_hash]
        out = mutate(parent, rng, catalog, experiment_limits, space=space)
        if out.architecture is None:
            res.rejections.append(
                Rejection(res.proposals, parent_hash, out.record.operator, out.rejection or "")
            )
            continue
        h = canonical_hash(out.architecture)
        if h in res.lineage:
            res.rejections.append(Rejection(res.proposals, parent_hash, out.record.operator,
                                            "duplicate"))
            continue
        admit(
            out.architecture,
            h,
            Lineage(
                parents=[parent_hash],
                mutation=out.record,
                seed=seed,
                generation=res.lineage[parent_hash].generation + 1,
            ),
        )
    return res


def run_methods(
    seed: int,
    seeds: Sequence[Architecture],
    catalog: Catalog,
    experiment_limits: Limits,
    budget: SearchBudget,
    evaluate: Evaluator,
    *,
    space: MutationSpace | None = None,
) -> dict[str, SearchResult]:
    """Run both methods, each with its own copy of the same global ceiling and proposal cap."""
    return {
        m: run_search(m, seed, seeds, catalog, experiment_limits, budget, evaluate, space=space)
        for m in METHODS
    }
