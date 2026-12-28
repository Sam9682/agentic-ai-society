"""`cas` command line entry point (Requirements 14.1, 14.5, 14.6).

Nothing here starts a real run on import or install. The runtime mode is read from the config
(or ``--runtime``) and a real run additionally needs ``--confirm``. Exit codes come from
``ExitCode``: 0 ok, 2 invalid config, 3 preflight blocked, 4 budget or security block,
5 runtime error, 6 interrupted.

``experiment plan`` (16.2), ``run``/``report`` (16.3) and ``cancel``/``resume``/``cleanup``
(16.4) are wired.
"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Annotated, Any, NoReturn

import typer

from cli_agentic_society.bench import FAMILIES, generate_dataset, write_manifest
from cli_agentic_society.config import Config, ConfigError, load_config
from cli_agentic_society.domain.architecture import Architecture, Limits
from cli_agentic_society.engine.experiment import ExperimentError, ExperimentManager
from cli_agentic_society.engine.planner import (
    PlanBudgetError,
    PlanError,
    build_plan,
    write_plan,
)
from cli_agentic_society.engine.recovery import (
    RecoveryReport,
    apply_retention,
    retention_candidates,
)
from cli_agentic_society.enums import ExitCode, RuntimeMode
from cli_agentic_society.registry.compile import CompileCollisionError, compile_skills
from cli_agentic_society.registry.loader import ArchitectureLoadError, canonical_hash, load
from cli_agentic_society.registry.skills import SkillLoadError, SkillRegistry
from cli_agentic_society.registry.validation import Catalog, validate
from cli_agentic_society.runtime.audit import load_audit
from cli_agentic_society.runtime.factory import build_runtime_factory
from cli_agentic_society.runtime.selection import BackendSelectionError, select_backend
from cli_agentic_society.storage.store import Store

DEFAULT_CONFIG = Path("config/local.yaml")
EXAMPLE_CONFIG = Path("config/local.example.yaml")
DEFAULT_AUDIT = Path("docs/integration-audit.yaml")

app = typer.Typer(
    help="cli-agentic-society: experiments on organizations of agents.",
    no_args_is_help=True,
)
skills_app = typer.Typer(help="Skill commands.", no_args_is_help=True)
arch_app = typer.Typer(help="Architecture commands.", no_args_is_help=True)
bench_app = typer.Typer(help="Benchmark commands.", no_args_is_help=True)
exp_app = typer.Typer(help="Experiment commands.", no_args_is_help=True)
search_app = typer.Typer(help="Search commands.", no_args_is_help=True)
app.add_typer(skills_app, name="skills")
app.add_typer(arch_app, name="architectures")
app.add_typer(bench_app, name="benchmark")
app.add_typer(exp_app, name="experiment")
app.add_typer(search_app, name="search")

ConfigOpt = Annotated[Path, typer.Option("--config", help="Config file (YAML).")]
RuntimeOpt = Annotated[
    str | None, typer.Option("--runtime", help="Override runtime: mock or real (no default).")
]


@app.callback()
def main() -> None:
    """CAS command group."""


# ---- helpers -----------------------------------------------------------------------------


def _fail(message: str, code: ExitCode) -> NoReturn:
    typer.echo(f"error: {message}", err=True)
    raise typer.Exit(int(code))


def _config(path: Path, runtime: str | None = None) -> Config:
    if path == DEFAULT_CONFIG and not path.exists() and EXAMPLE_CONFIG.exists():
        path = EXAMPLE_CONFIG
    if runtime is not None and runtime not in {m.value for m in RuntimeMode}:
        _fail(f"unknown runtime {runtime!r} (use mock or real)", ExitCode.INVALID_CONFIG)
    try:
        return load_config(path, runtime=runtime)
    except ConfigError as exc:
        _fail(str(exc), ExitCode.INVALID_CONFIG)


def _registry(skills_dir: Path) -> SkillRegistry:
    try:
        return SkillRegistry(skills_dir).load()
    except SkillLoadError as exc:
        _fail(str(exc), ExitCode.INVALID_CONFIG)


def _catalog(cfg: Config, registry: SkillRegistry) -> Catalog:
    specs = registry.all()
    return Catalog(
        skills={s.name: [s] for s in specs},
        roles=frozenset(r for s in specs for r in s.roles),
        models=frozenset(cfg.models),
        tools=frozenset(p for s in specs for p in s.permissions),
        allowed_tools=frozenset(cfg.policy.allowed_tools),
    )


def _experiment_limits(cfg: Config, arch: Architecture) -> Limits:
    """Ceilings from the policy. Fields the policy does not define use the candidate's value."""
    data = arch.limits.model_dump()
    data["total_tokens"] = cfg.policy.max_total_tokens
    data["max_parallel_agents"] = cfg.policy.max_parallel_agents
    return Limits.model_validate(data)


