"""Data-returning read-only operations shared by the CLI and the web layer.

Nothing here prints, echoes or raises ``typer.Exit``. Failures raise :class:`QueryError`, which
carries the CLI message text and exit code; the CLI turns it into ``_fail`` and the web layer
into an HTTP status.
"""
from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from cli_agentic_society.config import Config, ConfigError
from cli_agentic_society.domain.architecture import Architecture, Limits
from cli_agentic_society.enums import ExitCode
from cli_agentic_society.registry.loader import ArchitectureLoadError, canonical_hash, load
from cli_agentic_society.registry.skills import SkillLoadError, SkillRegistry
from cli_agentic_society.registry.validation import Catalog, validate
from cli_agentic_society.runtime.audit import load_audit
from cli_agentic_society.runtime.selection import BackendSelectionError, select_backend
from cli_agentic_society.storage.store import Store


class QueryError(Exception):
    """A read-only operation failed. ``kind`` is ``not_found``, ``invalid`` or ``runtime``."""

    def __init__(self, message: str, exit_code: ExitCode, kind: str = "invalid") -> None:
        super().__init__(message)
        self.message = message
        self.exit_code = exit_code
        self.kind = kind


# ---- config path ---------------------------------------------------------------------------


def resolve_config_path(
    path: Path, default: Path, example: Path, packaged_example: Path
) -> tuple[Path, bool]:
    """Apply the example-config fallback used when the default config is absent.

    Returns ``(path, used_example)``.
    """
    if path == default and not path.exists():
        if example.exists():
            return example, True
        if packaged_example.exists():
            return packaged_example, True
    return path, False


# ---- catalogue and validation --------------------------------------------------------------


def build_catalog(cfg: Config, registry: SkillRegistry) -> Catalog:
    specs = registry.all()
    return Catalog(
        skills={s.name: [s] for s in specs},
        roles=frozenset(r for s in specs for r in s.roles),
        models=frozenset(cfg.models),
        tools=frozenset(p for s in specs for p in s.permissions),
        allowed_tools=frozenset(cfg.policy.allowed_tools),
    )


def experiment_limits(cfg: Config, arch: Architecture) -> Limits:
    """Ceilings from the policy. Fields the policy does not define use the candidate's value."""
    data = arch.limits.model_dump()
    data["total_tokens"] = cfg.policy.max_total_tokens
    data["max_parallel_agents"] = cfg.policy.max_parallel_agents
    return Limits.model_validate(data)


def validate_file(
    path: Path, cfg: Config, catalog: Catalog
) -> tuple[Architecture | None, list[str]]:
    try:
        arch = load(path)
    except ArchitectureLoadError as exc:
        return None, [str(exc)]
    return arch, [str(e) for e in validate(arch, catalog, experiment_limits(cfg, arch))]


def load_registry(skills_dir: Path) -> SkillRegistry:
    try:
        return SkillRegistry(skills_dir).load()
    except SkillLoadError as exc:
        raise QueryError(str(exc), ExitCode.INVALID_CONFIG) from exc


@dataclass(frozen=True)
class ArchitectureRow:
    file: str
    name: str
    nodes: str
    coordination: str
    status: str


def architecture_rows(cfg: Config, files: list[Path], catalog: Catalog) -> list[ArchitectureRow]:
    """One row per architecture file (the data behind ``architectures list``)."""
    rows: list[ArchitectureRow] = []
    for path in files:
        arch, errs = validate_file(path, cfg, catalog)
        if arch is None:
            status = "invalid: " + (errs[0].splitlines()[0] if errs else "load error")[:80]
            rows.append(ArchitectureRow(path.name, "-", "-", "-", status))
            continue
        if errs:
            first = errs[0].splitlines()[0][:80]
            extra = f" (+{len(errs) - 1} more)" if len(errs) > 1 else ""
            status = f"invalid: {first}{extra}"
        else:
            status = "ok"
        rows.append(
            ArchitectureRow(
                path.name, arch.id, str(len(arch.nodes)), arch.coordination.kind, status
            )
        )
    return rows


@dataclass(frozen=True)
class ValidationResult:
    path: Path
    ok: bool
    hash: str | None
    errors: list[str]


def validate_files(cfg: Config, catalog: Catalog, files: list[Path]) -> list[ValidationResult]:
    out: list[ValidationResult] = []
    for path in files:
        arch, errs = validate_file(path, cfg, catalog)
        if arch is None or errs:
            out.append(ValidationResult(path, False, None, errs))
        else:
            out.append(ValidationResult(path, True, canonical_hash(arch), []))
    return out


def architecture_document(path: Path) -> dict[str, Any]:
    """Canonical JSON document of one architecture (``architectures show``)."""
    try:
        arch = load(path)
    except ArchitectureLoadError as exc:
        raise QueryError(str(exc), ExitCode.INVALID_CONFIG) from exc
    return {
        "hash": canonical_hash(arch),
        "architecture": arch.model_dump(mode="json", by_alias=True),
    }


# ---- doctor --------------------------------------------------------------------------------


@dataclass(frozen=True)
class DoctorCheck:
    check: str
    status: str
    detail: str


@dataclass
class DoctorOutcome:
    checks: list[DoctorCheck] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    #: A check that stopped the run (audit unreadable, backend not selectable).
    fatal: QueryError | None = None


