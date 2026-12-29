"""JSON Schema export for the domain models.

Run ``python -m cli_agentic_society.domain.schemas`` to regenerate the packaged
``src/cli_agentic_society/data/schemas/`` directory.
"""
from __future__ import annotations

import json
from pathlib import Path

from pydantic import BaseModel

from cli_agentic_society.data import data_path
from cli_agentic_society.domain.architecture import Architecture, Limits
from cli_agentic_society.domain.events import CASEvent
from cli_agentic_society.domain.pheromone import PheromoneTrail
from cli_agentic_society.domain.plan import RunPlan
from cli_agentic_society.domain.runtime import (
    AgentHandle,
    AgentMessage,
    AgentRequest,
    AgentResult,
)
from cli_agentic_society.domain.skill import SkillSpec
from cli_agentic_society.domain.usage import Usage

SCHEMA_MODELS: dict[str, type[BaseModel]] = {
    "architecture": Architecture,
    "limits": Limits,
    "skill_spec": SkillSpec,
    "agent_request": AgentRequest,
    "agent_handle": AgentHandle,
    "agent_result": AgentResult,
    "agent_message": AgentMessage,
    "usage": Usage,
    "cas_event": CASEvent,
    "pheromone_trail": PheromoneTrail,
    "run_plan": RunPlan,
}


def render_schema(model: type[BaseModel]) -> str:
    """Deterministic JSON Schema text for one model."""
    schema = model.model_json_schema(by_alias=True)
    return json.dumps(schema, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def export_schemas(out_dir: Path) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for name, model in SCHEMA_MODELS.items():
        path = out_dir / f"{name}.schema.json"
        path.write_text(render_schema(model), encoding="utf-8", newline="\n")
        written.append(path)
    return written


if __name__ == "__main__":
    for p in export_schemas(data_path("schemas")):
        print(p)
