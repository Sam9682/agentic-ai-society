"""ExperimentManager: executes an approved Run_Plan (Requirements 14.3, 14.4, 14.7, 14.9,
16.1, 16.5, 16.6, 16.7).

Guarantees:

* The plan is rebuilt from the manifest and its hash is verified. A supplied ``plan_hash`` must
  match; a real run needs both ``confirm`` and the plan hash (14.3, 14.4).
* Only the approved ceiling is authorized: each run gets at most ``tokens_per_run`` and the
  experiment never consumes more than the plan's ``token_ceiling``.
* Execution status (``runs.state``) is separate from the scientific score (``evaluations``).
  A finished experiment with low scores is ``completed`` (14.7).
* The manifest, plan, versions and randomness rules are stored with the experiment, so a rerun
  of the same manifest is reproducible (14.9). Mock reruns give identical outcomes.
* Architectures are compared on identical tasks and seeds: the seed depends on the task and
  the replicate only (16.1, 16.5).
* The test split is evaluated once, only after ``freeze.json`` exists (16.6, 16.7).
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import platform
import sqlite3
import sys
import time
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from cli_agentic_society.bench.generators import GeneratedTask, canonical_json, generate_dataset
from cli_agentic_society.bench.splits import FreezeError, FreezeGate
from cli_agentic_society.bench.templates import TemplateError, load_templates
from cli_agentic_society.config import Config
from cli_agentic_society.data import AUDIT_PATH
from cli_agentic_society.domain.architecture import Architecture
from cli_agentic_society.domain.plan import PlanPhase, RunPlan
from cli_agentic_society.engine.budget import BudgetController, PreflightError, Scope
from cli_agentic_society.engine.lifecycle import ExperimentState, Lifecycle
from cli_agentic_society.engine.planner import (
    PlanError,
    build_plan,
    load_manifest,
    verify_plan_hash,
    write_plan,
)
from cli_agentic_society.engine.recovery import (
    RUN_TERMINAL,
    Recovery,
    RecoveryError,
    RecoveryReport,
)
from cli_agentic_society.engine.runner import CognitiveGraphRunner, PublicTaskView, RunOutcome
from cli_agentic_society.enums import EnforcementMode, ExitCode, RuntimeMode
from cli_agentic_society.evaluator.core import Evaluator, HiddenStore
from cli_agentic_society.evaluator.stats import paired_bootstrap
from cli_agentic_society.ids import new_id, utc_now_iso
from cli_agentic_society.registry.loader import ArchitectureLoadError, canonical_hash, load
from cli_agentic_society.registry.skills import SkillRegistry
from cli_agentic_society.runtime.audit import load_audit
from cli_agentic_society.runtime.base import RuntimeAdapter
from cli_agentic_society.runtime.mock import MockRuntime
from cli_agentic_society.runtime.selection import BackendSelection, select_backend
from cli_agentic_society.storage.store import Store

TEST_PHASE_NAMES = frozenset({"test", "final_test"})
TEST_MARKER = "test_evaluation.json"
EVALUATOR_NAME = "cas-evaluator"

RuntimeFactory = Callable[[BackendSelection], RuntimeAdapter]
ArchValidator = Callable[[Architecture], list[str]]


class ExperimentError(Exception):
    """The experiment cannot start or continue. ``exit_code`` is the CLI exit code."""

    def __init__(self, message: str, exit_code: ExitCode) -> None:
        super().__init__(message)
        self.exit_code = exit_code


class ExperimentInterrupted(ExperimentError):
    def __init__(self, experiment_id: str) -> None:
        super().__init__(f"experiment {experiment_id} interrupted", ExitCode.INTERRUPTED)
        self.experiment_id = experiment_id


@dataclass
class ExperimentResult:
    experiment_id: str
    state: str
    plan_hash: str
    manifest_hash: str
    fictitious: bool
    rerun_of: str | None
    planned_runs: int
    executed_runs: int
    run_states: dict[str, int]  # execution status
    evaluated_runs: int
    successes: int  # scientific outcome, separate from run_states
    tokens_consumed: int
    stop_reason: str | None
    comparison: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class _Job:
    phase: PlanPhase
    split: str
    arch_file: str
    arch: Architecture
    arch_hash: str
    task: GeneratedTask
    replicate: int  # logical replicate within the phase
    seed: int


def run_seed(manifest_seed: int, task_id: str, replicate: int) -> int:
    """Seed of a run. Independent of the architecture, so comparisons share seeds (16.5)."""
    digest = hashlib.sha256(f"{manifest_seed}|{task_id}|{replicate}".encode()).hexdigest()
    return int(digest[:8], 16)


def _task_prompt(task: GeneratedTask) -> str:
    return canonical_json(task.public)


class ExperimentManager:
    def __init__(
        self,
        config: Config,
        store: Store,
        *,
        validator: ArchValidator | None = None,
        skills_dir: Path | None = None,
        audit_path: Path = AUDIT_PATH,
        runtime_factory: RuntimeFactory | None = None,
        should_stop: Callable[[], bool] | None = None,
        on_experiment: Callable[[str], None] | None = None,
    ) -> None:
        self.config = config
        self.store = store
        self.lifecycle = Lifecycle(store)
        self.validator = validator
        self.skills_dir = skills_dir or config.store.skills_dir
        self.audit_path = audit_path
        self.runtime_factory = runtime_factory
        self.should_stop = should_stop
        self.on_experiment = on_experiment
        self._resuming: str | None = None

    # ---- entry point -------------------------------------------------------------------
    def run(
        self, manifest_path: Path, *, plan_hash: str | None = None, confirm: bool = False
    ) -> ExperimentResult:
        cfg = self.config
        real = cfg.runtime is RuntimeMode.REAL
        if real and not confirm:
            raise ExperimentError(
                "real runtime requires --confirm", ExitCode.BUDGET_OR_SECURITY_BLOCK
            )
        try:
            plan = build_plan(manifest_path, cfg, audit_path=self.audit_path)
            manifest, manifest_hash = load_manifest(manifest_path)
        except PlanError as exc:
            raise ExperimentError(str(exc), ExitCode.INVALID_CONFIG) from exc
        if not verify_plan_hash(plan):
            raise ExperimentError("plan hash does not match plan content", ExitCode.INVALID_CONFIG)
        if real and plan_hash is None:
            raise ExperimentError(
                "real runtime requires --plan-hash of the approved plan (see `experiment plan`)",
                ExitCode.BUDGET_OR_SECURITY_BLOCK,
            )
        if plan_hash is not None and plan_hash != plan.plan_hash:
            raise ExperimentError(
                f"plan hash mismatch: approved {plan_hash}, current plan {plan.plan_hash}; "
                "the manifest, configuration or versions changed since approval",
                ExitCode.BUDGET_OR_SECURITY_BLOCK,
            )
        if plan.blockers:
            raise ExperimentError(
                "plan is blocked: " + "; ".join(plan.blockers), ExitCode.PREFLIGHT_BLOCKED
            )
        try:
            write_plan(plan)
        except (PlanError, OSError) as exc:
            raise ExperimentError(str(exc), ExitCode.INVALID_CONFIG) from exc

        runtime, selection = self._runtime()
        jobs, tasks_used = self._prepare_jobs(plan, manifest.seed, manifest_path)
        return self._execute(plan, manifest.model_dump(mode="json"), manifest_hash, jobs,
                             tasks_used, runtime, selection, manifest.seed)

    # ---- cancel, resume ----------------------------------------------------------------
    def recovery(self, *, require_runtime: bool = False) -> Recovery:
        """Recovery bound to this process's runtime adapter, if one can be built.

        Without a runtime, sessions that exist upstream are reported as unreleased.
        """
        try:
            runtime: RuntimeAdapter | None = self._runtime()[0]
        except ExperimentError:
            if require_runtime:
                raise
            runtime = None
        return Recovery(self.store, runtime)

    def cancel(self, experiment_id: str) -> RecoveryReport:
        try:
            return asyncio.run(self.recovery().cancel(experiment_id))
        except RecoveryError as exc:
            raise ExperimentError(str(exc), ExitCode.INVALID_CONFIG) from exc

    def emergency_stop(self) -> list[RecoveryReport]:
        return asyncio.run(self.recovery().emergency_stop())

    def resume(
        self, experiment_id: str, manifest_path: Path, *, confirm: bool = False
    ) -> ExperimentResult:
        """Continue an interrupted experiment after reconciling its sessions.

        Finished runs are kept. Interrupted runs are re-executed under their run id. The plan
        must hash to the one stored with the experiment.
        """
        cfg = self.config
        real = cfg.runtime is RuntimeMode.REAL
        if real and not confirm:
            raise ExperimentError(
                "real runtime requires --confirm", ExitCode.BUDGET_OR_SECURITY_BLOCK)
        rows = self.store.query(
            "SELECT plan_hash, manifest_hash, runtime_mode, fictitious, manifest_json "
            "FROM experiments WHERE experiment_id = ?", (experiment_id,))
        if not rows:
            raise ExperimentError(f"unknown experiment: {experiment_id}", ExitCode.INVALID_CONFIG)
        stored = rows[0]
        if stored["runtime_mode"] != cfg.runtime.value:
            raise ExperimentError(
                f"experiment ran with runtime {stored['runtime_mode']}, config says "
                f"{cfg.runtime.value}; refusing to resume under another runtime",
                ExitCode.BUDGET_OR_SECURITY_BLOCK)
        try:
            plan = build_plan(manifest_path, cfg, audit_path=self.audit_path)
            manifest, manifest_hash = load_manifest(manifest_path)
        except PlanError as exc:
            raise ExperimentError(str(exc), ExitCode.INVALID_CONFIG) from exc
        if plan.plan_hash != stored["plan_hash"] or manifest_hash != stored["manifest_hash"]:
            raise ExperimentError(
                f"plan or manifest changed since experiment {experiment_id} started "
                f"(stored {stored['plan_hash']}, current {plan.plan_hash}); refusing to resume",
                ExitCode.BUDGET_OR_SECURITY_BLOCK)
        if plan.blockers:
            raise ExperimentError(
                "plan is blocked: " + "; ".join(plan.blockers), ExitCode.PREFLIGHT_BLOCKED)

        runtime, selection = self._runtime()
        recovery = Recovery(self.store, runtime)
        try:
            asyncio.run(recovery.prepare_resume(experiment_id))
        except RecoveryError as exc:
            state = self.lifecycle.experiment_state(experiment_id)
            code = (ExitCode.RUNTIME_ERROR if state is ExperimentState.RUNNING
                    else ExitCode.INVALID_CONFIG)
            raise ExperimentError(str(exc), code) from exc
        mock = cfg.runtime is RuntimeMode.MOCK
        mode = EnforcementMode.OBSERVATIONAL if mock else cfg.policy.mode
        self._resuming = experiment_id
        try:
            jobs, _ = self._prepare_jobs(plan, manifest.seed, manifest_path)
        except ExperimentError:
            raise
        finally:
            self._resuming = None
        existing: dict[tuple[str, str, int, int], tuple[str, str]] = {
            (str(r["architecture_hash"]), str(r["task_id"]), int(r["seed"]), int(r["replicate"])):
                (str(r["run_id"]), str(r["state"]))
            for r in self.store.query(
                "SELECT run_id, architecture_hash, task_id, seed, replicate, state FROM runs "
                "WHERE experiment_id = ?", (experiment_id,))}
        spent = self.store.query(
            "SELECT COALESCE(SUM(l.reserved - l.released), 0) AS n FROM budget_ledger l "
            "JOIN runs r ON r.run_id = l.run_id WHERE l.experiment_id = ? AND l.scope = 'task' "
            "AND l.dimension = 'tokens' AND r.state IN ('completed','failed','timed_out',"
            "'cancelled')", (experiment_id,))
        consumed = int(spent[0]["n"])
        stop_reason: str | None = None
        state = ExperimentState.COMPLETED
        try:
            consumed, stop_reason = asyncio.run(self._run_jobs(
                experiment_id, plan, jobs, runtime, mode, selection, existing, consumed))
            if stop_reason is not None:
                state = ExperimentState.FAILED
        except (KeyboardInterrupt, asyncio.CancelledError):
            asyncio.run(recovery.cancel(experiment_id, "interrupted"))
            raise ExperimentInterrupted(experiment_id) from None
        except Exception as exc:
            asyncio.run(recovery.cancel(experiment_id, type(exc).__name__))
            raise ExperimentError(
                f"experiment {experiment_id} failed: {type(exc).__name__}: {exc}",
                ExitCode.RUNTIME_ERROR) from exc
        self._finish(experiment_id, state, {"resumed": True, **(
            {"stop_reason": stop_reason} if stop_reason else {})})
        comparison = self._compare(experiment_id, plan, jobs, manifest.seed)
        (self.store.runs_dir / experiment_id / "comparison.json").write_text(
            json.dumps(comparison, indent=2, sort_keys=True), encoding="utf-8")
        rerun = json.loads(stored["manifest_json"] or "{}").get("rerun_of")
        return self._result(experiment_id, plan, manifest_hash, rerun, consumed, stop_reason,
                            comparison, state)

    # ---- preparation -------------------------------------------------------------------
    def _runtime(self) -> tuple[RuntimeAdapter, BackendSelection]:
        try:
            selection = select_backend(self.config, load_audit(self.audit_path))
        except Exception as exc:
            code = getattr(exc, "exit_code", ExitCode.PREFLIGHT_BLOCKED)
            raise ExperimentError(str(exc), ExitCode(code)) from exc
        if self.config.runtime is RuntimeMode.MOCK:
            return MockRuntime(), selection
        if self.runtime_factory is None:
            raise ExperimentError(
                "real runtime has no adapter wiring (transport, profiles) in this process; "
                "refusing to fall back to mock",
                ExitCode.PREFLIGHT_BLOCKED,
            )
        try:
            return self.runtime_factory(selection), selection
        except Exception as exc:
            code = getattr(exc, "exit_code", ExitCode.PREFLIGHT_BLOCKED)
            raise ExperimentError(str(exc), ExitCode(code)) from exc

    def _load_arch(self, name: str) -> tuple[Architecture, str]:
        try:
            arch = load(self.config.store.architectures_dir / name)
        except ArchitectureLoadError as exc:
            raise ExperimentError(str(exc), ExitCode.INVALID_CONFIG) from exc
        if self.validator is not None:
            errors = self.validator(arch)
            if errors:
                raise ExperimentError(
                    f"architecture {name} invalid: {'; '.join(errors)}", ExitCode.INVALID_CONFIG
                )
        return arch, canonical_hash(arch)

    def _dataset_tasks(self, manifest_path: Path, dataset: str) -> dict[str, GeneratedTask]:
        import yaml

        path = Path(dataset)
        if not path.is_absolute() and not path.exists():
            path = manifest_path.parent / dataset
        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8"))
            templates = load_templates(self.config.store.tasks_dir)
            tasks = generate_dataset(
                int(data["seed"]), int(data["tasks_per_family_difficulty"]), templates
            )
        except TemplateError as exc:
            raise ExperimentError(
                f"invalid task templates: {exc}", ExitCode.INVALID_CONFIG
            ) from exc
        except (OSError, KeyError, TypeError, ValueError, yaml.YAMLError) as exc:
            raise ExperimentError(
                f"cannot rebuild dataset {path}: {exc}", ExitCode.INVALID_CONFIG
            ) from exc
        # Drift check: runs with or without ``task_templates_hash`` in the manifest.
        expected: dict[str, Any] = {}
        entries = data.get("tasks") if isinstance(data, dict) else None
        if isinstance(entries, list):
            expected = {
                e["task_id"]: e.get("public_hash")
                for e in entries
                if isinstance(e, dict) and "task_id" in e
            }
        for t in tasks:
            want = expected.get(t.task_id)
            if want is not None and want != t.public_hash():
                raise ExperimentError(
                    f"task {t.task_id}: task texts changed since the manifest was built "
                    f"(public_hash differs; templates in {self.config.store.tasks_dir}). "
                    "Rebuild the manifest or restore the task templates.",
                    ExitCode.INVALID_CONFIG,
                )
        return {t.task_id: t for t in tasks}

    def _prepare_jobs(
        self, plan: RunPlan, manifest_seed: int, manifest_path: Path
    ) -> tuple[list[_Job], dict[str, GeneratedTask]]:
        manifest, _ = load_manifest(manifest_path)
        by_id = self._dataset_tasks(manifest_path, manifest.dataset)
        missing = [t for t in plan.tasks if t not in by_id]
        if missing:
            raise ExperimentError(f"tasks not in dataset: {missing[:3]}", ExitCode.INVALID_CONFIG)

        test_phases = [p for p in plan.phases if p.name in TEST_PHASE_NAMES]
        other_tasks = {t for p in plan.phases if p not in test_phases for t in p.task_ids}
        for p in test_phases:
            if set(p.task_ids) & other_tasks:
                raise ExperimentError(
                    f"test phase {p.name} shares tasks with other phases (split leakage)",
                    ExitCode.BUDGET_OR_SECURITY_BLOCK,
                )

        jobs: list[_Job] = []
        for phase in plan.phases:
            is_test = phase in test_phases
            names = list(phase.architectures)
            if is_test:
                names = self._frozen_architectures(plan, phase)
            elif not names:
                raise ExperimentError(
                    f"phase {phase.name} has only a candidate count; candidates come from a "
                    "search that `run` does not perform",
                    ExitCode.PREFLIGHT_BLOCKED,
                )
            loaded = [(n, *self._load_arch(n)) for n in names]
            split = "test" if is_test else "validation"
            # Identical tasks and seeds for every architecture: task and replicate outermost.
            for task_id in phase.task_ids:
                for rep in range(phase.replicates):
                    seed = run_seed(manifest_seed, task_id, rep)
                    for name, arch, h in loaded:
                        jobs.append(_Job(phase, split, name, arch, h, by_id[task_id], rep, seed))
        used = {j.task.task_id: j.task for j in jobs}
        return jobs, used

    def _test_marker_is_ours(self, run_dir: Path) -> bool:
        """The test split runs once; only the experiment that wrote the marker may resume it."""
        if self._resuming is None:
            return False
        try:
            data = json.loads((run_dir / TEST_MARKER).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return False
        return isinstance(data, dict) and data.get("experiment_id") == self._resuming

    def _frozen_architectures(self, plan: RunPlan, phase: PlanPhase) -> list[str]:
        run_dir = Path(plan.artifact_dir)
        try:
            frozen = FreezeGate(run_dir).load()
        except FreezeError as exc:
            raise ExperimentError(str(exc), ExitCode.BUDGET_OR_SECURITY_BLOCK) from exc
        if (run_dir / TEST_MARKER).exists() and not self._test_marker_is_ours(run_dir):
            raise ExperimentError(
                f"the final test of {plan.manifest_name} was already evaluated; it runs once",
                ExitCode.BUDGET_OR_SECURITY_BLOCK,
            )
        names = [str(n) for n in frozen["selected_configurations"]]
        if phase.candidates and len(names) > phase.candidates:
            raise ExperimentError(
                f"freeze selects {len(names)} configurations, phase allows {phase.candidates}",
                ExitCode.BUDGET_OR_SECURITY_BLOCK,
            )
        return names

    # ---- execution ---------------------------------------------------------------------
    def _execute(
        self, plan: RunPlan, manifest_data: dict[str, Any], manifest_hash: str, jobs: list[_Job],
        tasks_used: dict[str, GeneratedTask], runtime: RuntimeAdapter,
        selection: BackendSelection, manifest_seed: int,
    ) -> ExperimentResult:
        cfg = self.config
        mock = cfg.runtime is RuntimeMode.MOCK
        mode = EnforcementMode.OBSERVATIONAL if mock else cfg.policy.mode
        prior = self.store.query(
            "SELECT experiment_id FROM experiments WHERE manifest_hash = ? "
            "ORDER BY created_at DESC LIMIT 1", (manifest_hash,))
        rerun_of = str(prior[0]["experiment_id"]) if prior else None
        exp_id = new_id("exp")
        if self.on_experiment is not None:
            self.on_experiment(exp_id)
        record = {
            "manifest": manifest_data,
            "manifest_hash": manifest_hash,
            "plan": plan.model_dump(mode="json"),
            "versions": {
                **plan.versions,
                "python": sys.version.split()[0],
                "platform": platform.platform(),
            },
            "randomness": {
                "manifest_seed": manifest_seed,
                "run_seed_rule": "int(sha256(f'{manifest_seed}|{task_id}|{replicate}')[:8], 16)",
                "task_order": "sha256(f'{seed}|{task_id}') ascending",
                "model_nondeterminism": "real backends may not repeat outputs for equal seeds"
                if not mock else "none (mock runtime is deterministic)",
            },
            "rerun_of": rerun_of,
        }
        self._insert_experiment(exp_id, plan, manifest_hash, record, mode)
        snapshot = self.store.runs_dir / exp_id / "manifest.json"
        snapshot.parent.mkdir(parents=True, exist_ok=True)
        snapshot.write_text(json.dumps(record, indent=2, sort_keys=True), encoding="utf-8")
        lc = self.lifecycle
        lc.transition_experiment(exp_id, ExperimentState.VALIDATED)

        probe = BudgetController(self.store, exp_id, {Scope.TASK: {"tokens": plan.tokens_per_run}},
                                 mode=mode)
        try:
            probe.preflight(enforced_token_limit_verified=selection.capabilities.enforced_token_limit)
        except PreflightError as exc:
            lc.transition_experiment(exp_id, ExperimentState.BLOCKED, payload={"reason": str(exc)})
            raise ExperimentError(str(exc), ExitCode.BUDGET_OR_SECURITY_BLOCK) from exc

        self._store_tasks(plan, tasks_used, jobs)
        lc.transition_experiment(exp_id, ExperimentState.RUNNING)
        if any(j.split == "test" for j in jobs):
            marker = Path(plan.artifact_dir) / TEST_MARKER
            marker.write_text(json.dumps({"experiment_id": exp_id, "at": utc_now_iso()}),
                              encoding="utf-8")

        state = ExperimentState.COMPLETED
        stop_reason: str | None = None
        consumed = 0
        try:
            consumed, stop_reason = asyncio.run(
                self._run_jobs(exp_id, plan, jobs, runtime, mode, selection))
            if stop_reason is not None:
                state = ExperimentState.FAILED
        except (KeyboardInterrupt, asyncio.CancelledError):
            self._finish(exp_id, ExperimentState.CANCELLED, {"reason": "interrupted"})
            raise ExperimentInterrupted(exp_id) from None
        except Exception as exc:
            self._finish(exp_id, ExperimentState.FAILED, {"reason": type(exc).__name__})
            raise ExperimentError(
                f"experiment {exp_id} failed: {type(exc).__name__}: {exc}", ExitCode.RUNTIME_ERROR
            ) from exc
        self._finish(exp_id, state, {"stop_reason": stop_reason} if stop_reason else None)
        comparison = self._compare(exp_id, plan, jobs, manifest_seed)
        (Path(plan.artifact_dir)).mkdir(parents=True, exist_ok=True)
        (self.store.runs_dir / exp_id / "comparison.json").write_text(
            json.dumps(comparison, indent=2, sort_keys=True), encoding="utf-8")
        return self._result(exp_id, plan, manifest_hash, rerun_of, consumed, stop_reason,
                            comparison, state)

    def _finish(self, exp_id: str, state: ExperimentState, payload: dict[str, Any] | None) -> None:
        self.lifecycle.transition_experiment(exp_id, state, payload=payload)

    def _insert_experiment(self, exp_id: str, plan: RunPlan, manifest_hash: str,
                           record: dict[str, Any], mode: EnforcementMode) -> None:
        now = utc_now_iso()
        comparability = "observational" if mode is EnforcementMode.OBSERVATIONAL else "strict"

        def work(conn: sqlite3.Connection) -> None:
            conn.execute(
                "INSERT INTO experiments (experiment_id, name, runtime_mode, comparability, "
                "state, manifest_hash, plan_hash, manifest_json, fictitious, created_at, "
                "updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (exp_id, plan.manifest_name, plan.runtime, comparability, "draft", manifest_hash,
                 plan.plan_hash, json.dumps(record, sort_keys=True), int(plan.fictitious),
                 now, now))

        self.store.writer.run(work)

    def _store_tasks(
        self, plan: RunPlan, tasks: dict[str, GeneratedTask], jobs: list[_Job]
    ) -> None:
        hidden = HiddenStore(self.store.hidden_dir, agent_volumes=[self.store.runs_dir])
        split_of = {j.task.task_id: ("test" if j.split == "test" else "selection") for j in jobs}
        dataset = plan.versions.get("dataset_ref", "unknown")
        arch_rows = {j.arch_hash: j.arch for j in jobs}
        now = utc_now_iso()
        for t in tasks.values():
            hidden.save(t)  # hidden tests only in the secure directory (11.10)

        def work(conn: sqlite3.Connection) -> None:
            for t in tasks.values():
                conn.execute(
                    "INSERT OR IGNORE INTO tasks (task_id, dataset_version, domain, split, "
                    "structural_hash, public_json, created_at) VALUES (?,?,?,?,?,?,?)",
                    (t.task_id, dataset, t.family, split_of[t.task_id], t.structure_key,
                     canonical_json(t.public), now))
            for h, a in arch_rows.items():
                conn.execute(
                    "INSERT OR IGNORE INTO architecture_versions (architecture_hash, "
                    "architecture_id, version, family, parent_hash, spec_json, created_at) "
                    "VALUES (?,?,?,?,?,?,?)",
                    (h, a.id, a.version, a.family, None,
                     json.dumps(a.model_dump(mode="json", by_alias=True), sort_keys=True), now))

        self.store.writer.run(work)

    async def _run_jobs(
        self, exp_id: str, plan: RunPlan, jobs: list[_Job], runtime: RuntimeAdapter,
        mode: EnforcementMode, selection: BackendSelection,
        existing: dict[tuple[str, str, int, int], tuple[str, str]] | None = None,
        consumed: int = 0,
    ) -> tuple[int, str | None]:
        registry = SkillRegistry(self.skills_dir).load()
        skills = {s.name: s for s in registry.all()}
        hidden = HiddenStore(self.store.hidden_dir, agent_volumes=[self.store.runs_dir])
        gate = FreezeGate(Path(plan.artifact_dir))
        evaluator = Evaluator(hidden, freeze_gate=gate)
        backend = selection.launch_backend.value
        seen: dict[tuple[str, str], int] = defaultdict(int)
        for job in jobs:
            col = seen[(job.arch_hash, job.task.task_id)]
            seen[(job.arch_hash, job.task.task_id)] += 1
            prior = (existing or {}).get(
                (job.arch_hash, job.task.task_id, job.seed, job.replicate + col * 1000))
            if prior is not None and prior[1] in RUN_TERMINAL:
                continue  # finished before the interruption
            if self.should_stop is not None and self.should_stop():
                return consumed, "stopped_by_user"
            remaining = plan.token_ceiling - consumed
            if remaining <= 0:
                return consumed, "token_ceiling_reached"
            limit = min(plan.tokens_per_run, job.arch.limits.total_tokens, remaining)
            if prior is not None:
                run_id = prior[0]  # interrupted run: re-executed under the same run id
            else:
                run_id = new_id("run")
                self._insert_run(exp_id, run_id, job, col)
            budget = BudgetController(
                self.store, exp_id,
                {Scope.TASK: {"tokens": limit, "llm_calls": job.arch.limits.max_llm_calls}},
                mode=mode)
            started = time.monotonic()
            self._update_run(run_id, state="running", started_at=utc_now_iso())
            outcome: RunOutcome | None = None
            error: dict[str, Any] | None = None
            try:
                runner = CognitiveGraphRunner(
                    job.arch, runtime=runtime, lifecycle=self.lifecycle, budget=budget,
                    experiment_id=exp_id, run_id=run_id, backend=backend, skills=skills,
                    task=PublicTaskView.from_task({
                        "task_id": job.task.task_id, "family": job.task.family,
                        "prompt": _task_prompt(job.task)}))
                outcome = await runner.run()
                state = outcome.status
                if outcome.stop_reason:
                    error = {"stop_reason": outcome.stop_reason}
            except Exception as exc:  # run boundary: one failed run never stops the others
                state, error = "failed", {"error": type(exc).__name__, "message": str(exc)[:500]}
            consumed += budget.used(Scope.TASK, "tokens", run_id=run_id)
            self._update_run(
                run_id, state=state, finished_at=utc_now_iso(),
                duration_ms=int((time.monotonic() - started) * 1000),
                error_json=json.dumps(error, sort_keys=True) if error else None)
            if outcome is not None and state == "completed":
                self._evaluate(evaluator, run_id, job, outcome)
        return consumed, None

    def _insert_run(self, exp_id: str, run_id: str, job: _Job, column: int) -> None:
        def work(conn: sqlite3.Connection) -> None:
            conn.execute(
                "INSERT INTO runs (run_id, experiment_id, architecture_hash, task_id, seed, "
                "replicate, state) VALUES (?,?,?,?,?,?, 'pending')",
                (run_id, exp_id, job.arch_hash, job.task.task_id, job.seed,
                 job.replicate + column * 1000))

        self.store.writer.run(work)

    def _update_run(self, run_id: str, **fields: Any) -> None:
        cols = ", ".join(f"{k} = ?" for k in fields)

        def work(conn: sqlite3.Connection) -> None:
            conn.execute(f"UPDATE runs SET {cols} WHERE run_id = ?", (*fields.values(), run_id))

        self.store.writer.run(work)

    def _evaluate(self, evaluator: Evaluator, run_id: str, job: _Job, outcome: RunOutcome) -> None:
        answer: Any = None
        for node_id in job.arch.outputs:
            out = outcome.outputs.get(node_id)
            if out is not None:
                answer = out.get("answer", out)
                break
        success: int | None
        try:
            res = evaluator.evaluate(job.task.task_id, answer, split=job.split)
            score: float | None = res.score
            success = int(res.success)
            details = {k: v for k, v in res.details.items() if k != "reference"}
        except FreezeError:
            raise
        except Exception as exc:  # evaluator failure is recorded, never turned into a score
            score, success, details = None, None, {"evaluator_error": type(exc).__name__}

        def work(conn: sqlite3.Connection) -> None:
            conn.execute(
                "INSERT INTO evaluations (evaluation_id, run_id, evaluator, split, success, "
                "score, details_json, created_at) VALUES (?,?,?,?,?,?,?,?)",
                (new_id("eval"), run_id, EVALUATOR_NAME, job.split, success, score,
                 json.dumps(details, sort_keys=True), utc_now_iso()))

        self.store.writer.run(work)

    # ---- comparison and results ----------------------------------------------------------
    def _compare(self, exp_id: str, plan: RunPlan, jobs: list[_Job],
                 manifest_seed: int) -> list[dict[str, Any]]:
        """Per phase, compare architectures on identical (task, seed) keys (16.1, 16.5)."""
        rows = self.store.query(
            "SELECT r.architecture_hash AS h, r.task_id AS t, r.seed AS s, r.state AS st, "
            "e.score AS score FROM runs r LEFT JOIN evaluations e ON e.run_id = r.run_id "
            "WHERE r.experiment_id = ?", (exp_id,))
        by_key: dict[tuple[str, str, int], float] = {}
        for r in rows:
            by_key[(r["h"], r["t"], r["s"])] = float(r["score"]) if r["score"] is not None else 0.0
        out: list[dict[str, Any]] = []
        for phase in plan.phases:
            archs = sorted({j.arch_hash for j in jobs if j.phase.name == phase.name})
            keys = {
                h: {(j.task.task_id, j.seed) for j in jobs
                    if j.phase.name == phase.name and j.arch_hash == h}
                for h in archs
            }
            identical = len({frozenset(k) for k in keys.values()}) <= 1
            entry: dict[str, Any] = {
                "phase": phase.name, "architectures": archs, "identical_tasks_and_seeds": identical,
                "pairs": [],
            }
            if len(archs) >= 2 and identical:
                def per_task(h: str, phase_name: str = phase.name) -> dict[str, list[float]]:
                    acc: dict[str, list[float]] = defaultdict(list)
                    for j in jobs:
                        if j.phase.name == phase_name and j.arch_hash == h:
                            acc[j.task.task_id].append(by_key.get((h, j.task.task_id, j.seed), 0.0))
                    return dict(acc)

                base = per_task(archs[0])
                for other in archs[1:]:
                    res = paired_bootstrap(
                        base, per_task(other), n_resamples=1000, seed=manifest_seed)
                    entry["pairs"].append({
                        "a": archs[0], "b": other, "mean_diff_a_minus_b": res.mean_diff,
                        "ci95": [res.ci_low, res.ci_high], "n_tasks": res.n_tasks})
            out.append(entry)
        return out

    def _result(self, exp_id: str, plan: RunPlan, manifest_hash: str, rerun_of: str | None,
                consumed: int, stop_reason: str | None, comparison: list[dict[str, Any]],
                state: ExperimentState) -> ExperimentResult:
        states = self.store.query(
            "SELECT state, COUNT(*) AS n FROM runs WHERE experiment_id = ? GROUP BY state",
            (exp_id,))
        ev = self.store.query(
            "SELECT COUNT(*) AS n, COALESCE(SUM(success), 0) AS ok FROM evaluations e "
            "JOIN runs r ON r.run_id = e.run_id WHERE r.experiment_id = ?", (exp_id,))
        run_states = {str(r["state"]): int(r["n"]) for r in states}
        return ExperimentResult(
            experiment_id=exp_id, state=state.value, plan_hash=plan.plan_hash,
            manifest_hash=manifest_hash, fictitious=plan.fictitious, rerun_of=rerun_of,
            planned_runs=plan.total_runs, executed_runs=sum(run_states.values()),
            run_states=run_states, evaluated_runs=int(ev[0]["n"]), successes=int(ev[0]["ok"]),
            tokens_consumed=consumed, stop_reason=stop_reason, comparison=comparison)
