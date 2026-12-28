"""Normalized CAS event (Requirements 11.1, 11.2; source spec 7.1)."""
from __future__ import annotations

from typing import Any

from pydantic import AwareDatetime, Field

from cli_agentic_society.domain.base import CasModel
from cli_agentic_society.domain.usage import Usage


class CASEvent(CasModel):
    event_id: str = Field(min_length=1)
    event_type: str = Field(pattern=r"^[a-z_]+(\.[a-z_]+)+$")
    timestamp: AwareDatetime
    experiment_id: str
    run_id: str | None = None
    architecture_hash: str | None = Field(default=None, pattern=r"^sha256:[0-9a-f]{64}$")
    task_id: str | None = None
    seed: int | None = None
    agent_id: str | None = None
    node_id: str | None = None
    external_session_id: str | None = None
    attempt_id: str | None = None
    trace_id: str | None = None
    source: str = Field(min_length=1)
    request_id: str | None = None
    source_event_id: str | None = None
    parent_span_id: str | None = None
    usage: Usage | None = None
    duration_ms: int | None = Field(default=None, ge=0)
    payload: dict[str, Any] = Field(default_factory=dict)
