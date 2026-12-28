from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest

from cli_agentic_society.domain.architecture import Architecture
from cli_agentic_society.domain.runtime import AgentHandle, AgentRequest, AgentResult
from cli_agentic_society.engine.budget import BudgetController, Scope
from cli_agentic_society.engine.lifecycle import Lifecycle
from cli_agentic_society.engine.runner import CognitiveGraphRunner, PublicTaskView
from cli_agentic_society.engine.scheduler import BoundedScheduler
from cli_agentic_society.runtime.mock import MockRuntime, MockScript
from cli_agentic_society.storage import Store


@pytest.fixture
def lc(tmp_path: Path):
    with Store(tmp_path / "runs" / "cas.sqlite", tmp_path / "runs", tmp_path / "hidden") as s:
        def seed(c: Any) -> None:
            c.execute("INSERT INTO experiments (experiment_id, name, runtime_mode, created_at, "
                      "updated_at) VALUES ('exp1','n','mock','t','t')")
            c.execute("INSERT INTO runs (run_id, experiment_id, architecture_hash, task_id, "
                      "seed, replicate) VALUES ('run1','exp1','h','t',1,0)")
        s.writer.run(seed)
        yield Lifecycle(s)


def _arch(nodes: list[str], edges: list[tuple[str, str]], *, parallel: int = 2,
          max_steps: int = 10, timeout_ms: int = 5000, tokens: int = 10000,
          outputs: list[str] | None = None, entry: list[str] | None = None) -> Architecture:
    return Architecture.model_validate({
        "id": "a", "version": "1", "family": "t", "model_ref": "m",
        "entrypoints": entry or [nodes[0]], "outputs": outputs or [nodes[-1]],
        "limits": {"max_nodes": 10, "max_steps": max_steps, "max_revision_rounds": 0,
                   "total_tokens": tokens, "max_llm_calls": 10, "timeout_ms": timeout_ms,
                   "max_parallel_agents": parallel},
        "nodes": [{"id": n, "kind": "agent"} for n in nodes],
        "edges": [{"from": a, "to": b} for a, b in edges],
        "coordination": {"kind": "t"},
    })


def _runner(lc: Lifecycle, arch: Architecture, runtime: Any, limits: dict[str, int] | None = None,
            task: PublicTaskView | None = None) -> CognitiveGraphRunner:
    budget = BudgetController(lc.store, "exp1", {Scope.TASK: limits or {}})
    task = task or PublicTaskView(task_id="t", prompt="p")
    return CognitiveGraphRunner(arch, runtime=runtime, lifecycle=lc, budget=budget,
                                experiment_id="exp1", run_id="run1", task=task, backend="mock")


def _types(lc: Lifecycle) -> list[str]:
    return [e["event_type"] for e in lc.store.iter_jsonl("exp1")]


def test_public_task_view_drops_hidden_keys() -> None:
    v = PublicTaskView.from_task({"task_id": "t", "prompt": "p", "hidden_tests": "CANARY",
                                  "verdict": "CANARY", "public_signals": {"k": 1}})
    assert "CANARY" not in str(v.to_public_task())
    assert set(PublicTaskView.model_fields) == {
        "schema_version", "task_id", "family", "prompt", "public_signals"}


def test_pipeline_runs_in_order_and_traces_decision_first(lc: Lifecycle) -> None:
    out = asyncio.run(_runner(lc, _arch(["a", "b", "c"], [("a", "b"), ("b", "c")]),
                              MockRuntime()).run())
    assert out.status == "completed" and out.activations == ["a", "b", "c"]
    assert out.steps == 3 and out.nodes == 3 and "c" in out.outputs
    types = _types(lc)
    assert types.index("policy.decision") < types.index("agent.reserved")
    assert types.count("policy.decision") == 3