def _validate_file(
    path: Path, cfg: Config, catalog: Catalog
) -> tuple[Architecture | None, list[str]]:
    try:
        arch = load(path)
    except ArchitectureLoadError as exc:
        return None, [str(exc)]
    return arch, [str(e) for e in validate(arch, catalog, _experiment_limits(cfg, arch))]


def _open_store(cfg: Config) -> Store:
    if not cfg.store.db_path.exists():
        _fail(f"no database at {cfg.store.db_path}; nothing to read", ExitCode.INVALID_CONFIG)
    try:
        return Store(cfg.store.db_path, cfg.store.runs_dir, cfg.store.hidden_tests_dir)
    except Exception as exc:
        _fail(f"cannot open store: {exc}", ExitCode.RUNTIME_ERROR)


def _echo_json(data: Any) -> None:
    typer.echo(json.dumps(data, indent=2, sort_keys=True, default=str))


def _require_experiment(store: Store, experiment_id: str) -> sqlite3.Row:
    rows = store.query("SELECT * FROM experiments WHERE experiment_id = ?", (experiment_id,))
    if not rows:
        _fail(f"unknown experiment: {experiment_id}", ExitCode.INVALID_CONFIG)
    return rows[0]


# ---- doctor ------------------------------------------------------------------------------


@app.command("doctor")
def doctor(
    config: ConfigOpt = DEFAULT_CONFIG,
    runtime: RuntimeOpt = None,
    audit_path: Annotated[Path, typer.Option("--audit")] = DEFAULT_AUDIT,
) -> None:
    """Offline preflight: config, audit gate, backend selection, skills and architectures."""
    cfg = _config(config, runtime)
    problems: list[str] = []
    typer.echo(f"config: ok (runtime={cfg.runtime.value}, policy={cfg.policy.name})")
    try:
        audit = load_audit(audit_path)
    except ConfigError as exc:
        _fail(str(exc), ExitCode.INVALID_CONFIG)
    typer.echo(f"audit: g0={audit.g0.value}")
    try:
        selection = select_backend(cfg, audit)
    except BackendSelectionError as exc:
        _fail(str(exc), exc.exit_code)
    typer.echo(f"backend: {selection.launch_backend.value}")
    for note in selection.notes:
        typer.echo(f"note: {note}")
    try:
        registry = SkillRegistry(cfg.store.skills_dir).load()
        typer.echo(f"skills: ok ({len(registry.names())})")
    except SkillLoadError as exc:
        problems.append(f"skills: {exc}")
        registry = None
    if registry is not None:
        catalog = _catalog(cfg, registry)
        for path in sorted(cfg.store.architectures_dir.glob("*.yaml")):
            arch, errs = _validate_file(path, cfg, catalog)
            if arch is None or errs:
                problems.extend(f"{path.name}: {e}" for e in errs)
        typer.echo("architectures: checked")
    if problems:
        for p in problems:
            typer.echo(f"problem: {p}", err=True)
        raise typer.Exit(int(ExitCode.INVALID_CONFIG))
    typer.echo("doctor: ok")


# ---- skills ------------------------------------------------------------------------------


@skills_app.command("list")
def skills_list(
    skills_dir: Annotated[Path, typer.Option("--skills-dir")] = Path("skills"),
) -> None:
    """List catalogue skills with version and content hash."""
    registry = _registry(skills_dir)
    for spec in registry.all():
        typer.echo(f"{spec.name}\t{spec.version}\t{spec.content_hash}")


