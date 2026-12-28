"""Pure KPI formulas (Requirements 15.2, 15.3, 15.4)."""
from __future__ import annotations

import math
from collections.abc import Iterable, Sequence


def success_rate(successes: int, expected_tasks: int) -> float | None:
    """Successes over expected tasks; failures, timeouts and missing count as non-successes."""
    if expected_tasks <= 0:
        return None
    return min(successes, expected_tasks) / expected_tasks


def cost_per_success(total_cost: float | None, successes: int) -> float | None:
    """Null when there are zero successes or the cost is unknown."""
    if successes <= 0 or total_cost is None:
        return None
    return total_cost / successes


def latency_percentile(durations_s: Iterable[float], q: float) -> float | None:
    """Linear-interpolated percentile (q in [0, 100]) over all runs, timeouts at real duration."""
    if not 0 <= q <= 100:
        raise ValueError("q must be within [0, 100]")
    values = sorted(durations_s)
    if not values:
        return None
    pos = (len(values) - 1) * q / 100
    lo = math.floor(pos)
    hi = math.ceil(pos)
    if lo == hi:
        return values[lo]
    return values[lo] + (values[hi] - values[lo]) * (pos - lo)


def latency_p50_p95(durations_s: Sequence[float]) -> dict[str, float | None]:
    return {"p50": latency_percentile(durations_s, 50), "p95": latency_percentile(durations_s, 95)}


def measurement_coverage(observed_usage: int, expected_usage: int) -> float | None:
    """observed_usage / expected_usage; the missing share is 1 - coverage."""
    if expected_usage <= 0:
        return None
    return min(observed_usage, expected_usage) / expected_usage


def costs_by_currency(costs: Iterable[tuple[float | None, str | None]]) -> dict[str, float]:
    """Sum costs per currency code; never mixes currencies. Unknown costs are skipped."""
    totals: dict[str, float] = {}
    for cost, currency in costs:
        if cost is None or currency is None:
            continue
        totals[currency] = totals.get(currency, 0.0) + cost
    return totals


def total_cost(costs: Iterable[tuple[float | None, str | None]]) -> tuple[float | None, str | None]:
    """Single total only when exactly one currency is present, else (None, None)."""
    totals = costs_by_currency(costs)
    if len(totals) != 1:
        return None, None
    (currency, amount), = totals.items()
    return amount, currency


def cost_per_success_by_currency(
    costs: Iterable[tuple[float | None, str | None]], successes: int
) -> dict[str, float | None]:
    return {c: cost_per_success(v, successes) for c, v in costs_by_currency(costs).items()}
