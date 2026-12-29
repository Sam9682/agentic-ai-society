"""Tests for skill compilation (Requirements 4.3 to 4.6)."""
from __future__ import annotations

from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st
from typer.testing import CliRunner

from cli_agentic_society.cli import app
from cli_agentic_society.data import data_path
from cli_agentic_society.registry.compile import (
    CompileCollisionError,
    compile_skills,
    profile_name,
)
from cli_agentic_society.registry.skills import SkillRegistry, split_front_matter

SKILLS_DIR = data_path("skills")


def _registry() -> SkillRegistry:
    return SkillRegistry(SKILLS_DIR, commit_resolver=lambda _p: "a" * 40).load()


def test_compile_writes_only_in_run_dir_with_unique_names(tmp_path: Path) -> None:
    run_dir = tmp_path / "runs" / "exp_1" / "run_1"
    planned = compile_skills(_registry(), "exp_12345678abc", run_dir)
    assert len(planned) == 16
    assert len({p.path for p in planned}) == 16
    for p in planned:
        assert p.path.is_relative_to(run_dir / "profiles")
        assert p.path.exists()
    skill_md = next(p for p in planned if p.path.name == "SKILL.md")
    meta, _ = split_front_matter(skill_md.path.read_text())
    assert meta["name"].startswith("cas-exp-1234")


def test_dry_run_writes_nothing(tmp_path: Path) -> None:
    planned = compile_skills(_registry(), "e", tmp_path / "r", dry_run=True)
    assert planned
    assert not (tmp_path / "r").exists()


def test_compile_is_idempotent_and_detects_collision(tmp_path: Path) -> None:
    reg = _registry()
    first = compile_skills(reg, "e", tmp_path)
    again = compile_skills(reg, "e", tmp_path)
    assert all(p.action == "unchanged" for p in again)
    first[0].path.write_text("tampered", encoding="utf-8")
    with pytest.raises(CompileCollisionError):
        compile_skills(reg, "e", tmp_path)


def test_compiled_files_grant_no_tools(tmp_path: Path) -> None:
    for p in compile_skills(_registry(), "e", tmp_path):
        meta, _ = split_front_matter(p.path.read_text())
        assert "allowed_tools" not in meta and "tools" not in meta


def test_cli_dry_run_lists_without_installing(tmp_path: Path) -> None:
    run_dir = tmp_path / "out"
    res = CliRunner().invoke(
        app,
        ["skills", "sync", "--dry-run", "--skills-dir", str(SKILLS_DIR), "--run-dir", str(run_dir)],
    )
    assert res.exit_code == 0, res.output
    assert "create" in res.output and "planner" in res.output
    assert not run_dir.exists()


@given(
    st.text(min_size=0, max_size=30),
    st.sampled_from(["planner", "meta-designer"]),
    st.text(alphabet="0123456789abcdef", min_size=64, max_size=64),
)
def test_profile_name_is_safe_and_hash_sensitive(exp: str, skill: str, h: str) -> None:
    """**Validates: Requirements 4.4**"""
    name = profile_name(exp, skill, "sha256:" + h)
    assert name.startswith("cas-") and name.endswith(h[:8])
    assert all(c.isalnum() or c == "-" for c in name)
