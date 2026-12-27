"""Runtime contract models (Requirements 5.4, 5.6, 5.9, 6.1)."""
from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import AwareDatetime, Field

from cli_agentic_society.domain.base import CasModel
from cli_agentic_society.domain.usage import Usage


class ToolPolicy(CasModel):
    allowed_tools: list[str] = Field(default_factory=list)
    network: bool = False
    shell: bool = False


class ReservedBudget(CasModel):
    tokens: int = Field(ge=0)
    llm_calls: int = Field(ge=0)
    wall_ms: int = Field(ge=0)


class AgentRequest(CasModel):
    experiment_id: str
    run_id: str
    node_id: str
    agent_id: str
    attempt_id: str
    idempotency_key: str
    skill_name: str
    skill_version: str
    skill_hash: str
    model_ref: str
    # Built from the PublicTaskView whitelist; never contains hidden data.
    public_task: dict[str, Any]
    public_context: dict[str, Any] = Field(default_factory=dict)
    tool_policy: ToolPolicy = Field(default_factory=ToolPolicy)
    budget: ReservedBudget


class AgentHandle(CasModel):
    external_session_id: str
    cas_agent_id: str


class ResultStatus(StrEnum):
    COMPLETED = "completed"
    FAILED = "failed"
    TIMED_OUT = "timed_out"
    CANCELLED = "cancelled"


class AgentError(CasModel):
    code: str
    message: str
    retryable: bool = False


class AgentResult(CasModel):
    status: ResultStatus
    output: dict[str, Any] | None = None
    artifact_refs: list[str] = Field(default_factory=list)
    external_session_id: str
    usage: Usage | None = None
    provenance: str
    error: AgentError | None = None


class AgentMessage(CasModel):
    message_id: str
    sender: str
    recipient: str
    run_id: str
    edge_id: str
    sequence: int = Field(ge=0)
    type: str
    payload: dict[str, Any]
    created_at: AwareDatetime
    size_bytes: int = Field(ge=0)
    payload_hash: str = Field(pattern=r"^sha256:[0-9a-f]{64}$")
