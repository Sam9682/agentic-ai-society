"""Experiment export: JSONL, CSV, manifest.json, lineage.json and optional AAP export.

Exports read the append-only JSONL (the source of truth) and the SQLite index. Stored events
are already redacted by the collector, so exports never add raw secrets.
"""
from __future__ import annotations

import csv
import hashlib
import json
import os
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from cli_agentic_society.ids import to_iso, utc_now
from cli_agentic_society.storage.store import Store

EXPORT_SCHEMA_VERSION = 1
EVENT_CSV_COLUMNS = (
    "event_id", "schema_version", "event_type", "timestamp", "experiment_id", "run_id",
    "architecture_hash", "task_id", "seed", "agent_id", "node_id", "attempt", "trace_id",
    "source", "source_event_id", "request_id", "duration_ms", "payload_json",
)
RUN_CSV_COLUMNS = (
    "run_id", "experiment_id", "architecture_hash", "task_id", "seed", "replicate", "state",
    "started_at", "finished_at", "duration_ms", "excluded_from_ranking",
)
USAGE_CSV_COLUMNS = (
    "request_id", "run_id", "cas_agent_id", "input_tokens", "output_tokens", "cached_tokens",
    "reasoning_tokens", "tool_calls", "gpu_ms", "cost_real", "cost_estimated", "currency",
    "usage_provenance", "missing_reasons_json", "created_at",
)
AAP_STATE_FILE = "aap_export_state.json"


class ExportError(ValueError):
    """The export cannot be produced."""


def _dumps(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "wb") as fh:
        fh.write(data)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def _check_experiment(store: Store, experiment_id: str) -> Any:
    rows = store.query("SELECT * FROM experiments WHERE experiment_id = ?", (experiment_id,))
    if not rows:
        raise ExportError(f"unknown experiment: {experiment_id}")
    return rows[0]


def _csv_cell(value: Any) -> Any:
    return "" if value is None else value


def _write_csv(path: Path, columns: tuple[str, ...], rows: Iterable[dict[str, Any]]) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    n = 0
    with open(tmp, "w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(columns)
        for r in rows:
            w.writerow([_csv_cell(r.get(c)) for c in columns])
            n += 1
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)
    return n


# ---- JSONL ------------------------------------------------------------------------------


def export_jsonl(store: Store, experiment_id: str, dest: Path) -> int:
    """Write the experiment events to ``dest`` (one canonical JSON object per line)."""
    _check_experiment(store, experiment_id)
    if Path(dest).resolve() == store.events_path(experiment_id).resolve():
        raise ExportError("export destination must not be the source events.jsonl")
    lines = [_dumps(e) + "\n" for e in store.iter_jsonl(experiment_id)]
    _atomic_write(Path(dest), "".join(lines).encode("utf-8"))
    return len(lines)


def read_jsonl(path: Path) -> Iterator[dict[str, Any]]:
    """Read events back from an exported JSONL file."""
    with open(path, "rb") as fh:
        for raw in fh:
            if raw.strip():
                yield json.loads(raw)


def import_jsonl(store: Store, path: Path) -> int:
    """Import an exported JSONL into ``store``. Duplicates are skipped. Returns events added."""
    return sum(1 for e in read_jsonl(Path(path)) if store.append_event(e))


# ---- CSV --------------------------------------------------------------------------------


def export_csv(store: Store, experiment_id: str, dest_dir: Path) -> dict[str, Path]:
    """Write ``events.csv``, ``runs.csv`` and ``usage.csv`` into ``dest_dir``."""
    _check_experiment(store, experiment_id)
    dest_dir = Path(dest_dir)
    events = (
        {**e, "payload_json": _dumps(e)} for e in store.iter_jsonl(experiment_id)
    )
    runs = [dict(r) for r in store.query(
        "SELECT * FROM runs WHERE experiment_id = ? ORDER BY run_id", (experiment_id,))]
    usage = [dict(r) for r in store.query(
        "SELECT u.* FROM usage_records u JOIN runs r ON r.run_id = u.run_id "
        "WHERE r.experiment_id = ? ORDER BY u.request_id", (experiment_id,))]
    out = {
        "events": dest_dir / "events.csv",
        "runs": dest_dir / "runs.csv",
        "usage": dest_dir / "usage.csv",
    }
    _write_csv(out["events"], EVENT_CSV_COLUMNS, events)
    _write_csv(out["runs"], RUN_CSV_COLUMNS, runs)
    _write_csv(out["usage"], USAGE_CSV_COLUMNS, usage)
    return out


