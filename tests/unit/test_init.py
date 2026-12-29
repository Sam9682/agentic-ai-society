"""`cas init` and packaged-data sync tests (packaged-defaults-and-init, task 3.3)."""
from __future__ import annotations

from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner

from cli_agentic_society.cli import app
from cli_agentic_society.data import data_path
from cli_agentic_society.enums import ExitCode

REPO = Path(__file__).resolve().parents[2]
runner = CliRunner()


def test_init_creates_expected_tree(tmp_path: Path) -> None:
    target = tmp_path / "ws"
    res = runner.invoke(app, ["init", str(target)])
    assert res.exit_code == 0, res.output
    for rel in (
        "experiments/smoke.yaml",
        "architectures/a0_single.yaml",
        "benchmarks/manifests/cas-benchmark-v1.yaml",
        "config/policies/strict.yaml",
        "config/local.example.yaml",
    ):
        assert (target / rel).is_file(), rel
    assert (target / "skills/solver/SKILL.md").is_file()
    assert any((target / "schemas").glob("*.json"))
    text = (target / "config/local.example.yaml").read_text(encoding="utf-8")
    cfg = yaml.safe_load(text)
    assert cfg["store"]["architectures_dir"] == "architectures"
    assert cfg["store"]["skills_dir"] == "skills"
    assert cfg["store"]["schemas_dir"] == "schemas"
    assert "skills/" in res.output and "schemas/" in res.output


def test_init_copies_no_runs_env_or_local_config(tmp_path: Path) -> None:
    target = tmp_path / "ws"
    assert runner.invoke(app, ["init", str(target)]).exit_code == 0
    names = {p.name for p in target.rglob("*")}
    assert "runs" not in names
    assert ".env" not in names
    assert "local.yaml" not in names
    assert (target / "skills").is_dir()
    assert (target / "schemas").is_dir()


def test_init_accepts_existing_empty_dir(tmp_path: Path) -> None:
    target = tmp_path / "empty"
    target.mkdir()
    assert runner.invoke(app, ["init", str(target)]).exit_code == 0


def test_init_dot_in_empty_cwd(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    res = runner.invoke(app, ["init", "."])
    assert res.exit_code == 0, res.output
    assert (tmp_path / "skills").is_dir()
    assert (tmp_path / "schemas").is_dir()
    cfg = yaml.safe_load((tmp_path / "config/local.example.yaml").read_text(encoding="utf-8"))
    assert cfg["store"]["skills_dir"] == "skills"
    # A second init in the now non-empty cwd is refused.
    assert runner.invoke(app, ["init", "."]).exit_code == 2


def test_init_refuses_non_empty_dir(tmp_path: Path) -> None:
    target = tmp_path / "busy"
    target.mkdir()
    keep = target / "keep.txt"
    keep.write_text("mine", encoding="utf-8")
    res = runner.invoke(app, ["init", str(target)])
    assert res.exit_code == int(ExitCode.INVALID_CONFIG) == 2
    assert keep.read_text(encoding="utf-8") == "mine"
    assert [p.name for p in target.iterdir()] == ["keep.txt"]


def test_init_refuses_existing_file(tmp_path: Path) -> None:
    target = tmp_path / "file"
    target.write_text("x", encoding="utf-8")
    assert runner.invoke(app, ["init", str(target)]).exit_code == 2


def test_fallback_note_without_runtime(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ws = tmp_path / "ws"
    assert runner.invoke(app, ["init", str(ws)]).exit_code == 0
    monkeypatch.chdir(ws)
    res = runner.invoke(app, ["doctor"])
    assert "using the example config" in res.output
    res = runner.invoke(app, ["doctor", "--runtime", "mock"])
    assert "using the example config" not in res.output


def _files(root: Path) -> dict[str, bytes]:
    return {
        p.relative_to(root).as_posix(): p.read_bytes()
        for p in root.rglob("*")
        if p.is_file() and p.name != ".gitkeep" and "__pycache__" not in p.parts
    }


@pytest.mark.parametrize(
    ("packaged", "top"),
    [
        ("experiments", "experiments"),
        ("benchmarks/manifests", "benchmarks/manifests"),
        ("config", "config"),
    ],
)
def test_packaged_data_matches_top_level(packaged: str, top: str) -> None:
    head, *rest = packaged.split("/")
    pkg_root = data_path(head)
    for part in rest:
        pkg_root = pkg_root / part
    pkg = _files(Path(str(pkg_root)))
    assert pkg, f"no packaged files under {packaged}"
    top_files = _files(REPO / top)
    for rel, content in pkg.items():
        assert rel in top_files, f"{top}/{rel} missing at top level"
        assert top_files[rel] == content, f"{top}/{rel} differs from the packaged copy"
