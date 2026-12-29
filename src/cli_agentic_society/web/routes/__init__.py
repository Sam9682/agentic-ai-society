"""Route modules, one per area. ``all_routers`` is included under the guarded ``/api`` router."""
from __future__ import annotations

from fastapi import APIRouter

from cli_agentic_society.web.routes import catalog, experiments, system

all_routers: list[APIRouter] = [system.router, catalog.router, experiments.router]