def run_doctor(cfg: Config, audit_path: Path) -> DoctorOutcome:
    """The offline preflight checks of ``cas doctor``, collected instead of printed."""
    out = DoctorOutcome()
    add = out.checks.append
    add(DoctorCheck("config", "ok", f"runtime={cfg.runtime.value}, policy={cfg.policy.name}"))
    try:
        audit = load_audit(audit_path)
    except ConfigError as exc:
        add(DoctorCheck("audit", "problem", str(exc)))
        out.fatal = QueryError(str(exc), ExitCode.INVALID_CONFIG)
        return out
    add(DoctorCheck("audit", "ok", f"g0={audit.g0.value}"))
    try:
        selection = select_backend(cfg, audit)
    except BackendSelectionError as exc:
        add(DoctorCheck("backend", "problem", str(exc)))
        out.fatal = QueryError(str(exc), exc.exit_code)
        return out
    add(DoctorCheck("backend", "ok", selection.launch_backend.value))
    for note in selection.notes:
        add(DoctorCheck("note", "", note))
    try:
        registry = SkillRegistry(cfg.store.skills_dir).load()
        add(DoctorCheck("skills", "ok", str(len(registry.names()))))
    except SkillLoadError as exc:
        out.problems.append(f"skills: {exc}")
        add(DoctorCheck("skills", "problem", str(exc)))
        return out
    catalog = build_catalog(cfg, registry)
    found: list[str] = []
    for path in sorted(cfg.store.architectures_dir.glob("*.yaml")):
        arch, errs = validate_file(path, cfg, catalog)
        if arch is None or errs:
            found.extend(f"{path.name}: {e}" for e in errs)
    out.problems.extend(found)
    add(DoctorCheck("architectures", "problem" if found else "ok", "checked"))
    return out


# ---- experiments ---------------------------------------------------------------------------


def open_store(cfg: Config) -> Store:
    if not cfg.store.db_path.exists():
        raise QueryError(
            f"no database at {cfg.store.db_path}; nothing to read", ExitCode.INVALID_CONFIG,
            "not_found",
        )
    try:
        return Store(cfg.store.db_path, cfg.store.runs_dir, cfg.store.hidden_tests_dir)
    except Exception as exc:
        raise QueryError(f"cannot open store: {exc}", ExitCode.RUNTIME_ERROR, "runtime") from exc


def require_experiment(store: Store, experiment_id: str) -> sqlite3.Row:
    rows = store.query("SELECT * FROM experiments WHERE experiment_id = ?", (experiment_id,))
    if not rows:
        raise QueryError(
            f"unknown experiment: {experiment_id}", ExitCode.INVALID_CONFIG, "not_found"
        )
    return rows[0]


def stored_record(runs_dir: Path, experiment_id: str, manifest_json: str | None) -> dict[str, Any]:
    """The stored manifest/plan record: the snapshot file first, then the database column."""
    path = runs_dir / experiment_id / "manifest.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = None
    if not isinstance(data, dict):
        try:
            data = json.loads(manifest_json or "{}")
        except ValueError:
            data = {}
    return data if isinstance(data, dict) else {}


def experiment_status_data(store: Store, experiment_id: str) -> dict[str, Any]:
    exp = require_experiment(store, experiment_id)
    runs = store.query(
        "SELECT state, COUNT(*) AS n FROM runs WHERE experiment_id = ? GROUP BY state",
        (experiment_id,),
    )
    return {
        "experiment_id": experiment_id,
        "state": exp["state"],
        "runtime_mode": exp["runtime_mode"],
        "fictitious": bool(exp["fictitious"]),
        "runs": {r["state"]: r["n"] for r in runs},
    }


def search_status_data(store: Store, experiment_id: str) -> dict[str, Any]:
    require_experiment(store, experiment_id)
    rows = store.query(
        "SELECT method, status, COUNT(*) AS n FROM search_candidates "
        "WHERE experiment_id = ? GROUP BY method, status",
        (experiment_id,),
    )
    return {
        "experiment_id": experiment_id,
        "candidates": [
            {"method": r["method"], "status": r["status"], "count": r["n"]} for r in rows
        ],
    }


def build_report(cfg: Config, experiment_id: str, dest: Path | None) -> dict[str, Any]:
    """Build and write the report; returns the builder output (``report``, ``json``, ...)."""
    from cli_agentic_society.reports import ReportBuilder, ReportError

    target = dest or cfg.store.runs_dir / experiment_id / "report"
    with open_store(cfg) as store:
        require_experiment(store, experiment_id)
        try:
            return dict(ReportBuilder(store).build_and_write(target, [experiment_id]))
        except (ReportError, OSError) as exc:
            raise QueryError(str(exc), ExitCode.RUNTIME_ERROR, "runtime") from exc


def export_data(cfg: Config, experiment_id: str, dest: Path | None) -> tuple[Path, Any]:
    """Export JSONL, CSV, manifest and lineage. Returns ``(target, result)``."""
    from cli_agentic_society.telemetry.export import ExportError, export_experiment

    target = dest or cfg.store.runs_dir / experiment_id / "export"
    with open_store(cfg) as store:
        require_experiment(store, experiment_id)
        try:
            return target, export_experiment(store, experiment_id, target)
        except (ExportError, OSError) as exc:
            raise QueryError(str(exc), ExitCode.RUNTIME_ERROR, "runtime") from exc
