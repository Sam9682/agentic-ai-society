"""Unit tests for domain models and exported JSON Schemas."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from cli_agentic_society.domain.architecture import Architecture
from cli_agentic_society.domain.events import CASEvent
from cli_agentic_society.domain.pheromone import PheromoneTrail
from cli_agentic_society.domain.schemas import SCHEMA_MODELS, render_schema
from cli_agentic_society.domain.usage import Usage

SCHEMAS_DIR = Path(__file__).resolve().parents[2] / "schemas"

A3 = """
schema_version: 1
id: a3_pipeline
version: "0.1.0"
family: pipeline
description: Planification, résolution et critique
model_ref: baseline-model
entrypoints: [plan]
outputs: [final]
limits: {max_nodes: 8, max_steps: 12, max_revision_rounds: 3, total_tokens: 8000,
  max_llm_calls: 12, timeout_ms: 120000, max_parallel_agents: 2}
memory: {kind: session, scope: task_run}
nodes:
  - {id: plan, kind: agent, role: planner, skills: [planner], max_output_tokens: 400}
  - {id: solve, kind: agent, role: solver, skills: [solver], max_output_tokens: 1000}
edges:
  - {from: plan, to: solve, event: completed}
coordination: {kind: sequential, termination: output_ready}
"""


def test_architecture_loads_and_round_trips() -> None:
    arch = Architecture.model_validate(yaml.safe_load(A3))
    assert arch.edges[0].from_ == "plan"
    dumped = arch.model_dump(mode="json", by_alias=True)
    assert dumped["edges"][0]["from"] == "plan"
    assert Architecture.model_validate(dumped) == arch


def test_architecture_rejects_unknown_field_and_bad_limit() -> None:
    data = yaml.safe_load(A3)
    data["limits"]["total_tokens"] = 0
    with pytest.raises(ValidationError):
        Architecture.model_validate(data)
    data = yaml.safe_load(A3)
    data["surprise"] = 1
    with pytest.raises(ValidationError):
        Architecture.model_validate(data)


def test_schema_version_must_be_one() -> None:
    data = yaml.safe_load(A3)
    data["schema_version"] = 2
    with pytest.raises(ValidationError):
        Architecture.model_validate(data)


def test_usage_null_requires_reason() -> None:
    with pytest.raises(ValidationError):
        Usage(input_tokens=1, usage_provenance="reported")  # type: ignore[arg-type]
    reasons = {
        k: "not reported"
        for k in ("output_tokens", "cached_tokens", "reasoning_tokens", "cost", "currency")
    }
    u = Usage(input_tokens=1, usage_provenance="reported", missing_reasons=reasons)  # type: ignore[arg-type]
    assert u.output_tokens is None


def test_usage_cached_is_subset_of_input() -> None:
    with pytest.raises(ValidationError):
        Usage(
            input_tokens=5,
            output_tokens=1,
            cached_tokens=6,
            reasoning_tokens=0,
            cost=0.0,
            currency="USD",
            usage_provenance="measured",  # type: ignore[arg-type]
        )


def test_event_round_trip_and_type_pattern() -> None:
    raw = {
        "event_id": "e1",
        "event_type": "agent.completed",
        "timestamp": "2026-12-27T10:00:00Z",
        "experiment_id": "exp-001",
        "source": "cao",
        "payload": {"status": "completed"},
    }
    ev = CASEvent.model_validate(raw)
    assert CASEvent.model_validate_json(ev.model_dump_json()) == ev
    with pytest.raises(ValidationError):
        CASEvent.model_validate({**raw, "event_type": "bogus"})
    with pytest.raises(ValidationError):
        CASEvent.model_validate({**raw, "timestamp": "2026-12-27T10:00:00"})


def test_pheromone_trail_bounds() -> None:
    PheromoneTrail(trail_id="t", hypothesis_hash="h", strength=0.0, last_epoch=0)
    with pytest.raises(ValidationError):
        PheromoneTrail(trail_id="t", hypothesis_hash="h", strength=-1.0, last_epoch=0)


@pytest.mark.parametrize("name", sorted(SCHEMA_MODELS))
def test_exported_schema_is_current_and_versioned(name: str) -> None:
    path = SCHEMAS_DIR / f"{name}.schema.json"
    assert path.exists(), "run: python -m cli_agentic_society.domain.schemas"
    text = path.read_text(encoding="utf-8")
    assert text == render_schema(SCHEMA_MODELS[name])
    props = json.loads(text)["properties"]
    assert props["schema_version"]["const"] == 1
