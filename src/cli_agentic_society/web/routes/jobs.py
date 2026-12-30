"""``/api/jobs``: list, read and cancel jobs."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Query, Request

from cli_agentic_society.web.jobs import JobRegistry

router = APIRouter(tags=["jobs"])


def get_registry(request: Request) -> JobRegistry:
    registry: JobRegistry = request.app.state.jobs
    return registry


@router.get("/jobs")
async def list_jobs(request: Request) -> dict[str, Any]:
    """Job summaries, newest first (progress lines are left out of the list)."""
    jobs = get_registry(request).list()
    return {"jobs": [{**j.snapshot(tail=0)} for j in jobs]}


@router.get("/jobs/{job_id}")
async def read_job(
    job_id: str,
    request: Request,
    tail: Annotated[int | None, Query(ge=0, le=5000)] = None,
) -> dict[str, Any]:
    job = get_registry(request).get(job_id)
    if job is None:
        raise HTTPException(404, f"job not found: {job_id}")
    return job.snapshot(tail=tail)


@router.post("/jobs/{job_id}/cancel")
async def cancel_job(job_id: str, request: Request) -> dict[str, Any]:
    job = await get_registry(request).cancel(job_id)
    if job is None:
        raise HTTPException(404, f"job not found: {job_id}")
    return job.snapshot()
