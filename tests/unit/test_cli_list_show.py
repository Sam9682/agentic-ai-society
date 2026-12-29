"""CliRunner tests for the read-only list/show commands (list-show-commands, task 4.1)."""
from __future__ import annotations

import re
import shutil
from pathlib import Path

import pytest
from typer.testing import CliRunner

from cli_agentic_society.cli import _registry, app
from cli_agentic_society.data import data_path
from cli_agentic_society.enums import ExitCode

SRC = Path(__file__).resolve().parents[2]
runner = CliRunner()
CONFIG = """schema_version: 1
runtime: mock
policy: policies/strict.yaml
default_model: mock-small
models:
  mock-small: {backend: mock, name: mock-small}
  baseline-model: {backend: mock, name: baseline-model}
  default: {backend: mock, name: default}
store:
  runs_dir: runs
  db_path: runs/cas.sqlite
  architectures_dir: architectures
  skills_dir: skills
  hidden_tests_dir: hidden
"""


def _workspace(root: Path, *, with_data: bool) -> Path:
    root.mkdir()
    for name in ("experiments", "benchmarks", "config", "docs"):
        shutil.copytree(SRC / name, root / name, ignore=shutil.ignore_patterns("local.yaml"))
    if with_data:
        for name in ("architectures", "skills"):
            shutil.copytree(data_path(name), root / name)
    (root / "config/e2e.yaml").write_text(CONFIG, encoding="utf-8")
    return root


@pytest.fixture
def empty_ws(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = _workspace(tmp_path / "empty", with_data=True)
    monkeypatch.chdir(root)
    return root


@pytest.fixture(scope="module")
def smoke_ws(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, str]:
    """A workspace holding one completed mock smoke experiment."""
    root = _workspace(tmp_path_factory.mktemp("populated") / "ws", with_data=True)
    mp = pytest.MonkeyPatch()
    mp.chdir(root)
    try:
        res = runner.invoke(
            app, ["experiment", "run", "experiments/smoke.yaml", "--config", "config/e2e.yaml"]
        )
        assert res.exit_code == ExitCode.OK, res.output
        m = re.search(r"experiment: (exp_[0-9a-f]+) \(completed\)", res.output)
        assert m, res.output
        return root, m.group(1)
    finally:
        mp.undo()


@pytest.fixture
def populated(smoke_ws: tuple[Path, str], monkeypatch: pytest.MonkeyPatch) -> tuple[Path, str]:
    monkeypatch.chdir(smoke_ws[0])
    return smoke_ws


# ---- experiment list ---------------------------------------------------------------------
def test_experiment_list_empty_store_creates_nothing(empty_ws: Path) -> None:
    res = runner.invoke(app, ["experiment", "list", "--config", "config/e2e.yaml"])
    assert res.exit_code == 0, res.output
    assert "no experiments found" in res.output
    assert not (empty_ws / "runs").exists()


def test_experiment_list_populated_shows_id_and_counts(populated: tuple[Path, str]) -> None:
    _, exp = populated
    res = runner.invoke(app, ["experiment", "list", "--config", "config/e2e.yaml"])
    assert res.exit_code == 0, res.output
    line = next(ln for ln in res.output.splitlines() if exp in ln)
    assert "completed" in line
    assert "6 (completed=6)" in line


# ---- experiment show ---------------------------------------------------------------------
def test_experiment_show_populated_key_sections(populated: tuple[Path, str]) -> None:
    _, exp = populated
    res = runner.invoke(app, ["experiment", "show", exp, "--config", "config/e2e.yaml"])
    assert res.exit_code == 0, res.output
    for section in (
        f"experiment: {exp}",
        "state: completed",
        "manifest hash:",
        "plan hash:",
        "runtime: mock",
        "phases:",
        "- smoke:",
        "budget (planned limits):",
        "budget ledger",
        "usage records:",
        "artifact dir:",
        "events dir:",
    ):
        assert section in res.output, section


def test_experiment_show_unknown_id_exit_2_creates_nothing(empty_ws: Path) -> None:
    res = runner.invoke(app, ["experiment", "show", "exp_nope", "--config", "config/e2e.yaml"])
    assert res.exit_code == int(ExitCode.INVALID_CONFIG) == 2
    assert "unknown experiment" in res.output
    assert not (empty_ws / "runs").exists()


# ---- skills show -------------------------------------------------------------------------
def test_skills_show_known_skill(empty_ws: Path) -> None:
    spec = _registry(empty_ws / "skills").get("critic")
    body = _registry(empty_ws / "skills").body("critic").strip()
    res = runner.invoke(app, ["skills", "show", "critic", "--skills-dir", "skills"])
    assert res.exit_code == 0, res.output
    assert "name: critic" in res.output
    assert f"version: {spec.version}" in res.output
    assert f"content_hash: {spec.content_hash}" in res.output
    assert body and body.splitlines()[0] in res.output


def test_skills_show_unknown_lists_available(empty_ws: Path) -> None:
    res = runner.invoke(app, ["skills", "show", "nope", "--skills-dir", "skills"])
    assert res.exit_code == 2
    assert "unknown skill" in res.output
    for name in _registry(empty_ws / "skills").names():
        assert name in res.output


# ---- architectures list ------------------------------------------------------------------
def test_architectures_list_all_valid(empty_ws: Path) -> None:
    res = runner.invoke(app, ["architectures", "list", "--config", "config/e2e.yaml"])
    assert res.exit_code == 0, res.output
    rows = [ln for ln in res.output.splitlines() if re.match(r"a\d_", ln)]
    assert {ln.split("\t")[0][:2] for ln in rows} == {f"a{i}" for i in range(9)}
    assert all(ln.endswith("\tok") for ln in rows), res.output


def test_architectures_list_empty_dir(empty_ws: Path) -> None:
    shutil.rmtree(empty_ws / "architectures")
    (empty_ws / "architectures").mkdir()
    res = runner.invoke(app, ["architectures", "list", "--config", "config/e2e.yaml"])
    assert res.exit_code == 0, res.output
    assert "no architecture files found" in res.output


def test_architectures_list_invalid_file_reported(empty_ws: Path) -> None:
    (empty_ws / "architectures" / "broken.yaml").write_text("not: [valid", encoding="utf-8")
    res = runner.invoke(app, ["architectures", "list", "--config", "config/e2e.yaml"])
    assert res.exit_code == 0, res.output
    line = next(ln for ln in res.output.splitlines() if ln.startswith("broken.yaml"))
    assert "invalid" in line
    assert "ok" in res.output
