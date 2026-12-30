"""Offline CaoRuntime contract tests replaying redacted fixtures (Req 5.6, 5.9, 17.1).

Fixtures in ``fixtures/cao`` follow the schemas recorded in docs/integration-audit.yaml.
They carry no real hosts, tokens or identifiers.
"""
import asyncio
import json
import re
from pathlib import Path

import pytest

from cli_agentic_society.data import AUDIT_PATH
from cli_agentic_society.domain.runtime import (
    AgentRequest,
    ReservedBudget,
    ResultStatus,
    ToolPolicy,
)
from cli_agentic_society.runtime import cao
from cli_agentic_society.runtime.audit import load_audit
from cli_agentic_society.runtime.cao import CaoResponse, CaoRuntime, extract_envelope

FIX = Path(__file__).parent / "fixtures" / "cao"
AUDIT = load_audit(AUDIT_PATH)


def fx(name: str) -> dict:
    return json.loads((FIX / name).read_text())


def _norm(path: str) -> str:
    path = re.sub(r"^/sessions/[^/]+", "/sessions/{name}", path)
    return re.sub(r"^/terminals/[^/]+", "/terminals/{id}", path)


class ReplayTransport:
    """Serves fixture responses by (method, normalized path); records calls."""

    def __init__(self, *fixtures: str) -> None:
        self.table = {(f["method"], f["path"]): f for f in map(fx, fixtures)}
        self.calls: list[tuple[str, str, dict | None]] = []

    async def request(self, method, path, params=None):
        self.calls.append((method, path, dict(params) if params else None))
        f = self.table.get((method, _norm(path)))
        assert f is not None, f"no fixture for {method} {path}"
        r = f["response"]
        return CaoResponse(r["status"], r["body"])


def request() -> AgentRequest:
    return AgentRequest(
        experiment_id="e", run_id="r", node_id="n", agent_id="a1", attempt_id="t1",
        idempotency_key="k1", skill_name="s", skill_version="1",
        skill_hash="sha256:" + "0" * 64, model_ref="redacted-model", public_task={"q": 1},
        tool_policy=ToolPolicy(allowed_tools=["fs_read"]),
        budget=ReservedBudget(tokens=10, llm_calls=1, wall_ms=1000),
    )


def runtime(tr: ReplayTransport) -> CaoRuntime:
    async def nosleep(_: float) -> None:
        return None

    ticks = iter([0.0, 0.0, 10.0, 20.0, 30.0, 40.0])
    return CaoRuntime(tr, AUDIT, provider="redacted-provider", profiles={"s": "redacted-profile"},
                      sleep=nosleep, clock=lambda: next(ticks))


def run(coro):
    return asyncio.run(coro)


def test_launch_params_match_fixture_schema() -> None:
    tr = ReplayTransport("launch_request.json", "terminals_list.json", "input_ok.json")
    run(runtime(tr).launch(request()))
    method, path, params = tr.calls[0]
    expected = fx("launch_request.json")
    assert (method, path) == (expected["method"], expected["path"])
    assert set(params) <= set(expected["params"])
    for key in ("agent_profile", "provider", "allowed_tools", "model", "idempotency_key"):
        assert params[key] == expected["params"][key]
    assert re.fullmatch(r"cas-[0-9a-f]{16}", params["session_name"])


def test_result_fixture_yields_completed_with_unavailable_usage() -> None:
    tr = ReplayTransport("launch_request.json", "terminals_list.json", "input_ok.json",
                         "output_result.json")
    rt = runtime(tr)
    h = run(rt.launch(request()))
    res = run(rt.wait(h, 1000))
    assert res.status is ResultStatus.COMPLETED
    assert res.output == {"answer": 42} and res.artifact_refs == ["a.txt"]
    # missing usage: null values with a reason, never estimates (Req 5.9)
    assert res.usage is not None
    assert res.usage.input_tokens is None and res.usage.output_tokens is None
    assert res.usage.missing_reasons["input_tokens"] == "not_exposed_by_runtime"
    assert res.provenance == "cao:terminal_envelope"
    assert ("GET", "/terminals/REDACTED_TERMINAL/output", {"mode": "last"}) in tr.calls


def test_output_without_envelope_never_yields_answer() -> None:
    tr = ReplayTransport("launch_request.json", "terminals_list.json", "input_ok.json",
                         "output_no_envelope.json")
    rt = runtime(tr)
    h = run(rt.launch(request()))
    res = run(rt.wait(h, 1000))
    assert res.status is ResultStatus.TIMED_OUT and res.output is None