# ---- lineage.json -----------------------------------------------------------------------


def build_lineage(store: Store, experiment_id: str) -> dict[str, Any]:
    """Architecture lineage (parents, mutation operator, generation) for the experiment."""
    _check_experiment(store, experiment_id)
    used = {
        r["architecture_hash"] for r in store.query(
            "SELECT DISTINCT architecture_hash FROM runs WHERE experiment_id = ?",
            (experiment_id,))
    }
    cands = [dict(r) for r in store.query(
        "SELECT * FROM search_candidates WHERE experiment_id = ? ORDER BY generation, candidate_id",
        (experiment_id,))]
    wanted = used | {c["architecture_hash"] for c in cands} | {
        c["parent_hash"] for c in cands if c["parent_hash"]}
    archs = {
        r["architecture_hash"]: dict(r) for r in store.query(
            "SELECT architecture_hash, architecture_id, version, family, parent_hash "
            "FROM architecture_versions")
        if r["architecture_hash"] in wanted
    }
    # Follow parent links of stored architectures so that ancestors are included.
    pending = [a["parent_hash"] for a in archs.values() if a["parent_hash"]]
    while pending:
        h = pending.pop()
        if h in archs:
            continue
        rows = store.query(
            "SELECT architecture_hash, architecture_id, version, family, parent_hash "
            "FROM architecture_versions WHERE architecture_hash = ?", (h,))
        if rows:
            archs[h] = dict(rows[0])
            if rows[0]["parent_hash"]:
                pending.append(rows[0]["parent_hash"])
    return {
        "schema_version": EXPORT_SCHEMA_VERSION,
        "experiment_id": experiment_id,
        "architectures": [archs[k] for k in sorted(archs)],
        "candidates": [
            {k: c[k] for k in (
                "candidate_id", "method", "architecture_hash", "parent_hash", "operator",
                "generation", "status", "reject_reason")}
            for c in cands
        ],
    }


def export_lineage(store: Store, experiment_id: str, dest: Path) -> Path:
    dest = Path(dest)
    _atomic_write(dest, (json.dumps(build_lineage(store, experiment_id), sort_keys=True,
                                    indent=2, ensure_ascii=False) + "\n").encode("utf-8"))
    return dest


# ---- manifest.json ----------------------------------------------------------------------


def export_manifest(
    store: Store, experiment_id: str, dest: Path, files: Iterable[Path] = ()
) -> Path:
    """Write ``manifest.json`` with experiment metadata, counts and file hashes."""
    exp = dict(_check_experiment(store, experiment_id))
    exp.pop("manifest_json", None)
    counts = {
        "events": len(store.query(
            "SELECT 1 FROM events WHERE experiment_id = ?", (experiment_id,))),
        "runs": len(store.query("SELECT 1 FROM runs WHERE experiment_id = ?", (experiment_id,))),
    }
    dest = Path(dest)
    entries = []
    for f in sorted({Path(p) for p in files}, key=lambda p: p.name):
        if f.exists() and f.resolve() != dest.resolve():
            entries.append({"name": f.name, "sha256": _sha256(f), "size_bytes": f.stat().st_size})
    manifest = {
        "schema_version": EXPORT_SCHEMA_VERSION,
        "experiment": exp,
        "counts": counts,
        "files": entries,
        "exported_at": to_iso(utc_now()),
    }
    _atomic_write(dest, (json.dumps(manifest, sort_keys=True, indent=2,
                                    ensure_ascii=False) + "\n").encode("utf-8"))
    return dest


