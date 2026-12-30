"""Read-only experiment routes. Report build and export write to the default locations only."""
from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Query

from cli_agentic_society.web import schemas, services
from cli_agentic_society.web.routes.common import Ctx, call

router = APIRouter(tags=["experiments"])


@router.get("/experiments", response_model=schemas.ExperimentList)
def list_experiments(ctx: Ctx) -> schemas.ExperimentList:
    return call(lambda: services.experiments_list(ctx))


@router.get("/experiments/{experiment_id}", response_model=schemas.ExperimentDetail)
def show_experiment(experiment_id: str, ctx: Ctx) -> schemas.ExperimentDetail:
    return call(lambda: services.experiment_show(ctx, experiment_id))


@router.get("/experiments/{experiment_id}/status", response_model=schemas.ExperimentStatus)
def experiment_status(experiment_id: str, ctx: Ctx) -> schemas.ExperimentStatus:
    return call(lambda: services.experiment_status(ctx, experiment_id))


@router.get("/experiments/{experiment_id}/events", response_model=schemas.ExperimentEvents)
def experiment_events(
    experiment_id: str,
    ctx: Ctx,
    after: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=2000)] = 500,
) -> schemas.ExperimentEvents:
    """Raw events of the run (events.jsonl), read from line ``after``."""
    return call(lambda: services.experiment_events(ctx, experiment_id, after, limit))


@router.get("/experiments/{experiment_id}/report", response_model=schemas.ReportResponse)
def read_report(experiment_id: str, ctx: Ctx) -> schemas.ReportResponse:
    return call(lambda: services.report_read(ctx, experiment_id))


@router.post("/experiments/{experiment_id}/report", response_model=schemas.ReportResponse)
def build_report(experiment_id: str, ctx: Ctx) -> schemas.ReportResponse:
    return call(lambda: services.report_build(ctx, experiment_id))


@router.get("/experiments/{experiment_id}/export", response_model=schemas.ExportResponse)
def export_experiment(experiment_id: str, ctx: Ctx) -> schemas.ExportResponse:
    return call(lambda: services.experiment_export(ctx, experiment_id))


@router.get("/search/{experiment_id}/status", response_model=schemas.SearchStatus)
def search_status(experiment_id: str, ctx: Ctx) -> schemas.SearchStatus:
    return call(lambda: services.search_status(ctx, experiment_id))
