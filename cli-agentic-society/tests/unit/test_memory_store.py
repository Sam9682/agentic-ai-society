"""Unit tests for the A6 blackboard MemoryStore (Requirements 3.11, 7.5, 7.7)."""
from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from cli_agentic_society.domain.architecture import Limits
from cli_agentic_society.domain.skill import SkillSpec
from cli_agentic_society.memory import (
    ItemKind,
    MemoryError_,
    MemoryHub,
    MemoryStore,
    Provenance,
    Scope,
)
from cli_agentic_society.registry.loader import load
from cli_agentic_society.registry.validation import Catalog, validate

H1 = "sha256:" + "1" * 64
H2 = "sha256:" + "2" * 64
PROV = Provenance(node_id="solve_a", agent_id="agt_1")


class Clock:
    def __init__(self) -> None:
        self.t = 0.0

    def __call__(self) -> float:
        return self.t


def make(clock: Clock | None = None) -> tuple[MemoryStore, list[dict[str, Any]], Clock]:
    events: list[dict[str, Any]] = []
    c = clock or Clock()
    return MemoryStore(Scope(H1, "t1", "run1"), emit=events.append, clock=c), events, c


def test_write_traces_and_stores_provenance() -> None:
    store, events, _ = make()
    a = store.write("evidence", "x is prime", PROV, public_score=0.8)
    b = store.write(ItemKind.CRITIQUE, "check x", Provenance("critic", None, (a.item_id,)))
    assert b.provenance.source_item_ids == (a.item_id,)
    assert [e["event_type"] for e in events] == ["memory.write", "memory.write"]
    assert events[0]["payload"]["item_id"] == a.item_id and events[0]["task_id"] == "t1"


def test_invalid_writes_rejected() -> None:
    store, _, _ = make()
    with pytest.raises(MemoryError_):
        store.write("secret", "x", PROV)
    with pytest.raises(MemoryError_):
        store.write("plan", "x", PROV, public_score=1.5)
    with pytest.raises(MemoryError_):
        store.write("plan", "x", PROV, ttl_s=0)
    with pytest.raises(MemoryError_):
        store.write("plan", "x", Provenance("n", None, ("mem_999999",)))


def test_ttl_expiry_and_read_trace() -> None:
    store, events, clock = make()
    short = store.write("plan", "alpha beta", PROV, ttl_s=10)
    keep = store.write("plan", "alpha gamma", PROV)
    clock.t = 9.9
    assert {i.item_id for i in store.read("n", "alpha")} == {short.item_id, keep.item_id}
    clock.t = 10.0
    got = store.read("n", "alpha")
    assert [i.item_id for i in got] == [keep.item_id]
    assert store.get(short.item_id) is None
    reads = [e for e in events if e["event_type"] == "memory.read"]
    assert reads[-1]["payload"]["item_ids"] == [keep.item_id]
    assert reads[-1]["node_id"] == "n"


def test_relevance_ordering_is_deterministic() -> None:
    store, _, _ = make()
    low = store.write("evidence", "unrelated words", PROV, public_score=0.9)
    rel = store.write("evidence", "prime number proof", PROV, public_score=0.1)
    tie1 = store.write("evidence", "other", PROV, public_score=0.5)
    tie2 = store.write("evidence", "other", PROV, public_score=0.5)
    got = [i.item_id for i in store.read("n", "prime proof", limit=10)]
    assert got == [rel.item_id, low.item_id, tie1.item_id, tie2.item_id]
    assert got == [i.item_id for i in store.read("n", "prime proof", limit=10)]


def test_kind_and_score_filters() -> None:
    store, _, _ = make()
    store.write("plan", "p", PROV, public_score=0.9)
    r = store.write("partial_result", "r", PROV, public_score=0.7)
    store.write("partial_result", "s", PROV)
    got = store.read("n", kinds=["partial_result"], min_score=0.5)
    assert [i.item_id for i in got] == [r.item_id]


def test_isolation_between_tasks_and_architectures() -> None:
    hub = MemoryHub()
    a = hub.store_for(Scope(H1, "t1", "r"))
    other_task = hub.store_for(Scope(H1, "t2", "r"))
    other_arch = hub.store_for(Scope(H2, "t1", "r"))
    assert hub.store_for(Scope(H1, "t1", "r")) is a
    a.write("plan", "secret-ish public note", PROV)
    assert len(other_task) == 0 and len(other_arch) == 0
    assert other_task.read("n", "note") == [] and other_arch.read("n", "note") == []


def test_full_board_refuses_writes() -> None:
    store = MemoryStore(Scope(H1, "t", None), max_items=1, clock=Clock())
    store.write("plan", "a", PROV)
    with pytest.raises(MemoryError_):
        store.write("plan", "b", PROV)


@settings(max_examples=100, deadline=None)
@given(
    ttls=st.lists(st.one_of(st.none(), st.floats(0.5, 50)), min_size=1, max_size=10),
    now=st.floats(0, 60),
)
def test_property_read_returns_only_live_items_and_traces(
    ttls: list[float | None], now: float
) -> None:
    store, events, clock = make()
    items = [store.write("evidence", f"w{i}", PROV, ttl_s=t) for i, t in enumerate(ttls)]
    clock.t = now
    got = store.read("n", "w1", limit=20)
    live = {i.item_id for i in items if i.ttl_s is None or now < i.created_at + i.ttl_s}
    assert {i.item_id for i in got} == live
    assert events[-1]["payload"]["item_ids"] == [i.item_id for i in got]


def test_a6_manifest_is_valid() -> None:
    root = Path(__file__).resolve().parents[2]
    arch = load(root / "architectures" / "a6_blackboard.yaml")
    sk = lambda n, roles: SkillSpec(  # noqa: E731
        name=n, version="1.0.0", content_hash="sha256:" + "0" * 64, roles=roles
    )
    catalog = Catalog(
        skills={
            "planner": [sk("planner", ["planner"])],
            "solver": [sk("solver", ["solver"])],
            "explorer": [sk("explorer", ["explorer"])],
            "aggregator": [sk("aggregator", ["aggregator"])],
        },
        roles=frozenset({"planner", "solver", "explorer", "aggregator"}),
        models=frozenset({"default"}),
    )
    exp = Limits(max_nodes=20, max_steps=50, max_revision_rounds=3, total_tokens=100000,
                 max_llm_calls=20, timeout_ms=1_000_000, max_parallel_agents=4)
    assert validate(arch, catalog, exp) == []
    assert arch.coordination.kind == "blackboard"
