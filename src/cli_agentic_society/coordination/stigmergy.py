"""A5 stigmergy policy: digital pheromones and credit allocation (Requirements 8.1-8.8).

The numeric core is made of pure functions (`update_strength`, `allocate`,
`public_reward`). `StigmergyPolicy` keeps the trail state and returns raw event dicts
for the TelemetryCollector. Rewards come from public signals only: the hidden score and
agent-declared confidence are never read.
"""
from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from cli_agentic_society.domain.pheromone import PheromoneTrail, TrailStatus

#: Keys of a public signal bundle that may produce a reward, each expected in [0, 1].
PUBLIC_SIGNAL_KEYS: tuple[str, ...] = ("public_score", "verifier_pass", "public_test_pass_rate")
#: Keys that must never influence rewards (Requirement 8.4).
FORBIDDEN_SIGNAL_KEYS: frozenset[str] = frozenset(
    {"hidden_score", "confidence", "declared_confidence"}
)

EVENT_TRAIL_CREATED = "trail.created"
EVENT_TRAIL_REINFORCED = "trail.reinforced"
EVENT_PHEROMONE_DECAYED = "pheromone.decayed"
EVENT_CREDITS_ALLOCATED = "credits.allocated"
EVENT_TRAIL_PRUNED = "trail.pruned"
EVENT_SOURCE = "cas.stigmergy"


class Ablation(StrEnum):
    """Ablations of Requirement 8.8. All run under the same credit ceiling."""

    NONE = "none"
    UNIFORM = "uniform"  # allocation ignores strengths
    NO_EVAPORATION = "no_evaporation"  # rho = 0
    NO_SHARED_MEMORY = "no_shared_memory"  # strengths are not carried between epochs


