"""RuntimeAdapter protocol (Requirements 5.1, 5.2, 5.9, 5.11).

The engine depends only on this protocol. Implementations: MockRuntime,
CaoRuntime, AapRuntime. There is no implicit fallback between them.
"""
from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Protocol, runtime_checkable

from cli_agentic_society.domain.events import CASEvent
from cli_agentic_society.domain.runtime import (
    CAPABILITY_FLAGS,
    AgentHandle,
    AgentMessage,
    AgentRequest,
    AgentResult,
    Capabilities,
    ExternalState,
    ModelRecord,
    RunRequirements,
    SkillHandle,
)
from cli_agentic_society.domain.skill import SkillSpec

RuntimeEvent = CASEvent

__all__ = [
    "CAPABILITY_FLAGS",
    "Capabilities",
    "ModelRecord",
    "RuntimeAdapter",
    "RuntimeEvent",
]


@runtime_checkable
class RuntimeAdapter(Protocol):
    async def preflight(self, requirements: RunRequirements) -> Capabilities: ...

    async def prepare_skill(self, skill: SkillSpec) -> SkillHandle: ...

    async def launch(self, request: AgentRequest) -> AgentHandle: ...

    async def send(self, handle: AgentHandle, message: AgentMessage) -> None: ...

    async def wait(self, handle: AgentHandle, timeout_ms: int) -> AgentResult: ...

    async def cancel(self, handle: AgentHandle, reason: str) -> None: ...

    async def reconcile(self, handle: AgentHandle) -> ExternalState: ...

    def events(self, handle: AgentHandle) -> AsyncIterator[RuntimeEvent]: ...

    def model_record(self, request: AgentRequest) -> ModelRecord:
        """Model, backend and parameters used; includes non-determinism note."""
        ...
