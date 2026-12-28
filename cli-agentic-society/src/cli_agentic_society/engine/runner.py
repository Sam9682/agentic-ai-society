"""Cognitive graph runner (Requirements 7.1, 7.2, 7.7, 7.8, 7.9, 9.5).

Nodes run in waves. A wave is the ordered list of nodes made ready by the previous wave
(entrypoints first, then successors in edge declaration order). For each node of a wave, in
that order, the runner:

1. traces a ``policy.decision`` event (before anything is applied);
2. counts the step and node against ``max_steps`` / ``max_nodes``;
3. under the ``max_parallel_agents`` semaphore, reserves budget with the BudgetController
   (refusal stops the run), creates the agent run, launches, waits with a timeout, reconciles.

An overrun of the run budget, a refused reservation or the run deadline cancels the sessions
still in flight (their cleanup cancels the upstream session) and ends the run.

``PublicTaskView`` is the only way task data reaches ``AgentRequest.public_task``. It has no
field for hidden tests, scores or verdicts, so they cannot be forwarded by construction.
Memory (7.7) is per runner: a runner serves one run, and inputs flow only along declared edges.
"""
from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from pydantic import Field

from cli_agentic_society.domain.architecture import Architecture, Edge, Node, NodeKind
from cli_agentic_society.domain.base import CasModel
from cli_agentic_society.domain.runtime import (
    AgentHandle,
    AgentRequest,
    AgentResult,
    ReservedBudget,
    ResultStatus,
)
from cli_agentic_society.domain.skill import SkillSpec
from cli_agentic_society.engine.budget import BudgetController, Scope
from cli_agentic_society.engine.lifecycle import AgentState, Lifecycle, Session
from cli_agentic_society.engine.mailbox import Mailbox, build_message, edge_key
from cli_agentic_society.engine.scheduler import BoundedScheduler
from cli_agentic_society.ids import new_id, utc_now_iso
from cli_agentic_society.registry.conditions import (
    DEFAULT_FIELDS,
    ConditionError,
    evaluate,
    parse_condition,
)
from cli_agentic_society.registry.functions import resolve_function
from cli_agentic_society.runtime.base import RuntimeAdapter

_PLACEHOLDER_HASH = "sha256:" + "0" * 64


class PublicTaskView(CasModel):
    """Whitelist of task data an agent may see. Hidden data has no field here."""

    task_id: str
    family: str | None = None
    prompt: str
    public_signals: dict[str, Any] = Field(default_factory=dict)

    @classmethod
    def from_task(cls, task: Mapping[str, Any]) -> PublicTaskView:
        """Copy only whitelisted keys; every other key (hidden tests, verdicts) is dropped."""
        keys = ("task_id", "family", "prompt", "public_signals")
        return cls.model_validate({k: task[k] for k in keys if k in task})

    def to_public_task(self) -> dict[str, Any]:
        return self.model_dump(exclude={"schema_version"})


@dataclass(frozen=True)
class Decision:
    """A scheduling decision, traced before it is applied."""

    step: int
    node_id: str
    action: str
    reserve: dict[str, int]
    reason: str


@dataclass
class NodeResult:
    node_id: str
    status: str  # a ResultStatus value
    output: dict[str, Any] | None = None
    agent_id: str | None = None


@dataclass
class RunOutcome:
    status: str  # completed | failed | timed_out | budget_exceeded | blocked
    stop_reason: str | None
    outputs: dict[str, dict[str, Any]]
    activations: list[str]  # node ids in activation (decision) order
    steps: int
    nodes: int
    max_parallel_observed: int
    results: list[NodeResult] = field(default_factory=list)


