"""Unit tests for benchmark generators (Requirements 12.1, 12.2, 12.3)."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml
from hypothesis import given, settings
from hypothesis import strategies as st

from cli_agentic_society.bench.generators import (
    DIFFICULTIES,
    FAMILIES,
    canonical_json,
    dedupe_by_structure,
    generate_dataset,
    generate_tasks,
    write_manifest,
)


@pytest.mark.parametrize("family", FAMILIES)
@pytest.mark.parametrize("difficulty", DIFFICULTIES)
def test_unique_structures_and_reproducible(family: str, difficulty: int) -> None:
    a = generate_tasks(family, difficulty, 42, 15)
    b = generate_tasks(family, difficulty, 42, 15)
    assert a == b
    assert len({t.structure_key for t in a}) == 15
    assert len({t.task_id for t in a}) == 15


@settings(max_examples=100, deadline=None)
@given(seed=st.integers(0, 2**31), family=st.sampled_from(FAMILIES))
def test_same_seed_same_tasks_and_no_hidden_leak(seed: int, family: str) -> None:
    a = generate_tasks(family, 1, seed, 3)
    assert a == generate_tasks(family, 1, seed, 3)
    for t in a:
        blob = canonical_json(t.public)
        if family == "logic":
            assert "answer" not in t.public
        if family == "cloud":
            assert '"root_cause"' not in blob
        if family == "python":
            assert "hidden_tests" not in blob and "reference_source" not in blob


def test_different_seeds_differ() -> None:
    assert generate_tasks("logic", 2, 1, 5) != generate_tasks("logic", 2, 2, 5)


def test_dedupe_is_structural_for_commutative_operands() -> None:
    tasks = generate_tasks("logic", 1, 7, 5)
    assert dedupe_by_structure(tasks + tasks) == tasks


def test_planning_reference_is_feasible_and_cloud_answer_valid() -> None:
    for t in generate_tasks("planning", 2, 3, 5):
        dur = {x["id"]: x["duration"] for x in t.public["tasks"]}
        sched = t.hidden["reference_schedule"]
        for a, b in t.public["prerequisites"]:
            assert sched[a][1] <= sched[b][0]
        assert max(e for _, e in sched.values()) == t.hidden["reference_makespan"]
        assert all(e - s == dur[k] for k, (s, e) in sched.items())
    for t in generate_tasks("cloud", 3, 3, 5):
        assert t.hidden["root_cause"] in {m["service"] for m in t.public["metrics"]}


def test_python_hidden_tests_disjoint_from_public() -> None:
    for t in generate_tasks("python", 2, 5, 10):
        pub = {canonical_json(x["input"]) for x in t.public["public_tests"]}
        hid = {canonical_json(x["input"]) for x in t.hidden["hidden_tests"]}
        assert not pub & hid


def test_dataset_unique_and_manifest_has_no_hidden(tmp_path: Path) -> None:
    tasks = generate_dataset(42, 5)
    assert len(tasks) == len(FAMILIES) * len(DIFFICULTIES) * 5
    assert len({t.structure_key for t in tasks}) == len(tasks)
    path = tmp_path / "m.yaml"
    m1 = write_manifest(tasks, 42, 5, path)
    m2 = write_manifest(generate_dataset(42, 5), 42, 5, path)
    assert m1["manifest_hash"] == m2["manifest_hash"]
    loaded = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert loaded["manifest_hash"] == m1["manifest_hash"]
    text = path.read_text(encoding="utf-8")
    assert "hidden" not in text and "reference_" not in text


def test_exhausted_space_raises() -> None:
    with pytest.raises(ValueError):
        generate_tasks("planning", 1, 1, 100000, max_attempts=3000)
