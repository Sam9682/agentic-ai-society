"""Digital pheromone trail state (Requirement 8.1)."""
from __future__ import annotations

from enum import StrEnum

from pydantic import Field

from cli_agentic_society.domain.base import CasModel


class TrailStatus(StrEnum):
    ACTIVE = "active"
    PRUNED = "pruned"


class PheromoneTrail(CasModel):
    trail_id: str = Field(min_length=1)
    parent_id: str | None = None
    hypothesis_hash: str = Field(min_length=1)
    evidence_refs: list[str] = Field(default_factory=list)
    strength: float = Field(ge=0)
    last_epoch: int = Field(ge=0)
    status: TrailStatus = TrailStatus.ACTIVE
    allocated_credits: int = Field(default=0, ge=0)
