"""Bounded scheduler (Requirements 7.1, 9.5).

Holds the structural counters of one run (steps, executed nodes), the parallelism bound
(``asyncio.Semaphore(max_parallel_agents)``) and the run deadline. It never launches
anything itself: the runner decides what to run and the scheduler only bounds it.
"""
from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from typing import TypeVar

T = TypeVar("T")


class BoundedScheduler:
    def __init__(
        self, *, max_parallel: int, max_steps: int, max_nodes: int, timeout_ms: int,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if min(max_parallel, max_steps, max_nodes, timeout_ms) <= 0:
            raise ValueError("scheduler bounds must be positive")
        self.max_parallel = max_parallel
        self.max_steps = max_steps
        self.max_nodes = max_nodes
        self.timeout_ms = timeout_ms
        self._clock = clock
        self._start = clock()
        self._sem = asyncio.Semaphore(max_parallel)
        self.steps = 0
        self._nodes: set[str] = set()
        self.running = 0
        self.max_running = 0

    # ---- deadline ----------------------------------------------------------------------
    def elapsed_ms(self) -> int:
        return int((self._clock() - self._start) * 1000)

    def remaining_ms(self) -> int:
        return max(self.timeout_ms - self.elapsed_ms(), 0)

    @property
    def expired(self) -> bool:
        return self.remaining_ms() <= 0

    # ---- counters ----------------------------------------------------------------------
    @property
    def nodes(self) -> int:
        return len(self._nodes)

    def try_count(self, node_id: str) -> str | None:
        """Count one step for ``node_id``; return a refusal reason or None if admitted.

        Nothing is counted on refusal. ``max_nodes`` bounds distinct nodes executed.
        """
        if self.steps >= self.max_steps:
            return f"max_steps {self.max_steps} reached"
        if node_id not in self._nodes and len(self._nodes) >= self.max_nodes:
            return f"max_nodes {self.max_nodes} reached"
        self.steps += 1
        self._nodes.add(node_id)
        return None

    # ---- parallelism -------------------------------------------------------------------
    async def run(self, fn: Callable[[], Awaitable[T]]) -> T:
        """Run ``fn`` while holding one of the ``max_parallel`` slots."""
        async with self._sem:
            self.running += 1
            self.max_running = max(self.max_running, self.running)
            try:
                return await fn()
            finally:
                self.running -= 1
