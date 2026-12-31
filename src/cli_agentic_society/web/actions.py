"""Mutating services of the web API.

Same rules as ``services``: library code only (never the ``cas`` binary), failures are
``QueryError`` with the CLI message text, request paths are confined to the workspace, and there
is no fallback to the mock runtime: a run needs an explicit ``runtime`` in the request, and a
real run needs the plan hash typed again by the operator (the web form of ``--confirm``).

Blocking work (plans, runs, recovery) runs in worker threads. A run is a job; cancelling it sets
the job's stop flag, which the experiment loop polls before each run.
"""
from __future__ import annotations

import asyncio
from dataclasses import asdict, replace
from pathlib import Path
from typing import Any

from cli_agentic_society.bench import FAMILIES, tasks_path_for
from cli_agentic_society.config import Config
from cli_agentic_society.domain.plan import RunPlan
from cli_agentic_society.engine.experiment import (
    ExperimentError,
    ExperimentManager,
    ExperimentResult,
)
from cli_agentic_society.engine.recovery import RecoveryReport
from cli_agentic_society.enums import ExitCode, RuntimeMode
from cli_agentic_society.inspection import (
    QueryError,
    build_catalog,
    experiment_limits,
    load_registry,
    open_store,
    require_experiment,
)
from cli_agentic_society.operations import (
    build_and_write_plan,
    build_benchmark,
    cleanup_candidates,
    compute_plan,
    delete_artifacts,
    init_workspace,
)
from cli_agentic_society.registry.compile import CompileCollisionError, compile_skills
from cli_agentic_society.registry.validation import validate
from cli_agentic_society.runtime.factory import build_runtime_factory
from cli_agentic_society.storage.store import Store
from cli_agentic_society.web import schemas as m
from cli_agentic_society.web.jobs import Job, JobRegistry, run_in_thread
from cli_agentic_society.web.security import PathConfinementError, confine_path
from cli_agentic_society.web.services import MOCK_NOTE, WebContext

BENCHMARK_OUT = Path("benchmarks/manifests/dataset.yaml")
SKILLS_RUN_DIR = Path("runs/local/local")
SKILLS_EXPERIMENT = "local"


# ---- helpers -------------------------------------------------------------------------------


def with_runtime(ctx: WebContext, runtime: str | None) -> WebContext:
    """Context for a request. An explicit runtime must agree with a server ``--runtime``."""
    if runtime is None:
        return ctx
    if ctx.runtime_override is not None and ctx.runtime_override != runtime:
        raise QueryError(
            f"the server runs with --runtime {ctx.runtime_override}; "
            f"a request for {runtime} is refused",
            ExitCode.BUDGET_OR_SECURITY_BLOCK,
            "conflict",
        )
    return replace(ctx, runtime_override=runtime)


def plan_config(ctx: WebContext) -> Config:
    """Config for plans and runs: store paths as written, so plan hashes equal the CLI's.

    That form is relative to the cwd, so the server's cwd must be the workspace (``cas web``
    guarantees it).
    """
    if Path.cwd().resolve() != ctx.workspace.resolve():
        raise QueryError(
            f"plans and runs need the server cwd to be the workspace ({ctx.workspace})",
            ExitCode.INVALID_CONFIG,
            "conflict",
        )
    return ctx.load_config(absolute=False).cfg


def resolve_manifest(ctx: WebContext, raw: str) -> Path:
    """A manifest file inside the workspace (``..`` and outside paths are refused).

    ``GET /api/manifests`` lists bare file names from ``<workspace>/experiments``, so a bare name
    that is not a file at the workspace root is looked up in ``experiments/`` as well.
    """
    try:
        path = confine_path(ctx.workspace, raw)
        if not path.is_file() and len(Path(raw).parts) == 1:
            path = confine_path(ctx.workspace, str(Path("experiments") / raw))
    except PathConfinementError as exc:
        raise QueryError(
            f"invalid manifest path: {exc}", ExitCode.INVALID_CONFIG, "invalid"
        ) from exc
    if not path.is_file():
        raise QueryError(
            f"manifest not found: {raw}", ExitCode.INVALID_CONFIG, "not_found"
        )
    return path