@skills_app.command("sync")
def skills_sync(
    dry_run: Annotated[
        bool, typer.Option("--dry-run", help="List planned changes, write nothing.")
    ] = False,
    skills_dir: Annotated[Path, typer.Option("--skills-dir")] = Path("skills"),
    run_dir: Annotated[Path, typer.Option("--run-dir")] = Path("runs/local/local"),
    experiment_id: Annotated[str, typer.Option("--experiment")] = "local",
) -> None:
    """Compile Skills into the run directory (never a global location)."""
    registry = _registry(skills_dir)
    try:
        planned = compile_skills(registry, experiment_id, run_dir, dry_run=dry_run)
    except CompileCollisionError as exc:
        _fail(str(exc), ExitCode.INVALID_CONFIG)
    for item in planned:
        typer.echo(f"{item.action}\t{item.path}")
    if dry_run:
        typer.echo("dry-run: nothing written")


# ---- architectures -----------------------------------------------------------------------


@arch_app.command("validate")
def architectures_validate(
    paths: Annotated[list[Path] | None, typer.Argument(help="Files; default: all.")] = None,
    config: ConfigOpt = DEFAULT_CONFIG,
) -> None:
    """Validate architecture files against the catalogue and policy ceilings."""
    cfg = _config(config)
    catalog = _catalog(cfg, _registry(cfg.store.skills_dir))
    files = paths or sorted(cfg.store.architectures_dir.glob("*.yaml"))
    if not files:
        _fail("no architecture files found", ExitCode.INVALID_CONFIG)
    bad = 0
    for path in files:
        arch, errs = _validate_file(path, cfg, catalog)
        if arch is None or errs:
            bad += 1
            typer.echo(f"INVALID\t{path}")
            for e in errs:
                typer.echo(f"  {e}", err=True)
        else:
            typer.echo(f"OK\t{path}\t{canonical_hash(arch)}")
    if bad:
        raise typer.Exit(int(ExitCode.INVALID_CONFIG))


@arch_app.command("show")
def architectures_show(
    path: Annotated[Path, typer.Argument()],
) -> None:
    """Print an architecture as canonical JSON with its hash."""
    try:
        arch = load(path)
    except ArchitectureLoadError as exc:
        _fail(str(exc), ExitCode.INVALID_CONFIG)
    _echo_json(
        {
            "hash": canonical_hash(arch),
            "architecture": arch.model_dump(mode="json", by_alias=True),
        }
    )


# ---- benchmark ---------------------------------------------------------------------------


@bench_app.command("build")
def benchmark_build(
    seed: Annotated[int, typer.Option("--seed")] = 0,
    per_cell: Annotated[int, typer.Option("--per-cell", min=1)] = 5,
    out: Annotated[Path, typer.Option("--out")] = Path("benchmarks/manifests/dataset.yaml"),
) -> None:
    """Generate the public task manifest (no hidden answers). Offline and deterministic."""
    try:
        tasks = generate_dataset(seed, per_cell)
        manifest = write_manifest(tasks, seed, per_cell, out)
    except (ValueError, OSError) as exc:
        _fail(str(exc), ExitCode.RUNTIME_ERROR)
    typer.echo(f"wrote {out}: {len(manifest['tasks'])} tasks, families={','.join(FAMILIES)}")


# ---- experiment --------------------------------------------------------------------------


