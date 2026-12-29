"""Offline tests for task delivery through CAO terminal input (cao-task-delivery 3.1).

A recording fake transport asserts the exact route, the ``message`` query parameter and call
counts. No network is used.
"""
import asyncio
import json
from datetime import UTC, datetime

import pytest

from cli_agentic_society.data import AUDIT_PATH
from cli_agentic_society.domain.runtime import (
    AgentHandle,
    AgentMessage,
    AgentRequest,
    ReservedBudget,
    ResultStatus,
    ToolPolicy,
)
from cli_agentic_society.runtime import cao
from cli_agentic_society.runtime.audit import load_audit
from cli_agentic_society.runtime.cao import (
    CaoError,
    CaoResponse,
    CaoRuntime,
    CapabilityRefused,
)
from cli_agentic_society.telemetry.redaction import Redactor

AUDIT = load_audit(AUDIT_PATH)
UNVERIFIED = AUDIT.model_copy(
    update={
        "entries": tuple(
            e.model_copy(update={"status": "partial"}) if e.key == "cao.terminal_input" else e
            for e in AUDIT.entries
        )
    }
)
TERMINAL = "term-1"
INPUT_PATH = f"/terminals/{TERMINAL}/input"


class RecordingTransport:
    def __init__(self, input_statuses: list[int] | None = None) -> None:
        self.calls: list[tuple[str, str, dict | None]] = []
        self.sessions: set[str] = set()
        self.output = ""
        self.input_statuses = list(input_statuses or [])

    def inputs(self) -> list[tuple[str, str, dict | None]]:
        return [c for c in self.calls if c[1].endswith("/input")]

    async def request(self, method, path, params=None):
        self.calls.append((method, path, dict(params) if params else None))
        parts = path.split("/")
        if (method, path) == ("POST", "/sessions"):
            self.sessions.add(params["session_name"])
            return CaoResponse(201, {})
        if method == "GET" and path.endswith("/terminals"):
            if parts[2] not in self.sessions:
                return CaoResponse(404)
            return CaoResponse(200, [{"id": TERMINAL}])
        if method == "GET" and path.endswith("/output"):
            return CaoResponse(200, {"output": self.output})
        if method == "DELETE":
            self.sessions.discard(parts[2])
            return CaoResponse(200)
        if method == "POST" and path.endswith("/input"):
            status = self.input_statuses.pop(0) if self.input_statuses else 200
            return CaoResponse(status, {"success": True} if status == 200 else {})
        return CaoResponse(200)


def req(attempt: str = "att-7", task: dict | None = None, key: str = "k1") -> AgentRequest:
    return AgentRequest(
        experiment_id="e", run_id="run-HIDDEN-id", node_id="n", agent_id="a1",
        attempt_id=attempt, idempotency_key=key, skill_name="s", skill_version="1",
        skill_hash="sha256:" + "0" * 64, model_ref="m", public_task=task or {"q": "2+2"},
        tool_policy=ToolPolicy(allowed_tools=["fs_read"]),
        budget=ReservedBudget(tokens=10, llm_calls=1, wall_ms=1000),
    )


def make(tr: RecordingTransport, audit=AUDIT, **kw) -> CaoRuntime:
    ticks = iter([0.0, 0.0, 10.0, 20.0, 30.0, 40.0])

    async def nosleep(_: float) -> None:
        return None

    return CaoRuntime(tr, audit, provider="p", profiles={"s": "prof"}, sleep=nosleep,
                      clock=lambda: next(ticks), **kw)


def run(coro):
    return asyncio.run(coro)


def message(payload: dict) -> AgentMessage:
    return AgentMessage(
        message_id="m1", sender="a1", recipient="a2", run_id="r", edge_id="e", sequence=0,
        type="note", payload=payload, created_at=datetime.now(UTC), size_bytes=2,
        payload_hash="sha256:" + "0" * 64,
    )


def test_launch_sends_exactly_one_input_with_task_and_envelope_instructions() -> None:
    tr = RecordingTransport()
    run(make(tr).launch(req()))
    assert len(tr.inputs()) == 1
    method, path, params = tr.inputs()[0]
    assert (method, path) == ("POST", INPUT_PATH)
    assert set(params) == {"message"}
    text = params["message"]
    assert '"q": "2+2"' in text
    assert cao.RESULT_BEGIN in text and cao.RESULT_END in text
    assert '"attempt_id": "att-7"' in text
    assert f"{cao.RESULT_BEGIN}, a space, the attempt id att-7" in text
    # task is sent after the session exists and nothing goes to another input route
    order = [(m, p) for m, p, _ in tr.calls]
    assert order.index(("POST", "/sessions")) < order.index(("POST", INPUT_PATH))


def test_prompt_never_contains_non_public_fields() -> None:
    tr = RecordingTransport()
    run(make(tr).launch(req(key="idem-HIDDEN-key")))
    text = tr.inputs()[0][2]["message"]
    for hidden in ("run-HIDDEN-id", "idem-HIDDEN-key", "sha256:" + "0" * 64, "fs_read"):
        assert hidden not in text


