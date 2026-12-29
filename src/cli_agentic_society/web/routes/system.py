"""``/api/doctor`` and ``/api/config`` (redacted)."""
from __future__ import annotations

from fastapi import APIRouter

from cli_agentic_society.web import schemas, services
from cli_agentic_society.web.routes.common import Ctx, call

router = APIRouter(tags=["system"])


@router.get("/doctor", response_model=schemas.DoctorResponse)
def get_doctor(ctx: Ctx) -> schemas.DoctorResponse:
    return call(lambda: services.doctor(ctx))


@router.get("/config", response_model=schemas.ConfigResponse)
def get_config(ctx: Ctx) -> schemas.ConfigResponse:
    return call(lambda: services.config_summary(ctx))


@router.get("/manifests", response_model=schemas.ManifestList)
def get_manifests(ctx: Ctx) -> schemas.ManifestList:
    return call(lambda: services.manifests_list(ctx))
