"""Data-returning mutating operations shared by the CLI and the web layer.

Nothing here prints or raises ``typer.Exit``. Failures raise :class:`QueryError`, which carries
the CLI message text and exit code (the CLI turns it into ``_fail``, the web layer into HTTP).
"""
from __future__ import annotations

import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from cli_agentic_society.bench import generate_dataset, write_manifest
from cli_agentic_society.bench.templates import TemplateError, load_templates
from cli_agentic_society.config import Config
from cli_agentic_society.data import data_path
from cli_agentic_society.domain.plan import RunPlan
from cli_agentic_society.engine.planner import PlanBudgetError, PlanError, build_plan, write_plan
from cli_agentic_society.engine.recovery import apply_retention, retention_candidates
from cli_agentic_society.enums import ExitCode
from cli_agentic_society.inspection import QueryError, open_store

_DIRS_BLOCK = (
    "  # architectures_dir, skills_dir, schemas_dir and tasks_dir default to the packaged data.\n"
    "  # Uncomment to use your own copies (relative paths are relative to the cwd):\n"
    "  # architectures_dir: architectures\n"
    "  # skills_dir: skills\n"
    "  # schemas_dir: schemas\n"
    "  # tasks_dir: tasks\n"
)
_DIRS_ACTIVE = (
    "  # Workspace copies created by `cas init`. Relative paths are relative to the cwd,\n"
    "  # so run cas from this directory. Remove a line to use the packaged data instead.\n"
    "  architectures_dir: architectures\n"
    "  skills_dir: skills\n"
    "  schemas_dir: schemas\n"
    "  tasks_dir: tasks\n"
)
_COPY_IGNORE = shutil.ignore_patterns(".gitkeep", "__pycache__", "*.pyc")


def init_workspace(directory: Path) -> list[str]:
    """Create a workspace (``cas init``). Returns the created items.

    Refuses an existing non-empty directory.
    """
    if directory.exists() and (not directory.is_dir() or any(directory.iterdir())):
        raise QueryError(
            f"{directory} exists and is not an empty directory", ExitCode.INVALID_CONFIG
        )
    created: list[str] = []
    try:
        directory.mkdir(parents=True, exist_ok=True)
        for name in ("experiments", "architectures", "skills", "schemas", "tasks"):
            shutil.copytree(data_path(name), directory / name, ignore=_COPY_IGNORE)
            created.append(f"{name}/")
        shutil.copytree(
            data_path("benchmarks") / "manifests",
            directory / "benchmarks" / "manifests",
            ignore=_COPY_IGNORE,
        )
        created.append("benchmarks/manifests/")
        config_src = data_path("config")
        shutil.copytree(
            config_src / "policies", directory / "config" / "policies", ignore=_COPY_IGNORE
        )
        created.append("config/policies/")
        example = (config_src / "local.example.yaml").read_text(encoding="utf-8")
        if _DIRS_BLOCK not in example:
            raise OSError(
                "packaged example config lacks the architectures/skills/schemas/tasks lines"
            )
        (directory / "config" / "local.example.yaml").write_text(
            example.replace(_DIRS_BLOCK, _DIRS_ACTIVE, 1), encoding="utf-8"
        )
        created.append("config/local.example.yaml")
    except OSError as exc:
        raise QueryError(
            f"cannot initialise {directory}: {exc}", ExitCode.RUNTIME_ERROR
        ) from exc
    return created


def build_benchmark(
    seed: int, per_cell: int, out: Path, tasks_dir: Path | None = None
) -> dict[str, Any]:
    """Generate and write the public task manifest. Returns the manifest document.

    ``tasks_dir`` selects the task template directory (``None`` means the packaged one).
    """
    try:
        templates = load_templates(tasks_dir)
        tasks = generate_dataset(seed, per_cell, templates)
        return write_manifest(tasks, seed, per_cell, out, templates=templates)
    except TemplateError as exc:
        raise QueryError(str(exc), ExitCode.INVALID_CONFIG) from exc
    except (ValueError, OSError) as exc:
        raise QueryError(str(exc), ExitCode.RUNTIME_ERROR) from exc


def compute_plan(manifest: Path, cfg: Config) -> RunPlan:
    """Build the plan without writing anything."""
    try:
        return build_plan(manifest, cfg)
    except PlanBudgetError as exc:
        raise QueryError(str(exc), ExitCode.BUDGET_OR_SECURITY_BLOCK) from exc
    except PlanError as exc:
        raise QueryError(str(exc), ExitCode.INVALID_CONFIG) from exc


def build_and_write_plan(manifest: Path, cfg: Config) -> tuple[RunPlan, Path]:
    """Build and persist the plan. Returns (plan, plan file). Nothing is executed."""
    try:
        plan = build_plan(manifest, cfg)
        path = write_plan(plan)
    except PlanBudgetError as exc:
        raise QueryError(str(exc), ExitCode.BUDGET_OR_SECURITY_BLOCK) from exc
    except PlanError as exc:
        raise QueryError(str(exc), ExitCode.INVALID_CONFIG) from exc
    except OSError as exc:
        raise QueryError(f"cannot write plan: {exc}", ExitCode.RUNTIME_ERROR) from exc
    return plan, path


@dataclass(frozen=True)
class CleanupResult:
    """Retention cleanup outcome. ``retention_days`` is None when retention is not configured."""

    retention_days: int | None
    paths: list[Path]
    deleted: int | None  # None for a dry run


def cleanup_candidates(cfg: Config) -> tuple[int | None, list[Path]]:
    """``(retention_days, directories to delete)``; days is None when not configured."""
    days = cfg.store.retention_days
    if days is None:
        return None, []
    with open_store(cfg) as store:
        return days, retention_candidates(store, days)


def delete_artifacts(paths: list[Path]) -> int:
    """Delete the directories. Returns the number removed."""
    try:
        return apply_retention(paths)
    except OSError as exc:
        raise QueryError(str(exc), ExitCode.RUNTIME_ERROR) from exc


def cleanup_artifacts(cfg: Config, *, apply: bool) -> CleanupResult:
    """List (default) or delete artifact directories older than ``store.retention_days``."""
    days, paths = cleanup_candidates(cfg)
    if days is None or not apply:
        return CleanupResult(days, paths, None)
    return CleanupResult(days, paths, delete_artifacts(paths))
