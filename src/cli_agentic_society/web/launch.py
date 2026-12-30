"""Guided launch as an API wizard: the web form of ``cas experiment launch``.

The CLI guide has seven numbered steps (``guide.STEP_NAMES``); the web form splits the approval
out of the run step, so there are eight:

    1 prerequisites  2 configuration  3 environment  4 preflight
    5 plan           6 approval       7 run            8 post-run

Each step is one stateless call that returns a ``LaunchStep``: outcome (passed, failed, skipped)
and the exit code the CLI would use for that failure. The pure decisions come from ``guide``
(``used_skills``, ``missing_profiles``, ``check_base_url``, ``describe_token``,
``approval_matches``, ``run_steps``). Nothing falls back to the mock runtime: ``runtime`` is part
of every request, and only the ``run`` step spends budget.
"""
from __future__ import annotations

import os
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from cli_agentic_society import guide
from cli_agentic_society.cli import DEFAULT_AUDIT
from cli_agentic_society.config import Config, ConfigError
from cli_agentic_society.domain.plan import RunPlan
from cli_agentic_society.engine.planner import PlanError, load_manifest
from cli_agentic_society.enums import ExitCode, RuntimeMode
from cli_agentic_society.inspection import (
    QueryError,
    open_store,
    require_experiment,
    run_doctor,
)
from cli_agentic_society.operations import build_and_write_plan, compute_plan
from cli_agentic_society.registry.loader import ArchitectureLoadError, load
from cli_agentic_society.runtime.audit import load_audit
from cli_agentic_society.runtime.selection import BackendSelectionError, select_backend
from cli_agentic_society.web import actions
from cli_agentic_society.web import schemas as m
from cli_agentic_society.web.services import MOCK_NOTE, WebContext

#: Web step names, in order. The CLI's ``run`` step is split into ``approval`` and ``run``.
WIZARD_STEPS: tuple[str, ...] = (
    *guide.STEP_NAMES[:5],
    "approval",
    *guide.STEP_NAMES[5:],
)
SPENDS_BUDGET: tuple[str, ...] = ("run",)
CHECK_STEPS: tuple[str, ...] = WIZARD_STEPS[:5]

PREREQUISITES: tuple[str, ...] = (
    "CAO server is running",
    "CAS skills are installed as CAO profiles",
    "provider credentials are configured in CAO",
)

Step = Callable[[], guide.StepResult]


def number_of(name: str) -> int:
    return WIZARD_STEPS.index(name) + 1


def _result(
    name: str,
    outcome: guide.StepOutcome,
    message: str = "",
    code: ExitCode = ExitCode.OK,
) -> guide.StepResult:
    return guide.StepResult(number_of(name), name, outcome, code, message)


def _failed(name: str, message: str, code: ExitCode) -> guide.StepResult:
    return _result(name, guide.StepOutcome.FAILED, message, code)


def to_step(
    res: guide.StepResult,
    *,
    fictitious: bool,
    data: dict[str, Any] | None = None,
    cancelled: bool = False,
    job: m.JobStarted | None = None,
) -> m.LaunchStep:
    return m.LaunchStep(
        step=res.step,
        name=res.name,
        outcome=res.outcome.value,
        exit_code=int(res.exit_code),
        message=res.message,
        cancelled=cancelled,
        spends_budget=res.name in SPENDS_BUDGET,
        fictitious=fictitious,
        note=MOCK_NOTE if fictitious else None,
        data=data or {},
        job=job,
    )


def step_list() -> m.LaunchStepList:
    return m.LaunchStepList(steps=list(WIZARD_STEPS), spends_budget=list(SPENDS_BUDGET))


