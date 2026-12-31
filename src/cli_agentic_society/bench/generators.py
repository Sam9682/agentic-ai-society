"""Deterministic, versioned benchmark task generators (Requirement 12.1-12.3).

Families: ``logic``, ``python``, ``planning`` and the ``cloud`` extension (synthetic
cloud-failure diagnosis). Every task is split into a ``public`` part (what workers may
see) and a ``hidden`` part (answers / hidden tests). Hidden parts never enter manifests;
the secure store (task 11.2/11.3) owns them.

Reproducibility: the RNG of a (family, difficulty, seed) triple is derived from the
generator version, so identical inputs give identical tasks, and a version bump changes
the stream. Deduplication is structural: tasks are keyed by a canonical form (commutative
operands sorted, graphs relabeled by Weisfeiler-Lehman refinement), not by prompt text.
"""

from __future__ import annotations

import hashlib
import json
import random
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from cli_agentic_society.bench.templates import TemplateSet, load_templates

FAMILIES: tuple[str, ...] = ("logic", "python", "planning", "cloud")
DIFFICULTIES: tuple[int, ...] = (1, 2, 3)
GENERATOR_VERSIONS: dict[str, str] = {
    "logic": "1.0.0",
    "python": "1.0.0",
    "planning": "1.0.0",
    "cloud": "1.0.0",
}
DATASET_REF = "cas-benchmark-v1"
MANIFEST_SCHEMA_VERSION = 1
# Frozen in the manifest before any test run: a planning answer succeeds when it is
# feasible and its makespan is at most ratio * reference makespan.
PLANNING_SUCCESS_THRESHOLD_RATIO = 1.0


def canonical_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class GeneratedTask:
    task_id: str
    family: str
    difficulty: int
    generator_version: str
    seed: int
    structure_key: str
    public: dict[str, Any]
    hidden: dict[str, Any] = field(repr=False)

    def public_hash(self) -> str:
        return _sha(canonical_json(self.public))


# ---------------------------------------------------------------- helpers


def _rng(family: str, difficulty: int, seed: int) -> random.Random:
    material = f"{family}|{GENERATOR_VERSIONS[family]}|{difficulty}|{seed}"
    return random.Random(int(_sha(material)[:16], 16))


def _wl_hash(
    labels: dict[str, str], edges: list[tuple[str, str]], rounds: int | None = None
) -> str:
    """Isomorphism-invariant hash of a labeled directed graph (WL refinement)."""
    cur = {n: _sha(lab)[:16] for n, lab in labels.items()}
    for _ in range(rounds if rounds is not None else len(labels)):
        nxt: dict[str, str] = {}
        for n in labels:
            preds = sorted(cur[a] for a, b in edges if b == n)
            succs = sorted(cur[b] for a, b in edges if a == n)
            nxt[n] = _sha(f"{cur[n]}|{preds}|{succs}")[:16]
        cur = nxt
    return _sha(canonical_json(sorted(cur.values())))


# ---------------------------------------------------------------- logic

Expr = int | tuple[str, Any, Any]


def _build_expr(rng: random.Random, n_ops: int, hi: int) -> Expr:
    if n_ops == 0:
        return rng.randint(1, hi)
    left_ops = rng.randint(0, n_ops - 1)
    op = rng.choice(["+", "-", "*"])
    return (op, _build_expr(rng, left_ops, hi), _build_expr(rng, n_ops - 1 - left_ops, hi))


def _eval_expr(e: Expr) -> int:
    if isinstance(e, int):
        return e
    op, a, b = e
    x, y = _eval_expr(a), _eval_expr(b)
    if op == "+":
        return x + y
    if op == "-":
        return x - y
    if op == "*":
        return x * y
    return x % y  # "%": right operand is a positive literal


def _canon_expr(e: Expr) -> str:
    if isinstance(e, int):
        return str(e)
    op, a, b = e
    ca, cb = _canon_expr(a), _canon_expr(b)
    if op in ("+", "*") and cb < ca:
        ca, cb = cb, ca
    return f"({ca}{op}{cb})"


def _render_expr(e: Expr) -> str:
    if isinstance(e, int):
        return str(e)
    op, a, b = e
    return f"({_render_expr(a)} {op} {_render_expr(b)})"