@exp_app.command("plan")
def experiment_plan(
    manifest: Annotated[Path, typer.Argument(help="Experiment manifest.")],
    config: ConfigOpt = DEFAULT_CONFIG,
    runtime: RuntimeOpt = None,
) -> None:
    """Build the immutable Run_Plan without executing anything."""
    cfg = _config(config, runtime)
    if not manifest.exists():
        _fail(f"manifest not found: {manifest}", ExitCode.INVALID_CONFIG)
    try:
        plan = build_plan(manifest, cfg)
        path = write_plan(plan)
    except PlanBudgetError as exc:
        _fail(str(exc), ExitCode.BUDGET_OR_SECURITY_BLOCK)
    except PlanError as exc:
        _fail(str(exc), ExitCode.INVALID_CONFIG)
    except OSError as exc:
        _fail(f"cannot write plan: {exc}", ExitCode.RUNTIME_ERROR)
    typer.echo(f"plan: {plan.manifest_name} ({plan.kind}), runtime={plan.runtime}")
    if plan.fictitious:
        typer.echo("note: mock runtime, data are fictitious")
    typer.echo(f"tasks: {len(plan.tasks)}")
    for ph in plan.phases:
        typer.echo(
            f"phase {ph.name}: {ph.candidates} candidates x {len(ph.task_ids)} tasks x "
            f"{ph.replicates} replicates = {ph.runs} runs"
        )
    typer.echo(f"runs: {plan.total_runs} (max sessions {plan.max_sessions})")
    typer.echo(f"token ceiling: {plan.token_ceiling} ({plan.tokens_per_run} per run)")
    cost = "unknown" if plan.estimated_cost is None else str(plan.estimated_cost)
    typer.echo(f"cost: {cost}" + (f" ({plan.cost_reason})" if plan.cost_reason else ""))
    typer.echo(f"missing capabilities: {', '.join(plan.missing_capabilities) or 'none'}")
    for b in plan.blockers:
        typer.echo(f"blocker: {b}")
    typer.echo(f"isolation: {json.dumps(plan.isolation, sort_keys=True)}")
    typer.echo(f"artifact folder: {plan.artifact_dir}")
    typer.echo(f"plan file: {path}")
    typer.echo(f"plan hash: {plan.plan_hash}")
    typer.echo("nothing was executed")


@exp_app.command("run")
def experiment_run(
    manifest: Annotated[Path, typer.Argument(help="Experiment manifest.")],
    config: ConfigOpt = DEFAULT_CONFIG,
    runtime: RuntimeOpt = None,
    plan_hash: Annotated[str | None, typer.Option("--plan-hash")] = None,
    confirm: Annotated[bool, typer.Option("--confirm", help="Required for real mode.")] = False,
) -> None:
    """Run an approved plan. Real mode is refused without --confirm."""
    cfg = _config(config, runtime)
    if cfg.runtime is RuntimeMode.REAL and not confirm:
        _fail("real runtime requires --confirm", ExitCode.BUDGET_OR_SECURITY_BLOCK)
    if not manifest.exists():
        _fail(f"manifest not found: {manifest}", ExitCode.INVALID_CONFIG)
    catalog = _catalog(cfg, _registry(cfg.store.skills_dir))
    try:
        store = Store(cfg.store.db_path, cfg.store.runs_dir, cfg.store.hidden_tests_dir)
    except Exception as exc:
        _fail(f"cannot open store: {exc}", ExitCode.RUNTIME_ERROR)
    factory = build_runtime_factory(cfg) if cfg.runtime is RuntimeMode.REAL else None
    with store:
        manager = ExperimentManager(
            cfg,
            store,
            validator=lambda a: [
                str(e) for e in validate(a, catalog, _experiment_limits(cfg, a))
            ],
            runtime_factory=factory,
        )
        try:
            result = manager.run(manifest, plan_hash=plan_hash, confirm=confirm)
        except ExperimentError as exc:
            _fail(str(exc), exc.exit_code)
        except OSError as exc:
            _fail(str(exc), ExitCode.RUNTIME_ERROR)
    if result.fictitious:
        typer.echo("note: mock runtime, data are fictitious")
    if result.rerun_of:
        typer.echo(f"rerun of: {result.rerun_of}")
    typer.echo(f"experiment: {result.experiment_id} ({result.state})")
    typer.echo(f"plan hash: {result.plan_hash}")
    typer.echo(
        f"execution: {result.executed_runs}/{result.planned_runs} runs, "
        f"states={json.dumps(result.run_states, sort_keys=True)}"
    )
    typer.echo(f"score: {result.successes}/{result.evaluated_runs} evaluated runs succeeded")
    typer.echo(f"tokens consumed: {result.tokens_consumed}")
    if result.stop_reason:
        _fail(f"stopped: {result.stop_reason}", ExitCode.BUDGET_OR_SECURITY_BLOCK)


