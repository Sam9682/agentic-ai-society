"""TelemetryCollector: normalize, tag provenance, deduplicate (Requirement 11).

The collector never fabricates events. Upstream events that cannot be observed
are recorded with :meth:`TelemetryCollector.document_unobserved` and nothing is
emitted for them (11.5). Estimates are never presented as measurements (11.6).
"""
from __future__ import annotations

import threading
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from typing import Any

from cli_agentic_society.domain.events import CASEvent
from cli_agentic_society.domain.usage import USAGE_FIELDS, Usage, UsageProvenance
from cli_agentic_society.ids import new_id, parse_iso, utc_now

#: Minimum event types of the source specification (Requirement 11.4).
MINIMUM_EVENT_TYPES: frozenset[str] = frozenset(
    {
        "experiment.started",
        "experiment.completed",
        "task.started",
        "task.completed",
        "architecture.registered",
        "architecture.mutated",
        "agent.launched",
        "agent.running",
        "agent.completed",
        "agent.failed",
        "agent.cancelled",
        "llm.usage",
        "tool.called",
        "tool.completed",
        "message.sent",
        "message.rejected",
        "budget.reserved",
        "budget.consumed",
        "budget.exhausted",
        "budget.released",
        "policy.violation",
        "memory.write",
        "memory.read",
        "coordination.decision",
        "evaluation.completed",
        "search.candidate_scored",
    }
)

#: Sources allowed to claim ``measured`` usage (observed by CAS itself).
DEFAULT_MEASURED_SOURCES: frozenset[str] = frozenset({"cas"})

_INT_FIELDS = ("input_tokens", "output_tokens", "cached_tokens", "reasoning_tokens")
_PASSTHROUGH = (
    "experiment_id",
    "run_id",
    "architecture_hash",
    "task_id",
    "seed",
    "agent_id",
    "node_id",
    "external_session_id",
    "attempt_id",
    "trace_id",
    "request_id",
    "source_event_id",
    "parent_span_id",
    "duration_ms",
)


def _valid_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def normalize_usage(
    raw: Mapping[str, Any] | None,
    *,
    source: str,
    measured_sources: frozenset[str] = DEFAULT_MEASURED_SOURCES,
) -> Usage:
    """Build a Usage where every absent field is null with a reason.

    Provenance rules: an explicit value is honored, except ``measured`` which is
    downgraded to ``reported`` unless ``source`` is in ``measured_sources``.
    Without an explicit value, provenance is ``reported`` if any field is
    present, else ``unavailable``.
    """
    raw = dict(raw or {})
    reasons_in = raw.get("missing_reasons") or {}
    values: dict[str, Any] = {}
    reasons: dict[str, str] = {}

    for name in USAGE_FIELDS:
        value = raw.get(name)
        if value is None:
            reasons[name] = str(reasons_in.get(name) or f"not provided by source {source!r}")
            continue
        if name in _INT_FIELDS:
            ok = _valid_int(value)
        elif name == "cost":
            ok = isinstance(value, (int, float)) and not isinstance(value, bool) and value >= 0
        else:
            ok = isinstance(value, str) and bool(value)
        if ok:
            values[name] = value
        else:
            reasons[name] = f"invalid value from source {source!r}"

    if "cost" in values and "currency" not in values:
        del values["cost"]
        reasons["cost"] = "currency missing"
    if (
        "cached_tokens" in values
        and "input_tokens" in values
        and values["cached_tokens"] > values["input_tokens"]
    ):
        del values["cached_tokens"]
        reasons["cached_tokens"] = "inconsistent: exceeds input_tokens"
    if "currency" in values and "cost" not in values:
        # Keep currency only alongside a cost.
        del values["currency"]
        reasons["currency"] = reasons.get("cost", "no cost reported")

    declared = raw.get("usage_provenance")
    if not values:
        provenance = UsageProvenance.UNAVAILABLE
    else:
        try:
            provenance = UsageProvenance(declared) if declared else UsageProvenance.REPORTED
        except ValueError:
            provenance = UsageProvenance.REPORTED
        if provenance is UsageProvenance.UNAVAILABLE:
            provenance = UsageProvenance.REPORTED
        if provenance is UsageProvenance.MEASURED and source not in measured_sources:
            provenance = UsageProvenance.REPORTED

    return Usage(**values, usage_provenance=provenance, missing_reasons=reasons)


def _timestamp(value: Any) -> datetime:
    if value is None:
        return utc_now()  # observation time of the raw event, not a made-up event
    if isinstance(value, datetime):
        if value.tzinfo is None:
            raise ValueError("naive timestamp not allowed")
        return value.astimezone(UTC)
    if isinstance(value, str):
        return parse_iso(value)
    raise ValueError(f"unsupported timestamp type: {type(value).__name__}")


class TelemetryCollector:
    """Normalizes raw events and deduplicates them on stable identifiers."""

    def __init__(
        self,
        experiment_id: str | None = None,
        *,
        measured_sources: frozenset[str] = DEFAULT_MEASURED_SOURCES,
        sink: Callable[[CASEvent], None] | None = None,
    ) -> None:
        self._experiment_id = experiment_id
        self._measured_sources = measured_sources
        self._sink = sink
        self._seen: set[tuple[str, ...]] = set()
        self._unobserved: list[dict[str, str]] = []
        self._lock = threading.Lock()

    @property
    def unobserved(self) -> list[dict[str, str]]:
        """Documented upstream events that could not be observed (11.5)."""
        return list(self._unobserved)

    def document_unobserved(self, event_type: str, source: str, reason: str) -> None:
        """Record that an upstream event is not observable. Emits no event."""
        self._unobserved.append({"event_type": event_type, "source": source, "reason": reason})

    @staticmethod
    def _keys(source: str, event_type: str, raw: Mapping[str, Any]) -> list[tuple[str, ...]]:
        keys: list[tuple[str, ...]] = []
        if raw.get("source_event_id"):
            keys.append(("src", source, str(raw["source_event_id"])))
        if raw.get("request_id"):
            keys.append(("req", str(raw["request_id"]), event_type))
        return keys

    def ingest(self, raw_event: Mapping[str, Any], source: str) -> CASEvent | None:
        """Normalize ``raw_event``; return ``None`` for a duplicate.

        Raises ``ValueError`` if the event cannot be normalized (it is then not
        recorded as seen, so a corrected retry is accepted).
        """
        if not source:
            raise ValueError("source is required")
        event_type = raw_event.get("event_type")
        if not isinstance(event_type, str):
            raise ValueError("event_type is required")
        experiment_id = raw_event.get("experiment_id") or self._experiment_id
        if not experiment_id:
            raise ValueError("experiment_id is required")

        fields: dict[str, Any] = {
            k: raw_event[k] for k in _PASSTHROUGH if raw_event.get(k) is not None
        }
        fields["experiment_id"] = experiment_id
        usage = None
        if event_type == "llm.usage" or raw_event.get("usage") is not None:
            usage = normalize_usage(
                raw_event.get("usage"), source=source, measured_sources=self._measured_sources
            )
        event = CASEvent(
            event_id=str(raw_event.get("event_id") or new_id("evt")),
            event_type=event_type,
            timestamp=_timestamp(raw_event.get("timestamp")),
            source=source,
            usage=usage,
            payload=dict(raw_event.get("payload") or {}),
            **{k: v for k, v in fields.items()},
        )

        keys = self._keys(source, event_type, raw_event)
        with self._lock:
            if any(k in self._seen for k in keys):
                return None
            self._seen.update(keys)
        if self._sink is not None:
            self._sink(event)
        return event
