"""Unit tests for SkillRegistry (Requirements 4.1, 4.2)."""
from __future__ import annotations

from pathlib import Path

import pytest

from cli_agentic_society.data import data_path
from cli_agentic_society.registry.skills import (
    REQUIRED_SKILLS,
    SkillLoadError,
    SkillNotFoundError,
    SkillRegistry,
    content_hash,
    split_front_matter,
)

SKILLS_DIR = data_path("skills")


def _registry() -> SkillRegistry:
    return SkillRegistry(SKILLS_DIR, commit_resolver=lambda _p: "a" * 40).load()


def test_all_eight_skills_present_with_metadata() -> None:
    reg = _registry()
    assert set(REQUIRED_SKILLS) <= set(reg.names())
    for spec in reg.all():
        assert spec.version
        assert spec.content_hash.startswith("sha256:")
        assert spec.roles
        assert spec.input_schema and spec.output_schema
        assert spec.source_commit == "a" * 40


def test_hash_matches_file_and_changes_with_content(tmp_path: Path) -> None:
    reg = _registry()
    raw = reg.path("planner").read_bytes()
    assert reg.get("planner").content_hash == content_hash(raw)
    assert content_hash(raw) != content_hash(raw + b"x")
    assert content_hash(b"a\r\nb") == content_hash(b"a\nb")


def test_for_role_and_unknown_skill() -> None:
    reg = _registry()
    assert [s.name for s in reg.for_role("critic")] == ["critic"]
    with pytest.raises(SkillNotFoundError):
        reg.get("nope")


def test_missing_required_skill_fails(tmp_path: Path) -> None:
    d = tmp_path / "planner"
    d.mkdir()
    (d / "SKILL.md").write_text(
        "---\nname: planner\nversion: 1.0.0\nroles: [planner]\n---\nbody\n", encoding="utf-8"
    )
    with pytest.raises(SkillLoadError, match="missing required skills"):
        SkillRegistry(tmp_path, commit_resolver=lambda _p: None).load()


@pytest.mark.parametrize("text", ["no front matter", "---\nname: x\n", "---\n- a\n---\n"])
def test_bad_front_matter_rejected(text: str) -> None:
    with pytest.raises(SkillLoadError):
        split_front_matter(text)


def test_name_must_match_directory(tmp_path: Path) -> None:
    d = tmp_path / "planner"
    d.mkdir()
    (d / "SKILL.md").write_text("---\nname: other\nversion: 1\n---\n", encoding="utf-8")
    with pytest.raises(SkillLoadError, match="directory name"):
        SkillRegistry(tmp_path, commit_resolver=lambda _p: None).load()
