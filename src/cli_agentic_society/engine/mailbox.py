"""Controlled Mailbox (Requirements 6.1, 6.2, 6.3, 6.4, 10.8).

Every inter-agent message goes through ``Mailbox.submit``. A message is accepted
only if sender identity, run, edge, message type, sequence, size and payload hash
all match the declared topology. Rejected messages are never altered or
truncated; they produce ``message.rejected`` and ``policy.violation`` events.

When the backend cannot constrain direct messaging (``controlled_messaging``
capability not verified), ``select_channel`` returns ``"cas_mailbox"`` and the
direct channel must stay disabled in experimental profiles.
"""
from __future__ import annotations

import hashlib
import json
import threading
from collections import defaultdict
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from cli_agentic_society.domain.architecture import Architecture, Edge
from cli_agentic_society.domain.runtime import AgentMessage, Capabilities
from cli_agentic_society.ids import new_id, utc_now

DEFAULT_MAX_MESSAGE_BYTES = 65536

EventSink = Callable[[dict[str, Any]], None]


def edge_key(edge: Edge) -> str:
    """Stable identifier of an edge: its id, else ``from->to``."""
    return edge.id or f"{edge.from_}->{edge.to}"


def payload_bytes(payload: Mapping[str, Any]) -> bytes:
    """Canonical UTF-8 JSON encoding of a payload (sorted keys, compact)."""
    return json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode("utf-8")


def payload_hash(payload: Mapping[str, Any]) -> str:
    return "sha256:" + hashlib.sha256(payload_bytes(payload)).hexdigest()


def build_message(
    *,
    sender: str,
    recipient: str,
    run_id: str,
    edge_id: str,
    sequence: int,
    type: str,
    payload: dict[str, Any],
) -> AgentMessage:
    """Build a message with correct size and hash (helper for honest senders)."""
    return AgentMessage(
        message_id=new_id("msg"),
        sender=sender,
        recipient=recipient,
        run_id=run_id,
        edge_id=edge_id,
        sequence=sequence,
        type=type,
        payload=payload,
        created_at=utc_now(),
        size_bytes=len(payload_bytes(payload)),
        payload_hash=payload_hash(payload),
    )


def select_channel(capabilities: Capabilities) -> str:
    """``"direct"`` only if the backend verifiably constrains messaging."""
    return "direct" if capabilities.controlled_messaging else "cas_mailbox"


@dataclass(frozen=True)
class Rejection:
    reason: str
    detail: str


class Mailbox:
    """Validates and delivers messages for one run."""

    def __init__(
        self,
        architecture: Architecture,
        *,
        experiment_id: str,
        run_id: str,
        emit: EventSink,
        max_message_bytes: int = DEFAULT_MAX_MESSAGE_BYTES,
    ) -> None:
        if max_message_bytes <= 0:
            raise ValueError("max_message_bytes must be positive")
        self._experiment_id = experiment_id
        self._run_id = run_id
        self._emit = emit
        self._max_bytes = max_message_bytes
        self._edges: dict[str, Edge] = {edge_key(e): e for e in architecture.edges}
        self._agents: dict[str, str] = {}  # agent_id -> node_id
        self._next_seq: dict[str, int] = defaultdict(int)
        self._inbox: dict[str, list[AgentMessage]] = defaultdict(list)
        self._violations = 0
        self._lock = threading.Lock()

    @property
    def violations(self) -> int:
        """Count of rejected messages; > 0 excludes the run from search ranking."""
        return self._violations

    def register_agent(self, agent_id: str, node_id: str) -> None:
        self._agents[agent_id] = node_id

    def inbox(self, agent_id: str) -> list[AgentMessage]:
        return list(self._inbox[agent_id])

    def _check(self, msg: AgentMessage) -> Rejection | None:
        if msg.run_id != self._run_id:
            return Rejection("wrong_run", "message run_id does not match this run")
        sender_node = self._agents.get(msg.sender)
        if sender_node is None:
            return Rejection("unknown_sender", "sender is not a registered agent")
        recipient_node = self._agents.get(msg.recipient)
        if recipient_node is None:
            return Rejection("unknown_recipient", "recipient is not a registered agent")
        edge = self._edges.get(msg.edge_id)
        if edge is None:
            return Rejection("unknown_edge", "edge is not in the declared topology")
        if edge.from_ != sender_node or edge.to != recipient_node:
            return Rejection("off_topology", "sender/recipient do not match the edge endpoints")
        if edge.message_type is not None and edge.message_type != msg.type:
            return Rejection("wrong_message_type", "type differs from the edge message_type")
        expected = self._next_seq[msg.edge_id]
        if msg.sequence != expected:
            return Rejection("bad_sequence", f"expected sequence {expected}")
        actual = len(payload_bytes(msg.payload))
        if actual > self._max_bytes or msg.size_bytes > self._max_bytes:
            return Rejection("oversize", f"payload exceeds {self._max_bytes} bytes")
        if msg.size_bytes != actual:
            return Rejection("size_mismatch", "declared size differs from payload size")
        if msg.payload_hash != payload_hash(msg.payload):
            return Rejection("hash_mismatch", "payload hash does not match payload")
        return None

    def _event(self, event_type: str, msg: AgentMessage, payload: dict[str, Any]) -> None:
        self._emit(
            {
                "event_type": event_type,
                "experiment_id": self._experiment_id,
                "run_id": self._run_id,
                "agent_id": msg.sender,
                "request_id": msg.message_id,
                "payload": payload,
            }
        )

    def submit(self, msg: AgentMessage) -> Rejection | None:
        """Deliver ``msg`` or reject it unaltered. Returns the rejection, if any."""
        with self._lock:
            rejection = self._check(msg)
            if rejection is None:
                self._next_seq[msg.edge_id] += 1
                self._inbox[msg.recipient].append(msg)
            else:
                self._violations += 1
        if rejection is None:
            self._event(
                "message.delivered",
                msg,
                {"edge_id": msg.edge_id, "recipient": msg.recipient,
                 "sequence": msg.sequence, "size_bytes": msg.size_bytes},
            )
            return None
        # Payload content is deliberately not logged, only metadata.
        info = {
            "reason": rejection.reason,
            "detail": rejection.detail,
            "edge_id": msg.edge_id,
            "recipient": msg.recipient,
            "sequence": msg.sequence,
            "size_bytes": msg.size_bytes,
        }
        self._event("message.rejected", msg, info)
        self._event("policy.violation", msg, {"policy": "mailbox", **info})
        return rejection