class _Slow(MockRuntime):
    def __init__(self, delay: float) -> None:
        super().__init__()
        self.delay = delay
        self.cancelled: list[str] = []

    async def wait(self, handle: AgentHandle, timeout_ms: int) -> AgentResult:
        await asyncio.sleep(self.delay)
        return await super().wait(handle, timeout_ms)

    async def cancel(self, handle: AgentHandle, reason: str) -> None:
        self.cancelled.append(reason)
        await super().cancel(handle, reason)


def test_parallelism_is_bounded_by_semaphore(lc: Lifecycle) -> None:
    arch = _arch(["s", "w1", "w2", "w3", "w4"], [("s", f"w{i}") for i in range(1, 5)],
                 parallel=2, outputs=["w1"])
    out = asyncio.run(_runner(lc, arch, _Slow(0.02)).run())
    assert out.status == "completed" and out.steps == 5
    assert out.max_parallel_observed == 2
    assert out.activations == ["s", "w1", "w2", "w3", "w4"]


def test_step_limit_blocks_run(lc: Lifecycle) -> None:
    arch = _arch(["a", "b", "c"], [("a", "b"), ("b", "c")], max_steps=2)
    out = asyncio.run(_runner(lc, arch, MockRuntime()).run())
    assert out.status == "blocked" and out.steps == 2
    assert "policy.violation" in _types(lc)


def test_budget_refusal_reserves_before_launch(lc: Lifecycle) -> None:
    rt = _Slow(0)
    out = asyncio.run(_runner(lc, _arch(["a"], []), rt, {"llm_calls": 0}).run())
    assert out.status == "budget_exceeded" and out.stop_reason == "budget_refused"
    assert rt._sessions == {}  # nothing launched


def test_overrun_cancels_in_flight_sessions(lc: Lifecycle) -> None:
    class Overrun(_Slow):
        async def wait(self, handle: AgentHandle, timeout_ms: int) -> AgentResult:
            node = self._sessions[handle.external_session_id].request.node_id
            if node in ("s", "fast"):
                return await MockRuntime.wait(self, handle, timeout_ms)
            return await super().wait(handle, timeout_ms)

    rt = Overrun(5.0)
    rt._scripts["fast"] = MockScript(input_tokens=5000, output_tokens=5000)
    arch = _arch(["s", "fast", "slow"], [("s", "fast"), ("s", "slow")], parallel=2,
                 tokens=100, outputs=["slow"])
    rt._scripts["s"] = MockScript(input_tokens=1, output_tokens=1)
    out = asyncio.run(_runner(lc, arch, rt, {"tokens": 100}).run())
    assert out.status == "budget_exceeded" and out.stop_reason == "budget_overrun"
    assert rt.cancelled  # the slow session was cancelled
    assert "budget.overrun" in _types(lc)


def test_timeout_cancels_session(lc: Lifecycle) -> None:
    rt = _Slow(5.0)
    out = asyncio.run(_runner(lc, _arch(["a"], [], timeout_ms=100), rt).run())
    assert out.status == "timed_out" and rt.cancelled


def test_scheduler_counters_refuse_without_counting() -> None:
    async def go() -> None:
        s = BoundedScheduler(max_parallel=1, max_steps=2, max_nodes=1, timeout_ms=1000)
        assert s.try_count("a") is None
        assert s.try_count("b") is not None and s.steps == 1
        assert s.try_count("a") is None
        assert s.try_count("a") is not None and s.steps == 2

    asyncio.run(go())


def test_request_has_no_hidden_data(lc: Lifecycle) -> None:
    seen: list[AgentRequest] = []

    class Spy(MockRuntime):
        async def launch(self, request: AgentRequest) -> AgentHandle:
            seen.append(request)
            return await super().launch(request)

    task = PublicTaskView.from_task({"task_id": "t", "prompt": "p", "hidden_tests": "CANARY"})
    asyncio.run(_runner(lc, _arch(["a"], []), Spy(), task=task).run())
    assert seen and "CANARY" not in seen[0].model_dump_json()
