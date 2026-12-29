"""Offline tests for CaoRuntime with a fake transport (Req 1.6, 1.10, 5.1, 5.6, 5.9)."""
import asyncio
import json

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from cli_agentic_society.data import AUDIT_PATH
from cli_agentic_society.domain.runtime import (
    AgentHandle,
    AgentRequest,
    ReservedBudget,
    ResultStatus,
    RunRequirements,
    ToolPolicy,
)
from cli_agentic_society.runtime.audit import load_audit
from cli_agentic_society.runtime.base import RuntimeAdapter
from cli_agentic_society.runtime.cao import (
    CaoProtocolError,
    CaoResponse,
    CaoRuntime,
    CapabilityRefused,
    extract_envelope,
)

AUDIT = load_audit(AUDIT_PATH)


class FakeTransport:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, dict | None]] = []
        self.sessions: set[str] = set()
        self.output = ""
        self.delete_removes = True
        self.terminals_body: object = None

    async def request(self, method, path, params=None):
        self.calls.append((method, path, dict(params) if params else None))
        if method == "POST" and path == "/sessions":
            self.sessions.add(params["session_name"])
            return CaoResponse(201, {})
        parts = path.split("/")
        if method == "GET" and path.endswith("/terminals") and parts[1] == "sessions":
            if parts[2] not in self.sessions:
                return CaoResponse(404)
            body = self.terminals_body if self.terminals_body is not None else [{"id": "t1"}]
            return CaoResponse(200, body)
        if method == "GET" and path.endswith("/output"):
            return CaoResponse(200, {"output": self.output})
        if method == "DELETE":
            if self.delete_removes:
                self.sessions.discard(parts[2])
            return CaoResponse(200)
        if method == "POST" and path.endswith("/input"):
            return CaoResponse(200, {"success": True})
        return CaoResponse(200)


def req(key: str = "k1", tools: list[str] | None = None, skill: str = "s") -> AgentRequest:
    return AgentRequest(
        experiment_id="e", run_id="r", node_id="n", agent_id="a1", attempt_id="t1",
        idempotency_key=key, skill_name=skill, skill_version="1",
        skill_hash="sha256:" + "0" * 64, model_ref="m", public_task={"q": 1},
        tool_policy=ToolPolicy(allowed_tools=tools or ["fs_read"]),
        budget=ReservedBudget(tokens=10, llm_calls=1, wall_ms=1000),
    )


def envelope(body: dict, attempt: str = "t1") -> str:
    data = json.dumps({"attempt_id": attempt, **body})
    return f"noise\nCAS_RESULT_BEGIN {attempt}{data}CAS_RESULT_END {attempt}\n"


def make(tr: FakeTransport, ticks: list[float] | None = None) -> CaoRuntime:
    clock_vals = iter(ticks or [0.0, 0.0, 10.0, 20.0, 30.0])

    async def nosleep(_: float) -> None:
        return None

    return CaoRuntime(tr, AUDIT, provider="p", profiles={"s": "prof"},
                      sleep=nosleep, clock=lambda: next(clock_vals))


def run(coro):
    return asyncio.run(coro)


def test_is_runtime_adapter() -> None:
    assert isinstance(make(FakeTransport()), RuntimeAdapter)


def test_preflight_grants_only_verified_and_refuses_strict() -> None:
    rt = make(FakeTransport())
    caps = run(rt.preflight(RunRequirements(required_capabilities=["cancel"])))
    assert caps.cancel and caps.idempotent_launch
    assert not caps.enforced_token_limit and not caps.structured_result
    with pytest.raises(CapabilityRefused):
        run(rt.preflight(RunRequirements(required_capabilities=["enforced_token_limit"])))
    run(rt.preflight(RunRequirements(required_capabilities=["usage_reporting"], strict=False)))


def test_launch_uses_audited_params_and_is_idempotent() -> None:
    tr = FakeTransport()
    rt = make(tr)
    h1 = run(rt.launch(req()))
    h2 = run(rt.launch(req()))
    assert h1 == h2 and len([c for c in tr.calls if c[:2] == ("POST", "/sessions")]) == 1
    params = tr.calls[0][2]
    assert params["agent_profile"] == "prof" and params["idempotency_key"] == "k1"
    assert set(params) <= {"agent_profile", "provider", "session_name", "working_directory",
                           "allowed_tools", "model", "idempotency_key"}


