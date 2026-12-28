from __future__ import annotations

from datetime import UTC, datetime

from hypothesis import given
from hypothesis import strategies as st

from cli_agentic_society.domain.events import CASEvent
from cli_agentic_society.telemetry.redaction import REDACTED, Redactor, secret_values_from_env


def test_key_name_rule_and_cot_drop() -> None:
    r = Redactor()
    out = r.redact(
        {"api_key": "abc", "ok": "fine", "reasoning": "private", "nested": {"Password": "x"}}
    )
    assert out == {"api_key": REDACTED, "ok": "fine", "nested": {"Password": REDACTED}}


def test_pattern_rules() -> None:
    r = Redactor()
    text = (
        "Authorization: Bearer abcdefgh12345 and sk-abcdefghijk "
        "and token=hunter2 AKIAABCDEFGHIJKLMNOP"
    )
    out = r.redact_text(text)
    for leaked in ("abcdefgh12345", "sk-abcdefghijk", "hunter2", "AKIAABCDEFGHIJKLMNOP"):
        assert leaked not in out


def test_injected_secret_in_error_and_event() -> None:
    r = Redactor(["s3cr3t-value"])
    assert "s3cr3t-value" not in r.redact_error(RuntimeError("failed with s3cr3t-value"))
    ev = CASEvent(
        event_id="e1", event_type="agent.error", timestamp=datetime.now(UTC),
        experiment_id="x", source="cao", payload={"error": "boom s3cr3t-value", "thinking": "hmm"},
    )
    red = r.redact_event(ev)
    assert red.payload == {"error": f"boom {REDACTED}"}


def test_env_secret_collection() -> None:
    assert secret_values_from_env({"MY_API_KEY": "abcd1234", "PATH": "/bin"}) == ["abcd1234"]


@given(
    secret=st.text(
        alphabet=st.characters(min_codepoint=33, max_codepoint=126), min_size=4, max_size=20
    ),
    pre=st.text(max_size=20),
    post=st.text(max_size=20),
)
def test_property_injected_secret_never_persisted(secret: str, pre: str, post: str) -> None:
    """**Validates: Requirements 10.4, 11.7**"""
    r = Redactor([secret])
    out = r.redact({"msg": f"{pre}{secret}{post}", "list": [secret], secret: 1})
    assert secret not in repr(out)
