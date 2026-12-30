"""Shared helpers for the route modules."""
from __future__ import annotations

from collections.abc import Callable
from typing import Annotated, TypeVar

from fastapi import Depends, HTTPException, Request

from cli_agentic_society.enums import ExitCode
from cli_agentic_society.inspection import QueryError
from cli_agentic_society.web.jobs import JobRegistry
from cli_agentic_society.web.services import WebContext

T = TypeVar("T")


def get_context(request: Request) -> WebContext:
    return WebContext.from_state(request.app.state)


def get_registry_from(request: Request) -> JobRegistry:
    registry: JobRegistry = request.app.state.jobs
    return registry


Ctx = Annotated[WebContext, Depends(get_context)]


def to_http(exc: QueryError) -> HTTPException:
    """Map a service error to HTTP. The detail is the CLI message text."""
    if exc.kind == "not_found":
        return HTTPException(404, exc.message)
    if exc.kind == "forbidden":
        return HTTPException(403, exc.message)
    if exc.kind == "conflict":
        return HTTPException(409, exc.message)
    if exc.exit_code == ExitCode.RUNTIME_ERROR:
        return HTTPException(500, exc.message)
    return HTTPException(422, exc.message)


def call(fn: Callable[[], T]) -> T:
    """Run a service call and translate ``QueryError`` into an HTTP error."""
    try:
        return fn()
    except QueryError as exc:
        raise to_http(exc) from exc