# ---- AAP export -------------------------------------------------------------------------


class AapSink(Protocol):
    """Destination for AAP telemetry. ``send`` raises on failure."""

    def send(self, events: list[dict[str, Any]]) -> None: ...


@dataclass
class AapExportResult:
    enabled: bool
    sent: int = 0
    skipped_duplicates: int = 0
    reason: str | None = None
    event_ids: list[str] = field(default_factory=list)


def _dedup_keys(e: dict[str, Any]) -> list[tuple[Any, ...]]:
    keys: list[tuple[Any, ...]] = [("id", e["event_id"])]
    if e.get("source_event_id"):
        keys.append(("src", e.get("source"), e["source_event_id"]))
    if e.get("request_id"):
        keys.append(("req", e["request_id"], e.get("event_type")))
    return keys


def export_aap(
    store: Store,
    experiment_id: str,
    sink: AapSink | None,
    *,
    aap_status: str,
    enabled: bool = True,
    batch_size: int = 100,
    transform: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
) -> AapExportResult:
    """Export events to AAP only when the audit marks AAP telemetry as ``verified``.

    No-op otherwise (``partial``, ``unavailable``, disabled, or no sink). Uses the same
    deduplication keys as ingestion (``event_id``, ``(source, source_event_id)``,
    ``(request_id, event_type)``) and persists exported ids so repeated runs never resend.
    """
    if aap_status != "verified":
        return AapExportResult(False, reason=f"aap telemetry status is {aap_status!r}")
    if not enabled or sink is None:
        return AapExportResult(False, reason="aap export disabled or no sink configured")
    _check_experiment(store, experiment_id)
    state_path = store.runs_dir / experiment_id / AAP_STATE_FILE
    done: set[tuple[Any, ...]] = set()
    if state_path.exists():
        for k in json.loads(state_path.read_text(encoding="utf-8")):
            done.add(tuple(k))
    result = AapExportResult(True)
    batch: list[dict[str, Any]] = []
    batch_keys: list[list[tuple[Any, ...]]] = []

    def flush() -> None:
        if not batch:
            return
        sink.send([transform(e) for e in batch] if transform else list(batch))
        for ks in batch_keys:
            done.update(ks)
        result.sent += len(batch)
        result.event_ids.extend(e["event_id"] for e in batch)
        _atomic_write(state_path, _dumps(sorted(map(list, done), key=str)).encode("utf-8"))
        batch.clear()
        batch_keys.clear()

    pending: set[tuple[Any, ...]] = set()
    for e in store.iter_jsonl(experiment_id):
        ks = _dedup_keys(e)
        if any(k in done or k in pending for k in ks):
            result.skipped_duplicates += 1
            continue
        pending.update(ks)
        batch.append(e)
        batch_keys.append(ks)
        if len(batch) >= batch_size:
            flush()
    flush()
    return result


# ---- one-call export --------------------------------------------------------------------


def export_experiment(
    store: Store,
    experiment_id: str,
    dest_dir: Path,
    *,
    aap_status: str = "partial",
    aap_sink: AapSink | None = None,
) -> dict[str, Any]:
    """Write all exports into ``dest_dir`` and return paths plus the AAP result."""
    dest_dir = Path(dest_dir)
    jsonl = dest_dir / "events.jsonl"
    export_jsonl(store, experiment_id, jsonl)
    csvs = export_csv(store, experiment_id, dest_dir)
    lineage = export_lineage(store, experiment_id, dest_dir / "lineage.json")
    manifest = export_manifest(
        store, experiment_id, dest_dir / "manifest.json", [jsonl, lineage, *csvs.values()]
    )
    aap = export_aap(store, experiment_id, aap_sink, aap_status=aap_status)
    return {"jsonl": jsonl, "csv": csvs, "lineage": lineage, "manifest": manifest, "aap": aap}
