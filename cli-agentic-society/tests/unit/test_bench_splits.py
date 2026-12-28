"""Unit tests for splits and the FreezeGate (Requirements 12.2, 12.3, 12.9, 12.10)."""

from __future__ import annotations

from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from cli_agentic_society.bench.generators import generate_dataset
from cli_agentic_society.bench.splits import (
    FreezeError,
    FreezeGate,
    SplitLeakError,
    assign_split,
    build_splits,
    select_best_on_validation,
)


@settings(max_examples=100, deadline=None)
@given(st.text(min_size=1, max_size=8), st.integers(0, 10**6), st.text(min_size=1, max_size=20))
def test_assign_split_is_pure(version: str, seed: int, key: str) -> None:
    assert assign_split(version, seed, key) == assign_split(version, seed, key)


@settings(max_examples=100, deadline=None)
@given(st.integers(0, 10**6))
def test_split_reproducible_and_disjoint(seed: int) -> None:
    tasks = generate_dataset(seed % 5, 3)
    a = build_splits(tasks, "v1", seed)
    assert a == build_splits(tasks, "v1", seed)
    s, v, t = set(a.search), set(a.validation), set(a.test)
    assert not (s & v or s & t or v & t)
    assert len(s | v | t) == len(tasks)


def test_gate_blocks_until_freeze(tmp_path: Path) -> None:
    splits = build_splits(generate_dataset(1, 3), "v1", 1)
    gate = FreezeGate(tmp_path)
    with pytest.raises(FreezeError):
        gate.test_task_ids(splits)
    gate.freeze(["cfg-a"])
    assert gate.test_task_ids(splits) == splits.test


def test_gate_rejects_empty_or_corrupt_freeze(tmp_path: Path) -> None:
    gate = FreezeGate(tmp_path)
    (tmp_path / "freeze.json").write_text("{not json", encoding="utf-8")
    assert not gate.is_frozen()
    (tmp_path / "freeze.json").write_text('{"selected_configurations": []}', encoding="utf-8")
    assert not gate.is_frozen()


def test_selection_uses_validation_only() -> None:
    splits = build_splits(generate_dataset(2, 4), "v1", 2)
    assert splits.validation and splits.test
    scores = {"b": 0.5, "a": 0.5, "c": 0.1}
    assert select_best_on_validation(scores, splits=splits, task_ids=splits.validation) == "a"
    with pytest.raises(SplitLeakError):
        select_best_on_validation(scores, splits=splits, task_ids=splits.test[:1])
    with pytest.raises(SplitLeakError):
        select_best_on_validation(scores, splits=splits, task_ids=splits.search[:1])
