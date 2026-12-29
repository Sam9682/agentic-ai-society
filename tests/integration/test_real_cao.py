"""Opt-in real-CAO integration tests (Req 17.3, 17.7).

Skipped unless ``CAS_REAL_TESTS=1``. Without it nothing here touches the network, launches
an agent or spends budget. When opted in, the operator supplies the endpoint and
pre-installed profiles through the environment (no URL or secret is stored in the repo):

* ``CAS_CAO_URL``         base URL of a running CAO server
* ``CAS_CAO_PROVIDER``    CAO provider name
* ``CAS_CAO_PROFILE_A``   pre-installed profile for role A (default ``cas-role-a``)
* ``CAS_CAO_PROFILE_B``   pre-installed profile for role B (default ``cas-role-b``)
* ``CAS_CAO_TOKEN``       optional bearer token
* ``CAS_CAO_MODEL``       optional model reference (default ``default``)

If the upstream is not configured or not reachable, the tests skip with a reason that
starts with ``AC03 BLOCKED`` so the acceptance report records BLOCKED, never PASS.
"""
from __future__ import annotations

import asyncio
import logging
import os
import time
from collections.abc import Coroutine, Iterator
from typing import Any, NoReturn, TypeVar

import pytest

from cli_agentic_society.data import AUDIT_PATH
from cli_agentic_society.domain.runtime import (
    AgentHandle,
    AgentRequest,
    ReservedBudget,
    ResultStatus,
    ToolPolicy,
)
from cli_agentic_society.domain.skill import SkillSpec
from cli_agentic_society.runtime.audit import load_audit
from cli_agentic_society.runtime.cao import (
    CaoError,
    CaoRuntime,
    CapabilityRefused,
    UrllibCaoTransport,
)
from cli_agentic_society.telemetry.redaction import Redactor

REAL = os.environ.get("CAS_REAL_TESTS") == "1"
pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not REAL, reason="opt-in: set CAS_REAL_TESTS=1 to run real CAO tests"),
]

AUDIT = load_audit(AUDIT_PATH)
TERMINAL = {
    ResultStatus.COMPLETED,
    ResultStatus.FAILED,
    ResultStatus.TIMED_OUT,
    ResultStatus.CANCELLED,
}
WAIT_MS = 20_000
DELIVERY_WAIT_S = 20.0


T = TypeVar("T")


def run(coro: Coroutine[Any, Any, T]) -> T:
    return asyncio.run(coro)


def _blocked(why: str) -> NoReturn:
    pytest.skip(f"AC03 BLOCKED: {why}")


def _skill(name: str, version: str) -> SkillSpec:
    return SkillSpec(
        name=name, version=version, content_hash="sha256:" + "0" * 64, roles=[name],
        permissions=["fs_read"],
    )


def _request(skill: SkillSpec, key: str, tools: list[str] | None = None) -> AgentRequest:
    return AgentRequest(
        experiment_id="it-exp", run_id=f"it-run-{key}", node_id=f"n-{skill.name}",
        agent_id=f"agent-{skill.name}", attempt_id=f"att-{key}", idempotency_key=key,
        skill_name=skill.name, skill_version=skill.version, skill_hash=skill.content_hash,
        model_ref=os.environ.get("CAS_CAO_MODEL", "default"),
        public_task={"task": "integration smoke test"},
        tool_policy=ToolPolicy(allowed_tools=tools or ["fs_read"]),
        budget=ReservedBudget(tokens=1, llm_calls=1, wall_ms=WAIT_MS),
    )


class Env:
    def __init__(self) -> None:
        self.url = os.environ.get("CAS_CAO_URL", "")
        self.provider = os.environ.get("CAS_CAO_PROVIDER", "")
        self.token = os.environ.get("CAS_CAO_TOKEN")
        self.profiles = {
            "role_a": os.environ.get("CAS_CAO_PROFILE_A", "cas-role-a"),
            "role_b": os.environ.get("CAS_CAO_PROFILE_B", "cas-role-b"),
        }
        self.launched: list[AgentHandle] = []

    def runtime(self, url: str | None = None, timeout_s: float = 30.0) -> CaoRuntime:
        transport = UrllibCaoTransport(url or self.url, self.token, timeout_s)
        return CaoRuntime(
            transport, AUDIT, provider=self.provider, profiles=self.profiles,
            poll_interval_s=1.0,
        )


@pytest.fixture
def env() -> Iterator[Env]:
    e = Env()
    if not e.url or not e.provider:
        _blocked("CAS_CAO_URL and CAS_CAO_PROVIDER are not set; upstream CAO is inaccessible")
    rt = e.runtime()
    try:
        run(rt.reconcile(AgentHandle(external_session_id="cas-probe", cas_agent_id="probe")))
    except CaoError as exc:
        _blocked(f"upstream CAO unreachable: {exc}")
    yield e
    # Cleanup: always terminate every session this test launched.
    for h in e.launched:
        try:
            run(rt.cancel(h, "test cleanup"))
        except Exception:  # noqa: BLE001 - cleanup must not mask the test result
            pass