def _is_real(cfg: Config) -> bool:
    return cfg.runtime is RuntimeMode.REAL


def _require_typed_hash(confirm_hash: str | None, expected: str) -> None:
    """Real mode: the request must repeat the hash the operator typed."""
    if confirm_hash is None:
        raise QueryError(
            "real runtime requires the typed plan hash (confirm_hash)",
            ExitCode.BUDGET_OR_SECURITY_BLOCK,
            "forbidden",
        )
    if confirm_hash != expected:
        raise QueryError(
            "typed plan hash does not match the plan hash", ExitCode.BUDGET_OR_SECURITY_BLOCK,
            "forbidden",
        )


# ---- init, skills sync, benchmark ---------------------------------------------------------


def workspace_init(ctx: WebContext, roots: list[Path], raw: str) -> m.InitResponse:
    """Create a workspace folder, only inside one of the allowed roots."""
    target: Path | None = None
    for root in roots:
        try:
            target = confine_path(root, raw)
            break
        except PathConfinementError:
            continue
    if target is None:
        raise QueryError(
            "directory is outside the allowed roots: " + ", ".join(str(r) for r in roots),
            ExitCode.INVALID_CONFIG,
        )
    created = init_workspace(target)
    return m.InitResponse(
        directory=str(target),
        created=created,
        next_steps=[
            f"cd {target}",
            "cp config/local.example.yaml config/local.yaml",
            "cas doctor --runtime mock",
        ],
    )


def skills_sync(ctx: WebContext, dry_run: bool) -> m.SkillsSyncResponse:
    """Compile skills into ``runs/local/local`` under the workspace (never a global location)."""
    registry = load_registry(ctx.load_config().cfg.store.skills_dir)
    try:
        planned = compile_skills(
            registry, SKILLS_EXPERIMENT, ctx.workspace / SKILLS_RUN_DIR, dry_run=dry_run
        )
    except CompileCollisionError as exc:
        raise QueryError(str(exc), ExitCode.INVALID_CONFIG) from exc
    return m.SkillsSyncResponse(
        dry_run=dry_run,
        items=[m.SkillsSyncItem(action=i.action, path=str(i.path)) for i in planned],
        message="dry-run: nothing written" if dry_run else None,
    )


def benchmark_build(ctx: WebContext, req: m.BenchmarkBuildRequest) -> m.BenchmarkBuildResponse:
    out = ctx.workspace / BENCHMARK_OUT
    if out.exists() and not req.overwrite:
        raise QueryError(
            f"{BENCHMARK_OUT} already exists; pass overwrite to replace it",
            ExitCode.INVALID_CONFIG,
            "conflict",
        )
    tasks_dir = ctx.workspace / "tasks"
    manifest = build_benchmark(
        req.seed, req.per_cell, out, tasks_dir if tasks_dir.is_dir() else None
    )
    return m.BenchmarkBuildResponse(
        path=str(out),
        tasks_path=str(tasks_path_for(out)),
        tasks=len(manifest["tasks"]),
        families=list(FAMILIES),
    )


# ---- plan ----------------------------------------------------------------------------------


def plan_response(plan: RunPlan, path: Path) -> m.PlanResponse:
    return m.PlanResponse(
        manifest_name=plan.manifest_name,
        kind=plan.kind,
        runtime=plan.runtime,
        fictitious=plan.fictitious,
        note=MOCK_NOTE if plan.fictitious else None,
        tasks=len(plan.tasks),
        phases=[ph.model_dump(mode="json") for ph in plan.phases],
        total_runs=plan.total_runs,
        max_sessions=plan.max_sessions,
        tokens_per_run=plan.tokens_per_run,
        token_ceiling=plan.token_ceiling,
        estimated_cost=plan.estimated_cost,
        cost_reason=plan.cost_reason,
        missing_capabilities=list(plan.missing_capabilities),
        blockers=list(plan.blockers),
        isolation=dict(plan.isolation),
        artifact_dir=plan.artifact_dir,
        plan_file=str(path),
        plan_hash=plan.plan_hash,
    )


