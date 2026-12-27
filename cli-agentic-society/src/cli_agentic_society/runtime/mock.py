"""Deterministic mock runtime (Requirements 5.2, 5.3, 5.10).

Scripted agents with fictitious usage. Never selected implicitly: the operator
must pass ``--runtime mock``. All results carry ``provenance == MOCK_PROVENANCE``
and all usage is labeled fictitious. No network, no spending.
"""
from __future__ import annotations

import hashlib
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import Field

from cli_agentic_society.domain.base import CasModel
from cli_agentic_society.domain.events import CASEvent
from cli_agentic_society.domain.runtime import (
    AgentError,
    AgentHandle,
    AgentMessage,
    AgentRequest,
    AgentResult,
    Capabilities,
    ExternalState,
    ModelRecord,
    ResultStatus,
    RunRequirements,
    SkillHandle,
)
from cli_agentic_society.domain.skill import SkillSpec
from cli_agentic_society.domain.usage import Usage, UsageProvenance

MOCK_BACKEND = "mock"
MOCK_PROVENANCE = "mock:fictitious"
FICTITIOUS_LABEL = "FICTITIOUS DATA"
FICTITIOUS_CURRENCY = "FICTITIOUS"
_EPOCH = datetime(2000, 1, 1, tzinfo=UTC)


class MockFailure(StrEnum):
    NONE = "none"
    FAIL = "fail"  # agent reports a failure
    TIMEOUT = "timeout"  # wait() returns TIMED_OUT
    CRASH = "crash"  # wait() raises MockCrash
    MISSING_USAGE = "missing_usage"  # completes without usage


class MockCrash(RuntimeError):
    """Simulated runtime crash."""


class MockScript(CasModel):
    """Scripted behavior for one agent. ``output`` overrides the default output."""

    failure: MockFailure = MockFailure.NONE
    output: dict[str, Any] | None = None
    input_tokens: int = Field(default=100, ge=0)
    output_tokens: int = Field(default=50, ge=0)
    # Fail only the first N attempts, then succeed (0 = every attempt).
    fail_attempts: int = Field(default=0, ge=0)
    retryable: bool = False


class _Session:
    def __init__(self, request: AgentRequest, session_id: str) -> None:
        self.request = request
        self.session_id = session_id
        self.status = "running"
        self.result: AgentResult | None = None
        self.messages: list[AgentMessage] = []
        self.events: list[CASEvent] = []


def _digest(*parts: str) -> str:
    return hashlib.sha256("\x1f".join(parts).encode()).hexdigest()


