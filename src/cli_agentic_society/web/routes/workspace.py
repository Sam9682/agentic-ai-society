"""Mutating routes outside experiments: init, skills sync, benchmark build."""
from __future__ import annotations

from fastapi import APIRouter, Request

from cli_agentic_society.web import actions, schemas
from cli_agentic_society.web.routes.common import Ctx, call

router = APIRouter(tags=["workspace"])


@router.post("/workspace/init", response_model=schemas.InitResponse)
def init_workspace(body: schemas.InitRequest, ctx: Ctx, request: Request) -> schemas.InitResponse:
    roots = list(request.app.state.allowed_roots)
    return call(lambda: actions.workspace_init(ctx, roots, body.directory))


@router.post("/skills/sync", response_model=schemas.SkillsSyncResponse)
def sync_skills(
    ctx: Ctx, body: schemas.SkillsSyncRequest | None = None
) -> schemas.SkillsSyncResponse:
    dry_run = body.dry_run if body else True
    return call(lambda: actions.skills_sync(ctx, dry_run))


@router.post("/benchmark/build", response_model=schemas.BenchmarkBuildResponse)
def build_benchmark(
    ctx: Ctx, body: schemas.BenchmarkBuildRequest | None = None
) -> schemas.BenchmarkBuildResponse:
    req = body or schemas.BenchmarkBuildRequest()
    return call(lambda: actions.benchmark_build(ctx, req))
