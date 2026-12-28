"""Experiment manifest and immutable Run_Plan (Requirements 14.2, 14.10, 14.11)."""
from __future__ import annotations

from typing import Any, Literal

from pydantic import ConfigDict, Field, model_validator

from cli_agentic_society.domain.base import CasModel

_HASH = r"^sha256:[0-9a-f]{64}$"


class PhaseSpec(CasModel):
    """One block of runs: candidates x tasks x replicates.

    Give either ``architectures`` (file names in the architectures dir) or ``candidates``
    (a count of candidates produced later, for example by search).
    """

    name: str = Field(min_length=1)
    architectures: list[str] = Field(default_factory=list)
    candidates: int | None = Field(default=None, ge=1)
    task_count: int = Field(ge=1)
    replicates: int = Field(default=1, ge=1)

    @model_validator(mode="after")
    def _one_source(self) -> PhaseSpec:
        if self.architectures and self.candidates is not None:
            raise ValueError("give architectures or candidates, not both")
        if not self.architectures and self.candidates is None:
            raise ValueError("a phase needs architectures or a candidates count")
        return self

    @property
    def candidate_count(self) -> int:
        return len(self.architectures) if self.architectures else int(self.candidates or 0)


class ExperimentManifest(CasModel):
    name: str = Field(pattern=r"^[A-Za-z0-9_.-]+$")
    kind: Literal["smoke", "calibration", "pilot", "ablations"]
    dataset: str
    seed: int = 0
    tokens_per_run: int = Field(gt=0)
    # True: phases use disjoint task slices (search, validation, test never share a task).
    disjoint_tasks: bool = False
    phases: list[PhaseSpec] = Field(min_length=1)


class PlanPhase(CasModel):
    name: str
    candidates: int = Field(ge=0)
    architectures: list[str] = Field(default_factory=list)
    task_ids: list[str] = Field(default_factory=list)
    replicates: int = Field(ge=1)
    runs: int = Field(ge=0)
    token_ceiling: int = Field(ge=0)


class RunPlan(CasModel):
    """Immutable plan. ``plan_hash`` covers every other field."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True, frozen=True)

    plan_hash: str = Field(pattern=_HASH)
    manifest_hash: str = Field(pattern=_HASH)
    manifest_name: str = ""
    kind: str = ""
    runtime: str = ""
    fictitious: bool = False
    versions: dict[str, str] = Field(default_factory=dict)
    tasks: list[str] = Field(default_factory=list)
    phases: list[PlanPhase] = Field(default_factory=list)
    total_runs: int = Field(default=0, ge=0)
    max_sessions: int = Field(ge=0)
    tokens_per_run: int = Field(default=0, ge=0)
    token_ceiling: int = Field(ge=0)
    # Null when no price is configured; never an estimate presented as a measurement.
    estimated_cost: float | None = None
    cost_reason: str | None = None
    missing_capabilities: list[str] = Field(default_factory=list)
    blockers: list[str] = Field(default_factory=list)
    isolation: dict[str, Any] = Field(default_factory=dict)
    artifact_dir: str
