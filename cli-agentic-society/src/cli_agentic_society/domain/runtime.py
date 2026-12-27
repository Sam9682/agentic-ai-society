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


class Capabilities(CasModel):
    """Verified backend capability flags (design: Runtime adapter).

    A flag is True only when verified by the Integration Audit or by the
    adapter itself; unknown means False.
    """

    enforced_token_limit: bool = False
    enforced_tool_policy: bool = False
    idempotent_launch: bool = False
    structured_result: bool = False
    cancel: bool = False
    usage_reporting: bool = False
    controlled_messaging: bool = False
    sandbox: bool = False
    backend: str = "unknown"

    def missing(self, required: list[str] | tuple[str, ...]) -> list[str]:
        """Return the names in ``required`` that are not verified (strict mode)."""
        names = set(CAPABILITY_FLAGS)
        unknown = [r for r in required if r not in names]
        if unknown:
            raise ValueError(f"unknown capability flags: {unknown}")
        return [r for r in required if not getattr(self, r)]


CAPABILITY_FLAGS: tuple[str, ...] = (
    "enforced_token_limit",
    "enforced_tool_policy",
    "idempotent_launch",
    "structured_result",
    "cancel",
    "usage_reporting",
    "controlled_messaging",
    "sandbox",
)


class RunRequirements(CasModel):
    """Capabilities the policy requires; strict mode refuses if any is missing."""

    required_capabilities: list[str] = Field(default_factory=list)
    strict: bool = True


class SkillHandle(CasModel):
    skill_name: str
    skill_version: str
    skill_hash: str
    profile_name: str | None = None


class ExternalState(CasModel):
    """Upstream view of a session, used by reconcile."""

    external_session_id: str | None = None
    exists: bool
    status: str  # e.g. "running", "completed", "failed", "cancelled", "unknown"
    result: AgentResult | None = None


NONDETERMINISM_NOTE = (
    "Backend does not guarantee seeded sampling; results may differ between identical runs."
)


class ModelRecord(CasModel):
    """Model, backend and parameters in use (Requirement 5.11)."""

    backend: str
    model_ref: str
    parameters: dict[str, Any] = Field(default_factory=dict)
    seed_guaranteed: bool = False
    nondeterminism_note: str | None = None

    @classmethod
    def create(
        cls,
        backend: str,
        model_ref: str,
        parameters: dict[str, Any] | None = None,
        seed_guaranteed: bool = False,
    ) -> "ModelRecord":
        """Build a record; adds the non-determinism note when no seed guarantee."""
        return cls(
            backend=backend,
            model_ref=model_ref,
            parameters=dict(parameters or {}),
            seed_guaranteed=seed_guaranteed,
            nondeterminism_note=None if seed_guaranteed else NONDETERMINISM_NOTE,
        )
