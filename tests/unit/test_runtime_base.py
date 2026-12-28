"""Tests for RuntimeAdapter protocol and Capabilities (Req 5.1, 5.2, 5.9, 5.11)."""
import pytest

from cli_agentic_society.runtime.base import (
    CAPABILITY_FLAGS,
    Capabilities,
    ModelRecord,
    RuntimeAdapter,
)

OPS = ["preflight", "prepare_skill", "launch", "send", "wait", "cancel", "reconcile", "events"]


def test_protocol_exposes_all_operations() -> None:
    for op in OPS:
        assert callable(getattr(RuntimeAdapter, op))


def test_capabilities_default_unverified() -> None:
    caps = Capabilities()
    assert all(getattr(caps, f) is False for f in CAPABILITY_FLAGS)
    assert set(CAPABILITY_FLAGS) == {
        "enforced_token_limit", "enforced_tool_policy", "idempotent_launch",
        "structured_result", "cancel", "usage_reporting", "controlled_messaging", "sandbox",
    }


def test_missing_reports_unverified_and_rejects_unknown() -> None:
    caps = Capabilities(cancel=True)
    assert caps.missing(["cancel", "sandbox"]) == ["sandbox"]
    with pytest.raises(ValueError):
        caps.missing(["bogus"])


def test_model_record_nondeterminism_note() -> None:
    rec = ModelRecord.create("cao", "m1", {"temperature": 0.2})
    assert rec.nondeterminism_note and rec.parameters == {"temperature": 0.2}
    seeded = ModelRecord.create("mock", "m1", seed_guaranteed=True)
    assert seeded.nondeterminism_note is None
