"""`cas` command line entry point (Requirements 14.1, 14.5, 14.6).

Nothing here starts a real run on import or install. The runtime mode is read from the config
(or ``--runtime``) and a real run additionally needs ``--confirm``. Exit codes come from
``ExitCode``: 0 ok, 2 invalid config, 3 preflight blocked, 4 budget or security block,
5 runtime error, 6 interrupted.

``experiment plan`` (16.2), ``run``/``report`` (16.3) and ``cancel``/``resume``/``cleanup``
(16.4) are wired. Read-only listing commands: ``experiment list``, ``experiment show <id>``,
``skills show <name>`` and ``architectures list``.

``experiment launch`` is the guided, interactive command. It walks the operator through
prerequisites, config, environment, preflight, plan, run and post-run steps, reusing the
``doctor``, ``experiment plan`` and ``experiment run`` logic. A real run still requires the
operator to type the plan hash, and it never falls back to the mock runtime.
"""
from __future__ import annotations

import json
import os
import shlex
import shutil
import sqlite3
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Annotated, Any, NoReturn

import typer

from cli_agentic_society import guide, ui
from cli_agentic_society.bench import FAMILIES, generate_dataset, write_manifest
from cli_agentic_society.config import Config, ConfigError, load_config
from cli_agentic_society.data import AUDIT_PATH, data_path
from cli_agentic_society.domain.architecture import Architecture, Limits
from cli_agentic_society.domain.plan import RunPlan
from cli_agentic_society.engine.experiment import (
    ExperimentError,
    ExperimentManager,
    ExperimentResult,
)
from cli_agentic_society.engine.planner import (
    PlanBudgetError,
    PlanError,
    build_plan,
    load_manifest,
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
from cli_agentic_society.storage.store import Store, get_experiment_details, list_experiments

DEFAULT_CONFIG = Path("config/local.yaml")
EXAMPLE_CONFIG = Path("config/local.example.yaml")
PACKAGED_EXAMPLE_CONFIG = data_path("config") / "local.example.yaml"
DEFAULT_AUDIT = AUDIT_PATH
DEFAULT_SKILLS_DIR = data_path("skills")

app = typer.Typer(
    help="cli-agentic-society: experiments on organizations of agents.",
    no_args_is_help=True,
    rich_markup_mode="rich",
)


def _sub_app(help_text: str) -> typer.Typer:
    return typer.Typer(help=help_text, no_args_is_help=True, rich_markup_mode="rich")


skills_app = _sub_app("Skill commands.")
arch_app = _sub_app("Architecture commands.")
bench_app = _sub_app("Benchmark commands.")
exp_app = _sub_app("Experiment commands.")
search_app = _sub_app("Search commands.")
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
    ui.print_error(message)
    raise typer.Exit(int(code))


def _config(path: Path, runtime: str | None = None) -> Config:
    if path == DEFAULT_CONFIG and not path.exists():
        if EXAMPLE_CONFIG.exists():
            path = EXAMPLE_CONFIG
        elif PACKAGED_EXAMPLE_CONFIG.exists():
            path = PACKAGED_EXAMPLE_CONFIG
        if path != DEFAULT_CONFIG and runtime is None:
            ui.print_note(
                f"{DEFAULT_CONFIG} not found, using the example config {path} "
                "(runtime comes from that file; pass --runtime to choose explicitly)"
            )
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


# ---- init --------------------------------------------------------------------------------
_DIRS_BLOCK = (
    "  # architectures_dir, skills_dir and schemas_dir default to the packaged data.\n"
    "  # Uncomment to use your own copies (relative paths are relative to the cwd):\n"
    "  # architectures_dir: architectures\n"
    "  # skills_dir: skills\n"
    "  # schemas_dir: schemas\n"
)
_DIRS_ACTIVE = (
    "  # Workspace copies created by `cas init`. Relative paths are relative to the cwd,\n"
    "  # so run cas from this directory. Remove a line to use the packaged data instead.\n"
    "  architectures_dir: architectures\n"
    "  skills_dir: skills\n"
    "  schemas_dir: schemas\n"
)
_COPY_IGNORE = shutil.ignore_patterns(".gitkeep", "__pycache__", "*.pyc")


@app.command("init")
def init(
    directory: Annotated[Path, typer.Argument(help="Workspace directory to create.")],
) -> None:
    """Create a workspace with the default experiments, architectures, skills, schemas and config.

    Refuses an existing non-empty directory.
    """
    if directory.exists() and (not directory.is_dir() or any(directory.iterdir())):
        _fail(f"{directory} exists and is not an empty directory", ExitCode.INVALID_CONFIG)
    created: list[str] = []
    try:
        directory.mkdir(parents=True, exist_ok=True)
        for name in ("experiments", "architectures", "skills", "schemas"):
            shutil.copytree(data_path(name), directory / name, ignore=_COPY_IGNORE)
            created.append(f"{name}/")
        shutil.copytree(
            data_path("benchmarks") / "manifests",
            directory / "benchmarks" / "manifests",
            ignore=_COPY_IGNORE,
        )
        created.append("benchmarks/manifests/")
        config_src = data_path("config")
        shutil.copytree(
            config_src / "policies", directory / "config" / "policies", ignore=_COPY_IGNORE
        )
        created.append("config/policies/")
        example = (config_src / "local.example.yaml").read_text(encoding="utf-8")
        if _DIRS_BLOCK not in example:
            raise OSError("packaged example config lacks the architectures/skills/schemas lines")
        (directory / "config" / "local.example.yaml").write_text(
            example.replace(_DIRS_BLOCK, _DIRS_ACTIVE, 1), encoding="utf-8"
        )
        created.append("config/local.example.yaml")
    except OSError as exc:
        _fail(f"cannot initialise {directory}: {exc}", ExitCode.RUNTIME_ERROR)
    typer.echo(f"initialised {directory}")
    for item in created:
        typer.echo(f"  created {item}")
    typer.echo("next steps:")
    typer.echo(f"  cd {shlex.quote(str(directory))}")
    typer.echo("  cp config/local.example.yaml config/local.yaml")
    typer.echo("  cas doctor --runtime mock")


# ---- doctor ------------------------------------------------------------------------------


@app.command("doctor")
def doctor(
    config: ConfigOpt = DEFAULT_CONFIG,
    runtime: RuntimeOpt = None,
    audit_path: Annotated[Path, typer.Option("--audit")] = DEFAULT_AUDIT,
) -> None:
    """Offline preflight: config, audit gate, backend selection, skills and architectures."""
    cfg = _config(config, runtime)
    rows: list[tuple[str, str, str]] | None = [] if ui.is_rich() else None
    try:
        problems = _doctor_checks(cfg, audit_path, rows)
    finally:
        _print_doctor_table(rows)
    if problems:
        for p in problems:
            ui.print_problem(p)
        raise typer.Exit(int(ExitCode.INVALID_CONFIG))
    ui.print_line([("doctor: ", ""), ("ok", "bold green")])


def _print_doctor_table(rows: list[tuple[str, str, str]] | None) -> None:
    if rows:
        ui.print_table(
            "Doctor",
            ["check", "status", "detail"],
            rows,
            wrap=["detail"],
            status_columns=["status"],
        )


def _doctor_line(
    rows: list[tuple[str, str, str]] | None, check: str, status: str, detail: str, plain: str
) -> None:
    """Plain mode echoes ``plain`` unchanged; rich mode collects a table row."""
    if rows is None:
        if plain:
            typer.echo(plain)
    else:
        rows.append((check, status, detail))


def _doctor_checks(
    cfg: Config, audit_path: Path, rows: list[tuple[str, str, str]] | None = None
) -> list[str]:
    """Report the preflight checks and return the problems found (empty when ok).

    With ``rows`` (rich mode) the checks are appended as table rows; otherwise they are echoed.
    """
    problems: list[str] = []
    detail = f"runtime={cfg.runtime.value}, policy={cfg.policy.name}"
    _doctor_line(rows, "config", "ok", detail, f"config: ok ({detail})")
    try:
        audit = load_audit(audit_path)
    except ConfigError as exc:
        _doctor_line(rows, "audit", "problem", str(exc), "")
        _fail(str(exc), ExitCode.INVALID_CONFIG)
    _doctor_line(rows, "audit", "ok", f"g0={audit.g0.value}", f"audit: g0={audit.g0.value}")
    try:
        selection = select_backend(cfg, audit)
    except BackendSelectionError as exc:
        _doctor_line(rows, "backend", "problem", str(exc), "")
        _fail(str(exc), exc.exit_code)
    backend = selection.launch_backend.value
    _doctor_line(rows, "backend", "ok", backend, f"backend: {backend}")
    for note in selection.notes:
        _doctor_line(rows, "note", "", note, f"note: {note}")
    try:
        registry = SkillRegistry(cfg.store.skills_dir).load()
        count = str(len(registry.names()))
        _doctor_line(rows, "skills", "ok", count, f"skills: ok ({count})")
    except SkillLoadError as exc:
        problems.append(f"skills: {exc}")
        _doctor_line(rows, "skills", "problem", str(exc), "")
        registry = None
    if registry is not None:
        catalog = _catalog(cfg, registry)
        found: list[str] = []
        for path in sorted(cfg.store.architectures_dir.glob("*.yaml")):
            arch, errs = _validate_file(path, cfg, catalog)
            if arch is None or errs:
                found.extend(f"{path.name}: {e}" for e in errs)
        problems.extend(found)
        status = "problem" if found else "ok"
        _doctor_line(rows, "architectures", status, "checked", "architectures: checked")
    return problems


# ---- skills ------------------------------------------------------------------------------


@skills_app.command("list")
def skills_list(
    skills_dir: Annotated[Path, typer.Option("--skills-dir")] = DEFAULT_SKILLS_DIR,
) -> None:
    """List catalogue skills with version and content hash."""
    registry = _registry(skills_dir)
    ui.print_table(
        "Skills",
        ["name", "version", "content hash"],
        [(s.name, s.version, s.content_hash) for s in registry.all()],
        plain_header=False,
        fixed=["content hash"],
    )


@skills_app.command("show")
def skills_show(
    name: Annotated[str, typer.Argument(help="Skill name.")],
    skills_dir: Annotated[Path, typer.Option("--skills-dir")] = DEFAULT_SKILLS_DIR,
) -> None:
    """Show one skill: its spec fields and SKILL.md instructions (read-only)."""
    registry = _registry(skills_dir)
    if name not in registry.names():
        _fail(
            f"unknown skill: {name!r}; available: {', '.join(registry.names())}",
            ExitCode.INVALID_CONFIG,
        )
    spec = registry.get(name)
    ui.print_kv(
        f"Skill {spec.name}",
        [
            ("name", spec.name),
            ("version", spec.version),
            ("content_hash", spec.content_hash),
            ("source_commit", spec.source_commit),
            ("path", registry.path(name)),
            ("roles", ", ".join(spec.roles) or "-"),
            ("permissions", ", ".join(spec.permissions) or "-"),
            ("input_schema", json.dumps(spec.input_schema, sort_keys=True)),
            ("output_schema", json.dumps(spec.output_schema, sort_keys=True)),
        ],
    )
    ui.print_panel("SKILL.md", registry.body(name))


@skills_app.command("sync")
def skills_sync(
    dry_run: Annotated[
        bool, typer.Option("--dry-run", help="List planned changes, write nothing.")
    ] = False,
    skills_dir: Annotated[Path, typer.Option("--skills-dir")] = DEFAULT_SKILLS_DIR,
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
    rich = ui.is_rich()
    rows: list[tuple[str, str, str]] = []
    details: list[str] = []
    for path in files:
        arch, errs = _validate_file(path, cfg, catalog)
        if arch is None or errs:
            bad += 1
            if rich:
                rows.append(("INVALID", str(path), ""))
                details.extend(errs)
            else:
                typer.echo(f"INVALID\t{path}")
                for e in errs:
                    typer.echo(f"  {e}", err=True)
        elif rich:
            rows.append(("OK", str(path), canonical_hash(arch)))
        else:
            typer.echo(f"OK\t{path}\t{canonical_hash(arch)}")
    if rich:
        ui.print_table(
            "Architecture validation",
            ["status", "file", "hash"],
            rows,
            wrap=["file"],
            fixed=["hash"],
            status_columns=["status"],
        )
        for e in details:
            typer.echo(f"  {e}", err=True)
    if bad:
        raise typer.Exit(int(ExitCode.INVALID_CONFIG))


@arch_app.command("list")
def architectures_list(config: ConfigOpt = DEFAULT_CONFIG) -> None:
    """List architecture files: name, node count, coordination, validation status (read-only)."""
    cfg = _config(config)
    files = sorted(cfg.store.architectures_dir.glob("*.yaml"))
    if not files:
        typer.echo(f"no architecture files found in {cfg.store.architectures_dir}")
        return
    catalog = _catalog(cfg, _registry(cfg.store.skills_dir))
    rows: list[tuple[str, str, str, str, str]] = []
    for path in files:
        arch, errs = _validate_file(path, cfg, catalog)
        if arch is None:
            status = "invalid: " + (errs[0].splitlines()[0] if errs else "load error")[:80]
            rows.append((path.name, "-", "-", "-", status))
            continue
        if errs:
            first = errs[0].splitlines()[0][:80]
            extra = f" (+{len(errs) - 1} more)" if len(errs) > 1 else ""
            status = f"invalid: {first}{extra}"
        else:
            status = "ok"
        rows.append((path.name, arch.id, str(len(arch.nodes)), arch.coordination.kind, status))
    ui.print_table(
        "Architectures",
        ["file", "name", "nodes", "coordination", "status"],
        rows,
        right_align=["nodes"],
        wrap=["status"],
        status_columns=["status"],
    )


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
    plan, path = _build_and_write_plan(manifest, cfg)
    _echo_plan(plan, path)


def _build_and_write_plan(manifest: Path, cfg: Config) -> tuple[RunPlan, Path]:
    """Build and persist the plan, mapping errors to exit codes. Returns (plan, plan file)."""
    try:
        plan = build_plan(manifest, cfg)
        path = write_plan(plan)
    except PlanBudgetError as exc:
        _fail(str(exc), ExitCode.BUDGET_OR_SECURITY_BLOCK)
    except PlanError as exc:
        _fail(str(exc), ExitCode.INVALID_CONFIG)
    except OSError as exc:
        _fail(f"cannot write plan: {exc}", ExitCode.RUNTIME_ERROR)
    return plan, path


def _echo_plan_rich(plan: RunPlan, path: Path) -> None:
    ui.print_kv(
        "Plan",
        [
            ("manifest", f"{plan.manifest_name} ({plan.kind})"),
            ("runtime", plan.runtime),
            ("tasks", len(plan.tasks)),
            ("runs", f"{plan.total_runs} (max sessions {plan.max_sessions})"),
            ("token ceiling", f"{plan.token_ceiling} ({plan.tokens_per_run} per run)"),
            (
                "cost",
                ("unknown" if plan.estimated_cost is None else str(plan.estimated_cost))
                + (f" ({plan.cost_reason})" if plan.cost_reason else ""),
            ),
            ("missing capabilities", ", ".join(plan.missing_capabilities) or "none"),
            ("isolation", json.dumps(plan.isolation, sort_keys=True)),
            ("artifact folder", plan.artifact_dir),
            ("plan file", path),
            ("plan hash", plan.plan_hash),
        ],
    )
    if plan.fictitious:
        typer.echo("note: mock runtime, data are fictitious")
    if plan.phases:
        ui.print_table(
            "Phases",
            ["phase", "candidates", "tasks", "replicates", "runs"],
            [
                (ph.name, ph.candidates, len(ph.task_ids), ph.replicates, ph.runs)
                for ph in plan.phases
            ],
            right_align=["candidates", "tasks", "replicates", "runs"],
        )
    for b in plan.blockers:
        typer.echo(f"blocker: {b}")
    typer.echo("nothing was executed")


def _echo_plan(plan: RunPlan, path: Path) -> None:
    if ui.is_rich():
        _echo_plan_rich(plan, path)
        return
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
    _echo_run_result(result)
    if result.stop_reason:
        _fail(f"stopped: {result.stop_reason}", ExitCode.BUDGET_OR_SECURITY_BLOCK)


def _echo_run_result_rich(result: ExperimentResult) -> None:
    if result.fictitious:
        typer.echo("note: mock runtime, data are fictitious")
    pairs: list[tuple[str, object]] = []
    if result.rerun_of:
        pairs.append(("rerun of", result.rerun_of))
    pairs += [
        ("experiment", f"{result.experiment_id} ({result.state})"),
        ("plan hash", result.plan_hash),
        ("execution", f"{result.executed_runs}/{result.planned_runs} runs"),
        ("score", f"{result.successes}/{result.evaluated_runs} evaluated runs succeeded"),
        ("tokens consumed", result.tokens_consumed),
    ]
    ui.print_kv("Result", pairs)
    if result.run_states:
        ui.print_table(
            "Runs by state",
            ["state", "count"],
            sorted(result.run_states.items()),
            right_align=["count"],
            status_columns=["state"],
        )


def _echo_run_result(result: ExperimentResult) -> None:
    if ui.is_rich():
        _echo_run_result_rich(result)
        return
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


def _is_interactive() -> bool:
    """True when both stdin and stdout are terminals. Tests monkeypatch this single function."""
    return sys.stdin.isatty() and sys.stdout.isatty()


def _echo_step_list() -> None:
    ui.print_line([("Guided run steps:", "bold")])
    for number, name in enumerate(guide.STEP_NAMES, start=1):
        segments = [(f"  {number}. ", "cyan"), (name, "")]
        if number in guide.SPENDS_BUDGET:
            segments.append(("  [spends budget]", "bold yellow"))
        ui.print_line(segments)


_PREREQUISITES = (
    "CAO server is running",
    "CAS skills are installed as CAO profiles",
    "provider credentials are configured in CAO",
)


def _step_result(
    number: int,
    outcome: guide.StepOutcome,
    message: str = "",
    code: ExitCode = ExitCode.OK,
) -> guide.StepResult:
    name = guide.STEP_NAMES[number - 1]
    ui.print_line(
        [
            (f"step {number} ({name}): ", ""),
            (outcome.value, "bold " + ui.status_style(outcome.value)),
        ]
    )
    return guide.StepResult(number, name, outcome, code, message)


def _exit_code(exc: typer.Exit) -> ExitCode:
    return ExitCode(exc.exit_code)


def _launch_declined(number: int) -> NoReturn:
    typer.echo(f"cancelled by the operator at step {number} ({guide.STEP_NAMES[number - 1]})")
    raise typer.Exit(int(ExitCode.OK))


def _launch_prerequisites(real: bool) -> guide.StepResult:
    typer.echo("\nStep 1: prerequisites")
    if not real:
        typer.echo("mock runtime: prerequisites check skipped")
        typer.echo("note: mock runtime, data are fictitious")
        return _step_result(1, guide.StepOutcome.SKIPPED)
    typer.echo("Confirm each external prerequisite:")
    for item in _PREREQUISITES:
        if not typer.confirm(f"  {item}?", default=False):
            _launch_declined(1)
    return _step_result(1, guide.StepOutcome.PASSED)


def _launch_config(cfg: Config, manifest: Path) -> guide.StepResult:
    typer.echo("\nStep 2: configuration")
    typer.echo(f"config: ok (runtime={cfg.runtime.value}, policy={cfg.policy.name})")
    fail = guide.StepOutcome.FAILED
    if cfg.runtime is not RuntimeMode.REAL:
        typer.echo("mock runtime: cao section check skipped")
        typer.echo("note: mock runtime, data are fictitious")
        return _step_result(2, guide.StepOutcome.PASSED)
    if cfg.cao is None:
        return _step_result(2, fail, "config has no `cao` section", ExitCode.INVALID_CONFIG)
    try:
        parsed, _ = load_manifest(manifest)
        archs = [
            load(cfg.store.architectures_dir / name)
            for phase in parsed.phases
            for name in phase.architectures
        ]
    except (PlanError, ArchitectureLoadError) as exc:
        return _step_result(2, fail, str(exc), ExitCode.INVALID_CONFIG)
    used = sorted(guide.used_skills(archs))
    missing = set(guide.missing_profiles(used, cfg.cao.profiles))
    typer.echo("skills used by the manifest:")
    for skill in used:
        typer.echo(f"  {skill}: {'MISSING in cao.profiles' if skill in missing else 'ok'}")
    if missing:
        return _step_result(
            2,
            fail,
            "no cao.profiles entry for: " + ", ".join(sorted(missing)),
            ExitCode.INVALID_CONFIG,
        )
    try:
        select_backend(cfg, load_audit(DEFAULT_AUDIT))
    except ConfigError as exc:
        return _step_result(2, fail, str(exc), ExitCode.INVALID_CONFIG)
    except BackendSelectionError as exc:
        return _step_result(2, fail, str(exc), exc.exit_code)
    return _step_result(2, guide.StepOutcome.PASSED)


def _launch_environment(real: bool) -> guide.StepResult:
    typer.echo("\nStep 3: environment")
    if not real:
        typer.echo("mock runtime: environment check skipped")
        typer.echo("note: mock runtime, data are fictitious")
        return _step_result(3, guide.StepOutcome.SKIPPED)
    url, error = guide.check_base_url(os.environ.get("CAO_BASE_URL"))
    typer.echo(guide.describe_token(os.environ))
    if url is None:
        return _step_result(3, guide.StepOutcome.FAILED, error or "", ExitCode.INVALID_CONFIG)
    typer.echo(f"CAO_BASE_URL: {url}")
    return _step_result(3, guide.StepOutcome.PASSED)


def _launch_run(cfg: Config, manifest: Path, launched: dict[str, Any]) -> guide.StepResult:
    """Step 6: obtain approval, then run with the plan hash. Never switches runtime."""
    fail = guide.StepOutcome.FAILED
    typer.echo("\nStep 6: run")
    plan_hash = str(launched["plan_hash"])
    plan: RunPlan = launched["plan"]
    if cfg.runtime is RuntimeMode.REAL:
        typer.echo(f"plan hash: {plan_hash}")
        typer.echo(f"token ceiling: {plan.token_ceiling}")
        typer.echo("WARNING: this run spends real budget and cannot be undone.")
        typed = typer.prompt("Type the plan hash to approve the run")
        if not guide.approval_matches(typed, plan_hash):
            return _step_result(
                6,
                fail,
                "typed value does not match the plan hash; nothing was run",
                ExitCode.BUDGET_OR_SECURITY_BLOCK,
            )
    else:
        typer.echo("note: mock runtime, data are fictitious")
        if not typer.confirm("Run the experiment now?", default=False):
            _launch_declined(6)
    catalog = _catalog(cfg, _registry(cfg.store.skills_dir))
    try:
        store = Store(cfg.store.db_path, cfg.store.runs_dir, cfg.store.hidden_tests_dir)
    except Exception as exc:
        return _step_result(6, fail, f"cannot open store: {exc}", ExitCode.RUNTIME_ERROR)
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
            result = manager.run(manifest, plan_hash=plan_hash, confirm=True)
        except ExperimentError as exc:
            return _step_result(6, fail, str(exc), exc.exit_code)
        except OSError as exc:
            return _step_result(6, fail, str(exc), ExitCode.RUNTIME_ERROR)
    _echo_run_result(result)
    launched["experiment_id"] = result.experiment_id
    if result.stop_reason:
        return _step_result(
            6,
            fail,
            f"stopped: {result.stop_reason}",
            ExitCode.BUDGET_OR_SECURITY_BLOCK,
        )
    return _step_result(6, guide.StepOutcome.PASSED)


def _launch_next(cfg: Config, config: Path, manifest: Path, experiment_id: str) -> None:
    """Step 7: print follow-up commands, offer the report, note unmeasured usage in real mode."""
    typer.echo("\nStep 7: post-run")
    real = cfg.runtime is RuntimeMode.REAL
    cfg_opt = f"--config {shlex.quote(str(config))}"
    resume = f"cas experiment resume {experiment_id} --manifest {shlex.quote(str(manifest))}"
    if real:
        resume += " --confirm"
    typer.echo("next commands:")
    typer.echo(f"  status:  cas experiment status {experiment_id} {cfg_opt}")
    typer.echo(f"  report:  cas experiment report {experiment_id} {cfg_opt}")
    typer.echo(f"  export:  cas experiment export {experiment_id} {cfg_opt}")
    typer.echo(f"  cancel:  cas experiment cancel {experiment_id} {cfg_opt}")
    typer.echo(f"  resume:  {resume} {cfg_opt}")
    if real:
        typer.echo(
            "usage: token usage and cost are null (reason: CAS has no measured source "
            "for them from CAO); they are not measured"
        )
    if typer.confirm("Build the report now?", default=False):
        _write_report(cfg, experiment_id, None)
    _step_result(7, guide.StepOutcome.PASSED)


@exp_app.command("launch")
def experiment_launch(
    manifest: Annotated[Path, typer.Argument(help="Experiment manifest.")],
    config: ConfigOpt = DEFAULT_CONFIG,
    runtime: RuntimeOpt = None,
) -> None:
    """Guided, interactive run: checks, plan, hash approval, run, next commands."""
    if not manifest.exists():
        _fail(f"manifest not found: {manifest}", ExitCode.INVALID_CONFIG)
    if not _is_interactive():
        _fail(
            "launch is interactive and needs a terminal; "
            "use `experiment plan` then `experiment run --confirm --plan-hash` in scripts",
            ExitCode.INVALID_CONFIG,
        )
    try:
        # The runtime is fixed here and never changed by later steps.
        cfg = _config(config, runtime)
        typer.echo(f"manifest: {manifest}")
        typer.echo(f"runtime: {cfg.runtime.value}")
        _echo_step_list()
        real = cfg.runtime is RuntimeMode.REAL
        # Plan and hash produced by step 5, read by step 6.
        launched: dict[str, Any] = {}

        def preflight() -> guide.StepResult:
            typer.echo("\nStep 4: preflight")
            try:
                problems = _doctor_checks(cfg, DEFAULT_AUDIT)
            except typer.Exit as exc:
                # The failed check already printed its error.
                return _step_result(
                    4, guide.StepOutcome.FAILED, "preflight check failed", _exit_code(exc)
                )
            for problem in problems:
                ui.print_problem(problem)
            if problems:
                return _step_result(
                    4,
                    guide.StepOutcome.FAILED,
                    f"{len(problems)} problem(s)",
                    ExitCode.INVALID_CONFIG,
                )
            return _step_result(4, guide.StepOutcome.PASSED)

        def plan_step() -> guide.StepResult:
            typer.echo("\nStep 5: plan (nothing is executed)")
            try:
                plan, path = _build_and_write_plan(manifest, cfg)
            except typer.Exit as exc:
                return _step_result(5, guide.StepOutcome.FAILED, "plan failed", _exit_code(exc))
            _echo_plan(plan, path)
            launched["plan"] = plan
            launched["plan_hash"] = plan.plan_hash
            if plan.blockers:
                return _step_result(
                    5,
                    guide.StepOutcome.FAILED,
                    f"plan has {len(plan.blockers)} blocker(s)",
                    ExitCode.BUDGET_OR_SECURITY_BLOCK,
                )
            return _step_result(5, guide.StepOutcome.PASSED)

        steps: list[Callable[[], guide.StepResult]] = [
            lambda: _launch_prerequisites(real),
            lambda: _launch_config(cfg, manifest),
            lambda: _launch_environment(real),
            preflight,
            plan_step,
            lambda: _launch_run(cfg, manifest, launched),
        ]
        results = guide.run_steps(steps)
        experiment_id = launched.get("experiment_id")
        if experiment_id:
            _launch_next(cfg, config, manifest, str(experiment_id))
    except (KeyboardInterrupt, typer.Abort):
        typer.echo("interrupted", err=True)
        raise typer.Exit(int(ExitCode.INTERRUPTED)) from None
    failed = next((r for r in results if r.outcome is guide.StepOutcome.FAILED), None)
    if failed is not None:
        _fail(f"step {failed.step} ({failed.name}) failed: {failed.message}", failed.exit_code)


@exp_app.command("list")
def experiment_list(config: ConfigOpt = DEFAULT_CONFIG) -> None:
    """List every experiment in the store: id, name, state, created time and run counts."""
    cfg = _config(config)
    rows = list_experiments(cfg.store.db_path)
    if not rows:
        typer.echo(f"no experiments found (store: {cfg.store.db_path})")
        return
    header = ("EXPERIMENT_ID", "NAME", "STATE", "CREATED", "RUNS")
    table: list[tuple[str, ...]] = []
    for r in rows:
        runs = r["runs"]
        detail = ", ".join(f"{k}={v}" for k, v in sorted(runs.items()))
        table.append(
            (r["experiment_id"], r["name"], r["state"], r["created_at"],
             f"{sum(runs.values())} ({detail})" if runs else "0")
        )
    ui.print_table(
        "Experiments",
        header,
        table,
        plain_aligned=True,
        fixed=["EXPERIMENT_ID", "STATE", "RUNS"],
        wrap=["NAME"],
        status_columns=["STATE"],
    )


def _stored_record(runs_dir: Path, experiment_id: str, manifest_json: str | None) -> dict[str, Any]:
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
def _show_value(value: Any) -> str:
    return "null" if value is None else str(value)


def _show_rich(
    cfg: Config,
    exp: dict[str, Any],
    record: dict[str, Any],
    manifest: dict[str, Any],
    plan: dict[str, Any],
) -> None:
    """Rich rendering of ``experiment show``: one panel or table per section."""
    sv = _show_value
    runtime = exp["runtime_mode"]
    header: list[tuple[str, object]] = [
        ("experiment", exp["experiment_id"]),
        ("state", exp["state"]),
        ("created", exp["created_at"]),
        ("updated", exp["updated_at"]),
        ("manifest", exp["name"]),
        ("kind", sv(manifest.get("kind") or plan.get("kind"))),
        ("seed", sv(manifest.get("seed"))),
        ("manifest hash", sv(exp["manifest_hash"])),
        ("plan hash", sv(exp["plan_hash"])),
        ("dataset", sv(manifest.get("dataset"))),
        ("runtime", runtime),
        ("fictitious", str(exp["fictitious"]).lower()),
    ]
    if record.get("rerun_of"):
        header.append(("rerun of", record["rerun_of"]))
    ui.print_kv("Experiment", header)
    if runtime == "mock":
        typer.echo("note: mock runtime, data are fictitious")
    versions = plan.get("versions") or {}
    isolation = plan.get("isolation") or {}
    policy: list[tuple[str, object]] = [
        ("policy", sv(versions.get("policy"))),
        ("comparability", exp["comparability"]),
    ]
    if isolation:
        policy.append(("isolation", ", ".join(f"{k}={v}" for k, v in sorted(isolation.items()))))
    if plan.get("missing_capabilities"):
        policy.append(("missing capabilities", ", ".join(plan["missing_capabilities"])))
    if plan.get("blockers"):
        policy.append(("blockers", "; ".join(plan["blockers"])))
    ui.print_kv("Policy", policy)
    phases = plan.get("phases") or []
    if phases:
        ui.print_table(
            "Phases",
            ["phase", "architectures", "tasks", "replicates", "runs", "token ceiling"],
            [
                (
                    sv(ph.get("name")),
                    ", ".join(ph.get("architectures") or [])
                    or f"{ph.get('candidates', 0)} candidates",
                    len(ph.get("task_ids") or []),
                    sv(ph.get("replicates")),
                    sv(ph.get("runs")),
                    sv(ph.get("token_ceiling")),
                )
                for ph in phases
            ],
            right_align=["tasks", "replicates", "runs", "token ceiling"],
            wrap=["architectures"],
        )
        task_ids = [
            (sv(ph.get("name")), ", ".join(ph["task_ids"])) for ph in phases if ph.get("task_ids")
        ]
        if task_ids:
            ui.print_kv("Task ids", task_ids)
    else:
        ui.print_kv("Phases", [("phases", 0)])
    runs = exp["runs"]
    ui.print_table(
        f"Runs (planned: {sv(plan.get('total_runs'))}, stored: {sum(runs.values())})",
        ["state", "count"],
        [(k, v) for k, v in sorted(runs.items())] or [("null", 0)],
        right_align=["count"],
        status_columns=["state"],
    )
    cost = plan.get("estimated_cost")
    reason = plan.get("cost_reason")
    ui.print_kv(
        "Budget (planned limits)",
        [
            ("tokens per run", sv(plan.get("tokens_per_run"))),
            ("token ceiling", sv(plan.get("token_ceiling"))),
            ("max sessions", sv(plan.get("max_sessions"))),
            (
                "estimated cost",
                sv(cost)
                + (f" (reason: {reason})" if cost is None else " (estimate, not measured)"),
            ),
        ],
    )
    synthetic = "; synthetic mock values" if runtime == "mock" else ""
    if exp["ledger"]:
        ui.print_table(
            f"Budget ledger (accounted by the budget controller{synthetic})",
            ["dimension", "reserved", "consumed", "released"],
            [(r["dimension"], r["reserved"], r["consumed"], r["released"]) for r in exp["ledger"]],
            right_align=["reserved", "consumed", "released"],
        )
    else:
        ui.print_kv("Budget ledger", [("ledger", "null (no ledger entries)")])
    if exp["usage"]:
        ui.print_table(
            "Usage records",
            ["provenance", "records", "input_tokens", "output_tokens", "cost_real",
             "cost_estimated"],
            [
                (r["provenance"], r["records"], sv(r["input_tokens"]), sv(r["output_tokens"]),
                 sv(r["cost_real"]), sv(r["cost_estimated"]))
                for r in exp["usage"]
            ],
            right_align=["records", "input_tokens", "output_tokens", "cost_real",
                         "cost_estimated"],
        )
    else:
        ui.print_kv(
            "Usage records",
            [("usage", "null (reason: no usage records stored for this experiment)")],
        )
    missing = sorted(exp["usage_missing_reasons"].items())
    if missing:
        ui.print_kv("Not measured", [(n, f"reason: {why}") for n, why in missing])
    artifact = plan.get("artifact_dir")
    note = "" if artifact is None or Path(str(artifact)).is_dir() else " (not found)"
    ui.print_kv(
        "Paths",
        [
            ("artifact dir", sv(artifact) + note),
            ("events dir", cfg.store.runs_dir / exp["experiment_id"]),
        ],
    )


@exp_app.command("show")
def experiment_show(
    experiment_id: Annotated[str, typer.Argument()],
    config: ConfigOpt = DEFAULT_CONFIG,
) -> None:
    """Show the stored configuration and details of one experiment (read-only)."""
    cfg = _config(config)
    exp = get_experiment_details(cfg.store.db_path, experiment_id)
    if exp is None:
        _fail(f"unknown experiment: {experiment_id} (store: {cfg.store.db_path})",
              ExitCode.INVALID_CONFIG)
    record = _stored_record(cfg.store.runs_dir, experiment_id, exp["manifest_json"])
    manifest = record.get("manifest") or {}
    plan = record.get("plan") or {}
    echo = typer.echo
    runtime = exp["runtime_mode"]
    if ui.is_rich():
        _show_rich(cfg, exp, record, manifest, plan)
        return
    echo(f"experiment: {exp['experiment_id']}")
    echo(f"state: {exp['state']}")
    echo(f"created: {exp['created_at']}  updated: {exp['updated_at']}")
    echo(f"manifest: {exp['name']}  kind: {_show_value(manifest.get('kind') or plan.get('kind'))}"
         f"  seed: {_show_value(manifest.get('seed'))}")
    echo(f"manifest hash: {_show_value(exp['manifest_hash'])}")
    echo(f"plan hash: {_show_value(exp['plan_hash'])}")
    echo(f"dataset: {_show_value(manifest.get('dataset'))}")
    echo(f"runtime: {runtime}  fictitious: {str(exp['fictitious']).lower()}"
         + ("  (mock runtime, data are fictitious)" if runtime == "mock" else ""))
    versions = plan.get("versions") or {}
    isolation = plan.get("isolation") or {}
    echo(f"policy: {_show_value(versions.get('policy'))}  comparability: {exp['comparability']}")
    if isolation:
        echo("  isolation: " + ", ".join(f"{k}={v}" for k, v in sorted(isolation.items())))
    if plan.get("missing_capabilities"):
        echo("  missing capabilities: " + ", ".join(plan["missing_capabilities"]))
    if plan.get("blockers"):
        echo("  blockers: " + "; ".join(plan["blockers"]))
    if record.get("rerun_of"):
        echo(f"rerun of: {record['rerun_of']}")
    echo(f"phases: {len(plan.get('phases') or [])}")
    for ph in plan.get("phases") or []:
        archs = ", ".join(ph.get("architectures") or []) or f"{ph.get('candidates', 0)} candidates"
        echo(f"  - {ph.get('name')}: architectures: {archs}")
        echo(f"    tasks: {len(ph.get('task_ids') or [])}  replicates: {ph.get('replicates')}"
             f"  runs: {ph.get('runs')}  token ceiling: {ph.get('token_ceiling')}")
        if ph.get("task_ids"):
            echo("    task ids: " + ", ".join(ph["task_ids"]))
    runs = exp["runs"]
    detail = ", ".join(f"{k}={v}" for k, v in sorted(runs.items()))
    echo(f"runs planned: {_show_value(plan.get('total_runs'))}  "
         f"stored: {sum(runs.values())}" + (f" ({detail})" if detail else ""))
    echo("budget (planned limits):")
    echo(f"  tokens per run: {_show_value(plan.get('tokens_per_run'))}  "
         f"token ceiling: {_show_value(plan.get('token_ceiling'))}  "
         f"max sessions: {_show_value(plan.get('max_sessions'))}")
    cost = plan.get("estimated_cost")
    reason = plan.get("cost_reason")
    echo(f"  estimated cost: {_show_value(cost)}" + (f" (reason: {reason})" if cost is None else
                                                     " (estimate, not a measurement)"))
    echo("budget ledger (accounted by the budget controller"
         + ("; synthetic mock values" if runtime == "mock" else "") + "):")
    if not exp["ledger"]:
        echo("  null (no ledger entries)")
    for row in exp["ledger"]:
        echo(f"  {row['dimension']}: reserved={row['reserved']} consumed={row['consumed']} "
             f"released={row['released']}")
    echo("usage records:")
    if not exp["usage"]:
        echo("  null (reason: no usage records stored for this experiment)")
    for row in exp["usage"]:
        echo(f"  provenance={row['provenance']} records={row['records']} "
             f"input_tokens={_show_value(row['input_tokens'])} "
             f"output_tokens={_show_value(row['output_tokens'])} "
             f"cost_real={_show_value(row['cost_real'])} "
             f"cost_estimated={_show_value(row['cost_estimated'])}"
             + (" (estimated, not measured)" if row["provenance"] == "estimated" else ""))
    for name, why in sorted(exp["usage_missing_reasons"].items()):
        echo(f"  not measured: {name} (reason: {why})")
    artifact = plan.get("artifact_dir")
    echo(f"artifact dir: {_show_value(artifact)}"
         + ("" if artifact is None else "" if Path(str(artifact)).is_dir() else " (not found)"))
    echo(f"events dir: {cfg.store.runs_dir / experiment_id}")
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
        if ui.is_rich():
            ui.print_kv(
                "Experiment status",
                [
                    ("experiment", experiment_id),
                    ("state", exp["state"]),
                    ("runtime", exp["runtime_mode"]),
                    ("fictitious", str(bool(exp["fictitious"])).lower()),
                ],
            )
            ui.print_table(
                "Runs by state",
                ["state", "count"],
                [(r["state"], r["n"]) for r in runs] or [("null", 0)],
                right_align=["count"],
                status_columns=["state"],
            )
            return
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
    _write_report(_config(config), experiment_id, dest)


def _write_report(cfg: Config, experiment_id: str, dest: Path | None) -> None:
    """Build and print the report; shared by `experiment report` and the guided run."""
    from cli_agentic_society.reports import ReportBuilder, ReportError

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