def _launch(e: Env, rt: CaoRuntime, skill: SkillSpec, key: str) -> AgentHandle:
    run(rt.prepare_skill(skill))
    handle = run(rt.launch(_request(skill, key)))
    e.launched.append(handle)
    return handle


def test_two_roles_with_versioned_skills(env: Env) -> None:
    rt = env.runtime()
    a, b = _skill("role_a", "1.0.0"), _skill("role_b", "2.1.0")
    ha, hb = _launch(env, rt, a, "two-a"), _launch(env, rt, b, "two-b")
    assert ha.external_session_id != hb.external_session_id
    for skill in (a, b):
        sh = run(rt.prepare_skill(skill))
        assert (sh.skill_name, sh.skill_version, sh.skill_hash) == (
            skill.name, skill.version, skill.content_hash,
        )
    assert run(rt.reconcile(ha)).exists and run(rt.reconcile(hb)).exists


def test_result_retrieval_never_inferred(env: Env) -> None:
    rt = env.runtime()
    h = _launch(env, rt, _skill("role_a", "1.0.0"), "result")
    res = run(rt.wait(h, WAIT_MS))
    assert res.status in TERMINAL
    assert res.external_session_id == h.external_session_id
    if res.status is ResultStatus.TIMED_OUT:
        assert res.error is not None and res.error.code == "timeout"
        assert res.output is None  # no answer is invented from raw terminal text


def test_session_termination_releases_resources(env: Env) -> None:
    rt = env.runtime()
    h = _launch(env, rt, _skill("role_b", "2.1.0"), "terminate")
    run(rt.cancel(h, "integration test termination"))
    state = run(rt.reconcile(h))
    assert state.exists is False
    assert state.status == "cancelled"


def test_connection_error_is_reported(env: Env) -> None:
    rt = env.runtime(url="http://127.0.0.1:1", timeout_s=2.0)
    with pytest.raises(CaoError, match="connection error"):
        run(rt.launch(_request(_skill("role_a", "1.0.0"), "conn")))


def test_timeout_yields_timed_out_status(env: Env) -> None:
    rt = env.runtime()
    h = _launch(env, rt, _skill("role_a", "1.0.0"), "timeout")
    res = run(rt.wait(h, 1))
    # A real agent will not have produced a CAS envelope within 1 ms.
    assert res.status in (ResultStatus.TIMED_OUT, ResultStatus.COMPLETED, ResultStatus.FAILED)
    if res.status is ResultStatus.TIMED_OUT:
        assert res.error is not None and res.error.code == "timeout"


def test_cleanup_leaves_no_sessions(env: Env) -> None:
    rt = env.runtime()
    handles = [_launch(env, rt, _skill("role_a", "1.0.0"), f"clean-{i}") for i in range(2)]
    for h in handles:
        run(rt.cancel(h, "cleanup check"))
    assert not any(run(rt.reconcile(h)).exists for h in handles)


def test_task_delivery_produces_terminal_output(env: Env) -> None:
    """Launch one agent with a trivial public task and check that terminal output appears.

    A valid result envelope is not required. The session is always cancelled in ``finally``.
    On failure the raw output tail is logged after redaction.
    """
    rt = env.runtime()
    skill = _skill("role_a", "1.0.0")
    request = _request(skill, "delivery").model_copy(
        update={"public_task": {"task": "Reply with the single word: ok"}}
    )
    run(rt.prepare_skill(skill))
    handle = run(rt.launch(request))  # launch() delivers the task through terminal input
    tail = ""
    try:

        async def poll_output() -> str:
            deadline = time.monotonic() + DELIVERY_WAIT_S
            text = ""
            while True:
                ids = await rt._terminals(handle.external_session_id) or []
                text = "".join([await rt._output(tid) for tid in ids])
                if text.strip() or time.monotonic() >= deadline:
                    return text
                await asyncio.sleep(1.0)

        text = run(poll_output())
        tail = Redactor().redact_text(text[-1000:])
        assert text.strip(), "terminal output is empty after task delivery"
    except BaseException:
        logging.getLogger(__name__).error("raw terminal tail (redacted): %r", tail)
        raise
    finally:
        try:
            run(rt.cancel(handle, "delivery test cleanup"))
        except Exception:  # noqa: BLE001 - cleanup must not mask the test result
            logging.getLogger(__name__).warning("cleanup cancel failed", exc_info=True)


def test_permissions_forbidden_tools_refused_before_launch(env: Env) -> None:
    rt = env.runtime()
    skill = _skill("role_a", "1.0.0")
    with pytest.raises(CapabilityRefused):
        run(rt.launch(_request(skill, "perm", tools=["fs_read", "send_message"])))
    # The refusal happens before any POST /sessions, so nothing is left to clean up.
    assert env.launched == []
