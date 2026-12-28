"""Compile Skills to the CAO format (Requirements 4.3 to 4.6).

CAO format (integration audit, capability 5): a ``<name>/SKILL.md`` folder per skill plus an agent
profile Markdown file with YAML front matter. Output goes only into a run-scoped directory
``runs/<exp>/<run>/profiles/``. Nothing is installed globally and no CAO API is called.

Tool policy is NOT written here. The Runtime_Adapter enforces it at launch (``allowed_tools``).
Compiled files carry no tool grants, and the skill text is never the policy (Requirement 4.6).
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from cli_agentic_society.registry.skills import SkillRegistry

_SAFE = re.compile(r"[^a-z0-9-]+")


class CompileCollisionError(RuntimeError):
    """A different file already exists at a planned path."""


@dataclass(frozen=True)
class PlannedFile:
    path: Path
    content: str
    action: str  # "create" | "unchanged"


def profile_name(experiment_id: str, skill: str, content_hash: str) -> str:
    """``cas-<exp8>-<skill>-<hash8>``: unique per experiment, skill and content."""
    exp8 = _SAFE.sub("", experiment_id.lower().replace("_", "-"))[:8] or "exp"
    skill_part = _SAFE.sub("-", skill.lower()).strip("-")
    return f"cas-{exp8}-{skill_part}-{content_hash.removeprefix('sha256:')[:8]}"


def _front_matter(meta: dict[str, Any], body: str) -> str:
    head = yaml.safe_dump(meta, sort_keys=True, allow_unicode=True, default_flow_style=False)
    return f"---\n{head}---\n{body.rstrip()}\n"


def plan_skill(
    registry: SkillRegistry, skill: str, experiment_id: str, profiles_dir: Path
) -> list[PlannedFile]:
    """Files compiling ``skill`` would write. Pure: touches the disk only to read existing files."""
    spec = registry.get(skill)
    name = profile_name(experiment_id, skill, spec.content_hash)
    body = registry.body(skill)
    description = next((ln.strip("# ").strip() for ln in body.splitlines() if ln.strip()), skill)
    cas_meta = {
        "skill": spec.name,
        "version": spec.version,
        "content_hash": spec.content_hash,
        "source_commit": spec.source_commit,
    }
    skill_md = _front_matter({"name": name, "description": description, "cas": cas_meta}, body)
    profile_md = _front_matter(
        {"name": name, "description": description, "skills": [name], "cas": cas_meta},
        f"Follow the skill `{name}`.",
    )
    planned: list[PlannedFile] = []
    for path, content in (
        (profiles_dir / name / "SKILL.md", skill_md),
        (profiles_dir / f"{name}.md", profile_md),
    ):
        action = "create"
        if path.exists():
            if path.read_text(encoding="utf-8") != content:
                raise CompileCollisionError(f"refusing to overwrite different file: {path}")
            action = "unchanged"
        planned.append(PlannedFile(path, content, action))
    return planned


def plan_all(
    registry: SkillRegistry,
    experiment_id: str,
    run_dir: Path,
    skills: list[str] | None = None,
) -> list[PlannedFile]:
    profiles_dir = Path(run_dir) / "profiles"
    out: list[PlannedFile] = []
    for skill in skills if skills is not None else registry.names():
        out.extend(plan_skill(registry, skill, experiment_id, profiles_dir))
    paths = [p.path for p in out]
    if len(set(paths)) != len(paths):
        raise CompileCollisionError("planned paths are not unique")
    return out


def compile_skills(
    registry: SkillRegistry,
    experiment_id: str,
    run_dir: Path,
    skills: list[str] | None = None,
    *,
    dry_run: bool = False,
) -> list[PlannedFile]:
    """Write compiled files under ``run_dir/profiles``. With ``dry_run`` nothing is written."""
    planned = plan_all(registry, experiment_id, run_dir, skills)
    if dry_run:
        return planned
    for item in planned:
        if item.action == "create":
            item.path.parent.mkdir(parents=True, exist_ok=True)
            item.path.write_text(item.content, encoding="utf-8")
    return planned
