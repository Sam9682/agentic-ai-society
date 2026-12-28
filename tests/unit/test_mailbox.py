from __future__ import annotations

from typing import Any

import pytest

from cli_agentic_society.domain.architecture import Architecture
from cli_agentic_society.domain.runtime import Capabilities
from cli_agentic_society.engine.mailbox import Mailbox, build_message, select_channel


def _arch() -> Architecture:
    return Architecture.model_validate(
        {
            "id": "a", "version": "1", "family": "pipeline", "model_ref": "m",
            "entrypoints": ["p"], "outputs": ["s"],
            "limits": {"max_nodes": 5, "max_steps": 5, "max_revision_rounds": 0,
                       "total_tokens": 100, "max_llm_calls": 5, "timeout_ms": 1000,
                       "max_parallel_agents": 1},
            "nodes": [{"id": "p", "kind": "agent"}, {"id": "s", "kind": "agent"},
                      {"id": "c", "kind": "agent"}],
            "edges": [{"id": "e1", "from": "p", "to": "s", "message_type": "plan"}],
            "coordination": {"kind": "pipeline"},
        }
    )


def _box(max_bytes: int = 100) -> tuple[Mailbox, list[dict[str, Any]]]:
    events: list[dict[str, Any]] = []
    box = Mailbox(_arch(), experiment_id="x", run_id="r", emit=events.append,
                  max_message_bytes=max_bytes)
    for agent, node in (("ap", "p"), ("as", "s"), ("ac", "c")):
        box.register_agent(agent, node)
    return box, events


def _msg(**kw: Any):
    base: dict[str, Any] = dict(sender="ap", recipient="as", run_id="r", edge_id="e1",
                                sequence=0, type="plan", payload={"k": "v"})
    base.update(kw)
    return build_message(**base)


def test_valid_message_delivered_in_sequence() -> None:
    box, events = _box()
    assert box.submit(_msg()) is None
    assert box.submit(_msg(sequence=1)) is None
    assert len(box.inbox("as")) == 2
    assert box.violations == 0
    assert {e["event_type"] for e in events} == {"message.delivered"}


@pytest.mark.parametrize(
    ("kw", "reason"),
    [
        ({"run_id": "other"}, "wrong_run"),
        ({"sender": "ghost"}, "unknown_sender"),
        ({"edge_id": "nope"}, "unknown_edge"),
        ({"recipient": "ac"}, "off_topology"),
        ({"sender": "ac"}, "off_topology"),
        ({"type": "other"}, "wrong_message_type"),
        ({"sequence": 3}, "bad_sequence"),
    ],
)
def test_rejections(kw: dict[str, Any], reason: str) -> None:
    box, events = _box()
    rej = box.submit(_msg(**kw))
    assert rej is not None and rej.reason == reason
    assert [e["event_type"] for e in events] == ["message.rejected", "policy.violation"]
    assert box.violations == 1
    assert box.inbox("as") == []


def test_oversize_rejected_not_truncated() -> None:
    box, _ = _box(max_bytes=20)
    msg = _msg(payload={"k": "x" * 100})
    rej = box.submit(msg)
    assert rej is not None and rej.reason == "oversize"
    assert box.inbox("as") == []
    assert msg.payload == {"k": "x" * 100}


def test_hash_and_size_mismatch() -> None:
    box, _ = _box()
    bad_hash = _msg().model_copy(update={"payload_hash": "sha256:" + "0" * 64})
    assert box.submit(bad_hash).reason == "hash_mismatch"  # type: ignore[union-attr]
    bad_size = _msg().model_copy(update={"size_bytes": 1})
    assert box.submit(bad_size).reason == "size_mismatch"  # type: ignore[union-attr]
    assert box.submit(_msg()) is None  # rejected messages did not advance sequence


def test_channel_selection() -> None:
    assert select_channel(Capabilities()) == "cas_mailbox"
    assert select_channel(Capabilities(controlled_messaging=True)) == "direct"
