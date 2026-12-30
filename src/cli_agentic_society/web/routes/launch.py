"""Guided launch wizard (``cas experiment launch`` as API steps). See ``web.launch``."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request, Response

from cli_agentic_society.web import actions, launch, schemas
from cli_agentic_society.web.jobs import ActiveRunError
from cli_agentic_society.web.routes.common import Ctx, get_registry_from
from cli_agentic_society.web.routes.runs import acall

router = APIRouter(prefix="/launch", tags=["launch"])


@router.get("/steps", response_model=schemas.LaunchStepList)
def list_steps() -> schemas.LaunchStepList:
    return launch.step_list()


@router.post("/check", response_model=schemas.LaunchCheckResponse)
async def check_steps(body: schemas.LaunchRequest, ctx: Ctx) -> schemas.LaunchCheckResponse:
    """Steps 1 to 5 (prerequisites to plan), stopped at the first failed step."""
    return await acall(lambda: launch.check(ctx, body))


@router.post("/run", response_model=schemas.LaunchStep, status_code=202)
async def run_step(
    body: schemas.LaunchRequest, ctx: Ctx, request: Request, response: Response
) -> schemas.LaunchStep:
    """Step 7. A refused run is a failed step (HTTP 200); an accepted one starts a job (202)."""
    step, ready = await acall(lambda: launch.prepare_run(ctx, body))
    if ready is None:
        response.status_code = 200
        return step
    cfg, manifest, plan = ready
    try:
        job = actions.start_run(get_registry_from(request), cfg, manifest, plan)
    except ActiveRunError as exc:
        raise HTTPException(409, str(exc)) from exc
    return step.model_copy(
        update={
            "job": schemas.JobStarted(
                job_id=job.id,
                kind=job.kind,
                experiment_id=job.experiment_id,
                state=job.state.value,
                fictitious=plan.fictitious,
                note=step.note,
            )
        }
    )


@router.post("/post-run", response_model=schemas.LaunchStep)
async def post_run_step(body: schemas.PostRunRequest, ctx: Ctx) -> schemas.LaunchStep:
    return await acall(lambda: launch.post_run(ctx, body))


@router.post("/{step}", response_model=schemas.LaunchStep)
async def other_step(step: str, body: schemas.LaunchRequest, ctx: Ctx) -> schemas.LaunchStep:
    """Steps 1 to 6 one at a time: prerequisites, configuration, environment, preflight,
    plan and approval."""
    if step not in launch.WIZARD_STEPS or step in ("run", "post-run"):
        raise HTTPException(404, f"unknown launch step: {step}")
    return await acall(lambda: launch.run_wizard_step(ctx, step, body))
