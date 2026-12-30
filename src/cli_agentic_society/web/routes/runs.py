"""Mutating experiment routes: plan, run, resume, cancel, cleanup."""
from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import TypeVar

from fastapi import APIRouter, HTTPException, Request

from cli_agentic_society.inspection import QueryError
from cli_agentic_society.web import actions, schemas
from cli_agentic_society.web.jobs import ActiveRunError, Job
from cli_agentic_society.web.routes.common import Ctx, call, get_registry_from, to_http
from cli_agentic_society.web.services import MOCK_NOTE

router = APIRouter(tags=["runs"])
T = TypeVar("T")


async def acall(fn: Callable[[], T]) -> T:
    """Run a blocking service call in a worker thread and map ``QueryError`` to HTTP."""
    try:
        return await asyncio.to_thread(fn)
    except QueryError as exc:
        raise to_http(exc) from exc


def _started(job: Job, fictitious: bool) -> schemas.JobStarted:
    return schemas.JobStarted(
        job_id=job.id,
        kind=job.kind,
        experiment_id=job.experiment_id,
        state=job.state.value,
        fictitious=fictitious,
        note=MOCK_NOTE if fictitious else None,
    )


@router.post("/experiments/plan", response_model=schemas.PlanResponse)
def plan_experiment(body: schemas.PlanRequest, ctx: Ctx) -> schemas.PlanResponse:
    """Build the plan and return it with its hash and blockers. Nothing is executed."""
    return call(lambda: actions.experiment_plan(ctx, body))


@router.post("/experiments/run", response_model=schemas.JobStarted, status_code=202)
async def run_experiment(
    body: schemas.RunRequest, ctx: Ctx, request: Request
) -> schemas.JobStarted:
    _, cfg, manifest, plan = await acall(lambda: actions.check_run(ctx, body))
    try:
        job = actions.start_run(get_registry_from(request), cfg, manifest, plan)
    except ActiveRunError as exc:
        raise HTTPException(409, str(exc)) from exc
    return _started(job, plan.fictitious)


@router.post("/experiments/cleanup", response_model=schemas.CleanupResponse)
def cleanup_experiments(
    ctx: Ctx, body: schemas.CleanupRequest | None = None
) -> schemas.CleanupResponse:
    apply = body.apply if body else False
    return call(lambda: actions.cleanup(ctx, apply))


@router.post(
    "/experiments/{experiment_id}/resume", response_model=schemas.JobStarted, status_code=202
)
async def resume_experiment(
    experiment_id: str, body: schemas.ResumeRequest, ctx: Ctx, request: Request
) -> schemas.JobStarted:
    cfg, manifest = await acall(lambda: actions.check_resume(ctx, body, experiment_id))
    try:
        job = actions.start_resume(get_registry_from(request), cfg, manifest, experiment_id)
    except ActiveRunError as exc:
        raise HTTPException(409, str(exc)) from exc
    return _started(job, body.runtime == "mock")


@router.post("/experiments/{experiment_id}/cancel", response_model=schemas.CancelResponse)
async def cancel_experiment(
    experiment_id: str, ctx: Ctx, request: Request
) -> schemas.CancelResponse:
    """Stop an active job of the experiment, then release its sessions and reserved budget."""
    registry = get_registry_from(request)
    stopped: list[str] = []
    for job in registry.list():
        if job.active and job.experiment_id == experiment_id:
            await registry.cancel(job.id)
            stopped.append(job.id)
    out = await acall(lambda: actions.cancel_experiment(ctx, experiment_id))
    return actions.cancel_response(experiment_id, stopped, out)