def test_launch_refusals() -> None:
    rt = make(FakeTransport())
    with pytest.raises(CapabilityRefused):
        run(rt.launch(req(tools=["send_message"])))
    with pytest.raises(CapabilityRefused):
        run(rt.launch(req(skill="unknown")))


def test_send_unknown_handle_raises() -> None:
    rt = make(FakeTransport())
    with pytest.raises(KeyError):
        run(rt.send(AgentHandle(external_session_id="x", cas_agent_id="a"), None))  # type: ignore[arg-type]


def test_wait_parses_envelope_with_unavailable_usage() -> None:
    tr = FakeTransport()
    rt = make(tr)
    h = run(rt.launch(req()))
    tr.output = envelope({"status": "completed", "output": {"answer": 42}})
    res = run(rt.wait(h, 1000))
    assert res.status is ResultStatus.COMPLETED and res.output == {"answer": 42}
    assert res.usage is not None and res.usage.input_tokens is None
    assert res.usage.missing_reasons["input_tokens"] == "not_exposed_by_runtime"
    assert run(rt.reconcile(h)).result == res
    events = run(_collect(rt, h))
    assert [e.event_type for e in events] == [
        "agent.launched", "agent.task_sent", "agent.completed"]


async def _collect(rt, h):
    return [e async for e in rt.events(h)]


def test_wait_never_infers_answer_from_plain_text() -> None:
    tr = FakeTransport()
    rt = make(tr)
    h = run(rt.launch(req()))
    tr.output = "The answer is 42"
    res = run(rt.wait(h, 1000))
    assert res.status is ResultStatus.TIMED_OUT and res.output is None


def test_wait_malformed_envelope_fails_with_redacted_text() -> None:
    tr = FakeTransport()
    rt = make(tr)
    h = run(rt.launch(req()))
    tr.output = "CAS_RESULT_BEGIN t1{bad json token=abc12345secret CAS_RESULT_END t1"
    res = run(rt.wait(h, 1000))
    assert res.status is ResultStatus.FAILED and res.output is None
    assert "abc12345secret" not in res.error.message


def test_wait_unexpected_shape_refuses() -> None:
    tr = FakeTransport()
    rt = make(tr)
    h = run(rt.launch(req()))
    tr.terminals_body = {"weird": 1}
    with pytest.raises(CaoProtocolError):
        run(rt.wait(h, 1000))


def test_cancel_exits_deletes_and_polls_until_gone() -> None:
    tr = FakeTransport()
    rt = make(tr)
    h = run(rt.launch(req()))
    run(rt.cancel(h, "stop"))
    methods = [(m, p.split("/")[1]) for m, p, _ in tr.calls]
    assert ("POST", "terminals") in methods and ("DELETE", "sessions") in methods
    state = run(rt.reconcile(h))
    assert not state.exists and state.status == "cancelled"
    assert state.result.status is ResultStatus.CANCELLED


def test_cancel_reports_session_that_stays() -> None:
    tr = FakeTransport()
    tr.delete_removes = False
    rt = make(tr)
    h = run(rt.launch(req()))
    with pytest.raises(Exception, match="still present"):
        run(rt.cancel(h, "stop"))


def test_model_record_notes_nondeterminism() -> None:
    rec = make(FakeTransport()).model_record(req())
    assert rec.backend == "cao" and rec.nondeterminism_note


@settings(max_examples=100)
@given(st.dictionaries(st.text(max_size=5), st.integers(), max_size=4),
       st.text(alphabet="abc XYZ\n", max_size=40))
def test_envelope_round_trip_ignores_surrounding_text(out: dict, noise: str) -> None:
    body = {"status": "completed", "output": out}
    env, bad = extract_envelope(noise + envelope(body) + noise, "t1")
    assert env is not None and env["output"] == out and not bad