@exp_app.command("status")
def experiment_status(
    experiment_id: Annotated[str, typer.Argument()],
    config: ConfigOpt = DEFAULT_CONFIG,
) -> None:
    """Show experiment state and run counts by state."""
    cfg = _config(config)
    with _open_store(cfg) as store:
        exp = _require_experiment(store, experiment_id)
        runs = store.query(
            "SELECT state, COUNT(*) AS n FROM runs WHERE experiment_id = ? GROUP BY state",
            (experiment_id,),
        )
        _echo_json(
            {
                "experiment_id": experiment_id,
                "state": exp["state"],
                "runtime_mode": exp["runtime_mode"],
                "fictitious": bool(exp["fictitious"]),
                "runs": {r["state"]: r["n"] for r in runs},
            }
        )


def _manager(cfg: Config, store: Store) -> ExperimentManager:
    catalog = _catalog(cfg, _registry(cfg.store.skills_dir))
    return ExperimentManager(
        cfg,
        store,
        validator=lambda a: [str(e) for e in validate(a, catalog, _experiment_limits(cfg, a))],
    )


def _echo_recovery(report: RecoveryReport) -> None:
    typer.echo(f"experiment: {report.experiment_id} ({report.state})")
    typer.echo(
        f"sessions: adopted={len(report.adopted)} cancelled={len(report.cancelled)} "
        f"missing={len(report.missing)}"
    )
    typer.echo(
        f"runs cancelled: {len(report.runs_cancelled)}, runs reset: {len(report.runs_reset)}, "
        f"reservations settled: {report.reservations_settled}"
    )
    for item in report.unresolved:
        typer.echo(f"unresolved: {item}", err=True)
    for item in report.unreleased:
        typer.echo(f"unreleased: {item}", err=True)


@exp_app.command("cancel")
def experiment_cancel(
    experiment_id: Annotated[str | None, typer.Argument()] = None,
    config: ConfigOpt = DEFAULT_CONFIG,
    runtime: RuntimeOpt = None,
    emergency: Annotated[
        bool, typer.Option("--emergency", help="Cancel every active experiment.")
    ] = False,
) -> None:
    """Cancel an experiment and release its sessions and reserved budget."""
    if (experiment_id is None) != emergency:
        _fail("give an experiment id, or --emergency without one", ExitCode.INVALID_CONFIG)
    cfg = _config(config, runtime)
    with _open_store(cfg) as store:
        manager = _manager(cfg, store)
        if emergency:
            reports = manager.emergency_stop()
            typer.echo(f"emergency stop: {len(reports)} experiment(s)")
        else:
            assert experiment_id is not None
            _require_experiment(store, experiment_id)
            try:
                reports = [manager.cancel(experiment_id)]
            except ExperimentError as exc:
                _fail(str(exc), exc.exit_code)
        for report in reports:
            _echo_recovery(report)
        if any(not r.clean for r in reports):
            _fail(
                "some sessions could not be released; clean them up manually",
                ExitCode.RUNTIME_ERROR,
            )


@exp_app.command("resume")
def experiment_resume(
    experiment_id: Annotated[str, typer.Argument()],
    config: ConfigOpt = DEFAULT_CONFIG,
    runtime: RuntimeOpt = None,
    confirm: Annotated[bool, typer.Option("--confirm")] = False,
    manifest: Annotated[
        Path | None, typer.Option("--manifest", help="Manifest of the experiment (required).")
    ] = None,
) -> None:
    """Resume after reconciling existing sessions; never launches duplicates."""
    cfg = _config(config, runtime)
    if cfg.runtime is RuntimeMode.REAL and not confirm:
        _fail("real runtime requires --confirm", ExitCode.BUDGET_OR_SECURITY_BLOCK)
    if manifest is None:
        _fail("resume needs --manifest", ExitCode.INVALID_CONFIG)
    if not manifest.exists():
        _fail(f"manifest not found: {manifest}", ExitCode.INVALID_CONFIG)
    with _open_store(cfg) as store:
        _require_experiment(store, experiment_id)
        manager = _manager(cfg, store)
        try:
            result = manager.resume(experiment_id, manifest, confirm=confirm)
        except ExperimentError as exc:
            _fail(str(exc), exc.exit_code)
        except OSError as exc:
            _fail(str(exc), ExitCode.RUNTIME_ERROR)
    if result.fictitious:
        typer.echo("note: mock runtime, data are fictitious")
    typer.echo(f"experiment: {result.experiment_id} ({result.state})")
    typer.echo(
        f"execution: {result.executed_runs}/{result.planned_runs} runs, "
        f"states={json.dumps(result.run_states, sort_keys=True)}"
    )
    typer.echo(f"score: {result.successes}/{result.evaluated_runs} evaluated runs succeeded")
    typer.echo(f"tokens consumed: {result.tokens_consumed}")
    if result.stop_reason:
        _fail(f"stopped: {result.stop_reason}", ExitCode.BUDGET_OR_SECURITY_BLOCK)


