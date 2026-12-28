"""Skill specification (Requirement 4.2)."""
from __future__ import annotations

from typing import Any

from pydantic import Field

from cli_agentic_society.domain.base import CasModel


class SkillSpec(CasModel):
    name: str = Field(min_length=1)
    version: str = Field(min_length=1)
    content_hash: str = Field(pattern=r"^sha256:[0-9a-f]{64}$")
    roles: list[str] = Field(default_factory=list)
    input_schema: dict[str, Any] = Field(default_factory=dict)
    output_schema: dict[str, Any] = Field(default_factory=dict)
    permissions: list[str] = Field(default_factory=list)
    source_commit: str | None = None
