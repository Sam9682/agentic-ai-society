"""Immutable run plan (Requirement 14.x; design Data Models)."""
from __future__ import annotations

from pydantic import Field

from cli_agentic_society.domain.base import CasModel

_HASH = r"^sha256:[0-9a-f]{64}$"


class RunPlan(CasModel):
    plan_hash: str = Field(pattern=_HASH)
    manifest_hash: str = Field(pattern=_HASH)
    versions: dict[str, str] = Field(default_factory=dict)
    tasks: list[str] = Field(default_factory=list)
    max_sessions: int = Field(ge=0)
    token_ceiling: int = Field(ge=0)
    missing_capabilities: list[str] = Field(default_factory=list)
    artifact_dir: str
