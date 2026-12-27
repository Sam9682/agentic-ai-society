from __future__ import annotations

import sqlite3
import threading
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from cli_agentic_society.storage import (
    MigrationError,
    SecureDirError,
    Store,
    WriterClosedError,
    ensure_secure_dir,
    migrate,
)
from cli_agentic_society.storage.migrations import DEFAULT_MIGRATIONS_DIR
from cli_agentic_society.storage.writer import connect

TABLES = {
    "experiments", "architecture_versions", "skills", "tasks", "runs", "agent_runs", "messages",
    "usage_records", "events", "evaluations", "search_candidates", "artifacts", "budget_ledger",
    "integration_sessions", "intent_journal", "schema_migrations",
}


@pytest.fixture
def store(tmp_path: Path):
    with Store(tmp_path / "runs" / "cas.sqlite", tmp_path / "runs", tmp_path / "hidden") as s:
        yield s


def ev(i: int, **kw):
    e = {"event_id": f"e{i}", "event_type": "task.started", "timestamp": "2025-01-01T00:00:00Z",
         "experiment_id": "exp1", "source": "cas"}
    e.update(kw)
    return e


def test_migrations_create_all_tables_and_indexes(store: Store) -> None:
    names = {r[0] for r in store.query("SELECT name FROM sqlite_master WHERE type='table'")}
    assert TABLES <= names
    idx = {r[0] for r in store.query("SELECT name FROM sqlite_master WHERE type='index'")}
    assert {"idx_events_timestamp", "idx_events_experiment", "idx_events_arch",
            "idx_events_agent"} <= idx
    assert store.query("SELECT version FROM schema_migrations")[0][0] == 1
    assert store.query("PRAGMA journal_mode")[0][0] == "wal"


def test_migrate_is_idempotent_and_detects_tampering(tmp_path: Path) -> None:
    conn = connect(tmp_path / "a.sqlite")
    assert migrate(conn) == [1]
    assert migrate(conn) == []
    mig = tmp_path / "m"
    mig.mkdir()
    (mig / "0001_initial.sql").write_text(
        (DEFAULT_MIGRATIONS_DIR / "0001_initial.sql").read_text() + "\n-- edit\n")
    with pytest.raises(MigrationError):
        migrate(conn, mig)
    conn.close()


def _run_row(conn: sqlite3.Connection, run_id: str, replicate: int) -> None:
    conn.execute("INSERT OR IGNORE INTO experiments VALUES "
                 "('x','n','mock','strict','draft',NULL,NULL,NULL,1,'t','t')")
    conn.execute("INSERT INTO runs (run_id, experiment_id, architecture_hash, task_id, seed, "
                 "replicate) VALUES (?, 'x', 'sha256:a', 't1', 1, ?)", (run_id, replicate))


def test_runs_unique_key(store: Store) -> None:
    store.writer.run(lambda c: _run_row(c, "r1", 0))
    store.writer.run(lambda c: _run_row(c, "r2", 1))
    with pytest.raises(sqlite3.IntegrityError):
        store.writer.run(lambda c: _run_row(c, "r3", 0))
    assert len(store.query("SELECT * FROM runs")) == 2


def test_failed_write_rolls_back(store: Store) -> None:
    def bad(c: sqlite3.Connection) -> None:
        _run_row(c, "r1", 0)
        raise RuntimeError("boom")

    with pytest.raises(RuntimeError):
        store.writer.run(bad)
    assert store.query("SELECT * FROM runs") == []


def test_events_append_only_and_deduplicated(store: Store) -> None:
    assert store.append_event(ev(1))
    assert store.append_event(ev(2, source_event_id="s1"))
    assert not store.append_event(ev(3, source_event_id="s1"))  # same (source, source_event_id)
    assert store.append_event(ev(4, request_id="q"))
    assert not store.append_event(ev(5, request_id="q"))  # same (request_id, event_type)
    assert not store.append_event(ev(1))  # same event_id
    lines = [e["event_id"] for e in store.iter_jsonl("exp1")]
    assert lines == ["e1", "e2", "e4"]
    rows = store.query("SELECT event_id, jsonl_offset FROM events ORDER BY seq")
    raw = store.events_path("exp1").read_bytes()
    for r in rows:
        assert raw[r["jsonl_offset"]:].startswith(b'{"')
    assert [r["event_id"] for r in rows] == lines


def test_event_validation(store: Store) -> None:
    from cli_agentic_society.storage import EventError

    with pytest.raises(EventError):
        store.append_event({"event_id": "x"})
    with pytest.raises(EventError):
        store.append_event(ev(1, experiment_id="../evil"))


def test_reindex_recovers_from_lost_index(store: Store) -> None:
    for i in range(3):
        store.append_event(ev(i))
    store.writer.run(lambda c: c.execute("DELETE FROM events"))
    assert store.reindex("exp1") == 3
    assert len(store.query("SELECT * FROM events")) == 3
    assert store.reindex("exp1") == 0


def test_single_writer_serializes_concurrent_callers(store: Store) -> None:
    def worker(n: int) -> None:
        for i in range(25):
            store.append_event(ev(n * 100 + i))

    ts = [threading.Thread(target=worker, args=(n,)) for n in range(4)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert len(store.query("SELECT * FROM events")) == 100
    seqs = [r[0] for r in store.query("SELECT seq FROM events ORDER BY seq")]
    assert seqs == list(range(1, 101))
    assert len(list(store.iter_jsonl("exp1"))) == 100


def test_closed_writer_rejects_work(tmp_path: Path) -> None:
    s = Store(tmp_path / "c.sqlite", tmp_path / "runs", tmp_path / "hidden")
    s.close()
    with pytest.raises(WriterClosedError):
        s.writer.run(lambda c: None)


def test_hidden_dir_separate_from_agent_volumes(tmp_path: Path) -> None:
    with pytest.raises(SecureDirError):
        Store(tmp_path / "runs" / "c.sqlite", tmp_path / "runs", tmp_path / "runs" / "hidden")
    with pytest.raises(SecureDirError):
        ensure_secure_dir(tmp_path, agent_volumes=[tmp_path / "runs"])
    with Store(tmp_path / "runs" / "c.sqlite", tmp_path / "runs", tmp_path / "h") as s:
        assert s.hidden_dir.is_dir()
        # Hidden data has no column in the task index.
        cols = {r["name"] for r in s.query("PRAGMA table_info(tasks)")}
        assert not {c for c in cols if "hidden" in c or "answer" in c}


@settings(max_examples=100, deadline=None)
@given(st.lists(st.integers(0, 15), max_size=40))
def test_property_one_stored_event_per_identifier(ids: list[int]) -> None:
    import tempfile

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d, Store(
        Path(d) / "s.sqlite", Path(d) / "runs", Path(d) / "hidden"
    ) as s:
        for i in ids:
            s.append_event(ev(i))
        assert len(s.query("SELECT * FROM events")) == len(set(ids))
        assert len(list(s.iter_jsonl("exp1"))) == len(set(ids))
