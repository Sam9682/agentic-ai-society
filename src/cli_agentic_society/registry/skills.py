"""SkillRegistry: reads ``skills/*/SKILL.md`` into SkillSpec records (Requirements 4.1, 4.2)."""
from __future__ import annotations

import hashlib
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Any

import yaml
from pydantic import ValidationError

from cli_agentic_society.domain.skill import SkillSpec

REQUIRED_SKILLS: tuple[str, ...] = (
    "planner",
    "solver",
    "critic",
    "verifier",
    "aggregator",
    "explorer",
    "pheromone",
    "meta-designer",
)

_FENCE = "---"


class SkillLoadError(ValueError):
    """Raised when a SKILL.md file is missing, malformed or invalid."""


class SkillNotFoundError(KeyError):
    """Raised when a skill name is not in the registry."""


def content_hash(data: bytes) -> str:
    """``sha256:<hex>`` of the file bytes, with CRLF normalized to LF."""
    normalized = data.replace(b"\r\n", b"\n")
    return "sha256:" + hashlib.sha256(normalized).hexdigest()


def split_front_matter(text: str) -> tuple[dict[str, Any], str]:
    """Split a SKILL.md into its YAML front matter mapping and the Markdown body."""
    lines = text.replace("\r\n", "\n").split("\n")
    if not lines or lines[0].strip() != _FENCE:
        raise SkillLoadError("missing front matter opening '---'")
    for i in range(1, len(lines)):
        if lines[i].strip() == _FENCE:
            try:
                meta = yaml.safe_load("\n".join(lines[1:i]))  # never yaml.load
            except yaml.YAMLError as exc:
                raise SkillLoadError(f"invalid front matter YAML: {exc}") from exc
            if not isinstance(meta, dict):
                raise SkillLoadError("front matter must be a mapping")
            return meta, "\n".join(lines[i + 1 :]).lstrip("\n")
    raise SkillLoadError("missing front matter closing '---'")


def git_head_commit(repo: Path) -> str | None:
    """Current commit of ``repo`` or None when git or the repository is unavailable."""
    try:
        proc = subprocess.run(  # noqa: S603 - fixed argv, no shell
            ["git", "-C", str(repo), "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    out = proc.stdout.strip()
    if proc.returncode != 0 or len(out) < 7 or any(c not in "0123456789abcdef" for c in out):
        return None
    return out


class SkillRegistry:
    """Catalogue of Skills read from a ``skills/`` directory."""

    def __init__(
        self,
        skills_dir: str | Path,
        *,
        commit_resolver: Callable[[Path], str | None] = git_head_commit,
    ) -> None:
        self.skills_dir = Path(skills_dir)
        self._commit_resolver = commit_resolver
        self._skills: dict[str, SkillSpec] = {}
        self._bodies: dict[str, str] = {}
        self._paths: dict[str, Path] = {}

    def load(self) -> SkillRegistry:
        """(Re)read every ``<skills_dir>/*/SKILL.md``. Raises SkillLoadError on any defect."""
        if not self.skills_dir.is_dir():
            raise SkillLoadError(f"skills directory not found: {self.skills_dir}")
        commit = self._commit_resolver(self.skills_dir)
        skills: dict[str, SkillSpec] = {}
        bodies: dict[str, str] = {}
        paths: dict[str, Path] = {}
        for path in sorted(self.skills_dir.glob("*/SKILL.md")):
            spec, body = self._read(path, commit)
            if spec.name in skills:
                raise SkillLoadError(f"duplicate skill name {spec.name!r}: {path}")
            skills[spec.name] = spec
            bodies[spec.name] = body
            paths[spec.name] = path
        missing = [n for n in REQUIRED_SKILLS if n not in skills]
        if missing:
            raise SkillLoadError(f"missing required skills: {', '.join(missing)}")
        self._skills, self._bodies, self._paths = skills, bodies, paths
        return self

    @staticmethod
    def _read(path: Path, commit: str | None) -> tuple[SkillSpec, str]:
        try:
            raw = path.read_bytes()
            text = raw.decode("utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            raise SkillLoadError(f"cannot read {path}: {exc}") from exc
        try:
            meta, body = split_front_matter(text)
        except SkillLoadError as exc:
            raise SkillLoadError(f"{path}: {exc}") from exc
        if meta.get("name") != path.parent.name:
            raise SkillLoadError(f"{path}: name {meta.get('name')!r} must equal directory name")
        data = {
            "name": meta.get("name"),
            "version": str(meta["version"]) if "version" in meta else None,
            "content_hash": content_hash(raw),
            "roles": meta.get("roles", []),
            "input_schema": meta.get("input_schema", {}),
            "output_schema": meta.get("output_schema", {}),
            "permissions": meta.get("permissions", []),
            "source_commit": meta.get("source_commit", commit),
        }
        try:
            return SkillSpec.model_validate(data), body
        except ValidationError as exc:
            raise SkillLoadError(f"{path}: {exc}") from exc

    def names(self) -> list[str]:
        return sorted(self._skills)

    def get(self, name: str) -> SkillSpec:
        try:
            return self._skills[name]
        except KeyError:
            raise SkillNotFoundError(name) from None

    def all(self) -> list[SkillSpec]:
        return [self._skills[n] for n in self.names()]

    def body(self, name: str) -> str:
        """Markdown instructions of a skill (without front matter)."""
        self.get(name)
        return self._bodies[name]

    def path(self, name: str) -> Path:
        self.get(name)
        return self._paths[name]

    def for_role(self, role: str) -> list[SkillSpec]:
        """Skills whose compatible roles include ``role``."""
        return [s for s in self.all() if role in s.roles]

    def catalog(self) -> dict[str, str]:
        """Mapping ``name -> version`` for architecture validation."""
        return {n: s.version for n, s in self._skills.items()}