def test_task_sent_event_has_length_and_hash_not_text() -> None:
    tr = RecordingTransport()
    rt = make(tr)
    h = run(rt.launch(req()))

    async def collect():
        return [e async for e in rt.events(h)]

    ev = [e for e in run(collect()) if e.event_type == "agent.task_sent"]
    assert len(ev) == 1
    assert ev[0].payload["prompt_chars"] == len(tr.inputs()[0][2]["message"])
    assert "2+2" not in json.dumps(ev[0].payload, default=str)


def test_idempotent_relaunch_sends_nothing_more() -> None:
    tr = RecordingTransport()
    rt = make(tr)
    h1 = run(rt.launch(req()))
    n = len(tr.calls)
    h2 = run(rt.launch(req()))
    assert h1 == h2 and len(tr.calls) == n and len(tr.inputs()) == 1


def test_409_then_200_succeeds_with_same_message() -> None:
    tr = RecordingTransport(input_statuses=[409, 409, 200])
    run(make(tr).launch(req()))
    inputs = tr.inputs()
    assert len(inputs) == 3 and {c[1] for c in inputs} == {INPUT_PATH}
    assert len({c[2]["message"] for c in inputs}) == 1
    assert not [c for c in tr.calls if c[0] == "DELETE"]


def test_persistent_409_fails_and_cancels_session() -> None:
    tr = RecordingTransport(input_statuses=[409] * 20)
    rt = make(tr, delivery_attempts=3)
    with pytest.raises(CaoError, match="409"):
        run(rt.launch(req()))
    assert len(tr.inputs()) == 3
    assert [c for c in tr.calls if c[0] == "DELETE"]
    assert tr.sessions == set()
    # a retry may relaunch: the failed attempt is not remembered as idempotent
    tr.input_statuses = []
    run(rt.launch(req()))
    assert len([c for c in tr.calls if c[:2] == ("POST", "/sessions")]) == 2


def test_other_error_status_fails_without_retry() -> None:
    tr = RecordingTransport(input_statuses=[500])
    with pytest.raises(CaoError, match="500"):
        run(make(tr).launch(req()))
    assert len(tr.inputs()) == 1


def test_unverified_terminal_input_refuses_before_any_session() -> None:
    tr = RecordingTransport()
    assert not UNVERIFIED.verified("cao.terminal_input")
    with pytest.raises(CapabilityRefused):
        run(make(tr, UNVERIFIED).launch(req()))
    assert tr.calls == []
    assert not [c for c in tr.calls if c[1].startswith("/sessions")]


def test_oversize_prompt_is_refused_and_session_cancelled() -> None:
    tr = RecordingTransport()
    big = {"q": "x" * (cao.MAX_INPUT_MESSAGE_ENCODED_CHARS + 1)}
    with pytest.raises(CaoError, match=str(cao.MAX_INPUT_MESSAGE_ENCODED_CHARS)):
        run(make(tr).launch(req(task=big)))
    assert tr.inputs() == [] and tr.sessions == set()


def test_secrets_in_task_are_redacted_in_sent_prompt() -> None:
    tr = RecordingTransport()
    rt = make(tr, redactor=Redactor(["s3cr3t-value-xyz"]))
    run(rt.launch(req(task={"q": "use s3cr3t-value-xyz now"})))
    text = tr.inputs()[0][2]["message"]
    assert "s3cr3t-value-xyz" not in text and "use " in text


def test_send_delivers_payload_to_terminal_input() -> None:
    tr = RecordingTransport()
    rt = make(tr)
    h = run(rt.launch(req()))
    run(rt.send(h, message({"hello": "world"})))
    assert len(tr.inputs()) == 2
    method, path, params = tr.inputs()[1]
    assert (method, path) == ("POST", INPUT_PATH)
    assert params == {"message": '{"hello": "world"}'}
    assert not [c for c in tr.calls if c[1] == "/sessions" and c[0] == "POST"][1:]


def test_send_refuses_unknown_handle_without_calls() -> None:
    tr = RecordingTransport()
    rt = make(tr)
    with pytest.raises(KeyError):
        run(rt.send(AgentHandle(external_session_id="nope", cas_agent_id="a"), message({})))
    assert tr.calls == []


def test_send_redacts_payload() -> None:
    tr = RecordingTransport()
    rt = make(tr, redactor=Redactor(["s3cr3t-value-xyz"]))
    h = run(rt.launch(req()))
    run(rt.send(h, message({"k": "s3cr3t-value-xyz"})))
    assert "s3cr3t-value-xyz" not in tr.inputs()[1][2]["message"]


def test_launch_send_wait_cycle_returns_envelope_result() -> None:
    tr = RecordingTransport()
    rt = make(tr)
    h = run(rt.launch(req()))
    run(rt.send(h, message({"hint": 1})))
    body = json.dumps({"attempt_id": "att-7", "status": "completed", "output": {"answer": 4}})
    tr.output = f"noise {cao.RESULT_BEGIN} att-7{body}{cao.RESULT_END} att-7"
    res = run(rt.wait(h, 1000))
    assert res.status is ResultStatus.COMPLETED and res.output == {"answer": 4}
    assert len(tr.inputs()) == 2
