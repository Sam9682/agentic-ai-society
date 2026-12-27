"""Architecture lineage record (Requirement 3.10).

Lineage is stored next to an Architecture, never inside it, so it does not change
the canonical hash of the Architecture.
"""
from __future__ import annotations

from typing import Any

from pydantic import Field

from cli_agentic_society.domain.base import CasModel


class MutationRecord(CasModel):
    operator: str = Field(min_length=1)
    params: dict[str, Any] = Field(default_factory=dict)


class Lineage(CasModel):
    # Canonical hashes ("sha256:...") of the parent Architectures.
    parents: list[str] = Field(default_factory=list)
    mutation: MutationRecord | None = None
    seed: int | None = None
    generation: int = Field(default=0, ge=0)
    # Skill name -> version, policy name -> version.
    skill_versions: dict[str, str] = Field(default_factory=dict)
    policy_versions: dict[str, str] = Field(default_factory=dict)
