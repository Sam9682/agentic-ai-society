"""Tests for MockRuntime (Req 5.2, 5.3, 5.10)."""
import asyncio

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from cli_agentic_society.domain.runtime import AgentRequest, ReservedBudget, ResultStatus
from cli_agentic_society.runtime.base import RuntimeAdapter
from cli_agentic_society.runtime.mock import (
    MOCK_PROVENANCE,
    MockCrash,
    MockFailure,
    MockRuntime,
    MockScript,
)


def req(agent: str = "a1", key: str = "k1", task: dict | None = None) -> AgentRequest:
    return AgentRequest(
        experiment_id="e", run_id="r", node_id="n1", agent_id=agent, attempt_id="t1",
        idempotency_key=key, skill_name="s", skill_version="1", skill_hash="sha256:" + "0" * 64,
        model_ref="m", public_task=task or {"q": 1},
        budget=ReservedBudget(tokens=10, llm_calls=1, wall_ms=1000),
    )


def run_one(rt: MockRuntime, r: AgentRequest):
    async def go():
        h = await rt.launch(r)
        return h, await rt.wait(h, 1000)
    return asyncio.run(go())


def test_satisfies_protocol_and_labels_fictitious() -> None:
    rt = MockRuntime()
    assert isinstance(rt, RuntimeAdapter)
    _, res = run_one(rt, req())
    assert res.status == ResultStatus.COMPLETED
    assert res.provenance == MOCK_PROVENANCE
    assert res.usage is not None and res.usage.currency == "FICTITIOUS"
    assert res.output is not None and res.output["label"] == "FICTITIOUS DATA"


@pytest.mark.parametrize(
    ("mode", "status", "usage_none"),
    [
        (MockFailure.FAIL, ResultStatus.FAILED, False),
        (MockFailure.TIMEOUT, ResultStatus.TIMED_OUT, True),
        (MockFailure.MISSING_USAGE, ResultStatus.COMPLETED, True),
    ],
)
def test_configurable_failures(mode, status, usage_none) -> None:
    rt = MockRuntime(default_script=MockScript(failure=mode))
    _, res = run_one(rt, req())
    assert res.status == status
    assert (res.usage is None) == usage_none


def test_crash_raises_and_reconcile_reports_failed() -> None:
    rt = MockRuntime(scripts={"a1": MockScript(failure=MockFailure.CRASH)})

    async def go():
        h = await rt.launch(req())
        with pytest.raises(MockCrash):
            await rt.wait(h, 1000)
        return await rt.reconcile(h)

    assert asyncio.run(go()).status == "failed"


def test_idempotent_launch_cancel_and_events() -> None:
    rt = MockRuntime()

    async def go():
        h1 = await rt.launch(req())
        h2 = await rt.launch(req())
        await rt.cancel(h1, "stop")
        res = await rt.wait(h1, 10)
        evs = [e.event_type async for e in rt.events(h1)]
        return h1, h2, res, evs

    h1, h2, res, evs = asyncio.run(go())
    assert h1 == h2
    assert res.status == ResultStatus.CANCELLED
    assert evs == ["agent.launched", "agent.cancelled"]


def test_fail_attempts_then_success() -> None:
    rt = MockRuntime(default_script=MockScript(failure=MockFailure.FAIL, fail_attempts=1))
    _, first = run_one(rt, req(key="k1"))
    _, second = run_one(rt, req(key="k2"))
    assert first.status == ResultStatus.FAILED
    assert second.status == ResultStatus.COMPLETED


@settings(max_examples=25, deadline=None)
@given(st.dictionaries(st.text(min_size=1, max_size=5), st.integers(), max_size=4))
def test_deterministic_output(task) -> None:
    a = run_one(MockRuntime(), req(task=task))[1]
    b = run_one(MockRuntime(), req(task=task))[1]
    assert a == b
