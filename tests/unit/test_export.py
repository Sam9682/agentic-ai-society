from __future__ import annotations

import csv
import json
from pathlib import Path

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from cli_agentic_society.storage import Store
from cli_agentic_society.telemetry.export import (
    ExportError,
    export_aap,
    export_csv,
    export_experiment,
    export_jsonl,
    import_jsonl,
    read_jsonl,
)

NOW = "2025-01-01T00:00:00Z"


def ev(i: int, **kw):
    e = {"event_id": f"e{i}", "event_type": "task.started", "timestamp": NOW,
         "experiment_id": "exp1", "source": "cas"}
    e.update(kw)
    return e


def new_store(tmp_path: Path, name: str = "a") -> Store:
    base = tmp_path / name
    return Store(base / "cas.sqlite", base / "runs", base / "hidden")


def seed_experiment(s: Store, exp: str = "exp1") -> None:
    s.writer.run(lambda c: c.execute(
        "INSERT INTO experiments (experiment_id, name, runtime_mode, created_at, updated_at) "
        "VALUES (?,?,?,?,?)", (exp, "n", "mock", NOW, NOW)))


@pytest.fixture
def store(tmp_path: Path):
    with new_store(tmp_path) as s:
        seed_experiment(s)
        yield s


class Sink:
    def __init__(self) -> None:
        self.batches: list[list[dict]] = []

    def send(self, events: list[dict]) -> None:
        self.batches.append(events)


def test_all_exports_written(store: Store, tmp_path: Path) -> None:
    store.append_event(ev(1, payload={"a": "x,y"}))
    store.writer.run(lambda c: c.execute(
        "INSERT INTO architecture_versions VALUES ('h2','a','1','f','h1','{}',?)", (NOW,)))
    store.writer.run(lambda c: c.execute(
        "INSERT INTO architecture_versions VALUES ('h1','a','1','f',NULL,'{}',?)", (NOW,)))
    store.writer.run(lambda c: c.execute(
        "INSERT INTO search_candidates (candidate_id, experiment_id, method, architecture_hash, "
        "parent_hash, operator, created_at) VALUES ('c1','exp1','random','h2','h1','add_node',?)",
        (NOW,)))
    out = export_experiment(store, "exp1", tmp_path / "out")
    manifest = json.loads(out["manifest"].read_text(encoding="utf-8"))
    assert manifest["counts"]["events"] == 1
    assert {f["name"] for f in manifest["files"]} >= {"events.jsonl", "lineage.json", "events.csv"}
    lineage = json.loads(out["lineage"].read_text(encoding="utf-8"))
    assert [a["architecture_hash"] for a in lineage["architectures"]] == ["h1", "h2"]
    assert lineage["candidates"][0]["operator"] == "add_node"
    with open(out["csv"]["events"], encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    assert rows[0]["event_id"] == "e1"
    assert json.loads(rows[0]["payload_json"])["payload"]["a"] == "x,y"
    assert out["aap"].enabled is False


def test_unknown_experiment_and_source_overwrite_refused(store: Store, tmp_path: Path) -> None:
    with pytest.raises(ExportError):
        export_jsonl(store, "nope", tmp_path / "x.jsonl")
    store.append_event(ev(1))
    with pytest.raises(ExportError):
        export_jsonl(store, "exp1", store.events_path("exp1"))
    assert store.events_path("exp1").read_text(encoding="utf-8")


def test_aap_noop_unless_verified(store: Store) -> None:
    store.append_event(ev(1))
    sink = Sink()
    for status in ("partial", "unavailable"):
        r = export_aap(store, "exp1", sink, aap_status=status)
        assert r.enabled is False and r.sent == 0
    assert sink.batches == []
    assert not (store.runs_dir / "exp1" / "aap_export_state.json").exists()


def test_aap_verified_dedups_and_is_idempotent(store: Store) -> None:
    store.append_event(ev(1, source_event_id="s1"))
    store.append_event(ev(2, request_id="r1"))
    store.append_event(ev(3))
    sink = Sink()
    r = export_aap(store, "exp1", sink, aap_status="verified", batch_size=2)
    assert r.sent == 3 and [len(b) for b in sink.batches] == [2, 1]
    again = export_aap(store, "exp1", sink, aap_status="verified")
    assert again.sent == 0 and again.skipped_duplicates == 3
    store.append_event(ev(4))
    assert export_aap(store, "exp1", sink, aap_status="verified").event_ids == ["e4"]


@settings(max_examples=100, deadline=None,
          suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(st.lists(st.tuples(st.sampled_from(["task.started", "agent.finished", "usage.recorded"]),
                          st.text(max_size=20)), max_size=15))
def test_jsonl_round_trip(tmp_path_factory, items) -> None:
    """**Validates: Requirements 11.12**"""
    tmp = tmp_path_factory.mktemp("rt")
    with new_store(tmp, "src") as src, new_store(tmp, "dst") as dst:
        seed_experiment(src)
        seed_experiment(dst)
        for i, (t, text) in enumerate(items):
            src.append_event(ev(i, event_type=t, payload={"text": text}))
        path = tmp / "e.jsonl"
        export_jsonl(src, "exp1", path)
        import_jsonl(dst, path)
        assert list(dst.iter_jsonl("exp1")) == list(src.iter_jsonl("exp1"))
        assert list(read_jsonl(path)) == list(src.iter_jsonl("exp1"))
        export_csv(src, "exp1", tmp / "csv")