def experiment_plan(ctx: WebContext, req: m.PlanRequest) -> m.PlanResponse:
    """Build and write the plan like ``cas experiment plan``. Nothing is executed."""
    ctx = with_runtime(ctx, req.runtime)
    cfg = plan_config(ctx)
    plan, path = build_and_write_plan(resolve_manifest(ctx, req.manifest), cfg)
    return plan_response(plan, path)


# ---- run and resume ------------------------------------------------------------------------


def _manager(
    cfg: Config, store: Store, job: Job | None = None, factory: Any = None,
    loop: asyncio.AbstractEventLoop | None = None,
) -> ExperimentManager:
    catalog = build_catalog(cfg, load_registry(cfg.store.skills_dir))

    def validator(arch: Any) -> list[str]:
        return [str(e) for e in validate(arch, catalog, experiment_limits(cfg, arch))]

    def started(experiment_id: str) -> None:
        if job is None:
            return
        job.experiment_id = experiment_id
        if loop is not None:
            loop.call_soon_threadsafe(job.log, f"experiment {experiment_id} started")

    return ExperimentManager(
        cfg,
        store,
        validator=validator,
        runtime_factory=factory,
        should_stop=job.stop_event.is_set if job is not None else None,
        on_experiment=started if job is not None else None,
    )


def _open(cfg: Config) -> Store:
    try:
        return Store(cfg.store.db_path, cfg.store.runs_dir, cfg.store.hidden_tests_dir)
    except Exception as exc:
        raise QueryError(f"cannot open store: {exc}", ExitCode.RUNTIME_ERROR) from exc


def _result_dict(result: ExperimentResult) -> dict[str, Any]:
    data = asdict(result)
    data["note"] = MOCK_NOTE if result.fictitious else None
    return data


def check_run(ctx: WebContext, req: m.RunRequest) -> tuple[WebContext, Config, Path, RunPlan]:
    """Every refusal that happens before a job starts. Returns what the job needs."""
    if req.runtime == "real":
        _require_typed_hash(req.confirm_hash, req.plan_hash)  # before any other work
    ctx = with_runtime(ctx, req.runtime)
    cfg = plan_config(ctx)
    manifest = resolve_manifest(ctx, req.manifest)
    if _is_real(cfg):
        _require_typed_hash(req.confirm_hash, req.plan_hash)
    plan = compute_plan(manifest, cfg)
    if req.plan_hash != plan.plan_hash:
        raise QueryError(
            f"plan hash mismatch: approved {req.plan_hash}, current plan {plan.plan_hash}; "
            "the manifest, configuration or versions changed since approval",
            ExitCode.BUDGET_OR_SECURITY_BLOCK,
            "conflict",
        )
    if plan.blockers:
        raise QueryError(
            "plan is blocked: " + "; ".join(plan.blockers), ExitCode.PREFLIGHT_BLOCKED, "conflict"
        )
    return ctx, cfg, manifest, plan


def start_run(
    registry: JobRegistry, cfg: Config, manifest: Path, plan: RunPlan
) -> Job:
    """Start the run as a job. One active job per plan until the experiment id is known."""
    real = _is_real(cfg)

    async def fn(job: Job) -> dict[str, Any]:
        loop = asyncio.get_running_loop()
        job.log(f"run started: {plan.manifest_name} (runtime {cfg.runtime.value})")
        if plan.fictitious:
            job.log(MOCK_NOTE)

        def work() -> ExperimentResult:
            factory = build_runtime_factory(cfg) if real else None
            with _open(cfg) as store:
                manager = _manager(cfg, store, job, factory, loop)
                return manager.run(manifest, plan_hash=plan.plan_hash, confirm=real)

        result = await run_in_thread(job, work)
        job.experiment_id = result.experiment_id
        job.log(f"experiment {result.experiment_id} {result.state}")
        if result.stop_reason:
            job.log(f"stopped: {result.stop_reason}")
        return _result_dict(result)

    return registry.start("run", fn, experiment_id=f"plan:{plan.plan_hash}")


