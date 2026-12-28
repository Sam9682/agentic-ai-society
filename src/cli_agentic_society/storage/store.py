"""Store: SQLite index + append-only JSONL events behind a single logical writer."""
from __future__ import annotations

import asyncio
import json
import os
import sqlite3
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any, TypeVar

from cli_agentic_society.storage.migrations import DEFAULT_MIGRATIONS_DIR, migrate
from cli_agentic_society.storage.secure import SecureDirError, ensure_secure_dir
from cli_agentic_society.storage.writer import Writer, connect

T = TypeVar("T")

REQUIRED_EVENT_FIELDS = ("event_id", "event_type", "timestamp", "experiment_id", "source")
_INSERT_EVENT = (
    "INSERT OR IGNORE INTO events (event_id, schema_version, event_type, timestamp, "
    "experiment_id, run_id, architecture_hash, task_id, seed, agent_id, node_id, attempt, "
    "trace_id, source, source_event_id, request_id, duration_ms, payload_json, jsonl_path, "
    "jsonl_offset, seq) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)"
)


class EventError(ValueError):
    """The event cannot be stored."""


def _dumps(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _index_params(event: dict[str, Any], path: str, offset: int, seq: int) -> tuple[Any, ...]:
    g = event.get
    return (
        event["event_id"], g("schema_version", 1), event["event_type"], event["timestamp"],
        event["experiment_id"], g("run_id"), g("architecture_hash"), g("task_id"), g("seed"),
        g("agent_id"), g("node_id"), g("attempt"), g("trace_id"), event["source"],
        g("source_event_id"), g("request_id"), g("duration_ms"), _dumps(event), path, offset, seq,
    )


def _validate_event(event: dict[str, Any]) -> None:
    missing = [f for f in REQUIRED_EVENT_FIELDS if not event.get(f)]
    if missing:
        raise EventError(f"event missing required fields: {missing}")
    exp = str(event["experiment_id"])
    if exp in {".", ".."} or any(c in exp for c in "/\\\0") or ":" in exp:
        raise EventError("experiment_id is not a safe directory name")


class Store:
    """Owns the database, the runs directory and the hidden-tests directory.

    All writes go through :attr:`writer`; reads use short-lived read-only connections.
    """

    def __init__(
        self,
        db_path: Path,
        runs_dir: Path,
        hidden_dir: Path,
        *,
        migrations_dir: Path = DEFAULT_MIGRATIONS_DIR,
    ) -> None:
        self.db_path = Path(db_path)
        self.runs_dir = Path(runs_dir)
        self.runs_dir.mkdir(parents=True, exist_ok=True)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.hidden_dir = ensure_secure_dir(hidden_dir, agent_volumes=[self.runs_dir])
        if self.hidden_dir in self.db_path.expanduser().resolve().parents:
            raise SecureDirError("database must not live inside the hidden tests directory")
        conn = connect(self.db_path)
        try:
            migrate(conn, migrations_dir)
        except BaseException:
            conn.close()
            raise
        self.writer = Writer(conn)

    def close(self) -> None:
        self.writer.close()

    def __enter__(self) -> Store:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # ---- reads -------------------------------------------------------------------------
    def read(self, fn: Callable[[sqlite3.Connection], T]) -> T:
        conn = connect(self.db_path, readonly=True)
        try:
            return fn(conn)
        finally:
            conn.close()

    def query(self, sql: str, params: tuple[Any, ...] = ()) -> list[sqlite3.Row]:
        return self.read(lambda c: c.execute(sql, params).fetchall())

    # ---- events ------------------------------------------------------------------------
    def events_path(self, experiment_id: str) -> Path:
        return self.runs_dir / experiment_id / "events.jsonl"

    def append_event(self, event: dict[str, Any]) -> bool:
        """Append ``event`` to the experiment JSONL and index it. Returns False for duplicates.

        Duplicates are detected by ``event_id``, ``(source, source_event_id)`` and
        ``(request_id, event_type)``; a duplicate writes nothing to the JSONL.
        """
        _validate_event(event)
        return self.writer.run(lambda conn: self.append_event_tx(conn, event))

    def append_event_tx(self, conn: sqlite3.Connection, event: dict[str, Any]) -> bool:
        """Like :meth:`append_event` but inside the caller's writer transaction.

        Only call from a function running on :attr:`writer` (it must not re-enter the writer).
        """
        _validate_event(event)
        path = self.events_path(str(event["experiment_id"]))
        path.parent.mkdir(parents=True, exist_ok=True)
        offset = path.stat().st_size if path.exists() else 0
        row = conn.execute(
            "SELECT COALESCE(MAX(seq), 0) + 1 FROM events WHERE experiment_id = ?",
            (event["experiment_id"],),
        ).fetchone()
        cur = conn.execute(_INSERT_EVENT, _index_params(event, str(path), offset, int(row[0])))
        if cur.rowcount == 0:
            return False
        line = (_dumps(event) + "\n").encode("utf-8")
        # If this fails the transaction rolls back, so the index never gets ahead of the file.
        with open(path, "ab") as fh:
            fh.write(line)
            fh.flush()
            os.fsync(fh.fileno())
        return True

    async def append_event_async(self, event: dict[str, Any]) -> bool:
        _validate_event(event)
        return await asyncio.to_thread(self.append_event, event)

    def iter_jsonl(self, experiment_id: str) -> Iterator[dict[str, Any]]:
        path = self.events_path(experiment_id)
        if not path.exists():
            return
        with open(path, "rb") as fh:
            for raw in fh:
                if raw.strip():
                    yield json.loads(raw)

    def reindex(self, experiment_id: str) -> int:
        """Rebuild missing index rows from the JSONL (crash recovery). Returns rows added."""
        path = self.events_path(experiment_id)
        if not path.exists():
            return 0

        def work(conn: sqlite3.Connection) -> int:
            added = 0
            seq = int(conn.execute(
                "SELECT COALESCE(MAX(seq), 0) FROM events WHERE experiment_id = ?",
                (experiment_id,),
            ).fetchone()[0])
            offset = 0
            with open(path, "rb") as fh:
                for raw in fh:
                    start, offset = offset, offset + len(raw)
                    if not raw.strip():
                        continue
                    event = json.loads(raw)
                    seq += 1
                    cur = conn.execute(_INSERT_EVENT, _index_params(event, str(path), start, seq))
                    added += cur.rowcount
            return added

        return self.writer.run(work)