def _gen_logic(
    rng: random.Random, difficulty: int, templates: TemplateSet
) -> tuple[str, dict[str, Any], dict[str, Any]]:
    n_ops = {1: 2, 2: 4, 3: 6}[difficulty]
    expr: Expr = _build_expr(rng, n_ops, {1: 9, 2: 20, 3: 40}[difficulty])
    if difficulty == 3:
        expr = ("%", expr, rng.randint(7, 97))
    key = _canon_expr(expr)
    prompt = templates.render("logic", expression=_render_expr(expr))
    if difficulty == 3:
        prompt += " " + templates.render("logic_modulo_note")
    return key, {"prompt": prompt, "answer_format": "integer"}, {"answer": _eval_expr(expr)}


# ---------------------------------------------------------------- python


def _ref_multiples(p: dict[str, int], n: int) -> int:
    return sum(i for i in range(n) if i % p["k"] == 0)


def _ref_digit(p: dict[str, int], n: int) -> int:
    return sum(str(i).count(str(p["d"])) for i in range(n + 1))


def _ref_clamp(p: dict[str, int], xs: list[int]) -> int:
    return sum(min(max(x, p["lo"]), p["hi"]) for x in xs)


def _ref_affine(p: dict[str, int], n: int) -> int:
    a = p["s"]
    for _ in range(n):
        a = (a * p["m"] + p["c"]) % p["mod"]
    return a


_PY_TEMPLATES: dict[str, dict[str, Any]] = {
    "multiples": {
        "name": "total_multiples",
        "args": "n",
        "text": "python_multiples",
        "ref": _ref_multiples,
        "good": "sum(i for i in range(n) if i % {k} == 0)",
        "bad": "sum(i for i in range(n + 1) if i % {k} == 0)",
        "ranges": {"k": (2, 9)},
        "input": "int",
    },
    "digit": {
        "name": "count_digit",
        "args": "n",
        "text": "python_digit",
        "ref": _ref_digit,
        "good": "sum(str(i).count('{d}') for i in range(n + 1))",
        "bad": "sum(str(i).count('{d}') for i in range(n))",
        "ranges": {"d": (1, 9)},
        "input": "int",
    },
    "clamp": {
        "name": "clamp_sum",
        "args": "xs",
        "text": "python_clamp",
        "ref": _ref_clamp,
        "good": "sum(min(max(x, {lo}), {hi}) for x in xs)",
        "bad": "sum(max(min(x, {lo}), {hi}) for x in xs)",
        "ranges": {"lo": (-9, 0), "hi": (1, 12)},
        "input": "list",
    },
    "affine": {
        "name": "affine_term",
        "args": "n",
        "text": "python_affine",
        "ref": _ref_affine,
        "good": "_affine(n)",
        "bad": "_affine(n - 1)",
        "ranges": {"s": (0, 20), "m": (2, 9), "c": (0, 20), "mod": (11, 101)},
        "input": "int",
    },
}


def _py_source(tpl: dict[str, Any], p: dict[str, int], body_key: str) -> str:
    body = tpl[body_key].format(**p)
    if tpl["name"] == "affine_term":
        helper = (
            "def _affine(k):\n"
            f"    a = {p['s']}\n"
            "    for _ in range(k):\n"
            f"        a = (a * {p['m']} + {p['c']}) % {p['mod']}\n"
            "    return a\n\n"
        )
        return f"{helper}def {tpl['name']}({tpl['args']}):\n    return {body}\n"
    return f"def {tpl['name']}({tpl['args']}):\n    return {body}\n"


def _py_inputs(
    rng: random.Random, kind: str, difficulty: int, count: int, avoid: set[str]
) -> list[Any]:
    hi = {1: 30, 2: 120, 3: 400}[difficulty]
    out: list[Any] = []
    seen = set(avoid)
    guard = 0
    while len(out) < count and guard < 10_000:
        guard += 1
        v: Any
        if kind == "list":
            v = [rng.randint(-20, 25) for _ in range(rng.randint(0, 4 + difficulty * 2))]
        else:
            v = rng.randint(0, hi)
        if (k := canonical_json(v)) not in seen:
            seen.add(k)
            out.append(v)
    return out


