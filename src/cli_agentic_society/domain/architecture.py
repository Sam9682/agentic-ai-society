"""Declarative architecture model (Requirement 3.1)."""
from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import Field

from cli_agentic_society.domain.base import CasModel


class NodeKind(StrEnum):
    AGENT = "agent"
    DETERMINISTIC = "deterministic"
    MEMORY = "memory"
    ROUTER = "router"


class Limits(CasModel):
    """Per-run ceilings. Candidate limits may not exceed experiment limits."""

    max_nodes: int = Field(gt=0)
    max_steps: int = Field(gt=0)
    max_revision_rounds: int = Field(ge=0)
    total_tokens: int = Field(gt=0)
    max_llm_calls: int = Field(gt=0)
    timeout_ms: int = Field(gt=0)
    max_parallel_agents: int = Field(gt=0)


class MemorySpec(CasModel):
    kind: str = "session"
    scope: str = "task_run"


class Node(CasModel):
    id: str = Field(min_length=1)
    kind: NodeKind
    role: str | None = None
    skills: list[str] = Field(default_factory=list)
    tools: list[str] = Field(default_factory=list)
    max_output_tokens: int | None = Field(default=None, gt=0)
    # Name of an allowlisted internal function (deterministic, memory, router nodes).
    function: str | None = None
    params: dict[str, Any] = Field(default_factory=dict)


class Edge(CasModel):
    id: str | None = None
    from_: str = Field(alias="from", min_length=1)
    to: str = Field(min_length=1)
    event: str = "completed"
    message_type: str | None = None
    # Restricted condition AST as plain data; parsed and checked by the condition module.
    condition: dict[str, Any] | None = None
    # Iteration counter cap; required for any edge that closes a cycle.
    max_iterations: int | None = Field(default=None, gt=0)


class Coordination(CasModel):
    kind: str
    termination: str = "output_ready"
    params: dict[str, Any] = Field(default_factory=dict)


class Architecture(CasModel):
    id: str = Field(min_length=1)
    version: str = Field(min_length=1)
    family: str = Field(min_length=1)
    description: str = ""
    model_ref: str = Field(min_length=1)
    entrypoints: list[str] = Field(min_length=1)
    outputs: list[str] = Field(min_length=1)
    limits: Limits
    memory: MemorySpec = Field(default_factory=MemorySpec)
    nodes: list[Node] = Field(min_length=1)
    edges: list[Edge] = Field(default_factory=list)
    coordination: Coordination
