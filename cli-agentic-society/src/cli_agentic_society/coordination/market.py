"""A7 market policy: structured bids and bounded, audited allocation (Requirements 3.11, 7.6).

Credits are fictitious integers. They never trigger real spending: the policy only returns
numbers and audit events. Allocation is greedy by public marginal value
(`estimated_benefit / request`, ties broken by bidder id) under a per-bid cap, a total cap
and the pool, so the allocated sum never exceeds the pool.
"""
from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

EVENT_BID_SUBMITTED = "market.bid_submitted"
EVENT_BID_REJECTED = "market.bid_rejected"
EVENT_CREDITS_ALLOCATED = "market.credits_allocated"
EVENT_SOURCE = "cas.market"


@dataclass(frozen=True)
class Bid:
    """`(request, estimated_benefit, evidence)` plus the bidder id."""

    bidder: str
    request: int
    estimated_benefit: float
    evidence: tuple[str, ...] = ()

    @property
    def marginal_value(self) -> float:
        return self.estimated_benefit / self.request if self.request > 0 else 0.0

    @classmethod
    def from_mapping(cls, data: Mapping[str, Any]) -> Bid:
        """Build a bid from untrusted data. Raises ValueError when it is malformed."""
        bidder = data.get("bidder")
        request = data.get("request")
        benefit = data.get("estimated_benefit")
        evidence = data.get("evidence", ())
        if not isinstance(bidder, str) or not bidder:
            raise ValueError("bidder must be a non-empty string")
        if isinstance(request, bool) or not isinstance(request, int) or request <= 0:
            raise ValueError("request must be a positive integer")
        if isinstance(benefit, bool) or not isinstance(benefit, int | float) \
                or not math.isfinite(benefit) or benefit < 0:
            raise ValueError("estimated_benefit must be a finite number >= 0")
        if isinstance(evidence, str) or not isinstance(evidence, Sequence) \
                or not all(isinstance(e, str) for e in evidence):
            raise ValueError("evidence must be a list of strings")
        return cls(bidder, request, float(benefit), tuple(evidence))


@dataclass(frozen=True)
class MarketParams:
    pool: int = 10000
    per_bid_cap: int = 2000
    total_cap: int = 10000
    min_marginal_value: float = 0.0

    def __post_init__(self) -> None:
        if self.pool < 0 or self.per_bid_cap < 0 or self.total_cap < 0:
            raise ValueError("pool, per_bid_cap and total_cap must be >= 0")
        if self.min_marginal_value < 0:
            raise ValueError("min_marginal_value must be >= 0")

    @classmethod
    def from_mapping(cls, data: Mapping[str, Any]) -> MarketParams:
        return cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})


@dataclass
class MarketResult:
    allocations: dict[str, int]
    rejected: dict[str, str]
    events: list[dict[str, Any]] = field(default_factory=list)
    report: dict[str, Any] = field(default_factory=dict)


def _event(event_type: str, payload: dict[str, Any]) -> dict[str, Any]:
    return {"event_type": event_type, "source": EVENT_SOURCE, "payload": payload}


def allocate_bids(bids: Sequence[Bid], params: MarketParams) -> dict[str, int]:
    """Pure allocation. Sum of the result <= min(pool, total_cap); each <= per_bid_cap."""
    left = min(params.pool, params.total_cap)
    out: dict[str, int] = {}
    ranked = sorted(bids, key=lambda b: (-b.marginal_value, b.bidder))
    for bid in ranked:
        if bid.bidder in out:
            continue
        grant = 0
        if bid.marginal_value > params.min_marginal_value:
            grant = max(0, min(bid.request, params.per_bid_cap, left))
        out[bid.bidder] = grant
        left -= grant
    return out


class MarketPolicy:
    """Collects structured bids and runs one audited allocation round."""

    def __init__(self, params: MarketParams | None = None) -> None:
        self.params = params or MarketParams()

    def run_round(self, raw_bids: Sequence[Mapping[str, Any] | Bid]) -> MarketResult:
        events: list[dict[str, Any]] = []
        rejected: dict[str, str] = {}
        valid: list[Bid] = []
        seen: set[str] = set()
        for i, raw in enumerate(raw_bids):
            label = raw.bidder if isinstance(raw, Bid) else str(raw.get("bidder", f"#{i}"))
            try:
                bid = raw if isinstance(raw, Bid) else Bid.from_mapping(raw)
                if bid.request <= 0 or bid.estimated_benefit < 0 \
                        or not math.isfinite(bid.estimated_benefit):
                    raise ValueError("invalid bid values")
                if bid.bidder in seen:
                    raise ValueError("duplicate bidder")
            except ValueError as exc:
                key = label if label not in rejected else f"{label}#{i}"
                rejected[key] = str(exc)
                events.append(_event(EVENT_BID_REJECTED, {"bidder": label, "reason": str(exc)}))
                continue
            seen.add(bid.bidder)
            valid.append(bid)
            events.append(_event(EVENT_BID_SUBMITTED, {
                "bidder": bid.bidder, "request": bid.request,
                "estimated_benefit": bid.estimated_benefit,
                "marginal_value": bid.marginal_value, "evidence": list(bid.evidence)}))
        alloc = allocate_bids(valid, self.params)
        total = sum(alloc.values())
        pool = min(self.params.pool, self.params.total_cap)
        report = {
            "pool": self.params.pool, "total_cap": self.params.total_cap,
            "per_bid_cap": self.params.per_bid_cap, "allocated_total": total,
            "unallocated": pool - total, "allocations": dict(alloc),
            "rejected": dict(rejected), "fictitious": True,
        }
        events.append(_event(EVENT_CREDITS_ALLOCATED, report))
        return MarketResult(dict(alloc), rejected, events, report)