def _gen_python(
    rng: random.Random, difficulty: int, templates: TemplateSet
) -> tuple[str, dict[str, Any], dict[str, Any]]:
    tname = rng.choice(sorted(_PY_TEMPLATES))
    tpl = _PY_TEMPLATES[tname]
    scale = {1: 1, 2: 2, 3: 3}[difficulty]
    p: dict[str, int] = {}
    for key, (lo, hi) in sorted(tpl["ranges"].items()):
        p[key] = rng.randint(lo, lo + max(1, (hi - lo) * scale // 3))
    if tname == "clamp" and p["lo"] > p["hi"]:
        p["lo"], p["hi"] = p["hi"], p["lo"]
    kind = rng.choice(["function", "bugfix"])
    inputs = _py_inputs(rng, tpl["input"], difficulty, 3, set())
    hidden_inputs = _py_inputs(
        rng, tpl["input"], difficulty, 8, {canonical_json(v) for v in inputs}
    )
    ref: Callable[[dict[str, int], Any], int] = tpl["ref"]
    public: dict[str, Any] = {
        "kind": kind,
        "function_name": tpl["name"],
        "description": templates.render(tpl["text"], **p),
        "public_tests": [{"input": v, "expected": ref(p, v)} for v in inputs],
    }
    if kind == "bugfix":
        public["buggy_source"] = _py_source(tpl, p, "bad")
        public["description"] = (
            templates.render("python_bugfix_prefix") + " " + public["description"]
        )
    else:
        public["signature"] = f"def {tpl['name']}({tpl['args']}):"
    hidden = {
        "hidden_tests": [{"input": v, "expected": ref(p, v)} for v in hidden_inputs],
        "reference_source": _py_source(tpl, p, "good"),
    }
    return canonical_json([tname, kind, sorted(p.items())]), public, hidden


# ---------------------------------------------------------------- planning


def _list_schedule(
    order: list[str], dur: dict[str, int], preds: dict[str, list[str]], workers: int
) -> tuple[int, dict[str, tuple[int, int]]]:
    free = [0] * workers
    sched: dict[str, tuple[int, int]] = {}
    for t in order:
        ready = max((sched[q][1] for q in preds[t]), default=0)
        w = min(range(workers), key=lambda i: (free[i], i))
        start = max(ready, free[w])
        sched[t] = (start, start + dur[t])
        free[w] = start + dur[t]
    return max(e for _, e in sched.values()), sched


def _best_schedule(
    dur: dict[str, int], preds: dict[str, list[str]], workers: int
) -> tuple[int, dict[str, tuple[int, int]]]:
    """Best list schedule over all topological orders (n is small by construction)."""
    names = sorted(dur)
    best: list[Any] = [None, None]

    def rec(order: list[str], left: set[str]) -> None:
        if not left:
            span, sched = _list_schedule(order, dur, preds, workers)
            if best[0] is None or span < best[0]:
                best[0], best[1] = span, sched
            return
        for t in sorted(left):
            if all(q in order for q in preds[t]):
                rec([*order, t], left - {t})

    rec([], set(names))
    return int(best[0]), best[1]


def _gen_planning(
    rng: random.Random, difficulty: int, templates: TemplateSet
) -> tuple[str, dict[str, Any], dict[str, Any]]:
    n = {1: 4, 2: 5, 3: 7}[difficulty]
    names = [f"T{i + 1}" for i in range(n)]
    dur = {t: rng.randint(1, {1: 4, 2: 6, 3: 9}[difficulty]) for t in names}
    edges: list[tuple[str, str]] = []
    for j in range(1, n):
        for i in range(j):
            if rng.random() < 0.3 + 0.05 * difficulty:
                edges.append((names[i], names[j]))
    workers = rng.randint(2, 3) if difficulty > 1 else 2
    preds = {t: [a for a, b in edges if b == t] for t in names}
    span, sched = _best_schedule(dur, preds, workers)
    key = _sha(f"{_wl_hash({t: str(d) for t, d in dur.items()}, edges)}|{workers}")
    public = {
        "prompt": templates.render("planning", workers=workers),
        "tasks": [{"id": t, "duration": dur[t]} for t in names],
        "prerequisites": [list(e) for e in edges],
        "workers": workers,
        "success_threshold_ratio": PLANNING_SUCCESS_THRESHOLD_RATIO,
    }
    hidden = {
        "reference_makespan": span,
        "reference_schedule": {t: list(se) for t, se in sched.items()},
    }
    return key, public, hidden


# ---------------------------------------------------------------- cloud diagnosis

_SERVICE_POOL = (
    "gateway", "auth", "catalog", "cart", "orders", "payments", "search", "inventory",
    "shipping", "notify", "profile", "billing", "reviews", "recs",
)  # fmt: skip
_FAULTS: dict[str, tuple[str, str]] = {
    "cpu_saturation": ("cpu_pct", "scale_out"),
    "memory_leak": ("mem_trend_mb_per_h", "restart_service"),
    "bad_deploy": ("minutes_since_deploy", "rollback_deploy"),
    "pool_exhaustion": ("db_pool_wait_ms", "increase_connection_pool"),
}


def _gen_cloud(
    rng: random.Random, difficulty: int, templates: TemplateSet
) -> tuple[str, dict[str, Any], dict[str, Any]]:
    n = {1: 4, 2: 6, 3: 9}[difficulty]
    svc = rng.sample(_SERVICE_POOL, n)
    edges = [(svc[rng.randrange(0, i)], svc[i]) for i in range(1, n)]  # caller -> callee
    root = rng.choice(svc[1:])
    fault = rng.choice(sorted(_FAULTS))
    signal, remedy = _FAULTS[fault]
    callers: set[str] = set()
    frontier = {root}
    while frontier:
        frontier = {a for a, b in edges if b in frontier} - callers
        callers |= frontier
    metrics: list[dict[str, Any]] = []
    for s in sorted(svc):
        sick = s == root
        row: dict[str, Any] = {
            "service": s,
            "error_rate": round(
                rng.uniform(0.2, 0.5)
                if sick
                else rng.uniform(0.05, 0.2)
                if s in callers
                else rng.uniform(0.0, 0.01),
                3,
            ),
            "p95_ms": rng.randint(900, 2500) if sick or s in callers else rng.randint(40, 200),
            "cpu_pct": rng.randint(35, 70),
            "mem_trend_mb_per_h": rng.randint(0, 20),
            "minutes_since_deploy": rng.randint(600, 5000),
            "db_pool_wait_ms": rng.randint(0, 15),
        }
        if sick:
            row[signal] = {
                "cpu_pct": rng.randint(93, 100),
                "mem_trend_mb_per_h": rng.randint(150, 400),
                "minutes_since_deploy": rng.randint(1, 20),
                "db_pool_wait_ms": rng.randint(400, 1500),
            }[signal]
        elif difficulty >= 2 and rng.random() < 0.25:  # decoy: mild anomaly on a healthy node
            row[rng.choice(sorted(v[0] for v in _FAULTS.values()))] = rng.choice([60, 80])
        metrics.append(row)
    labels = {s: ("root" if s == root else "svc") for s in svc}
    key = _sha(f"{_wl_hash(labels, edges)}|{fault}")
    public = {
        "prompt": templates.render(
            "cloud",
            fault_types=str(sorted(_FAULTS)),
            remediations=str(sorted(r for _, r in _FAULTS.values())),
        ),
        "call_edges": [list(e) for e in edges],
        "metrics": metrics,
    }
    hidden = {"root_cause": root, "fault": fault, "remediation": remedy}
    return key, public, hidden


_GENERATORS: dict[
    str,
    Callable[[random.Random, int, TemplateSet], tuple[str, dict[str, Any], dict[str, Any]]],
] = {
    "logic": _gen_logic,
    "python": _gen_python,
    "planning": _gen_planning,
    "cloud": _gen_cloud,
}


# ---------------------------------------------------------------- public API


def generate_tasks(
    family: str,
    difficulty: int,
    seed: int,
    count: int,
    *,
    exclude_keys: frozenset[str] = frozenset(),
    max_attempts: int | None = None,
    templates: TemplateSet | None = None,
) -> list[GeneratedTask]:
    """Generate ``count`` structurally unique tasks; raise if the space is too small.

    ``templates`` supplies the task wording; ``None`` means the packaged defaults.
    """
    if family not in _GENERATORS:
        raise ValueError(f"unknown family: {family!r}")
    if difficulty not in DIFFICULTIES:
        raise ValueError(f"unknown difficulty: {difficulty!r}")
    tset = templates if templates is not None else load_templates()
    rng = _rng(family, difficulty, seed)
    gen = _GENERATORS[family]
    version = GENERATOR_VERSIONS[family]
    seen: set[str] = set(exclude_keys)
    tasks: list[GeneratedTask] = []
    for _ in range(max_attempts if max_attempts is not None else count * 200 + 200):
        if len(tasks) == count:
            return tasks
        key, public, hidden = gen(rng, difficulty, tset)
        full_key = _sha(f"{family}|{difficulty}|{key}")
        if full_key in seen:
            continue
        seen.add(full_key)
        tasks.append(
            GeneratedTask(
                task_id=f"{family}-d{difficulty}-{full_key[:12]}",
                family=family,
                difficulty=difficulty,
                generator_version=version,
                seed=seed,
                structure_key=full_key,
                public=public,
                hidden=hidden,
            )
        )
    if len(tasks) == count:
        return tasks
    raise ValueError(
        f"cannot generate {count} unique {family} d{difficulty} tasks (got {len(tasks)})"
    )


def generate_dataset(
    seed: int, per_cell: int, templates: TemplateSet | None = None
) -> list[GeneratedTask]:
    """``per_cell`` unique tasks for every (family, difficulty), unique across the dataset."""
    tset = templates if templates is not None else load_templates()
    out: list[GeneratedTask] = []
    for family in FAMILIES:
        for difficulty in DIFFICULTIES:
            out.extend(generate_tasks(family, difficulty, seed, per_cell, templates=tset))
    return out


def dedupe_by_structure(tasks: list[GeneratedTask]) -> list[GeneratedTask]:
    """Keep the first task for each structure key, preserving order."""
    seen: set[str] = set()
    kept: list[GeneratedTask] = []
    for t in tasks:
        if t.structure_key not in seen:
            seen.add(t.structure_key)
            kept.append(t)
    return kept


def build_manifest(
    tasks: list[GeneratedTask],
    seed: int,
    per_cell: int,
    templates: TemplateSet | None = None,
) -> dict[str, Any]:
    """Manifest with public metadata only (no hidden answers, no hidden tests)."""
    tset = templates if templates is not None else load_templates()
    body: dict[str, Any] = {
        "schema_version": MANIFEST_SCHEMA_VERSION,
        "dataset_ref": DATASET_REF,
        "seed": seed,
        "tasks_per_family_difficulty": per_cell,
        "generator_versions": dict(GENERATOR_VERSIONS),
        "planning_success_threshold_ratio": PLANNING_SUCCESS_THRESHOLD_RATIO,
        "task_templates_hash": tset.content_hash(),
        "tasks": [
            {
                "task_id": t.task_id,
                "family": t.family,
                "difficulty": t.difficulty,
                "structure_key": t.structure_key,
                "public_hash": t.public_hash(),
            }
            for t in tasks
        ],
    }
    body["manifest_hash"] = _sha(canonical_json(body))
    return body


def tasks_path_for(manifest_path: Path) -> Path:
    """Task text file written next to a manifest: ``dataset.yaml`` -> ``dataset.tasks.jsonl``."""
    return manifest_path.with_name(f"{manifest_path.stem}.tasks.jsonl")


def task_record(task: GeneratedTask) -> dict[str, Any]:
    """Public view of one task, for humans and tools. Hidden answers and tests are left out.

    ``prompt`` is the exact text placed in the agent's ``TASK:`` line
    (``canonical_json(public)``); ``public_hash`` matches the manifest entry.
    """
    return {
        "task_id": task.task_id,
        "family": task.family,
        "difficulty": task.difficulty,
        "generator_version": task.generator_version,
        "public_hash": task.public_hash(),
        "public": task.public,
        "prompt": canonical_json(task.public),
    }


def write_tasks(tasks: list[GeneratedTask], path: Path) -> Path:
    """Write one JSON line per task (public data only) and return the path."""
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [json.dumps(task_record(t), sort_keys=True, ensure_ascii=False) for t in tasks]
    path.write_text("".join(f"{line}\n" for line in lines), encoding="utf-8")
    return path


def write_manifest(
    tasks: list[GeneratedTask],
    seed: int,
    per_cell: int,
    path: Path,
    templates: TemplateSet | None = None,
) -> dict[str, Any]:
    """Write the manifest YAML and, next to it, the public task text (``tasks_path_for``)."""
    manifest = build_manifest(tasks, seed, per_cell, templates)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(manifest, sort_keys=True), encoding="utf-8")
    write_tasks(tasks, tasks_path_for(path))
    return manifest
