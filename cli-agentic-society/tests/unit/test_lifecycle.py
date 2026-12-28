from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from cli_agentic_society.engine.lifecycle import (
    AGENT_TRANSITIONS,
    EXPERIMENT_TRANSITIONS,
    AgentState,
    ExperimentState,
    IllegalTransitionError,
    LaunchRefusedError,
    Lifecycle,
)
from cli_agentic_society.storage import Store


@pytest.fixture
def lc(tmp_path: Path):
    with Store(tmp_path / "runs" / "cas.sqlite", tmp_path / "runs", tmp_path / "hidden") as s:
        def seed(c):
            c.execute("INSERT INTO experiments (experiment_id, name, runtime_mode, created_at, "
                      "updated_at) VALUES ('exp1','n','mock','t','t')")
            c.execute("INSERT INTO runs (run_id, experiment_id, architecture_hash, task_id, seed, "
                      "replicate) VALUES ('run1','exp1','h','t',1,0)")
        s.writer.run(seed)
        yield Lifecycle(s)


def _events(lc: Lifecycle) -> list[str]:
    return [e["event_type"] for e in lc.store.iter_jsonl("exp1")]


def test_agent_happy_path_emits_events(lc: Lifecycle) -> None:
    a = lc.create_agent_run("run1", "n1")
    for s in (AgentState.RESERVED, AgentState.LAUNCHED, AgentState.RUNNING, AgentState.COMPLETED):
        lc.transition_agent(a, s)
    assert lc.agent_state(a) is AgentState.COMPLETED
    assert _events(lc) == ["agent.reserved", "agent.launched", "agent.running", "agent.completed"]


def test_illegal_agent_transition_changes_nothing(lc: Lifecycle) -> None:
    a = lc.create_agent_run("run1", "n1")
    with pytest.raises(IllegalTransitionError):
        lc.transition_agent(a, AgentState.RUNNING)
    assert lc.agent_state(a) is AgentState.PENDING
    assert _events(lc) == []


def test_experiment_transitions(lc: Lifecycle) -> None:
    lc.transition_experiment("exp1", ExperimentState.VALIDATED)
    lc.transition_experiment("exp1", ExperimentState.RUNNING)
    lc.transition_experiment("exp1", ExperimentState.COMPLETED)
    with pytest.raises(IllegalTransitionError):
        lc.transition_experiment("exp1", ExperimentState.RUNNING)
    assert _events(lc) == ["experiment.validated", "experiment.running", "experiment.completed"]


def test_launch_journals_before_upstream_and_maps_session(lc: Lifecycle) -> None:
    a = lc.create_agent_run("run1", "n1", attempt_id="att1")
    lc.transition_agent(a, AgentState.RESERVED)
    seen: list[str | None] = []
    cleaned: list[str] = []

    async def launch() -> str:
        seen.append(lc.intent_status("att1", "launch"))
        return "ext-1"

    async def body(session):
        assert session.external_session_id == "ext-1"
        raise RuntimeError("boom")

    async def cleanup(session):
        cleaned.append(session.external_session_id)

    with pytest.raises(RuntimeError):
        asyncio.run(lc.run_session(a, "cao", launch, body, cleanup))
    assert seen == ["intended"]
    assert cleaned == ["ext-1"]
    assert lc.intent_status("att1", "launch") == "launched"
    assert lc.session(a).external_session_id == "ext-1"  # type: ignore[union-attr]
    row = lc.store.query("SELECT state FROM integration_sessions")[0]
    assert row["state"] == "closed"


def test_second_launch_for_attempt_refused(lc: Lifecycle) -> None:
    a = lc.create_agent_run("run1", "n1", attempt_id="att1")
    lc.transition_agent(a, AgentState.RESERVED)
    calls: list[int] = []

    async def launch() -> str:
        calls.append(1)
        return "ext"

    asyncio.run(lc.launch(a, "cao", launch))
    with pytest.raises(IllegalTransitionError):  # state is now launched, so no second launch
        asyncio.run(lc.launch(a, "cao", launch))
    assert calls == [1]
    assert LaunchRefusedError  # exported


def test_failed_launch_marks_agent_failed(lc: Lifecycle) -> None:
    a = lc.create_agent_run("run1", "n1", attempt_id="att1")
    lc.transition_agent(a, AgentState.RESERVED)

    async def launch() -> str:
        raise OSError("down")

    with pytest.raises(OSError):
        asyncio.run(lc.launch(a, "cao", launch))
    assert lc.agent_state(a) is AgentState.FAILED
    assert lc.intent_status("att1", "launch") == "failed"


@settings(max_examples=40, deadline=None)
@given(st.lists(st.sampled_from(list(AgentState)), max_size=10))
def test_agent_transitions_follow_table(requests: list[AgentState]) -> None:
    import tempfile
    with tempfile.TemporaryDirectory() as d, Store(
        Path(d) / "r" / "c.sqlite", Path(d) / "r", Path(d) / "h"
    ) as s:
        s.writer.run(lambda c: (
            c.execute("INSERT INTO experiments (experiment_id, name, runtime_mode, created_at, "
                      "updated_at) VALUES ('exp1','n','mock','t','t')"),
            c.execute("INSERT INTO runs (run_id, experiment_id, architecture_hash, task_id, seed,"
                      " replicate) VALUES ('run1','exp1','h','t',1,0)")))
        lc = Lifecycle(s)
        a = lc.create_agent_run("run1", "n1")
        for r in requests:
            cur = lc.agent_state(a)
            if r in AGENT_TRANSITIONS[cur]:
                lc.transition_agent(a, r)
                assert lc.agent_state(a) is r
            else:
                with pytest.raises(IllegalTransitionError):
                    lc.transition_agent(a, r)
                assert lc.agent_state(a) is cur
    assert EXPERIMENT_TRANSITIONS[ExperimentState.COMPLETED] == frozenset()