class MockRuntime:
    """Deterministic RuntimeAdapter. Scripts are looked up by agent_id, node_id,
    then skill_name; otherwise ``default_script`` applies."""

    def __init__(
        self,
        scripts: dict[str, MockScript] | None = None,
        default_script: MockScript | None = None,
    ) -> None:
        self._scripts = dict(scripts or {})
        self._default = default_script or MockScript()
        self._sessions: dict[str, _Session] = {}
        self._by_key: dict[str, str] = {}
        self._attempts: dict[str, int] = {}

    # -- helpers -----------------------------------------------------------
    def _script_for(self, request: AgentRequest) -> MockScript:
        for key in (request.agent_id, request.node_id, request.skill_name):
            if key in self._scripts:
                return self._scripts[key]
        return self._default

    def _session(self, handle: AgentHandle) -> _Session:
        try:
            return self._sessions[handle.external_session_id]
        except KeyError:
            raise KeyError(f"unknown mock session {handle.external_session_id!r}") from None

    def _emit(self, s: _Session, name: str, payload: dict[str, Any] | None = None,
              usage: Usage | None = None) -> None:
        r = s.request
        s.events.append(
            CASEvent(
                event_id=f"{s.session_id}:{len(s.events)}",
                event_type=name,
                timestamp=_EPOCH,
                experiment_id=r.experiment_id,
                run_id=r.run_id,
                agent_id=r.agent_id,
                node_id=r.node_id,
                external_session_id=s.session_id,
                attempt_id=r.attempt_id,
                source=MOCK_BACKEND,
                usage=usage,
                payload={"label": FICTITIOUS_LABEL, **(payload or {})},
            )
        )

    def _usage(self, script: MockScript) -> Usage:
        return Usage(
            input_tokens=script.input_tokens,
            output_tokens=script.output_tokens,
            cached_tokens=0,
            reasoning_tokens=None,
            cost=0.0,
            currency=FICTITIOUS_CURRENCY,
            usage_provenance=UsageProvenance.ESTIMATED,
            missing_reasons={"reasoning_tokens": "mock runtime: fictitious usage"},
        )

    # -- RuntimeAdapter ----------------------------------------------------
    async def preflight(self, requirements: RunRequirements) -> Capabilities:
        # The mock supports every flag, but only as simulation; not real enforcement.
        return Capabilities(
            enforced_token_limit=True,
            enforced_tool_policy=True,
            idempotent_launch=True,
            structured_result=True,
            cancel=True,
            usage_reporting=True,
            controlled_messaging=True,
            sandbox=False,
            backend=MOCK_BACKEND,
        )

    async def prepare_skill(self, skill: SkillSpec) -> SkillHandle:
        return SkillHandle(
            skill_name=skill.name,
            skill_version=skill.version,
            skill_hash=skill.content_hash,
            profile_name=f"mock-{skill.name}",
        )

    async def launch(self, request: AgentRequest) -> AgentHandle:
        existing = self._by_key.get(request.idempotency_key)
        if existing is not None:
            return AgentHandle(external_session_id=existing, cas_agent_id=request.agent_id)
        digest = _digest(request.run_id, request.agent_id, request.idempotency_key)
        session_id = "mock-" + digest[:16]
        s = _Session(request, session_id)
        self._sessions[session_id] = s
        self._by_key[request.idempotency_key] = session_id
        self._emit(s, "agent.launched")
        return AgentHandle(external_session_id=session_id, cas_agent_id=request.agent_id)

    async def send(self, handle: AgentHandle, message: AgentMessage) -> None:
        s = self._session(handle)
        s.messages.append(message)
        self._emit(s, "message.delivered", {"message_id": message.message_id})

    async def wait(self, handle: AgentHandle, timeout_ms: int) -> AgentResult:
        s = self._session(handle)
        if s.result is not None:
            return s.result
        script = self._script_for(s.request)
        key = f"{s.request.run_id}:{s.request.agent_id}"
        self._attempts[key] = self._attempts.get(key, 0) + 1
        failing = script.failure != MockFailure.NONE and (
            script.fail_attempts == 0 or self._attempts[key] <= script.fail_attempts
        )
        mode = script.failure if failing else MockFailure.NONE

        if mode == MockFailure.CRASH:
            s.status = "failed"
            self._emit(s, "agent.crashed")
            raise MockCrash(f"mock agent {s.request.agent_id} crashed")

        usage: Usage | None = self._usage(script)
        error: AgentError | None = None
        output: dict[str, Any] | None
        if mode == MockFailure.TIMEOUT:
            status, output, usage = ResultStatus.TIMED_OUT, None, None
            error = AgentError(code="mock_timeout", message=f"exceeded {timeout_ms} ms",
                               retryable=script.retryable)
        elif mode == MockFailure.FAIL:
            status, output = ResultStatus.FAILED, None
            error = AgentError(code="mock_failure", message="scripted failure",
                               retryable=script.retryable)
        else:
            status = ResultStatus.COMPLETED
            output = script.output if script.output is not None else {
                "answer": "mock-" + _digest(s.request.skill_name, s.request.node_id,
                                            str(sorted(s.request.public_task.items())))[:12],
                "label": FICTITIOUS_LABEL,
            }
            if mode == MockFailure.MISSING_USAGE:
                usage = None
        result = AgentResult(
            status=status,
            output=output,
            external_session_id=s.session_id,
            usage=usage,
            provenance=MOCK_PROVENANCE,
            error=error,
        )
        s.result = result
        s.status = status.value
        self._emit(s, f"agent.{status.value}", usage=usage)
        return result

    async def cancel(self, handle: AgentHandle, reason: str) -> None:
        s = self._session(handle)
        if s.result is not None:
            return
        s.status = "cancelled"
        s.result = AgentResult(
            status=ResultStatus.CANCELLED,
            external_session_id=s.session_id,
            provenance=MOCK_PROVENANCE,
            error=AgentError(code="cancelled", message=reason),
        )
        self._emit(s, "agent.cancelled", {"reason": reason})

    async def reconcile(self, handle: AgentHandle) -> ExternalState:
        s = self._sessions.get(handle.external_session_id)
        if s is None:
            return ExternalState(external_session_id=None, exists=False, status="unknown")
        return ExternalState(
            external_session_id=s.session_id, exists=True, status=s.status, result=s.result
        )

    def events(self, handle: AgentHandle) -> AsyncIterator[CASEvent]:
        s = self._session(handle)

        async def gen() -> AsyncIterator[CASEvent]:
            for e in list(s.events):
                yield e

        return gen()

    def model_record(self, request: AgentRequest) -> ModelRecord:
        return ModelRecord.create(
            MOCK_BACKEND,
            request.model_ref,
            {"scripted": True, "label": FICTITIOUS_LABEL},
            seed_guaranteed=True,
        )
