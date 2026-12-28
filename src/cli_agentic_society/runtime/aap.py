"""AAP runtime adapter (gated by the integration audit).

Requirements 1.6, 1.9, 5.1, 10.1, 10.2.

Only capabilities that ``docs/integration-audit.yaml`` marks ``verified`` are usable:

* Launch path (``aap.launch``): when verified, sessions are created through AAP and the
  session id returned by AAP is the only id followed (send, wait, cancel, reconcile,
  events). This adapter has no CAO client, so it cannot start a second CAO session.
* Governance (``aap.governance``): optional pre-launch decision. A denial blocks the launch.
* Telemetry (``aap.telemetry``): optional export through an injected sink. No-op otherwise.

No endpoint is assumed. All network access sits behind the injected client protocols, which
a real HTTP client implements only after the audit's runtime checks pass. Anything not
verified raises ``UnverifiedCapabilityError``; there is no fallback to CAO or mock.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any, Protocol, runtime_checkable

from cli_agentic_society.domain.events import CASEvent
from cli_agentic_society.domain.runtime import (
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
from cli_agentic_society.runtime.audit import AuditBackend, IntegrationAudit
from cli_agentic_society.telemetry.export import AapSink

AAP_BACKEND = "aap"
KEY_LAUNCH = "aap.launch"
KEY_GOVERNANCE = "aap.governance"
KEY_TELEMETRY = "aap.telemetry"


class UnverifiedCapabilityError(RuntimeError):
    """A capability that the Integration Audit does not mark verified was requested."""

    def __init__(self, capability: str, detail: str = "") -> None:
        msg = f"AAP capability {capability!r} is not verified by the integration audit"
        super().__init__(f"{msg}: {detail}" if detail else msg)
        self.capability = capability


class GovernanceDenied(RuntimeError):
    """AAP governance refused the action; the agent was not launched."""

    def __init__(self, reason: str) -> None:
        super().__init__(f"AAP governance denied launch: {reason}")
        self.reason = reason


@runtime_checkable
class AapLaunchClient(Protocol):
    """Session operations of a verified AAP launch path. Returns AAP's own session id."""

    async def prepare_skill(self, skill: SkillSpec) -> SkillHandle: ...
    async def create_session(self, request: AgentRequest) -> str: ...
    async def send(self, session_id: str, message: AgentMessage) -> None: ...
    async def wait(self, session_id: str, timeout_ms: int) -> AgentResult: ...
    async def cancel(self, session_id: str, reason: str) -> None: ...
    async def reconcile(self, session_id: str) -> ExternalState: ...
    def events(self, session_id: str) -> AsyncIterator[CASEvent]: ...


class AapGovernanceClient(Protocol):
    """Returns a decision mapping with a boolean ``allowed`` and an optional ``reason``."""

    async def evaluate(self, action: dict[str, Any]) -> dict[str, Any]: ...


class AapRuntime:
    def __init__(
        self,
        audit: IntegrationAudit,
        launch_client: AapLaunchClient | None = None,
        governance: AapGovernanceClient | None = None,
        telemetry_sink: AapSink | None = None,
    ) -> None:
        self._audit = audit
        self._client = launch_client
        self._governance = governance
        self._sink = telemetry_sink
        self._by_key: dict[str, AgentHandle] = {}
        self._handles: dict[str, AgentHandle] = {}  # external_session_id -> handle

    # -- gating ------------------------------------------------------------
    def _launch_client(self) -> AapLaunchClient:
        if not self._audit.verified(KEY_LAUNCH):
            raise UnverifiedCapabilityError(
                KEY_LAUNCH, f"status is {self._audit.status(KEY_LAUNCH).value}; use CAO for launch"
            )
        if self._client is None:
            raise UnverifiedCapabilityError(KEY_LAUNCH, "no AAP launch client configured")
        return self._client

    def _known(self, handle: AgentHandle) -> str:
        known = self._handles.get(handle.external_session_id)
        if known is None or known.cas_agent_id != handle.cas_agent_id:
            raise KeyError(f"unknown AAP session {handle.external_session_id!r}")
        return known.external_session_id

    @property
    def governance_enabled(self) -> bool:
        return self._audit.verified(KEY_GOVERNANCE) and self._governance is not None

    @property
    def telemetry_enabled(self) -> bool:
        return self._audit.verified(KEY_TELEMETRY) and self._sink is not None

    # -- RuntimeAdapter ----------------------------------------------------
    async def preflight(self, requirements: RunRequirements) -> Capabilities:
        self._launch_client()
        grants = self._audit.verified_grants(AuditBackend.AAP)
        caps = Capabilities(backend=AAP_BACKEND, **{g: True for g in grants})
        if requirements.strict:
            required = list(requirements.required_capabilities)
            if "enforced_token_limit" not in required:
                required.append("enforced_token_limit")
            missing = caps.missing(required)
            if missing:
                raise UnverifiedCapabilityError(
                    ", ".join(missing), "required in strict mode"
                )
        return caps

    async def prepare_skill(self, skill: SkillSpec) -> SkillHandle:
        return await self._launch_client().prepare_skill(skill)

    async def launch(self, request: AgentRequest) -> AgentHandle:
        client = self._launch_client()
        existing = self._by_key.get(request.idempotency_key)
        if existing is not None:
            return existing
        if self.governance_enabled:
            assert self._governance is not None
            decision = await self._governance.evaluate(
                {
                    "action": "agent.launch",
                    "run_id": request.run_id,
                    "agent_id": request.agent_id,
                    "skill_name": request.skill_name,
                    "allowed_tools": list(request.tool_policy.allowed_tools),
                    "network": request.tool_policy.network,
                    "shell": request.tool_policy.shell,
                }
            )
            if decision.get("allowed") is not True:
                raise GovernanceDenied(str(decision.get("reason", "no reason given")))
        session_id = await client.create_session(request)
        if not session_id:
            raise RuntimeError("AAP returned an empty session id")
        handle = AgentHandle(external_session_id=session_id, cas_agent_id=request.agent_id)
        self._by_key[request.idempotency_key] = handle
        self._handles[session_id] = handle
        return handle

    async def send(self, handle: AgentHandle, message: AgentMessage) -> None:
        client = self._launch_client()
        await client.send(self._known(handle), message)

    async def wait(self, handle: AgentHandle, timeout_ms: int) -> AgentResult:
        client = self._launch_client()
        return await client.wait(self._known(handle), timeout_ms)

    async def cancel(self, handle: AgentHandle, reason: str) -> None:
        client = self._launch_client()
        await client.cancel(self._known(handle), reason)

    async def reconcile(self, handle: AgentHandle) -> ExternalState:
        client = self._launch_client()
        return await client.reconcile(handle.external_session_id)

    def events(self, handle: AgentHandle) -> AsyncIterator[CASEvent]:
        client = self._launch_client()
        return client.events(self._known(handle))

    def model_record(self, request: AgentRequest) -> ModelRecord:
        # AAP exposes no seed control (audit row 7/11): never claim determinism.
        return ModelRecord.create(AAP_BACKEND, request.model_ref, {}, seed_guaranteed=False)

    # -- optional services -------------------------------------------------
    def export_events(self, events: list[dict[str, Any]]) -> int:
        """Send events to AAP telemetry. No-op (returns 0) unless verified and enabled."""
        if not events or not self.telemetry_enabled:
            return 0
        assert self._sink is not None
        self._sink.send(events)
        return len(events)
