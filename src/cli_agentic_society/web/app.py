"""FastAPI application factory for ``cas web``."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, Response

from cli_agentic_society import __version__
from cli_agentic_society.web import services
from cli_agentic_society.web.jobs import JobRegistry
from cli_agentic_society.web.routes import all_routers
from cli_agentic_society.web.security import (
    generate_token,
    require_same_origin,
    require_token,
)

STATIC_DIR = Path(__file__).parent / "static"

_NOT_BUILT_HTML = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>CAS: UI not built</title></head>
<body><h1>UI not built</h1>
<p>The file <code>static/index.html</code> is missing. Build the frontend with
<code>npm run build</code> in <code>src/cli_agentic_society/web/frontend</code>.
The API is available under <code>/api</code>.</p></body></html>
"""


def create_app(
    config_path: Path | None = None,
    workspace: Path | None = None,
    runtime_override: str | None = None,
    token: str | None = None,
    static_dir: Path | None = None,
    allowed_roots: list[Path] | None = None,
) -> FastAPI:
    """Build the app. A fresh token is generated when none is given.

    ``allowed_roots`` are the folders inside which ``init`` may create a workspace
    (default: the workspace itself).
    """
    jobs = JobRegistry()

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        try:
            yield
        finally:
            await jobs.shutdown()

    app = FastAPI(
        title="CAS Web", version=__version__, docs_url=None, redoc_url=None, lifespan=lifespan
    )
    app.state.jobs = jobs
    app.state.token = token if token is not None else generate_token()
    app.state.workspace = (workspace or Path.cwd()).resolve()
    app.state.allowed_roots = [r.resolve() for r in (allowed_roots or [app.state.workspace])]
    app.state.config_path = config_path
    app.state.runtime_override = runtime_override
    static_root = (static_dir or STATIC_DIR).resolve()

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    # All /api routes (GET included) need the token; non-GET also need a same-origin Origin.
    api = APIRouter(
        prefix="/api",
        dependencies=[Depends(require_token), Depends(require_same_origin)],
    )

    @api.get("/session")
    async def session(request: Request) -> dict[str, Any]:
        state = request.app.state
        return {
            "version": __version__,
            "runtime": services.session_runtime(services.WebContext.from_state(state)).model_dump(),
            "workspace": str(state.workspace),
            "token_set": bool(state.token),
        }

    for router in all_routers:
        api.include_router(router)
    app.include_router(api)

    @app.get("/{path:path}", include_in_schema=False)
    async def spa(path: str) -> Response:
        if path == "api" or path.startswith("api/"):
            raise HTTPException(404, "not found")
        index = static_root / "index.html"
        if not index.is_file():
            return HTMLResponse(_NOT_BUILT_HTML, status_code=503)
        if path:
            target = (static_root / path).resolve()
            if target.is_relative_to(static_root) and target.is_file():
                return FileResponse(target)
        return FileResponse(index)

    return app
