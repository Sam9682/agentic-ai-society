"""A0-A3 manifests load and pass registry validation (Requirements 3.11, 7.3)."""
from __future__ import annotations

from pathlib import Path

import pytest

from cli_agentic_society.data import data_path
from cli_agentic_society.domain.architecture import Limits
from cli_agentic_society.registry.loader import canonical_hash, load
from cli_agentic_society.registry.skills import SkillRegistry
from cli_agentic_society.registry.validation import Catalog, validate

ROOT = Path(__file__).resolve().parents[2]
NAMES = ["a0_single", "a1_single_revision", "a2_ensemble", "a3_pipeline"]
EXPERIMENT = Limits(
    max_nodes=8,
    max_steps=20,
    max_revision_rounds=3,
    total_tokens=20000,
    max_llm_calls=20,
    timeout_ms=300000,
    max_parallel_agents=3,
)


def _catalog() -> Catalog:
    reg = SkillRegistry(data_path("skills"), commit_resolver=lambda _p: None).load()
    return Catalog(
        skills={s.name: [s] for s in reg.all()},
        roles=frozenset(r for s in reg.all() for r in s.roles),
        models=frozenset({"baseline-model"}),
    )


@pytest.mark.parametrize("name", NAMES)
def test_manifest_is_valid(name: str) -> None:
    arch = load(data_path("architectures") / f"{name}.yaml")
    assert arch.id == name
    assert validate(arch, _catalog(), EXPERIMENT) == []
    assert canonical_hash(arch).startswith("sha256:")


def test_families_and_bounds() -> None:
    archs = {n: load(data_path("architectures") / f"{n}.yaml") for n in NAMES}
    assert archs["a0_single"].limits.max_revision_rounds == 0
    assert archs["a2_ensemble"].coordination.params["n"] == 3
    revise = next(e for e in archs["a1_single_revision"].edges if e.id == "revise")
    assert revise.max_iterations == archs["a1_single_revision"].limits.max_revision_rounds
