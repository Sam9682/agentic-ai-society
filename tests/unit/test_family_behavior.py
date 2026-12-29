"""One behavior test per family A0..A8 on the mock runtime (Requirements 7.3, 17.4).

Each shipped manifest must validate, then run end to end on the MockRuntime and
produce an output. Invalid graphs and unbounded cycles must be rejected.
"""
from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest

from cli_agentic_society.data import data_path
from cli_agentic_society.domain.architecture import Limits
from cli_agentic_society.engine.budget import BudgetController, Scope
from cli_agentic_society.engine.lifecycle import Lifecycle
from cli_agentic_society.engine.runner import CognitiveGraphRunner, PublicTaskView
from cli_agentic_society.registry.loader import load, parse_architecture
from cli_agentic_society.registry.skills import SkillRegistry
from cli_agentic_society.registry.validation import Catalog, validate
from cli_agentic_society.runtime.mock import MockRuntime
from cli_agentic_society.storage import Store

ROOT = Path(__file__).resolve().parents[2]
FAMILIES = {
    "A0": "a0_single",
    "A1": "a1_single_revision",
    "A2": "a2_ensemble",
    "A3": "a3_pipeline",
    "A4": "a4_hierarchy",
    "A5": "a5_swarm",
    "A6": "a6_blackboard",
    "A7": "a7_market",
    "A8": "a8_recursive",
}
EXPERIMENT = Limits(
    max_nodes=12, max_steps=40, max_revision_rounds=3, total_tokens=100000,
    max_llm_calls=40, timeout_ms=600000, max_parallel_agents=4,
)


def _catalog() -> Catalog:
    reg = SkillRegistry(data_path("skills"), commit_resolver=lambda _p: None).load()
    return Catalog(
        skills={s.name: [s] for s in reg.all()},
        roles=frozenset(r for s in reg.all() for r in s.roles),
        models=frozenset({"baseline-model", "mock-small", "default"}),
    )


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


@pytest.mark.parametrize(("family", "name"), list(FAMILIES.items()))
def test_family_runs_on_mock_runtime(lc: Lifecycle, family: str, name: str) -> None:
    arch = load(data_path("architectures") / f"{name}.yaml")
    assert validate(arch, _catalog(), EXPERIMENT) == []
    budget = BudgetController(lc.store, "exp1", {Scope.TASK: {}})
    runner = CognitiveGraphRunner(
        arch, runtime=MockRuntime(), lifecycle=lc, budget=budget, experiment_id="exp1",
        run_id="run1", task=PublicTaskView(task_id="t", prompt="p"), backend="mock",
    )
    out = asyncio.run(runner.run())
    assert out.status == "completed", (family, out.status, out.stop_reason)
    assert out.activations, family
    assert out.steps <= arch.limits.max_steps
    assert out.nodes <= arch.limits.max_nodes
    assert set(out.activations) <= {n.id for n in arch.nodes}
    # every declared output node that was activated produced a result
    assert any(o in out.outputs for o in arch.outputs), family


def _base() -> dict[str, Any]:
    return {
        "id": "x", "version": "1", "family": "t", "model_ref": "baseline-model",
        "entrypoints": ["a"], "outputs": ["b"],
        "limits": EXPERIMENT.model_dump(),
        "nodes": [{"id": "a", "kind": "agent", "role": "solver", "skills": ["solver"]},
                  {"id": "b", "kind": "agent", "role": "critic", "skills": ["critic"]}],
        "edges": [{"id": "ab", "from": "a", "to": "b", "message_type": "result"}],
        "coordination": {"kind": "t"},
    }


def _codes(data: dict[str, Any]) -> set[str]:
    return {e.code for e in validate(parse_architecture(data), _catalog(), EXPERIMENT)}


def test_base_graph_is_valid() -> None:
    assert _codes(_base()) == set()


def test_rejects_unbounded_cycle() -> None:
    d = _base()
    d["edges"].append({"id": "ba", "from": "b", "to": "a", "message_type": "critique"})
    assert "unbounded_cycle" in _codes(d)


def test_accepts_bounded_cycle() -> None:
    d = _base()
    d["edges"].append({"id": "ba", "from": "b", "to": "a", "message_type": "critique",
                       "max_iterations": 2})
    assert "unbounded_cycle" not in _codes(d)


def test_rejects_invalid_graph_edge_endpoint() -> None:
    d = _base()
    d["edges"].append({"id": "bad", "from": "b", "to": "ghost", "message_type": "result"})
    assert _codes(d)


def test_rejects_duplicate_node_ids() -> None:
    d = _base()
    d["nodes"].append({"id": "a", "kind": "agent", "role": "solver", "skills": ["solver"]})
    assert _codes(d)
