"""Blackboard MemoryStore for the A6 family (Requirements 3.11, 7.5, 7.7).

A `MemoryStore` is bound to one scope `(architecture_hash, task_id, run_id)`. Items live only in
the store of their scope, so memory never crosses tasks, runs or architectures. `MemoryHub`
hands out one store per scope and never shares items between them.

Items are typed, carry provenance and a public score, and expire after an optional TTL.
Every read is traced with a `memory.read` event naming the items returned, and every write with
a `memory.write` event. Relevance is deterministic: token overlap with the query, then public
score, then insertion order, then id. Only public data is stored: callers pass a `public_score`
and never hidden-test results.
"""
from __future__ import annotations

import re
import time
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

EventSink = Callable[[dict[str, Any]], None]
Clock = Callable[[], float]

_TOKEN = re.compile(r"[a-z0-9_]+")


class ItemKind(StrEnum):
    HYPOTHESIS = "hypothesis"
    EVIDENCE = "evidence"
    PARTIAL_RESULT = "partial_result"
    CRITIQUE = "critique"
    PLAN = "plan"
    VERDICT = "verdict"


class MemoryError_(ValueError):  # noqa: N801 - avoids shadowing the builtin MemoryError
    """Invalid memory operation (bad kind, score or TTL)."""


@dataclass(frozen=True)
class Provenance:
    """Who produced an item and from which items it derives."""

    node_id: str
    agent_id: str | None = None
    source_item_ids: tuple[str, ...] = ()


@dataclass(frozen=True)
class MemoryItem:
    item_id: str
    kind: ItemKind
    content: str
    provenance: Provenance
    public_score: float | None
    created_at: float
    ttl_s: float | None
    seq: int

    def expired(self, now: float) -> bool:
        return self.ttl_s is not None and now >= self.created_at + self.ttl_s


@dataclass(frozen=True)
class Scope:
    architecture_hash: str
    task_id: str
    run_id: str | None = None


def tokens(text: str) -> frozenset[str]:
    return frozenset(_TOKEN.findall(text.lower()))


def relevance(query: str, content: str) -> float:
    """Jaccard overlap of lowercase word tokens; 0.0 when either side is empty."""
    q, c = tokens(query), tokens(content)
    if not q or not c:
        return 0.0
    return len(q & c) / len(q | c)


@dataclass
class MemoryStore:
    scope: Scope
    emit: EventSink | None = None
    clock: Clock = time.monotonic
    default_ttl_s: float | None = None
    max_items: int = 1000
    _items: dict[str, MemoryItem] = field(default_factory=dict, init=False, repr=False)
    _seq: int = field(default=0, init=False, repr=False)

    def _trace(self, event_type: str, node_id: str | None, **payload: Any) -> None:
        if self.emit is None:
            return
        ev: dict[str, Any] = {
            "event_type": event_type,
            "architecture_hash": self.scope.architecture_hash,
            "task_id": self.scope.task_id,
            "payload": payload,
        }
        if self.scope.run_id:
            ev["run_id"] = self.scope.run_id
        if node_id:
            ev["node_id"] = node_id
        self.emit(ev)

    def purge_expired(self) -> list[str]:
        now = self.clock()
        gone = sorted(i for i, it in self._items.items() if it.expired(now))
        for item_id in gone:
            del self._items[item_id]
        return gone

    def write(
        self,
        kind: ItemKind | str,
        content: str,
        provenance: Provenance,
        *,
        public_score: float | None = None,
        ttl_s: float | None = None,
    ) -> MemoryItem:
        try:
            kind = ItemKind(kind)
        except ValueError:
            raise MemoryError_(f"unknown item kind {kind!r}") from None
        if public_score is not None and not 0.0 <= public_score <= 1.0:
            raise MemoryError_("public_score must be within [0, 1]")
        ttl = self.default_ttl_s if ttl_s is None else ttl_s
        if ttl is not None and ttl <= 0:
            raise MemoryError_("ttl_s must be positive")
        self.purge_expired()
        if len(self._items) >= self.max_items:
            raise MemoryError_(f"blackboard is full ({self.max_items} items)")
        for src in provenance.source_item_ids:
            if src not in self._items:
                raise MemoryError_(f"provenance references unknown item {src!r}")
        self._seq += 1
        item = MemoryItem(
            item_id=f"mem_{self._seq:06d}",
            kind=kind,
            content=content,
            provenance=provenance,
            public_score=public_score,
            created_at=self.clock(),
            ttl_s=ttl,
            seq=self._seq,
        )
        self._items[item.item_id] = item
        self._trace(
            "memory.write", provenance.node_id, item_id=item.item_id, kind=kind.value,
            public_score=public_score, ttl_s=ttl, sources=list(provenance.source_item_ids),
        )
        return item

    def read(
        self,
        reader_node_id: str,
        query: str = "",
        *,
        kinds: Iterable[ItemKind | str] | None = None,
        limit: int = 5,
        min_score: float | None = None,
    ) -> list[MemoryItem]:
        """Return up to `limit` live items ranked deterministically, and trace the read."""
        if limit <= 0:
            raise MemoryError_("limit must be positive")
        wanted = {ItemKind(k) for k in kinds} if kinds is not None else None
        self.purge_expired()
        cands = [
            it for it in self._items.values()
            if (wanted is None or it.kind in wanted)
            and (
                min_score is None
                or (it.public_score is not None and it.public_score >= min_score)
            )
        ]
        cands.sort(
            key=lambda it: (
                -relevance(query, it.content),
                -(it.public_score if it.public_score is not None else -1.0),
                it.seq,
                it.item_id,
            )
        )
        out = cands[:limit]
        self._trace(
            "memory.read", reader_node_id, item_ids=[it.item_id for it in out],
            query_tokens=len(tokens(query)), returned=len(out),
        )
        return out

    def get(self, item_id: str) -> MemoryItem | None:
        self.purge_expired()
        return self._items.get(item_id)

    def __len__(self) -> int:
        self.purge_expired()
        return len(self._items)

    def snapshot(self) -> list[Mapping[str, Any]]:
        self.purge_expired()
        return [
            {"item_id": it.item_id, "kind": it.kind.value, "public_score": it.public_score,
             "node_id": it.provenance.node_id, "seq": it.seq}
            for it in sorted(self._items.values(), key=lambda i: i.seq)
        ]


class MemoryHub:
    """One independent `MemoryStore` per scope. Stores never share items."""

    def __init__(self, emit: EventSink | None = None, clock: Clock = time.monotonic,
                 default_ttl_s: float | None = None) -> None:
        self._emit = emit
        self._clock = clock
        self._ttl = default_ttl_s
        self._stores: dict[Scope, MemoryStore] = {}

    def store_for(self, scope: Scope) -> MemoryStore:
        store = self._stores.get(scope)
        if store is None:
            store = MemoryStore(scope, emit=self._emit, clock=self._clock,
                                default_ttl_s=self._ttl)
            self._stores[scope] = store
        return store

    def discard(self, scope: Scope) -> None:
        self._stores.pop(scope, None)
