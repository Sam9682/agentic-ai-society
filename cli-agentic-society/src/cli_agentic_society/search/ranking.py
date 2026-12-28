"""Ranking, Pareto archive, shortlist and final selection rules (Requirements 13.7-13.9, 13.11).

Pure functions over scored candidates. Ranking key: ``(-success, mean_cost, p95, simplicity,
hash)``. Candidates with violations or incompatible measurements are excluded. Only
search/validation scores enter here; the test split is never read. The shortlist rule
(3 per method) and the final selection rule are written to ``freeze.json`` before any test
access, through the ``FreezeGate``.
"""
from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Any

from cli_agentic_society.bench.splits import FreezeGate

SHORTLIST_PER_METHOD = 3
RANKING_KEY_DESCRIPTION = ("-success", "mean_cost", "p95_latency", "n_nodes+n_edges", "hash")
FINAL_SELECTION_RULE = "best_by_ranking_key_among_shortlist_on_validation"


@dataclass(frozen=True)
class ScoredCandidate:
    candidate_hash: str
    method: str
    success: float
    mean_cost: float
    p95_latency: float
    n_nodes: int
    n_edges: int
    violations: int = 0
    measurements_compatible: bool = True

    @property
    def simplicity(self) -> int:
        return self.n_nodes + self.n_edges


def is_eligible(c: ScoredCandidate) -> bool:
    """Exclude candidates with violations or incompatible measurements (Req 13.7)."""
    return c.violations == 0 and c.measurements_compatible


def rank_key(c: ScoredCandidate) -> tuple[float, float, float, int, str]:
    """Maximize success, minimize cost and p95, then simplicity, then hash (Req 13.8)."""
    return (-c.success, c.mean_cost, c.p95_latency, c.simplicity, c.candidate_hash)


def rank(candidates: Iterable[ScoredCandidate]) -> list[ScoredCandidate]:
    """Eligible candidates in ranking order, deduplicated by hash (first best wins)."""
    seen: set[str] = set()
    out: list[ScoredCandidate] = []
    for c in sorted((c for c in candidates if is_eligible(c)), key=rank_key):
        if c.candidate_hash not in seen:
            seen.add(c.candidate_hash)
            out.append(c)
    return out


def dominates(a: ScoredCandidate, b: ScoredCandidate) -> bool:
    """``a`` dominates ``b`` on (success up, mean_cost down, p95 down).

    Candidates with identical objective vectors are ordered by the remaining tie-break
    (simplicity, hash) so that exactly one of them stays in the archive.
    """
    va = (-a.success, a.mean_cost, a.p95_latency)
    vb = (-b.success, b.mean_cost, b.p95_latency)
    if va == vb:
        return rank_key(a) < rank_key(b)
    return all(x <= y for x, y in zip(va, vb, strict=True))


def pareto_update(
    archive: Sequence[ScoredCandidate], candidate: ScoredCandidate
) -> list[ScoredCandidate]:
    """Insert ``candidate`` keeping only non-dominated points; ineligible ones are ignored."""
    current = list(archive)
    if not is_eligible(candidate):
        return current
    if any(m.candidate_hash == candidate.candidate_hash for m in current):
        return current
    if any(dominates(m, candidate) for m in current):
        return current
    kept = [m for m in current if not dominates(candidate, m)]
    kept.append(candidate)
    return sorted(kept, key=rank_key)


def build_archive(candidates: Iterable[ScoredCandidate]) -> list[ScoredCandidate]:
    archive: list[ScoredCandidate] = []
    for c in rank(candidates):
        archive = pareto_update(archive, c)
    return archive


def shortlist(
    candidates: Iterable[ScoredCandidate], per_method: int = SHORTLIST_PER_METHOD
) -> list[ScoredCandidate]:
    """Top ``per_method`` eligible candidates of each method, in ranking order per method."""
    by_method: dict[str, list[ScoredCandidate]] = {}
    for c in rank(candidates):
        by_method.setdefault(c.method, []).append(c)
    out: list[ScoredCandidate] = []
    for method in sorted(by_method):
        out.extend(by_method[method][:per_method])
    return out


def select_final(shortlisted: Iterable[ScoredCandidate]) -> ScoredCandidate:
    """Final selection: best of the shortlist by the ranking key."""
    ranked = rank(shortlisted)
    if not ranked:
        raise ValueError("no eligible candidate to select")
    return ranked[0]


def selection_rules(per_method: int = SHORTLIST_PER_METHOD) -> dict[str, Any]:
    return {
        "ranking_key": list(RANKING_KEY_DESCRIPTION),
        "exclusions": ["violations", "incompatible_measurements"],
        "shortlist": {"per_method": per_method, "order": "ranking_key"},
        "final_selection": FINAL_SELECTION_RULE,
        "data": "search_and_validation_splits_only",
    }


def freeze_selection(
    gate: FreezeGate,
    candidates: Iterable[ScoredCandidate],
    *,
    search_cost: dict[str, Any] | None = None,
    per_method: int = SHORTLIST_PER_METHOD,
) -> dict[str, Any]:
    """Write rules, shortlist and final choice to ``freeze.json`` (before test access)."""
    cands = list(candidates)
    short = shortlist(cands, per_method)
    final = select_final(short)
    selected = [final.candidate_hash]
    return gate.freeze(
        selected,
        rules=selection_rules(per_method),
        shortlist=[{"hash": c.candidate_hash, "method": c.method} for c in short],
        search_cost=search_cost or {},
    )
