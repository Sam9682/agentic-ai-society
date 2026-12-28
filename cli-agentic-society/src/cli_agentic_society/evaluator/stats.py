"""Paired bootstrap and gain classification (Requirements 16.1, 16.2, 16.3, 16.4)."""
from __future__ import annotations

import math
import random
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

GainLabel = Literal["robust", "exploratory", "inconclusive"]


@dataclass(frozen=True)
class BootstrapResult:
    mean_diff: float
    ci_low: float
    ci_high: float
    n_tasks: int
    confidence: float

    @property
    def interval(self) -> tuple[float, float]:
        return (self.ci_low, self.ci_high)


@dataclass(frozen=True)
class GainThresholds:
    """Defaults: +5 percentage points, cost at most +10%, coverage at least 0.95."""

    min_gain: float = 0.05
    max_cost_ratio: float = 1.10
    min_coverage: float = 0.95


def _per_task_means(scores: Mapping[str, Sequence[float]]) -> dict[str, float]:
    """Average replicates and seeds within each task."""
    out: dict[str, float] = {}
    for task, values in scores.items():
        if len(values) == 0:
            raise ValueError(f"task {task!r} has no scores")
        out[task] = math.fsum(values) / len(values)
    return out


def _percentile(sorted_vals: Sequence[float], q: float) -> float:
    if len(sorted_vals) == 1:
        return sorted_vals[0]
    pos = q * (len(sorted_vals) - 1)
    lo = math.floor(pos)
    hi = math.ceil(pos)
    frac = pos - lo
    return sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * frac


def paired_bootstrap(
    per_task_a: Mapping[str, Sequence[float]],
    per_task_b: Mapping[str, Sequence[float]],
    n_resamples: int = 10_000,
    seed: int = 0,
    confidence: float = 0.95,
    strata: Mapping[str, str] | None = None,
) -> BootstrapResult:
    """Resample tasks and return the mean of (a - b) with a percentile interval.

    Replicates and seeds are averaged per task first. When `strata` maps task ids to
    a stratum label, tasks are resampled within each stratum, keeping stratum sizes.
    """
    if n_resamples <= 0:
        raise ValueError("n_resamples must be positive")
    if not 0 < confidence < 1:
        raise ValueError("confidence must be within (0, 1)")
    if set(per_task_a) != set(per_task_b):
        raise ValueError("arms must cover the same tasks")
    if not per_task_a:
        raise ValueError("at least one task is required")

    mean_a = _per_task_means(per_task_a)
    mean_b = _per_task_means(per_task_b)
    tasks = sorted(mean_a)
    diffs = {t: mean_a[t] - mean_b[t] for t in tasks}

    groups: list[list[float]]
    if strata is None:
        groups = [[diffs[t] for t in tasks]]
    else:
        by_stratum: dict[str, list[float]] = {}
        for t in tasks:
            by_stratum.setdefault(strata.get(t, ""), []).append(diffs[t])
        groups = [by_stratum[k] for k in sorted(by_stratum)]

    n = len(tasks)
    rng = random.Random(seed)
    means: list[float] = []
    for _ in range(n_resamples):
        total = 0.0
        for g in groups:
            size = len(g)
            total += math.fsum(g[rng.randrange(size)] for _ in range(size))
        means.append(total / n)
    means.sort()
    alpha = (1.0 - confidence) / 2.0
    return BootstrapResult(
        mean_diff=math.fsum(diffs.values()) / n,
        ci_low=_percentile(means, alpha),
        ci_high=_percentile(means, 1.0 - alpha),
        n_tasks=n,
        confidence=confidence,
    )


def classify_gain(
    diff_ci: tuple[float, float],
    comparable: bool,
    coverage: float,
    cost_ratio: float | None,
    thresholds: GainThresholds | None = None,
    mean_diff: float | None = None,
) -> GainLabel:
    """Label a gain robust, exploratory or inconclusive.

    robust: interval excludes zero on the positive side, measurements are comparable,
    coverage is sufficient, gain >= min_gain and cost_ratio <= max_cost_ratio.
    inconclusive: not comparable, insufficient coverage, or interval contains zero.
    exploratory: otherwise (interval excludes zero but a gain or cost condition fails).
    `mean_diff` defaults to the interval midpoint.
    """
    th = thresholds or GainThresholds()
    low, high = diff_ci
    if low > high:
        raise ValueError("interval lower bound exceeds upper bound")
    if not comparable or coverage < th.min_coverage or low <= 0 <= high:
        return "inconclusive"
    gain = (low + high) / 2.0 if mean_diff is None else mean_diff
    cost_ok = cost_ratio is not None and cost_ratio <= th.max_cost_ratio
    if low > 0 and gain >= th.min_gain and cost_ok:
        return "robust"
    return "exploratory"
