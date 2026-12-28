"""Deterministic splits and the FreezeGate (Requirements 12.2, 12.3, 12.9, 12.10).

The split of a task is a pure function of ``(dataset_version, seed, structure_key)``, so
identical inputs always give identical splits, and since the structure key is unique per
dataset the splits are pairwise disjoint by structure. Selection of configurations uses the
validation split only; the test split is only readable through a ``FreezeGate`` that refuses
until a ``freeze.json`` with the selected configurations exists.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from cli_agentic_society.bench.generators import GeneratedTask, _sha, canonical_json

SPLIT_NAMES: tuple[str, ...] = ("search", "validation", "test")
DEFAULT_RATIOS: tuple[float, float, float] = (0.5, 0.2, 0.3)
FREEZE_FILENAME = "freeze.json"


class FreezeError(RuntimeError):
    """Raised when the test split is requested before configurations are frozen."""


class SplitLeakError(ValueError):
    """Raised when test-split task ids appear in search or selection inputs."""


def _validate_ratios(ratios: Sequence[float]) -> tuple[float, float, float]:
    if len(ratios) != 3 or any(r < 0 for r in ratios) or abs(sum(ratios) - 1.0) > 1e-9:
        raise ValueError("ratios must be three non-negative numbers summing to 1")
    return ratios[0], ratios[1], ratios[2]


def assign_split(
    dataset_version: str,
    seed: int,
    structure_key: str,
    ratios: Sequence[float] = DEFAULT_RATIOS,
) -> str:
    """Pure split assignment from a hash of (dataset_version, seed, structure_key)."""
    r_search, r_val, _ = _validate_ratios(ratios)
    digest = _sha(f"split|{dataset_version}|{seed}|{structure_key}")
    u = int(digest[:16], 16) / float(1 << 64)
    if u < r_search:
        return "search"
    if u < r_search + r_val:
        return "validation"
    return "test"


@dataclass(frozen=True)
class Splits:
    search: tuple[str, ...]
    validation: tuple[str, ...]
    test: tuple[str, ...]

    def as_dict(self) -> dict[str, tuple[str, ...]]:
        return {"search": self.search, "validation": self.validation, "test": self.test}

    @property
    def selection_ids(self) -> tuple[str, ...]:
        """Task ids that configuration selection may use: validation only (Req 12.10)."""
        return self.validation


def build_splits(
    tasks: Iterable[GeneratedTask],
    dataset_version: str,
    seed: int,
    ratios: Sequence[float] = DEFAULT_RATIOS,
) -> Splits:
    """Deduplicate by structure key (first wins) and assign each task to one split."""
    seen: set[str] = set()
    buckets: dict[str, list[str]] = {name: [] for name in SPLIT_NAMES}
    for t in tasks:
        if t.structure_key in seen:
            continue
        seen.add(t.structure_key)
        buckets[assign_split(dataset_version, seed, t.structure_key, ratios)].append(t.task_id)
    return Splits(
        search=tuple(sorted(buckets["search"])),
        validation=tuple(sorted(buckets["validation"])),
        test=tuple(sorted(buckets["test"])),
    )


def assert_no_test_leak(task_ids: Iterable[str], splits: Splits) -> None:
    """Raise if any of ``task_ids`` belongs to the test split (Req 12.10)."""
    leaked = sorted(set(task_ids) & set(splits.test))
    if leaked:
        raise SplitLeakError(f"test-split tasks used outside the frozen evaluation: {leaked}")


def select_best_on_validation(
    validation_scores: Mapping[str, float], *, splits: Splits, task_ids: Iterable[str]
) -> str:
    """Pick the configuration with the highest validation score (ties: smallest id).

    ``task_ids`` are the tasks the scores were computed on; they must lie in the
    validation split, so selection never touches test data.
    """
    ids = set(task_ids)
    assert_no_test_leak(ids, splits)
    if not ids <= set(splits.validation):
        raise SplitLeakError("selection must use validation-split tasks only")
    if not validation_scores:
        raise ValueError("no configurations to select from")
    return min(validation_scores, key=lambda c: (-validation_scores[c], c))


class FreezeGate:
    """Blocks test-split evaluation until ``freeze.json`` with selections exists (Req 12.9)."""

    def __init__(self, run_dir: Path) -> None:
        self.path = Path(run_dir) / FREEZE_FILENAME

    def is_frozen(self) -> bool:
        try:
            self.load()
        except FreezeError:
            return False
        return True

    def load(self) -> dict[str, Any]:
        if not self.path.is_file():
            raise FreezeError(f"test evaluation blocked: {self.path} does not exist")
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise FreezeError(f"test evaluation blocked: unreadable {self.path}") from exc
        selected = data.get("selected_configurations") if isinstance(data, dict) else None
        if not isinstance(selected, list) or not selected:
            raise FreezeError("test evaluation blocked: freeze.json selects no configurations")
        result: dict[str, Any] = data
        return result

    def freeze(self, selected_configurations: Sequence[str], **extra: Any) -> dict[str, Any]:
        """Write freeze.json (selected configurations plus selection rules/metadata)."""
        if not selected_configurations:
            raise ValueError("cannot freeze an empty selection")
        data = {**extra, "selected_configurations": list(selected_configurations)}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(canonical_json(data), encoding="utf-8")
        return data

    def test_task_ids(self, splits: Splits) -> tuple[str, ...]:
        """Return the test split, or raise FreezeError when not frozen."""
        self.load()
        return splits.test
