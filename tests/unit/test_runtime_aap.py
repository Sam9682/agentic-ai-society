"""Tests for AapRuntime gating (Req 1.6, 1.9, 5.1, 10.1, 10.2). Offline, no real agents."""

import asyncio
from pathlib import Path

import pytest

from cli_agentic_society.data import AUDIT_PATH
from cli_agentic_society.domain.runtime import (
    AgentHandle,
    AgentRequest,
    AgentResult,
    ExternalState,
    ReservedBudget,
    ResultStatus,
    RunRequirements,
    SkillHandle,
    ToolPolicy,
)
from cli_agentic_society.runtime.aap import (
    AapRuntime,
    GovernanceDenied,
    UnverifiedCapabilityError,
)
from cli_agentic_society.runtime.audit import (
    AuditBackend,
    AuditEntry,
    AuditStatus,
    GateG0,
    IntegrationAudit,
    load_audit,
)
from cli_agentic_society.runtime.base import RuntimeAdapter

ROOT = Path(__file__).resolve().parents[2]


def _e(key, status, grants=(), service=False):
    return AuditEntry(
        key=key, backend=AuditBackend.AAP, status=status, grants=tuple(grants), service=service
    )


V = AuditStatus.VERIFIED
P = AuditStatus.PARTIAL


def _audit(*entries):
    return IntegrationAudit(g0=GateG0.PARTIAL, entries=tuple(entries))


def req(key="k1", agent="a1"):
    return AgentRequest(
        experiment_id="e", run_id="r", node_id="n", agent_id=agent, attempt_id="t",
        idempotency_key=key, skill_name="s", skill_version="1", skill_hash="sha256:" + "0" * 64,
        model_ref="m", public_task={"q": 1},
        tool_policy=ToolPolicy(allowed_tools=["read"]),
        budget=ReservedBudget(tokens=1, llm_calls=1, wall_ms=1),
    )


class FakeClient:
    """In-memory stand-in implementing the launch protocol; records every call."""

    def __init__(self):
        self.created = []
        self.calls = []

    async def prepare_skill(self, skill):
        return SkillHandle(skill_name="s", skill_version="1", skill_hash="h")

    async def create_session(self, request):
        self.created.append(request.idempotency_key)
        return f"aap-{len(self.created)}"

    async def send(self, session_id, message):
        self.calls.append(("send", session_id))

    async def wait(self, session_id, timeout_ms):
        self.calls.append(("wait", session_id))
        return AgentResult(
            status=ResultStatus.COMPLETED, external_session_id=session_id, provenance="aap"
        )

    async def cancel(self, session_id, reason):
        self.calls.append(("cancel", session_id))

    async def reconcile(self, session_id):
        self.calls.append(("reconcile", session_id))
        return ExternalState(external_session_id=session_id, exists=True, status="running")

    def events(self, session_id):
        async def gen():
            return
            yield

        return gen()


class Gov:
    def __init__(self, allowed):
        self.allowed = allowed
        self.actions = []

    async def evaluate(self, action):
        self.actions.append(action)
        return {"allowed": self.allowed, "reason": "no"}


class Sink:
    def __init__(self):
        self.sent = []

    def send(self, events):
        self.sent.extend(events)


def run(coro):
    return asyncio.run(coro)


def test_conforms_to_protocol():
    assert isinstance(AapRuntime(_audit()), RuntimeAdapter)


def test_real_audit_refuses_launch_and_never_touches_client():
    audit = load_audit(AUDIT_PATH)
    client = FakeClient()
    rt = AapRuntime(audit, client)
    with pytest.raises(UnverifiedCapabilityError):
        run(rt.launch(req()))
    with pytest.raises(UnverifiedCapabilityError):
        run(rt.preflight(RunRequirements(strict=False)))
    assert client.created == []


def test_verified_without_client_refuses():
    with pytest.raises(UnverifiedCapabilityError):
        run(AapRuntime(_audit(_e("aap.launch", V))).launch(req()))


def test_same_session_id_followed_and_launch_idempotent():
    client = FakeClient()
    rt = AapRuntime(_audit(_e("aap.launch", V)), client)

    async def go():
        h = await rt.launch(req())
        h2 = await rt.launch(req())
        await rt.wait(h, 10)
        await rt.reconcile(h)
        await rt.cancel(h, "x")
        return h, h2

    h, h2 = run(go())
    assert h == h2 and client.created == ["k1"]
    assert {sid for _, sid in client.calls} == {h.external_session_id}


def test_unknown_handle_rejected():
    rt = AapRuntime(_audit(_e("aap.launch", V)), FakeClient())
    with pytest.raises(KeyError):
        run(rt.wait(AgentHandle(external_session_id="zzz", cas_agent_id="a1"), 1))


def test_preflight_strict_refuses_missing_token_limit_and_reports_grants():
    audit = _audit(_e("aap.launch", V, grants=["cancel"]))
    rt = AapRuntime(audit, FakeClient())
    with pytest.raises(UnverifiedCapabilityError, match="enforced_token_limit"):
        run(rt.preflight(RunRequirements(strict=True)))
    caps = run(rt.preflight(RunRequirements(strict=False)))
    assert caps.cancel and not caps.enforced_token_limit and caps.backend == "aap"


def test_governance_denial_blocks_launch_and_allow_passes():
    client = FakeClient()
    audit = _audit(_e("aap.launch", V), _e("aap.governance", V, service=True))
    with pytest.raises(GovernanceDenied):
        run(AapRuntime(audit, client, governance=Gov(False)).launch(req()))
    assert client.created == []
    gov = Gov(True)
    run(AapRuntime(audit, client, governance=gov).launch(req()))
    assert client.created == ["k1"] and gov.actions[0]["allowed_tools"] == ["read"]


def test_governance_ignored_when_not_verified():
    gov = Gov(False)
    audit = _audit(_e("aap.launch", V), _e("aap.governance", P, service=True))
    run(AapRuntime(audit, FakeClient(), governance=gov).launch(req()))
    assert gov.actions == []


def test_telemetry_only_when_verified():
    sink = Sink()
    ev = [{"event_id": "1"}]
    assert AapRuntime(_audit(_e("aap.telemetry", P, service=True)), telemetry_sink=sink
                      ).export_events(ev) == 0
    assert AapRuntime(_audit(_e("aap.telemetry", V, service=True)), telemetry_sink=sink
                      ).export_events(ev) == 1
    assert sink.sent == ev


def test_model_record_claims_no_determinism():
    rec = AapRuntime(_audit()).model_record(req())
    assert rec.backend == "aap" and not rec.seed_guaranteed and rec.nondeterminism_note
