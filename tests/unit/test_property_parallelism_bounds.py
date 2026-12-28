"""Property 9: parallelism and structural bounds (Requirements 7.1, 7.4)."""
from __future__ import annotations

import asyncio
import tempfile
from pathlib import Path
from typing import Any

from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from cli_agentic_society.domain.architecture import Architecture
from cli_agentic_society.domain.runtime import AgentHandle, AgentResult
from cli_agentic_society.engine.budget import BudgetController, Scope
from cli_agentic_society.engine.lifecycle import Lifecycle
from cli_agentic_society.engine.runner import CognitiveGraphRunner, PublicTaskView
from cli_agentic_society.runtime.mock import MockRuntime
from cli_agentic_society.storage import Store


class _Probe(MockRuntime):
    """Counts agents concurrently in flight between launch and wait completion."""

    def __init__(self) -> None:
        super().__init__()
        self.active = 0
        self.peak = 0

    async def wait(self, handle: AgentHandle, timeout_ms: int) -> AgentResult:
        self.active += 1
        self.peak = max(self.peak, self.active)
        try:
            await asyncio.sleep(0.001)
            return await super().wait(handle, timeout_ms)
        finally:
            self.active -= 1


@st.composite
def _trees(draw: Any) -> tuple[list[int], int, int, int]:
    """Random tree as parent indices (node i>0 has parent < i), plus bounds."""
    n = draw(st.integers(1, 12))
    parents = [draw(st.integers(0, i - 1)) for i in range(1, n)]
    return (parents, draw(st.integers(1, 4)), draw(st.integers(1, 12)), draw(st.integers(1, 14)))


def _arch(
    n: int, parents: list[int], parallel: int, max_nodes: int, max_steps: int
) -> Architecture:
    ids = [f"n{i}" for i in range(n)]
    return Architecture.model_validate({
        "id": "a", "version": "1", "family": "recursive", "model_ref": "m",
        "entrypoints": [ids[0]], "outputs": [ids[-1]],
        "limits": {"max_nodes": max_nodes, "max_steps": max_steps, "max_revision_rounds": 0,
                   "total_tokens": 10**6, "max_llm_calls": 100, "timeout_ms": 20000,
                   "max_parallel_agents": parallel},
        "nodes": [{"id": i, "kind": "agent"} for i in ids],
        "edges": [{"from": ids[p], "to": ids[i + 1]} for i, p in enumerate(parents)],
        "coordination": {"kind": "t"},
    })


# Feature: cli-agentic-society, Property 9: Parallelism and structural bounds
# **Validates: Requirements 7.1, 7.4**
@settings(max_examples=100, deadline=None, suppress_health_check=list(HealthCheck))
@given(_trees())
def test_parallelism_and_structural_bounds(case: tuple[list[int], int, int, int]) -> None:
    parents, parallel, max_nodes, max_steps = case
    n = len(parents) + 1
    arch = _arch(n, parents, parallel, max_nodes, max_steps)
    rt = _Probe()
    with tempfile.TemporaryDirectory() as d, Store(
        Path(d) / "runs" / "cas.sqlite", Path(d) / "runs", Path(d) / "hidden"
    ) as store:
        def seed(c: Any) -> None:
            c.execute("INSERT INTO experiments (experiment_id, name, runtime_mode, created_at, "
                      "updated_at) VALUES ('exp1','n','mock','t','t')")
            c.execute("INSERT INTO runs (run_id, experiment_id, architecture_hash, task_id, "
                      "seed, replicate) VALUES ('run1','exp1','h','t',1,0)")
        store.writer.run(seed)
        runner = CognitiveGraphRunner(
            arch, runtime=rt, lifecycle=Lifecycle(store),
            budget=BudgetController(store, "exp1", {Scope.TASK: {}}),
            experiment_id="exp1", run_id="run1",
            task=PublicTaskView(task_id="t", prompt="p"), backend="mock")
        out = asyncio.run(runner.run())

    # concurrency bound
    assert rt.peak <= parallel
    assert out.max_parallel_observed <= parallel
    # structural bounds on executed nodes / steps
    executed = set(out.activations)
    assert out.nodes == len(executed) <= max_nodes
    assert out.steps <= max_steps
    # depth and width of the executed subtree never exceed the maxima
    depth = {0: 1}
    for i, p in enumerate(parents, start=1):
        depth[i] = depth[p] + 1
    ex = {int(x[1:]) for x in executed}
    levels: dict[int, int] = {}
    for i in ex:
        levels[depth[i]] = levels.get(depth[i], 0) + 1
    assert max(depth[i] for i in ex) <= min(max_nodes, max_steps)
    assert max(levels.values()) <= min(max_nodes, max_steps)