def clip(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def update_strength(s: float, reward: float, rho: float, alpha: float, max_s: float) -> float:
    """strength(t+1) = clip((1-rho)*s + alpha*reward, 0, max_s)."""
    return clip((1.0 - rho) * s + alpha * reward, 0.0, max_s)


def public_reward(signals: Mapping[str, Any] | None) -> float | None:
    """Mean of the reliable public signals, in [0, 1]; None when there is none.

    Only keys in `PUBLIC_SIGNAL_KEYS` are read. Booleans count as 0 or 1. Non-finite or
    non-numeric values are ignored.
    """
    if not signals:
        return None
    values: list[float] = []
    for key in PUBLIC_SIGNAL_KEYS:
        raw = signals.get(key)
        if isinstance(raw, bool):
            values.append(1.0 if raw else 0.0)
        elif isinstance(raw, int | float) and math.isfinite(raw):
            values.append(clip(float(raw), 0.0, 1.0))
    return sum(values) / len(values) if values else None


def _largest_remainder(
    total: int, weights: Mapping[str, float], tiebreak: Mapping[str, float] | None = None
) -> dict[str, int]:
    """Split integer `total` by weights; the parts sum to exactly `total`."""
    ids = sorted(weights)
    if total <= 0 or not ids:
        return dict.fromkeys(ids, 0)
    wsum = sum(weights[i] for i in ids)
    if wsum <= 0:
        weights = dict.fromkeys(ids, 1.0)
        wsum = float(len(ids))
    quotas = {i: total * weights[i] / wsum for i in ids}
    out = {i: int(math.floor(quotas[i])) for i in ids}
    left = total - sum(out.values())
    order = sorted(ids, key=lambda i: (-(quotas[i] - out[i]), -(tiebreak or weights)[i], i))
    for i in order[:left]:
        out[i] += 1
    return out


def allocate(
    remaining: int,
    weights: Mapping[str, float],
    per_trail_cap: int,
    explore_share: float,
) -> dict[str, int]:
    """Distribute integer credits by weight with a per-trail cap and an exploration floor.

    `floor(remaining * explore_share)` credits are split evenly (exploration). The rest is
    split by weight. Any amount above `per_trail_cap` is redistributed among trails with
    room left; what cannot be placed stays unallocated. The sum never exceeds `remaining`.
    """
    ids = sorted(weights)
    if not ids or remaining <= 0 or per_trail_cap <= 0:
        return dict.fromkeys(ids, 0)
    share = clip(explore_share, 0.0, 1.0)
    explore_pool = int(math.floor(remaining * share))
    alloc = {
        i: min(per_trail_cap, a)
        for i, a in _largest_remainder(explore_pool, dict.fromkeys(ids, 1.0), weights).items()
    }
    pool = remaining - sum(alloc.values())
    open_ids = [i for i in ids if alloc[i] < per_trail_cap]
    while pool > 0 and open_ids:
        part = _largest_remainder(pool, {i: max(weights[i], 0.0) for i in open_ids})
        placed = 0
        for i in open_ids:
            take = min(part[i], per_trail_cap - alloc[i])
            alloc[i] += take
            placed += take
        pool -= placed
        open_ids = [i for i in open_ids if alloc[i] < per_trail_cap]
        if placed == 0:
            break
    return alloc


@dataclass(frozen=True)
class StigmergyParams:
    rho: float = 0.15
    alpha: float = 1.0
    epsilon: float = 0.1
    max_strength: float = 1.0
    per_trail_cap: int = 100
    explore_share: float = 0.1
    prune_threshold: float = 0.0
    ablation: Ablation = Ablation.NONE

    def __post_init__(self) -> None:
        if not 0.0 <= self.rho <= 1.0:
            raise ValueError("rho must be in [0, 1]")
        if self.alpha < 0 or self.epsilon < 0 or self.max_strength <= 0:
            raise ValueError("alpha, epsilon must be >= 0 and max_strength > 0")
        if self.per_trail_cap < 0:
            raise ValueError("per_trail_cap must be >= 0")
        if not 0.0 <= self.explore_share <= 1.0:
            raise ValueError("explore_share must be in [0, 1]")

    @property
    def effective_rho(self) -> float:
        return 0.0 if self.ablation is Ablation.NO_EVAPORATION else self.rho

    @classmethod
    def from_mapping(cls, data: Mapping[str, Any]) -> StigmergyParams:
        known = {k: v for k, v in data.items() if k in cls.__dataclass_fields__}
        if "ablation" in known:
            known["ablation"] = Ablation(known["ablation"])
        return cls(**known)


@dataclass
class EpochResult:
    epoch: int
    allocations: dict[str, int]
    uniform_fallback: bool
    events: list[dict[str, Any]] = field(default_factory=list)
    report: dict[str, Any] = field(default_factory=dict)


def _event(event_type: str, payload: dict[str, Any]) -> dict[str, Any]:
    return {"event_type": event_type, "source": EVENT_SOURCE, "payload": payload}


class StigmergyPolicy:
    """Holds pheromone trails and applies the epoch update of Requirement 8."""

    def __init__(self, params: StigmergyParams | None = None) -> None:
        self.params = params or StigmergyParams()
        self.trails: dict[str, PheromoneTrail] = {}

    def create_trail(
        self,
        trail_id: str,
        hypothesis_hash: str,
        *,
        epoch: int = 0,
        parent_id: str | None = None,
        evidence_refs: Sequence[str] = (),
        strength: float = 0.0,
    ) -> dict[str, Any]:
        if trail_id in self.trails:
            raise ValueError(f"trail {trail_id!r} already exists")
        trail = PheromoneTrail(
            trail_id=trail_id,
            parent_id=parent_id,
            hypothesis_hash=hypothesis_hash,
            evidence_refs=list(evidence_refs),
            strength=clip(strength, 0.0, self.params.max_strength),
            last_epoch=epoch,
        )
        self.trails[trail_id] = trail
        return _event(
            EVENT_TRAIL_CREATED,
            {"trail_id": trail_id, "parent_id": parent_id, "hypothesis_hash": hypothesis_hash,
             "strength": trail.strength, "epoch": epoch},
        )

    def active(self) -> list[PheromoneTrail]:
        return [t for _, t in sorted(self.trails.items()) if t.status is TrailStatus.ACTIVE]

    def end_epoch(
        self,
        epoch: int,
        signals: Mapping[str, Mapping[str, Any] | None],
        remaining_credits: int,
    ) -> EpochResult:
        """Update strengths from public signals, then allocate `remaining_credits`."""
        p = self.params
        events: list[dict[str, Any]] = []
        rewards = {t.trail_id: public_reward(signals.get(t.trail_id)) for t in self.active()}
        has_signal = any(r is not None for r in rewards.values())

        if has_signal:
            for trail in self.active():
                reward = rewards[trail.trail_id] or 0.0
                prev = 0.0 if p.ablation is Ablation.NO_SHARED_MEMORY else trail.strength
                new = update_strength(prev, reward, p.effective_rho, p.alpha, p.max_strength)
                payload = {"trail_id": trail.trail_id, "epoch": epoch, "reward": reward,
                           "previous": trail.strength, "strength": new}
                if reward > 0:
                    events.append(_event(EVENT_TRAIL_REINFORCED, payload))
                if p.effective_rho > 0 or new < trail.strength:
                    events.append(_event(EVENT_PHEROMONE_DECAYED, payload))
                trail.strength = new
                trail.last_epoch = epoch
                if new <= p.prune_threshold:
                    trail.status = TrailStatus.PRUNED
                    trail.allocated_credits = 0
                    events.append(_event(EVENT_TRAIL_PRUNED,
                                         {"trail_id": trail.trail_id, "epoch": epoch,
                                          "strength": new}))

        live = self.active()
        uniform = (not has_signal) or p.ablation is Ablation.UNIFORM
        if uniform:
            weights = {t.trail_id: 1.0 for t in live}
            alloc = allocate(remaining_credits, weights, p.per_trail_cap, 0.0)
        else:
            weights = {t.trail_id: p.epsilon + t.strength for t in live}
            alloc = allocate(remaining_credits, weights, p.per_trail_cap, p.explore_share)
        for t in self.trails.values():
            t.allocated_credits = alloc.get(t.trail_id, 0)

        reason = None
        if not has_signal:
            reason = "no_reliable_public_signal"
        elif p.ablation is Ablation.UNIFORM:
            reason = "ablation_uniform"
        report = {
            "epoch": epoch,
            "uniform_fallback": not has_signal,
            "uniform": uniform,
            "reason": reason,
            "ablation": p.ablation.value,
            "remaining_credits": remaining_credits,
            "allocated_total": sum(alloc.values()),
            "unallocated": remaining_credits - sum(alloc.values()),
            "allocations": dict(alloc),
        }
        events.append(_event(EVENT_CREDITS_ALLOCATED, report))
        return EpochResult(epoch, dict(alloc), not has_signal, events, report)
