"""Unit and property tests for TelemetryCollector (Requirement 11.1-11.6)."""
from __future__ import annotations

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from cli_agentic_society.domain.usage import USAGE_FIELDS, UsageProvenance
from cli_agentic_society.telemetry.collector import MINIMUM_EVENT_TYPES, TelemetryCollector


def raw(**kw):
    base = {"event_type": "task.started", "experiment_id": "exp1"}
    base.update(kw)
    return base


def test_normalizes_event_with_source_and_schema_version():
    ev = TelemetryCollector().ingest(raw(timestamp="2025-01-01T00:00:00Z", task_id="t1"), "mock")
    assert ev is not None
    assert ev.source == "mock" and ev.schema_version == 1 and ev.task_id == "t1"
    assert ev.timestamp.utcoffset().total_seconds() == 0
    assert ev.event_id


def test_dedup_on_source_event_id_and_request_id():
    c = TelemetryCollector()
    assert c.ingest(raw(source_event_id="a"), "cao") is not None
    assert c.ingest(raw(source_event_id="a"), "cao") is None
    assert c.ingest(raw(source_event_id="a"), "aap") is not None  # different source
    assert c.ingest(raw(event_type="llm.usage", request_id="r1"), "cao") is not None
    assert c.ingest(raw(event_type="llm.usage", request_id="r1"), "aap") is None
    assert c.ingest(raw(event_type="tool.called", request_id="r1"), "cao") is not None


def test_events_without_identifiers_are_not_deduplicated():
    c = TelemetryCollector()
    assert c.ingest(raw(), "cas") is not None
    assert c.ingest(raw(), "cas") is not None


def test_invalid_event_not_recorded_as_seen():
    c = TelemetryCollector()
    with pytest.raises(ValueError):
        c.ingest(raw(event_type="Bad Type", source_event_id="x"), "cas")
    assert c.ingest(raw(source_event_id="x"), "cas") is not None


def test_missing_usage_is_null_with_reason_and_unavailable():
    ev = TelemetryCollector().ingest(raw(event_type="llm.usage"), "cao")
    assert ev.usage.usage_provenance is UsageProvenance.UNAVAILABLE
    assert set(ev.usage.missing_reasons) == set(USAGE_FIELDS)


def test_partial_usage_reported_and_estimate_never_measured():
    c = TelemetryCollector()
    u = c.ingest(
        raw(event_type="llm.usage", usage={"input_tokens": 5, "usage_provenance": "measured"}),
        "cao",
    ).usage
    assert u.usage_provenance is UsageProvenance.REPORTED  # not a measuring source
    assert u.input_tokens == 5 and "output_tokens" in u.missing_reasons
    m = c.ingest(
        raw(event_type="llm.usage", usage={"input_tokens": 5, "usage_provenance": "measured"}),
        "cas",
    ).usage
    assert m.usage_provenance is UsageProvenance.MEASURED
    e = c.ingest(
        raw(event_type="llm.usage", usage={"input_tokens": 5, "usage_provenance": "estimated"}),
        "cas",
    ).usage
    assert e.usage_provenance is UsageProvenance.ESTIMATED


def test_inconsistent_usage_nulled_with_reason():
    u = TelemetryCollector().ingest(
        raw(event_type="llm.usage", usage={"input_tokens": 2, "cached_tokens": 9, "cost": 1.0}),
        "cao",
    ).usage
    assert u.cached_tokens is None and "cached_tokens" in u.missing_reasons
    assert u.cost is None and u.missing_reasons["cost"] == "currency missing"


def test_never_fabricates_unobserved_events():
    emitted = []
    c = TelemetryCollector(sink=emitted.append)
    c.document_unobserved("llm.usage", "cao", "no usage hook")
    assert emitted == []
    assert c.unobserved[0]["reason"] == "no usage hook"


def test_minimum_event_types_accepted():
    c = TelemetryCollector("exp1")
    for t in MINIMUM_EVENT_TYPES:
        assert c.ingest({"event_type": t}, "cas") is not None
    assert len(MINIMUM_EVENT_TYPES) == 26


@settings(deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(
    st.dictionaries(
        st.sampled_from(
            ["input_tokens", "output_tokens", "cached_tokens", "reasoning_tokens", "cost",
             "currency"]  # fmt: skip
        ),
        st.one_of(st.none(), st.integers(-5, 100), st.floats(0, 10), st.text(max_size=3)),
    ),
    st.sampled_from(["measured", "reported", "estimated", "unavailable", "bogus", None]),
    st.sampled_from(["cas", "cao"]),
)
def test_property_usage_always_valid_and_estimates_not_measured(usage, prov, source):
    """**Validates: Requirements 11.2, 11.6**"""
    ev = TelemetryCollector().ingest(
        raw(event_type="llm.usage", usage={**usage, "usage_provenance": prov}), source
    )
    u = ev.usage
    for name in USAGE_FIELDS:
        assert (getattr(u, name) is None) == (name in u.missing_reasons)
    if prov == "estimated" and any(getattr(u, n) is not None for n in USAGE_FIELDS):
        assert u.usage_provenance is UsageProvenance.ESTIMATED
    if source != "cas":
        assert u.usage_provenance is not UsageProvenance.MEASURED


@given(
    st.lists(
        st.tuples(st.sampled_from(["a", "b"]), st.sampled_from(["x", "y", "z"])), max_size=30
    )
)
def test_property_dedup_counts_unique_keys(items):
    """**Validates: Requirements 11.3**"""
    c = TelemetryCollector()
    emitted = [c.ingest(raw(source_event_id=sid), src) for src, sid in items]
    assert sum(e is not None for e in emitted) == len(set(items))