def check_resume(
    ctx: WebContext, req: m.ResumeRequest, experiment_id: str
) -> tuple[Config, Path]:
    ctx = with_runtime(ctx, req.runtime)
    cfg = plan_config(ctx)
    manifest = resolve_manifest(ctx, req.manifest)
    with open_store(cfg) as store:
        row = require_experiment(store, experiment_id)
        stored_hash = str(row["plan_hash"])
    if _is_real(cfg):
        _require_typed_hash(req.confirm_hash, stored_hash)
    return cfg, manifest


def start_resume(
    registry: JobRegistry, cfg: Config, manifest: Path, experiment_id: str
) -> Job:
    real = _is_real(cfg)

    async def fn(job: Job) -> dict[str, Any]:
        loop = asyncio.get_running_loop()
        job.log(f"resume started: {experiment_id} (runtime {cfg.runtime.value})")

        def work() -> ExperimentResult:
            factory = build_runtime_factory(cfg) if real else None
            with _open(cfg) as store:
                manager = _manager(cfg, store, job, factory, loop)
                return manager.resume(experiment_id, manifest, confirm=real)

        result = await run_in_thread(job, work)
        job.log(f"experiment {result.experiment_id} {result.state}")
        if result.stop_reason:
            job.log(f"stopped: {result.stop_reason}")
        return _result_dict(result)

    return registry.start("resume", fn, experiment_id=experiment_id)


# ---- cancel --------------------------------------------------------------------------------


def _recovery_out(report: RecoveryReport) -> m.RecoveryOut:
    return m.RecoveryOut(
        experiment_id=report.experiment_id,
        state=str(report.state),
        adopted=len(report.adopted),
        cancelled=len(report.cancelled),
        missing=len(report.missing),
        runs_cancelled=len(report.runs_cancelled),
        runs_reset=len(report.runs_reset),
        reservations_settled=report.reservations_settled,
        unresolved=list(report.unresolved),
        unreleased=list(report.unreleased),
        clean=report.clean,
    )


def cancel_experiment(ctx: WebContext, experiment_id: str) -> m.RecoveryOut:
    """Release sessions and reserved budget of an experiment (as ``cas experiment cancel``)."""
    cfg = ctx.load_config().cfg
    with open_store(cfg) as store:
        require_experiment(store, experiment_id)
        manager = _manager(cfg, store)
        try:
            report = manager.cancel(experiment_id)
        except ExperimentError as exc:
            raise QueryError(str(exc), exc.exit_code) from exc
    return _recovery_out(report)


def cancel_response(
    experiment_id: str, stopped: list[str], out: m.RecoveryOut
) -> m.CancelResponse:
    clean = out.clean
    return m.CancelResponse(
        experiment_id=experiment_id,
        stopped_jobs=stopped,
        reports=[out],
        exit_code=int(ExitCode.OK if clean else ExitCode.RUNTIME_ERROR),
        message=None if clean else "some sessions could not be released; clean them up manually",
    )


# ---- cleanup -------------------------------------------------------------------------------


def cleanup(ctx: WebContext, apply: bool) -> m.CleanupResponse:
    """Retention cleanup. Dry-run unless ``apply``. Only paths under ``runs_dir`` are deleted."""
    cfg = ctx.load_config().cfg
    days, paths = cleanup_candidates(cfg)
    if days is None:
        return m.CleanupResponse(
            applied=False,
            retention_days=None,
            paths=[],
            deleted=None,
            message="retention: not configured (store.retention_days); nothing to do",
        )
    runs_root = cfg.store.runs_dir.resolve()
    safe = [p for p in paths if p.resolve().is_relative_to(runs_root) and not p.is_symlink()]
    names = [str(p) for p in safe]
    if not apply:
        return m.CleanupResponse(
            applied=False,
            retention_days=days,
            paths=names,
            deleted=None,
            message=f"{len(safe)} directories older than {days} days (apply to delete)",
        )
    deleted = delete_artifacts(safe)
    return m.CleanupResponse(
        applied=True,
        retention_days=days,
        paths=names,
        deleted=deleted,
        message=f"deleted {deleted} directories",
    )