class _Wizard:
    """One request's view: the context with the explicit runtime, its config and manifest."""

    def __init__(self, ctx: WebContext, req: m.LaunchRequest) -> None:
        self.req = req
        self.ctx = actions.with_runtime(ctx, req.runtime)
        self.cfg: Config = actions.plan_config(self.ctx)
        self.fictitious = self.cfg.runtime is RuntimeMode.MOCK
        self.real = self.cfg.runtime is RuntimeMode.REAL
        self.data: dict[str, Any] = {}
        self.cancelled = False

    def manifest(self) -> Path:
        return actions.resolve_manifest(self.ctx, self.req.manifest)

    # ---- steps ------------------------------------------------------------------------------

    def prerequisites(self) -> guide.StepResult:
        name = "prerequisites"
        if not self.real:
            return _result(name, guide.StepOutcome.SKIPPED, "mock runtime: check skipped")
        self.data["items"] = list(PREREQUISITES)
        if not self.req.acknowledged:
            self.cancelled = True
            return _failed(name, "cancelled by the operator at step 1 (prerequisites)", ExitCode.OK)
        return _result(name, guide.StepOutcome.PASSED)

    def configuration(self) -> guide.StepResult:
        name = "configuration"
        cfg = self.cfg
        self.data["runtime"] = cfg.runtime.value
        self.data["policy"] = cfg.policy.name
        if not self.real:
            return _result(name, guide.StepOutcome.PASSED, "mock runtime: cao section skipped")
        if cfg.cao is None:
            return _failed(name, "config has no `cao` section", ExitCode.INVALID_CONFIG)
        try:
            parsed, _ = load_manifest(self.manifest())
            archs = [
                load(cfg.store.architectures_dir / arch)
                for phase in parsed.phases
                for arch in phase.architectures
            ]
        except (PlanError, ArchitectureLoadError) as exc:
            return _failed(name, str(exc), ExitCode.INVALID_CONFIG)
        used = sorted(guide.used_skills(archs))
        missing = set(guide.missing_profiles(used, cfg.cao.profiles))
        self.data["skills"] = {s: ("missing" if s in missing else "ok") for s in used}
        if missing:
            return _failed(
                name,
                "no cao.profiles entry for: " + ", ".join(sorted(missing)),
                ExitCode.INVALID_CONFIG,
            )
        try:
            select_backend(cfg, load_audit(DEFAULT_AUDIT))
        except ConfigError as exc:
            return _failed(name, str(exc), ExitCode.INVALID_CONFIG)
        except BackendSelectionError as exc:
            return _failed(name, str(exc), exc.exit_code)
        return _result(name, guide.StepOutcome.PASSED)

    def environment(self, env: Mapping[str, str] | None = None) -> guide.StepResult:
        name = "environment"
        if not self.real:
            return _result(name, guide.StepOutcome.SKIPPED, "mock runtime: check skipped")
        env = os.environ if env is None else env
        url, error = guide.check_base_url(env.get("CAO_BASE_URL"))
        self.data["token"] = guide.describe_token(env)  # set or not set, never the value
        if url is None:
            return _failed(name, error or "", ExitCode.INVALID_CONFIG)
        self.data["cao_base_url"] = url
        return _result(name, guide.StepOutcome.PASSED)

    def preflight(self) -> guide.StepResult:
        name = "preflight"
        outcome = run_doctor(self.ctx.load_config().cfg, DEFAULT_AUDIT)
        self.data["checks"] = [
            {"check": c.check, "status": c.status, "detail": c.detail} for c in outcome.checks
        ]
        self.data["problems"] = list(outcome.problems)
        if outcome.fatal is not None:
            return _failed(name, outcome.fatal.message, outcome.fatal.exit_code)
        if outcome.problems:
            return _failed(
                name, f"{len(outcome.problems)} problem(s)", ExitCode.INVALID_CONFIG
            )
        return _result(name, guide.StepOutcome.PASSED)

    def plan(self) -> guide.StepResult:
        name = "plan"
        plan, path = build_and_write_plan(self.manifest(), self.cfg)
        self.data["plan"] = actions.plan_response(plan, path).model_dump(mode="json")
        if plan.blockers:
            return _failed(
                name,
                f"plan has {len(plan.blockers)} blocker(s)",
                ExitCode.BUDGET_OR_SECURITY_BLOCK,
            )
        return _result(name, guide.StepOutcome.PASSED)

    def approval(self) -> guide.StepResult:
        """Same rule as CLI step 6: real needs the typed hash, mock needs a yes."""
        name = "approval"
        block = ExitCode.BUDGET_OR_SECURITY_BLOCK
        plan = self._current_plan()
        self.data["plan_hash"] = plan.plan_hash
        self.data["token_ceiling"] = plan.token_ceiling
        if self.req.plan_hash is None or self.req.plan_hash != plan.plan_hash:
            return _failed(
                name,
                "plan hash does not match the current plan; run the plan step again",
                block,
            )
        if plan.blockers:
            return _failed(name, "plan is blocked: " + "; ".join(plan.blockers), block)
        if self.real:
            self.data["warning"] = "this run spends real budget and cannot be undone"
            typed = self.req.confirm_hash
            if typed is None or not guide.approval_matches(typed, plan.plan_hash):
                return _failed(
                    name, "typed value does not match the plan hash; nothing was run", block
                )
        elif not self.req.acknowledged:
            self.cancelled = True
            return _failed(name, "cancelled by the operator at step 6 (approval)", ExitCode.OK)
        return _result(name, guide.StepOutcome.PASSED)

    def _current_plan(self) -> RunPlan:
        return compute_plan(self.manifest(), self.cfg)