@exp_app.command("cleanup")
def experiment_cleanup(
    config: ConfigOpt = DEFAULT_CONFIG,
    apply: Annotated[bool, typer.Option("--apply", help="Delete; default lists only.")] = False,
) -> None:
    """Apply store.retention_days to artifacts of finished experiments."""
    cfg = _config(config)
    days = cfg.store.retention_days
    if days is None:
        typer.echo("retention: not configured (store.retention_days); nothing to do")
        return
    with _open_store(cfg) as store:
        paths = retention_candidates(store, days)
    for p in paths:
        typer.echo(f"{'delete' if apply else 'would delete'}\t{p}")
    if apply:
        try:
            typer.echo(f"deleted {apply_retention(paths)} directories")
        except OSError as exc:
            _fail(str(exc), ExitCode.RUNTIME_ERROR)
    else:
        typer.echo(f"{len(paths)} directories older than {days} days (use --apply)")


@exp_app.command("report")
def experiment_report(
    experiment_id: Annotated[str, typer.Argument()],
    config: ConfigOpt = DEFAULT_CONFIG,
    dest: Annotated[Path | None, typer.Option("--dest")] = None,
) -> None:
    """Write report.json, CSV files and the static dashboard from stored data."""
    from cli_agentic_society.reports import ReportBuilder, ReportError

    cfg = _config(config)
    target = dest or cfg.store.runs_dir / experiment_id / "report"
    with _open_store(cfg) as store:
        _require_experiment(store, experiment_id)
        try:
            out = ReportBuilder(store).build_and_write(target, [experiment_id])
        except (ReportError, OSError) as exc:
            _fail(str(exc), ExitCode.RUNTIME_ERROR)
    if out["report"].get("banner"):
        typer.echo(out["report"]["banner"])
    typer.echo(f"report: {out['json']}")
    typer.echo(f"dashboard: {out['html']}")
    typer.echo(f"csv: {', '.join(sorted(out['csv']))}")


@exp_app.command("export")
def experiment_export(
    experiment_id: Annotated[str, typer.Argument()],
    dest: Annotated[Path | None, typer.Option("--dest")] = None,
    config: ConfigOpt = DEFAULT_CONFIG,
) -> None:
    """Export JSONL, CSV, manifest.json and lineage.json."""
    from cli_agentic_society.telemetry.export import ExportError, export_experiment

    cfg = _config(config)
    target = dest or cfg.store.runs_dir / experiment_id / "export"
    with _open_store(cfg) as store:
        _require_experiment(store, experiment_id)
        try:
            result = export_experiment(store, experiment_id, target)
        except (ExportError, OSError) as exc:
            _fail(str(exc), ExitCode.RUNTIME_ERROR)
    typer.echo(f"exported to {target}: {', '.join(sorted(result))}")


# ---- search ------------------------------------------------------------------------------


@search_app.command("status")
def search_status(
    experiment_id: Annotated[str, typer.Argument()],
    config: ConfigOpt = DEFAULT_CONFIG,
) -> None:
    """Candidate counts by method and status for an experiment."""
    cfg = _config(config)
    with _open_store(cfg) as store:
        _require_experiment(store, experiment_id)
        rows = store.query(
            "SELECT method, status, COUNT(*) AS n FROM search_candidates "
            "WHERE experiment_id = ? GROUP BY method, status",
            (experiment_id,),
        )
        _echo_json(
            {
                "experiment_id": experiment_id,
                "candidates": [
                    {"method": r["method"], "status": r["status"], "count": r["n"]} for r in rows
                ],
            }
        )


if __name__ == "__main__":
    app()
