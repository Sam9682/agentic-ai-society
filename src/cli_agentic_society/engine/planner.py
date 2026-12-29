"""`cas experiment plan`: build the immutable, hashed Run_Plan (Requirements 14.2, 14.10, 14.11).

Planning is pure computation plus one file write (``plan.json``). It launches no agent and
opens no network connection. The plan hash covers the manifest hash, versions, tasks, ceilings
and capabilities, so ``run`` can verify that it executes exactly what was approved.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import yaml
from pydantic import ValidationError

import cli_agentic_society
from cli_agentic_society.config import Config
from cli_agentic_society.data import AUDIT_PATH
from cli_agentic_society.domain.plan import ExperimentManifest, PlanPhase, RunPlan
from cli_agentic_society.enums import EnforcementMode, RuntimeMode
from cli_agentic_society.registry.loader import ArchitectureLoadError, canonical_hash, load
from cli_agentic_society.runtime.audit import load_audit
from cli_agentic_society.runtime.selection import (
    STRICT_ALWAYS_REQUIRED,
    BackendSelectionError,
    select_backend,
)

PLAN_FILENAME = "plan.json"


class PlanError(Exception):
    """The manifest or its inputs are invalid (exit code 2)."""


class PlanBudgetError(PlanError):
    """The plan exceeds a policy ceiling (exit code 4)."""


def _digest(data: Any) -> str:
    blob = json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return "sha256:" + hashlib.sha256(blob.encode("utf-8")).hexdigest()


def load_manifest(path: Path) -> tuple[ExperimentManifest, str]:
    """Parse an experiment manifest with ``safe_load``. Returns the model and its hash."""
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise PlanError(f"cannot read manifest {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise PlanError(f"{path}: top-level value must be a mapping")
    try:
        manifest = ExperimentManifest.model_validate(data)
    except ValidationError as exc:
        raise PlanError(f"invalid manifest {path}: {exc}") from exc
    return manifest, _digest(manifest.model_dump(mode="json"))


def _order_tasks(task_ids: list[str], seed: int) -> list[str]:
    """Deterministic pseudo-random order, independent of file order."""
    return sorted(
        set(task_ids), key=lambda t: hashlib.sha256(f"{seed}|{t}".encode()).hexdigest()
    )


def _load_dataset(path: Path) -> tuple[list[str], dict[str, str]]:
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise PlanError(f"cannot read dataset {path}: {exc}") from exc
    if not isinstance(data, dict) or not isinstance(data.get("tasks"), list):
        raise PlanError(f"{path}: not a benchmark manifest")
    ids = [str(t["task_id"]) for t in data["tasks"] if isinstance(t, dict) and "task_id" in t]
    versions = {"dataset_ref": str(data.get("dataset_ref", path.stem))}
    for fam, ver in (data.get("generator_versions") or {}).items():
        versions[f"generator.{fam}"] = str(ver)
    return ids, versions


def _slice_tasks(manifest: ExperimentManifest, ordered: list[str]) -> list[list[str]]:
    needed = (
        sum(p.task_count for p in manifest.phases)
        if manifest.disjoint_tasks
        else max(p.task_count for p in manifest.phases)
    )
    if needed > len(ordered):
        raise PlanError(f"manifest needs {needed} tasks, dataset has {len(ordered)}")
    if not manifest.disjoint_tasks:
        return [ordered[: p.task_count] for p in manifest.phases]
    out: list[list[str]] = []
    start = 0
    for p in manifest.phases:
        out.append(ordered[start : start + p.task_count])
        start += p.task_count
    return out


def build_plan(
    manifest_path: Path,
    config: Config,
    *,
    audit_path: Path = AUDIT_PATH,
) -> RunPlan:
    """Compute the Run_Plan. Nothing is launched or written."""
    manifest, manifest_hash = load_manifest(manifest_path)
    dataset_path = Path(manifest.dataset)
    if not dataset_path.is_absolute() and not dataset_path.exists():
        dataset_path = manifest_path.parent / manifest.dataset
    task_ids, versions = _load_dataset(dataset_path)
    slices = _slice_tasks(manifest, _order_tasks(task_ids, manifest.seed))

    versions["cas"] = cli_agentic_society.__version__
    versions["policy"] = config.policy.name
    for ref, entry in sorted(config.models.items()):
        versions[f"model.{ref}"] = f"{entry.backend}:{entry.name}"

    phases: list[PlanPhase] = []
    for spec, ids in zip(manifest.phases, slices, strict=True):
        for arch_file in spec.architectures:
            try:
                arch = load(config.store.architectures_dir / arch_file)
            except ArchitectureLoadError as exc:
                raise PlanError(f"phase {spec.name}: {exc}") from exc
            versions[f"architecture.{arch_file}"] = canonical_hash(arch)
        runs = spec.candidate_count * spec.task_count * spec.replicates
        phases.append(
            PlanPhase(
                name=spec.name,
                candidates=spec.candidate_count,
                architectures=list(spec.architectures),
                task_ids=ids,
                replicates=spec.replicates,
                runs=runs,
                token_ceiling=runs * manifest.tokens_per_run,
            )
        )

    if manifest.tokens_per_run > config.policy.max_total_tokens:
        raise PlanBudgetError(
            f"tokens_per_run {manifest.tokens_per_run} exceeds policy ceiling "
            f"{config.policy.max_total_tokens}"
        )

    missing: list[str] = []
    blockers: list[str] = []
    required = list(config.policy.required_capabilities)
    if config.policy.mode is EnforcementMode.STRICT:
        required += [c for c in STRICT_ALWAYS_REQUIRED if c not in required]
    if config.runtime is RuntimeMode.MOCK:
        # The mock runtime verifies no real enforcement; the run is fictitious (Req 5.x).
        missing = required
        versions["runtime"] = "mock"
    else:
        try:
            sel = select_backend(config, load_audit(audit_path))
            missing = list(sel.missing_capabilities)
            versions["runtime"] = sel.launch_backend.value
        except BackendSelectionError as exc:
            missing = list(exc.missing)
            blockers.append(str(exc))
            versions["runtime"] = "unavailable"
        except Exception as exc:  # audit unreadable: still a plan, but a blocked one
            blockers.append(f"integration audit: {exc}")
            versions["runtime"] = "unavailable"

    total_runs = sum(p.runs for p in phases)
    all_tasks = sorted({t for p in phases for t in p.task_ids})
    run_root = config.store.runs_dir / f"{manifest.name}-{manifest_hash[7:19]}"
    body: dict[str, Any] = {
        "manifest_hash": manifest_hash,
        "manifest_name": manifest.name,
        "kind": manifest.kind,
        "runtime": config.runtime.value,
        "fictitious": config.runtime is RuntimeMode.MOCK,
        "versions": dict(sorted(versions.items())),
        "tasks": all_tasks,
        "phases": [p.model_dump(mode="json") for p in phases],
        "total_runs": total_runs,
        "max_sessions": total_runs,
        "tokens_per_run": manifest.tokens_per_run,
        "token_ceiling": total_runs * manifest.tokens_per_run,
        "estimated_cost": None,
        "cost_reason": "no price table configured for the models in use",
        "missing_capabilities": sorted(missing),
        "blockers": blockers,
        "isolation": {
            "per_run_directory": True,
            "hidden_tests_outside_agent_volumes": True,
            "network_forbidden": config.policy.forbid_network,
            "allowed_tools": list(config.policy.allowed_tools),
            "max_parallel_agents": config.policy.max_parallel_agents,
        },
        "artifact_dir": run_root.as_posix(),
    }
    return RunPlan.model_validate({**body, "plan_hash": _digest(body)})


def verify_plan_hash(plan: RunPlan) -> bool:
    """True when ``plan_hash`` matches the plan content (used by `run`, task 16.3)."""
    body = plan.model_dump(mode="json", exclude={"plan_hash", "schema_version"})
    return plan.plan_hash == _digest(body)


def write_plan(plan: RunPlan) -> Path:
    """Write ``plan.json`` once. An existing different plan is never overwritten."""
    path = Path(plan.artifact_dir) / PLAN_FILENAME
    text = json.dumps(plan.model_dump(mode="json"), indent=2, sort_keys=True) + "\n"
    if path.exists():
        existing = RunPlan.model_validate_json(path.read_text(encoding="utf-8"))
        if existing.plan_hash != plan.plan_hash:
            raise PlanError(f"{path} holds a different immutable plan; not overwriting")
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path