def run_wizard_step(
    ctx: WebContext, name: str, req: m.LaunchRequest, env: Mapping[str, str] | None = None
) -> m.LaunchStep:
    """One of the steps that do not start a job (everything except ``run``)."""
    w = _Wizard(ctx, req)
    fns: dict[str, Step] = {
        "prerequisites": w.prerequisites,
        "configuration": w.configuration,
        "environment": lambda: w.environment(env),
        "preflight": w.preflight,
        "plan": w.plan,
        "approval": w.approval,
    }
    return _guarded(w, name, fns[name])


def _guarded(w: _Wizard, name: str, fn: Step) -> m.LaunchStep:
    """A ``QueryError`` inside a step is a failed step carrying the CLI exit code."""
    try:
        res = fn()
    except QueryError as exc:
        res = _failed(name, exc.message, exc.exit_code)
    return to_step(res, fictitious=w.fictitious, data=w.data, cancelled=w.cancelled)


def check(
    ctx: WebContext, req: m.LaunchRequest, env: Mapping[str, str] | None = None
) -> m.LaunchCheckResponse:
    """Steps 1 to 5 in order, stopping after the first failed one (``guide.run_steps``)."""
    w = _Wizard(ctx, req)
    fns: dict[str, Step] = {
        "prerequisites": w.prerequisites,
        "configuration": w.configuration,
        "environment": lambda: w.environment(env),
        "preflight": w.preflight,
        "plan": w.plan,
    }
    out: dict[int, m.LaunchStep] = {}

    def wrap(name: str) -> Step:
        def step() -> guide.StepResult:
            w.data = {}
            w.cancelled = False
            try:
                res = fns[name]()
            except QueryError as exc:
                res = _failed(name, exc.message, exc.exit_code)
            out[res.step] = to_step(
                res, fictitious=w.fictitious, data=w.data, cancelled=w.cancelled
            )
            return res

        return step

    results = guide.run_steps([wrap(n) for n in CHECK_STEPS])
    failed = next((r for r in results if r.outcome is guide.StepOutcome.FAILED), None)
    steps = [out[r.step] for r in results]
    return m.LaunchCheckResponse(
        ok=failed is None,
        exit_code=int(failed.exit_code) if failed else 0,
        stopped_at=failed.name if failed else None,
        steps=steps,
    )


def prepare_run(
    ctx: WebContext, req: m.LaunchRequest
) -> tuple[m.LaunchStep, tuple[Config, Path, RunPlan] | None]:
    """Run-step refusals. Returns a failed step, or a passed step with what the job needs."""
    w = _Wizard(ctx, req)
    name = "run"
    block = ExitCode.BUDGET_OR_SECURITY_BLOCK
    if req.plan_hash is None:
        res = _failed(name, "plan_hash is required: run the plan step first", block)
        return to_step(res, fictitious=w.fictitious), None
    run_req = m.RunRequest(
        manifest=req.manifest,
        plan_hash=req.plan_hash,
        runtime=req.runtime,
        confirm_hash=req.confirm_hash.strip() if req.confirm_hash is not None else None,
    )
    try:
        _, cfg, manifest, plan = actions.check_run(ctx, run_req)
    except QueryError as exc:
        res = _failed(name, exc.message, exc.exit_code)
        return to_step(res, fictitious=w.fictitious), None
    ok = _result(name, guide.StepOutcome.PASSED, "run started as a job")
    return to_step(ok, fictitious=w.fictitious, data={"plan_hash": plan.plan_hash}), (
        cfg,
        manifest,
        plan,
    )


def post_run(ctx: WebContext, req: m.PostRunRequest) -> m.LaunchStep:
    """Step 8: where to read the results. Usage in real mode is null with a reason."""
    name = "post-run"
    ctx = actions.with_runtime(ctx, req.runtime)
    real = req.runtime == "real"
    try:
        cfg = ctx.load_config().cfg
        with open_store(cfg) as store:
            require_experiment(store, req.experiment_id)
    except QueryError as exc:
        res = _failed(name, exc.message, exc.exit_code)
        return to_step(res, fictitious=not real)
    base = f"/api/experiments/{req.experiment_id}"
    data: dict[str, Any] = {
        "experiment_id": req.experiment_id,
        "links": {
            "status": f"{base}/status",
            "report": f"{base}/report",
            "build_report": f"{base}/report",
            "export": f"{base}/export",
            "cancel": f"{base}/cancel",
            "resume": f"{base}/resume",
        },
    }
    if real:
        data["usage"] = None
        data["usage_reason"] = (
            "CAS has no measured source for token usage and cost from CAO; they are not measured"
        )
    return to_step(_result(name, guide.StepOutcome.PASSED), fictitious=not real, data=data)
