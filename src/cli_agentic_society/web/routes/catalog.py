"""Skills and architectures."""
from __future__ import annotations

from fastapi import APIRouter

from cli_agentic_society.web import schemas, services
from cli_agentic_society.web.routes.common import Ctx, call

router = APIRouter(tags=["catalog"])


@router.get("/skills", response_model=schemas.SkillList)
def list_skills(ctx: Ctx) -> schemas.SkillList:
    return call(lambda: services.skills_list(ctx))


@router.get("/skills/{name}", response_model=schemas.SkillDetail)
def show_skill(name: str, ctx: Ctx) -> schemas.SkillDetail:
    return call(lambda: services.skill_show(ctx, name))


@router.get("/architectures", response_model=schemas.ArchitectureList)
def list_architectures(ctx: Ctx) -> schemas.ArchitectureList:
    return call(lambda: services.architectures_list(ctx))


# Declared before ``/architectures/{file}`` so the literal path wins for POST.
@router.post("/architectures/validate", response_model=schemas.ValidateResponse)
def validate_architectures(
    ctx: Ctx, body: schemas.ValidateRequest | None = None
) -> schemas.ValidateResponse:
    names = body.files if body else None
    return call(lambda: services.architectures_validate(ctx, names))


@router.get("/architectures/{file}", response_model=schemas.ArchitectureDetail)
def show_architecture(file: str, ctx: Ctx) -> schemas.ArchitectureDetail:
    return call(lambda: services.architecture_show(ctx, file))