def test_cancel_sequence_from_fixtures() -> None:
    class Gone(ReplayTransport):
        deleted = False

        async def request(self, method, path, params=None):
            if method == "DELETE":
                self.deleted = True
            if method == "GET" and path.endswith("/terminals") and self.deleted:
                self.calls.append((method, path, None))
                f = fx("terminals_gone.json")["response"]
                return CaoResponse(f["status"], f["body"])
            return await super().request(method, path, params)

    tr = Gone("launch_request.json", "terminals_list.json", "input_ok.json", "cancel_exit.json",
              "cancel_delete.json")  # terminals_gone is served explicitly after DELETE
    rt = runtime(tr)
    h = run(rt.launch(request()))
    run(rt.cancel(h, "stop"))
    seq = [(m, _norm(p)) for m, p, _ in tr.calls]
    assert seq.index(("POST", "/terminals/{id}/exit")) < seq.index(("DELETE", "/sessions/{name}"))
    state = run(rt.reconcile(h))
    assert not state.exists and state.status == "cancelled"


def test_message_is_delivered_as_payload_only() -> None:
    """send pastes only the payload through the audited terminal input route."""
    from datetime import UTC, datetime

    from cli_agentic_society.domain.runtime import AgentMessage

    tr = ReplayTransport("launch_request.json", "terminals_list.json", "input_ok.json")
    rt = runtime(tr)
    h = run(rt.launch(request()))
    n_calls = len(tr.calls)
    msg = AgentMessage(
        message_id="m1", sender="a1", recipient="a2", run_id="r", edge_id="e", sequence=0,
        type="note", payload={"hello": "x"}, created_at=datetime.now(UTC), size_bytes=2,
        payload_hash="sha256:" + "0" * 64,
    )
    run(rt.send(h, msg))
    assert len(tr.calls) == n_calls + 1
    method, path, params = tr.calls[-1]
    assert (method, _norm(path)) == ("POST", "/terminals/{id}/input")
    assert path == "/terminals/REDACTED_TERMINAL/input"
    # the query carries only ``message`` and it is exactly the payload, no envelope fields
    assert params == {"message": json.dumps({"hello": "x"})}
    for leaked in ("m1", "a2", "sha256:", "edge"):
        assert leaked not in params["message"]


def test_fixtures_contain_no_secrets() -> None:
    for p in FIX.glob("*.json"):
        text = p.read_text().lower()
        assert not re.search(r"bearer|token=|api[_-]?key|secret|https?://", text), p.name


# -- envelope format lock (Req 5.6) -----------------------------------------------
def test_envelope_markers_are_locked() -> None:
    assert cao.RESULT_BEGIN == "CAS_RESULT_BEGIN"
    assert cao.RESULT_END == "CAS_RESULT_END"


def test_envelope_exact_format() -> None:
    text = 'x CAS_RESULT_BEGIN a9{"attempt_id":"a9","status":"failed","error":{"code":"c"}}'
    text += "CAS_RESULT_END a9 y"
    env, bad = extract_envelope(text, "a9")
    assert env == {"attempt_id": "a9", "status": "failed", "error": {"code": "c"}} and not bad


@pytest.mark.parametrize(
    "text",
    [
        'CAS_RESULT_BEGIN t2{"attempt_id":"t2","status":"completed"}CAS_RESULT_END t2',
        'CAS_RESULT_BEGIN t1{"attempt_id":"t2","status":"completed"}CAS_RESULT_END t1',
        'CAS_RESULT_BEGIN t1{"attempt_id":"t1","status":"running"}CAS_RESULT_END t1',
        'CAS_RESULT_BEGIN t1{"attempt_id":"t1","status":"completed"}',
        'CAS_RESULT_BEGIN{"attempt_id":"t1","status":"completed"}CAS_RESULT_END',
        'cas_result_begin t1{"attempt_id":"t1","status":"completed"}cas_result_end t1',
    ],
)
def test_envelope_rejects_deviations(text: str) -> None:
    env, _ = extract_envelope(text, "t1")
    assert env is None


def test_last_valid_envelope_wins_and_bad_one_is_flagged() -> None:
    a = 'CAS_RESULT_BEGIN t1{"attempt_id":"t1","status":"failed"}CAS_RESULT_END t1'
    b = 'CAS_RESULT_BEGIN t1{"attempt_id":"t1","status":"completed"}CAS_RESULT_END t1'
    env, bad = extract_envelope(a + "\n" + "CAS_RESULT_BEGIN t1{oops}CAS_RESULT_END t1\n" + b, "t1")
    assert env is not None and env["status"] == "completed" and bad


def test_envelope_survives_terminal_hard_wrap() -> None:
    aid = "att_9783d6f4eb62472e95dc70e9662d6344"
    body = (
        f'{{"attempt_id":"{aid}","status":"completed",'
        '"output":{"k":"v w"},"artifact_refs":[]}'
    )
    text = (
        f"  CAS_RESULT_BEGIN {aid}\r\r\n  {body} CAS_RESULT_\r\r\n  END\r\r\n"
        "  att_9783d6f4eb62\r\n"
        "  472e95dc70e9662d6344\r\n"
    )
    env, bad = extract_envelope(text, aid)
    assert env is not None and env["output"] == {"k": "v w"} and not bad
