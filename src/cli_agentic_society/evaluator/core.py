"""Independent, deterministic Evaluator (Requirements 12.4-12.8).

* Hidden tests and answers are read from the secure directory (outside agent volumes).
* Scorers are pure and deterministic; Python code is run in the subprocess sandbox.
* Planning answers are checked for feasibility first; the objective (makespan against the
  frozen threshold ratio) is only computed for feasible plans.
* An LLM judge is optional, labeled, and only fills ``secondary``; it never changes
  ``score`` or ``success``.
* Results are for the experimenter. Workers get ``worker_feedback`` (no scores).
"""
from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from cli_agentic_society.bench.generators import PLANNING_SUCCESS_THRESHOLD_RATIO, GeneratedTask
from cli_agentic_society.bench.splits import FreezeGate
from cli_agentic_society.evaluator.sandbox import SandboxLimits, run_python_tests
from cli_agentic_society.storage.secure import ensure_secure_dir

_SAFE_ID = re.compile(r"^[A-Za-z0-9._-]+$")


class HiddenStore:
    """Hidden tests/answers in a secure directory that never overlaps an agent volume."""

    def __init__(self, hidden_dir: Path, *, agent_volumes: list[Path]) -> None:
        self.root = ensure_secure_dir(hidden_dir, agent_volumes=agent_volumes)

    def _path(self, task_id: str) -> Path:
        if not _SAFE_ID.match(task_id) or task_id in (".", ".."):
            raise ValueError(f"invalid task id: {task_id!r}")
        return self.root / f"{task_id}.json"

    def save(self, task: GeneratedTask) -> None:
        record = {"family": task.family, "public": task.public, "hidden": task.hidden}
        self._path(task.task_id).write_text(json.dumps(record, sort_keys=True), encoding="utf-8")

    def load(self, task_id: str) -> dict[str, Any]:
        data = json.loads(self._path(task_id).read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("corrupt hidden record")
        return data


@dataclass(frozen=True)
class EvaluationResult:
    task_id: str
    family: str
    score: float  # in [0, 1]
    success: bool
    details: dict[str, Any] = field(default_factory=dict)
    secondary: dict[str, Any] | None = None  # labeled LLM-judge metric, never the objective
    hidden: bool = True  # scores are never shown to the workers of the task


def worker_feedback(result: EvaluationResult) -> dict[str, Any]:
    """The only thing workers may receive: acknowledgement without any score (Req 12.8)."""
    return {"task_id": result.task_id, "evaluated": True}


# ---------------------------------------------------------------- scorers

_INT = re.compile(r"-?\d+")
_FENCE = re.compile(r"```(?:python|py)?\s*\n(.*?)```", re.DOTALL)


def score_logic(answer: Any, hidden: dict[str, Any]) -> tuple[float, bool, dict[str, Any]]:
    if isinstance(answer, bool):
        return 0.0, False, {"reason": "unparseable"}
    if isinstance(answer, int):
        value: int | None = answer
    else:
        found = _INT.findall(str(answer).replace(",", ""))
        value = int(found[-1]) if found else None
    ok = value is not None and value == hidden["answer"]
    return (1.0 if ok else 0.0), ok, {"parsed": value}


def extract_code(answer: Any) -> str:
    text = str(answer)
    blocks = _FENCE.findall(text)
    return blocks[-1] if blocks else text


def score_python(
    answer: Any,
    public: dict[str, Any],
    hidden: dict[str, Any],
    limits: SandboxLimits | None = None,
) -> tuple[float, bool, dict[str, Any]]:
    tests = hidden["hidden_tests"]
    res = run_python_tests(extract_code(answer), public["function_name"], tests, limits)
    if not res.ok:
        return 0.0, False, {"error": res.error, "total": len(tests)}
    n = sum(res.passed)
    return n / len(tests), n == len(tests), {"passed": n, "total": len(tests)}


def check_plan_feasibility(
    answer: Any, public: dict[str, Any]
) -> tuple[dict[str, tuple[int, int, int]] | None, str | None]:
    """Return ({task: (start, end, worker)}, None) or (None, reason)."""
    sched = answer.get("schedule", answer) if isinstance(answer, dict) else None
    if not isinstance(sched, dict):
        return None, "malformed"
    dur = {t["id"]: int(t["duration"]) for t in public["tasks"]}
    workers = int(public["workers"])
    if set(sched) != set(dur):
        return None, "tasks_mismatch"
    plan: dict[str, tuple[int, int, int]] = {}
    for t, v in sched.items():
        try:
            if isinstance(v, dict):
                start, worker = v["start"], v["worker"]
            else:
                start, worker = v[0], v[1]
        except (KeyError, IndexError, TypeError):
            return None, "malformed"
        ok = all(isinstance(x, int) and not isinstance(x, bool) for x in (start, worker))
        if not ok or start < 0 or not 0 <= worker < workers:
            return None, "invalid_value"
        plan[t] = (start, start + dur[t], worker)
    for a, b in public["prerequisites"]:
        if plan[b][0] < plan[a][1]:
            return None, "prerequisite_violated"
    ordered = sorted(plan.values(), key=lambda x: (x[2], x[0]))
    for x, y in zip(ordered, ordered[1:], strict=False):
        if x[2] == y[2] and y[0] < x[1]:
            return None, "worker_overlap"
    return plan, None


def score_planning(
    answer: Any,
    public: dict[str, Any],
    hidden: dict[str, Any],
    threshold_ratio: float | None = None,
) -> tuple[float, bool, dict[str, Any]]:
    ratio = (
        threshold_ratio
        if threshold_ratio is not None
        else float(public.get("success_threshold_ratio", PLANNING_SUCCESS_THRESHOLD_RATIO))
    )
    plan, reason = check_plan_feasibility(answer, public)  # feasibility first
    if plan is None:
        return 0.0, False, {"feasible": False, "reason": reason}
    makespan = max(e for _, e, _ in plan.values())
    ref = int(hidden["reference_makespan"])
    success = makespan <= ratio * ref
    score = min(1.0, ref / makespan) if makespan > 0 else 1.0
    return score, success, {"feasible": True, "makespan": makespan, "reference": ref,
                            "threshold_ratio": ratio}  # fmt: skip


def score_cloud(answer: Any, hidden: dict[str, Any]) -> tuple[float, bool, dict[str, Any]]:
    got = answer if isinstance(answer, dict) else {}
    keys = ("root_cause", "fault", "remediation")
    hits = {k: str(got.get(k, "")).strip().lower() == str(hidden[k]).lower() for k in keys}
    n = sum(hits.values())
    return n / len(keys), n == len(keys), {"correct": hits}


# ---------------------------------------------------------------- evaluator

# A judge maps (public task, answer) to a score in [0, 1].
JudgeFn = Callable[[dict[str, Any], Any], float]


class Evaluator:
    def __init__(
        self,
        store: HiddenStore,
        *,
        freeze_gate: FreezeGate | None = None,
        sandbox_limits: SandboxLimits | None = None,
        planning_threshold_ratio: float | None = None,
        judge: JudgeFn | None = None,
        judge_label: str = "llm-judge",
    ) -> None:
        self.store = store
        self.freeze_gate = freeze_gate
        self.limits = sandbox_limits
        self.threshold_ratio = planning_threshold_ratio
        self.judge = judge
        self.judge_label = judge_label

    def evaluate(self, task_id: str, answer: Any, *, split: str = "validation") -> EvaluationResult:
        if split == "test":
            if self.freeze_gate is None:
                from cli_agentic_society.bench.splits import FreezeError

                raise FreezeError("test evaluation blocked: no freeze gate configured")
            self.freeze_gate.load()
        rec = self.store.load(task_id)
        family, public, hidden = rec["family"], rec["public"], rec["hidden"]
        if family == "logic":
            score, ok, details = score_logic(answer, hidden)
        elif family == "python":
            score, ok, details = score_python(answer, public, hidden, self.limits)
        elif family == "planning":
            score, ok, details = score_planning(answer, public, hidden, self.threshold_ratio)
        elif family == "cloud":
            score, ok, details = score_cloud(answer, hidden)
        else:
            raise ValueError(f"unknown family: {family!r}")
        return EvaluationResult(
            task_id, family, score, ok, details, self._secondary(public, answer)
        )

    def _secondary(self, public: dict[str, Any], answer: Any) -> dict[str, Any] | None:
        if self.judge is None:
            return None
        label = {"judge": "llm", "judge_id": self.judge_label, "secondary": True}
        try:
            return {**label, "value": float(self.judge(public, answer))}
        except Exception as exc:  # judge failure must not affect the objective
            return {**label, "value": None, "reason": f"judge_error: {type(exc).__name__}"}