class CognitiveGraphRunner:
    def __init__(
        self,
        architecture: Architecture,
        *,
        runtime: RuntimeAdapter,
        lifecycle: Lifecycle,
        budget: BudgetController,
        experiment_id: str,
        run_id: str,
        task: PublicTaskView,
        backend: str,
        skills: Mapping[str, SkillSpec] | None = None,
        max_message_bytes: int | None = None,
    ) -> None:
        self.arch = architecture
        self.runtime = runtime
        self.lifecycle = lifecycle
        self.store = lifecycle.store
        self.budget = budget
        self.experiment_id = experiment_id
        self.run_id = run_id
        self.task = task
        self.backend = backend
        self.skills = dict(skills or {})
        lim = architecture.limits
        self.sched = BoundedScheduler(
            max_parallel=lim.max_parallel_agents, max_steps=lim.max_steps,
            max_nodes=lim.max_nodes, timeout_ms=lim.timeout_ms)
        self._nodes: dict[str, Node] = {n.id: n for n in architecture.nodes}
        self._conditions = {
            edge_key(e): parse_condition(e.condition) for e in architecture.edges if e.condition}
        mb_kwargs = {} if max_message_bytes is None else {"max_message_bytes": max_message_bytes}
        self.mailbox = Mailbox(
            architecture, experiment_id=experiment_id, run_id=run_id, emit=self._sink,
            **mb_kwargs)
        for n in architecture.nodes:
            self.mailbox.register_agent(n.id, n.id)
        self._edge_count: dict[str, int] = {}
        # A resumed run continues attempt numbers, so idempotency keys of earlier (reconciled
        # or cancelled) sessions are never reused.
        self._attempts: dict[str, int] = {
            str(r["node_id"]): int(r["n"]) for r in self.store.query(
                "SELECT node_id, MAX(attempt) AS n FROM agent_runs WHERE run_id = ? "
                "GROUP BY node_id", (run_id,))}
        self._inputs: dict[str, dict[str, Any]] = {}
        self._stop_reason: str | None = None
        self._stop_status = "failed"

    # ---- events ------------------------------------------------------------------------
    def _sink(self, event: dict[str, Any]) -> None:
        ev = {"event_id": new_id("evt"), "schema_version": 1, "timestamp": utc_now_iso(),
              "source": "cas", **event}
        self.store.append_event(ev)

    def _emit(self, event_type: str, node_id: str | None = None,
              agent_id: str | None = None, **payload: Any) -> None:
        ev: dict[str, Any] = {"event_type": event_type, "experiment_id": self.experiment_id,
                              "run_id": self.run_id, "payload": payload}
        if node_id:
            ev["node_id"] = node_id
        if agent_id:
            ev["agent_id"] = agent_id
        self._sink(ev)

    def _request_stop(self, reason: str, status: str) -> None:
        if self._stop_reason is None:
            self._stop_reason, self._stop_status = reason, status

    # ---- main loop ---------------------------------------------------------------------
    async def run(self) -> RunOutcome:
        frontier = list(self.arch.entrypoints)
        activations: list[str] = []
        results: list[NodeResult] = []
        outputs: dict[str, dict[str, Any]] = {}
        while frontier and self._stop_reason is None:
            if self.sched.expired:
                self._request_stop("timeout", "timed_out")
                break
            wave: list[tuple[str, asyncio.Future[NodeResult]]] = []
            for node_id in frontier:
                decision = self._decide(node_id)
                reason = self.sched.try_count(node_id)
                if reason is not None:
                    self._emit("policy.violation", node_id, policy="structural_limit",
                               reason=reason)
                    self._request_stop(reason, "blocked")
                    break
                activations.append(node_id)
                wave.append((node_id, asyncio.ensure_future(
                    self.sched.run(self._thunk(decision)))))
            await self._await_wave([f for _, f in wave])
            done: list[NodeResult] = []
            for _, fut in wave:
                if fut.cancelled() or fut.exception() is not None:
                    continue
                done.append(fut.result())
            results.extend(done)
            for r in done:
                if r.status == ResultStatus.COMPLETED.value and r.output is not None:
                    outputs[r.node_id] = r.output
            frontier = [] if self._stop_reason else self._route(done)
        return self._outcome(activations, results, outputs)

    def _thunk(self, decision: Decision) -> Callable[[], Awaitable[NodeResult]]:
        async def call() -> NodeResult:
            return await self._execute(decision)

        return call

    def _decide(self, node_id: str) -> Decision:
        lim = self.arch.limits
        reserve = {}
        if self._nodes[node_id].kind is NodeKind.AGENT:
            reserve = {"tokens": max(lim.total_tokens // lim.max_steps, 1), "llm_calls": 1}
        dec = Decision(step=self.sched.steps + 1, node_id=node_id, action="activate",
                       reserve=reserve, reason="edge_event_or_entrypoint")
        self._emit("policy.decision", node_id, step=dec.step, action=dec.action,
                   reserve=dec.reserve, reason=dec.reason)
        return dec

    async def _await_wave(self, futures: list[asyncio.Future[NodeResult]]) -> None:
        pending = set(futures)
        try:
            while pending:
                timeout = self.sched.remaining_ms() / 1000
                done, pending = await asyncio.wait(
                    pending, timeout=timeout, return_when=asyncio.FIRST_COMPLETED)
                if not done:
                    self._request_stop("timeout", "timed_out")
                if self.sched.expired and pending:
                    self._request_stop("timeout", "timed_out")
                if self._stop_reason is not None and pending:
                    for f in pending:
                        f.cancel()
                    await asyncio.gather(*pending, return_exceptions=True)
                    return
        except asyncio.CancelledError:
            for f in pending:
                f.cancel()
            await asyncio.gather(*pending, return_exceptions=True)
            raise

    def _outcome(self, activations: list[str], results: list[NodeResult],
                 outputs: dict[str, dict[str, Any]]) -> RunOutcome:
        if self._stop_reason is not None:
            status = self._stop_status
        elif any(o in outputs for o in self.arch.outputs):
            status = "completed"
        else:
            status = "failed"
        return RunOutcome(
            status=status, stop_reason=self._stop_reason, outputs=outputs,
            activations=activations, steps=self.sched.steps, nodes=self.sched.nodes,
            max_parallel_observed=self.sched.max_running, results=results)

    # ---- node execution ----------------------------------------------------------------
    async def _execute(self, decision: Decision) -> NodeResult:
        node = self._nodes[decision.node_id]
        inputs = self._inputs.pop(node.id, {})
        if node.kind is NodeKind.AGENT:
            return await self._run_agent(decision, node, inputs)
        return self._run_function(node, inputs)

    def _run_function(self, node: Node, inputs: dict[str, Any]) -> NodeResult:
        try:
            fn = resolve_function(node.kind, node.function or "")
            raw = fn(inputs, node.params)
        except Exception as exc:  # noqa: BLE001 - node boundary (includes UnknownFunctionError)
            self._emit("node.failed", node.id, error=type(exc).__name__)
            return NodeResult(node.id, ResultStatus.FAILED.value)
        out = raw if isinstance(raw, dict) else {"route": raw}
        return NodeResult(node.id, ResultStatus.COMPLETED.value, out)

    def _request(self, node: Node, attempt: int, agent_id: str, attempt_id: str,
                 inputs: dict[str, Any], reserved: dict[str, int]) -> AgentRequest:
        skill_name = node.skills[0] if node.skills else (node.role or node.id)
        spec = self.skills.get(skill_name)
        return AgentRequest(
            experiment_id=self.experiment_id, run_id=self.run_id, node_id=node.id,
            agent_id=agent_id, attempt_id=attempt_id,
            idempotency_key=f"{self.run_id}:{node.id}:{attempt}",
            skill_name=skill_name,
            skill_version=spec.version if spec else "unversioned",
            skill_hash=spec.content_hash if spec else _PLACEHOLDER_HASH,
            model_ref=self.arch.model_ref,
            public_task=self.task.to_public_task(),
            public_context={"inputs": inputs},
            budget=ReservedBudget(tokens=reserved["tokens"], llm_calls=reserved["llm_calls"],
                                  wall_ms=reserved["wall_ms"]))

    async def _run_agent(self, decision: Decision, node: Node,
                         inputs: dict[str, Any]) -> NodeResult:
        reserved = {"tokens": decision.reserve["tokens"], "llm_calls": 1,
                    "wall_ms": max(self.sched.remaining_ms(), 1)}
        res = self.budget.reserve(Scope.TASK, reserved, run_id=self.run_id)
        if not res.granted or res.reservation_id is None:
            self._emit("budget.refused", node.id, reason=res.reason, dimension=res.dimension)
            self._request_stop("budget_refused", "budget_exceeded")
            return NodeResult(node.id, ResultStatus.FAILED.value)
        rid = res.reservation_id
        attempt = self._attempts[node.id] = self._attempts.get(node.id, 0) + 1
        attempt_id = new_id("att")
        agent_id = self.lifecycle.create_agent_run(
            self.run_id, node.id, attempt=attempt, role=node.role, attempt_id=attempt_id)
        handle_box: list[AgentHandle] = []
        result_box: list[AgentResult] = []
        started = self.sched.elapsed_ms()
        settled = False

        def settle() -> None:
            nonlocal settled
            if settled:
                return
            settled = True
            if not handle_box:
                self.budget.release(rid)  # never launched: nothing was spent
                return
            usage = result_box[0].usage if result_box else None
            wall = max(self.sched.elapsed_ms() - started, 0)
            rec = self.budget.reconcile(rid, attempt_id, usage, wall_ms=wall)
            over = rec.consumed.get("tokens", 0) > reserved["tokens"] or any(
                self.budget.used(Scope.TASK, d, run_id=self.run_id) > limit
                for d, limit in self.budget.limits.get(Scope.TASK, {}).items()
                if d != "concurrency")
            if over:
                self._emit("budget.overrun", node.id, agent_id, consumed=rec.consumed)
                self._request_stop("budget_overrun", "budget_exceeded")

        request = self._request(node, attempt, agent_id, attempt_id, inputs, reserved)
        try:
            await self.lifecycle.transition_agent_async(
                agent_id, AgentState.RESERVED, payload={"reservation_id": rid})

            async def launch_fn() -> str:
                h = await self.runtime.launch(request)
                handle_box.append(h)
                return h.external_session_id

            async def body(_: Session) -> NodeResult:
                return await self._wait_and_finish(node, agent_id, handle_box[0], result_box)

            async def cleanup(_: Session) -> None:
                # Cancel any session that did not reach a terminal result (9.5).
                if not result_box:
                    await self.runtime.cancel(handle_box[0], self._stop_reason or "cleanup")

            node_result: NodeResult = await self.lifecycle.run_session(
                agent_id, self.backend, launch_fn, body, cleanup)
            return node_result
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - node boundary; lifecycle already recorded
            self._emit("node.failed", node.id, agent_id, error=type(exc).__name__)
            return NodeResult(node.id, ResultStatus.FAILED.value, agent_id=agent_id)
        finally:
            settle()

    async def _wait_and_finish(self, node: Node, agent_id: str, handle: AgentHandle,
                               result_box: list[AgentResult]) -> NodeResult:
        timeout_ms = max(self.sched.remaining_ms(), 1)
        lc = self.lifecycle
        try:
            result = await asyncio.wait_for(
                self.runtime.wait(handle, timeout_ms), timeout_ms / 1000)
        except TimeoutError:
            await self.runtime.cancel(handle, "run timeout")
            await lc.transition_agent_async(agent_id, AgentState.TIMED_OUT,
                                            error={"stage": "wait"})
            self._request_stop("timeout", "timed_out")
            return NodeResult(node.id, ResultStatus.TIMED_OUT.value, agent_id=agent_id)
        except asyncio.CancelledError:
            await lc.transition_agent_async(agent_id, AgentState.CANCELLED,
                                            payload={"reason": self._stop_reason})
            raise
        except Exception as exc:  # noqa: BLE001 - adapter crash
            await lc.transition_agent_async(agent_id, AgentState.FAILED,
                                            error={"stage": "wait", "type": type(exc).__name__})
            return NodeResult(node.id, ResultStatus.FAILED.value, agent_id=agent_id)
        result_box.append(result)
        try:
            external = (await self.runtime.reconcile(handle)).status
        except Exception:  # noqa: BLE001 - informational only
            external = "unknown"
        state = AgentState(result.status.value)
        await lc.transition_agent_async(
            agent_id, state, payload={"external_status": external},
            error=result.error.model_dump() if result.error else None)
        return NodeResult(node.id, result.status.value, result.output, agent_id)

    # ---- routing -----------------------------------------------------------------------
    def _route(self, done: list[NodeResult]) -> list[str]:
        nxt: list[str] = []
        for r in done:
            node = self._nodes[r.node_id]
            route = (r.output or {}).get("route") if node.kind is NodeKind.ROUTER else None
            for edge in self.arch.edges:
                if edge.from_ != r.node_id or edge.event != r.status:
                    continue
                if route is not None and edge.to != route:
                    continue
                if self._follow(edge, r) and edge.to not in nxt:
                    nxt.append(edge.to)
        return nxt

    def _follow(self, edge: Edge, r: NodeResult) -> bool:
        key = edge_key(edge)
        count = self._edge_count.get(key, 0)
        if edge.max_iterations is not None and count >= edge.max_iterations:
            return False
        out = r.output or {}
        if key in self._conditions:
            try:
                if not evaluate(self._conditions[key], self._context(edge, r, out, count)):
                    return False
            except ConditionError as exc:
                self._emit("policy.violation", r.node_id, policy="condition", reason=str(exc))
                return False
        msg = build_message(
            sender=edge.from_, recipient=edge.to, run_id=self.run_id, edge_id=key,
            sequence=count, type=edge.message_type or "output", payload=dict(out))
        if self.mailbox.submit(msg) is not None:
            return False
        self._edge_count[key] = count + 1
        self._inputs.setdefault(edge.to, {})[edge.from_] = dict(out)
        return True

    def _context(self, edge: Edge, r: NodeResult, out: dict[str, Any],
                 iteration: int) -> dict[str, Any]:
        def num(name: str) -> float:
            v = out.get(name, 0.0)
            return float(v) if isinstance(v, int | float) and not isinstance(v, bool) else 0.0

        ctx: dict[str, Any] = {
            "output_ready": r.status == ResultStatus.COMPLETED.value,
            "review_approved": out.get("review_approved") is True,
            "verdict": str(out.get("verdict", "")),
            "message_type": edge.message_type or "output",
            "event": r.status,
            "score": num("score"),
            "confidence": num("confidence"),
            "iteration": iteration,
            "tokens_used": self.budget.used(Scope.TASK, "tokens", run_id=self.run_id),
            "llm_calls": self.budget.used(Scope.TASK, "llm_calls", run_id=self.run_id),
        }
        assert set(ctx) == set(DEFAULT_FIELDS)
        return ctx
