"""``cas web`` option validation and startup. No port is ever bound: ``serve`` is replaced."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from hypothesis import given, settings
from hypothesis import strategies as st
from typer.testing import CliRunner

from cli_agentic_society.cli import app
from cli_agentic_society.web import server

ROOT = Path(__file__).resolve().parents[2]
runner = CliRunner()


@pytest.fixture(autouse=True)
def _in_root(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(ROOT)


@pytest.fixture
def calls(monkeypatch: pytest.MonkeyPatch) -> list[tuple[FastAPI, str, int]]:
    seen: list[tuple[FastAPI, str, int]] = []
    monkeypatch.setattr(server, "serve", lambda a, h, p: seen.append((a, h, p)))
    return seen


def _cfg(tmp_path: Path) -> str:
    p = tmp_path / "cfg.yaml"
    p.write_text(
        f"schema_version: 1\nruntime: mock\npolicy: {ROOT / 'config/policies/strict.yaml'}\n"
    )
    return str(p)


def test_defaults_start_on_loopback_and_print_fragment_token(
    calls: list[Any], tmp_path: Path
) -> None:
    result = runner.invoke(app, ["web", "--config", _cfg(tmp_path), "--runtime", "mock"])
    assert result.exit_code == 0, result.output
    (web_app, host, port), = calls
    assert (host, port) == ("127.0.0.1", 8765)
    token = web_app.state.token
    assert f"http://127.0.0.1:8765/#token={token}" in result.output.replace("\n", "")


def test_non_loopback_requires_allow_remote(calls: list[Any], tmp_path: Path) -> None:
    result = runner.invoke(app, ["web", "--host", "0.0.0.0", "--config", _cfg(tmp_path)])
    assert result.exit_code == 2
    assert "--allow-remote" in result.output
    assert calls == []


def test_allow_remote_warns_about_budget_and_tls(calls: list[Any], tmp_path: Path) -> None:
    result = runner.invoke(
        app, ["web", "--host", "0.0.0.0", "--allow-remote", "--config", _cfg(tmp_path)]
    )
    assert result.exit_code == 0, result.output
    assert "spend budget" in result.output and "no TLS" in result.output
    assert len(calls) == 1


def test_bad_runtime_and_bad_config_exit_2(calls: list[Any], tmp_path: Path) -> None:
    bad_rt = runner.invoke(app, ["web", "--config", _cfg(tmp_path), "--runtime", "nope"])
    assert bad_rt.exit_code == 2
    missing = runner.invoke(app, ["web", "--config", str(tmp_path / "missing.yaml")])
    assert missing.exit_code == 2
    assert calls == []


def test_keyboard_interrupt_exits_6(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    def boom(*_: Any) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr(server, "serve", boom)
    result = runner.invoke(app, ["web", "--config", _cfg(tmp_path)])
    assert result.exit_code == 6


def test_browser_opens_only_with_open_flag(
    calls: list[Any], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    opened: list[str] = []
    monkeypatch.setattr(
        "cli_agentic_society.cli._open_browser_quietly", lambda url: opened.append(url) or True
    )
    runner.invoke(app, ["web", "--config", _cfg(tmp_path)])  # not a TTY: no open
    assert opened == []
    runner.invoke(app, ["web", "--open", "--config", _cfg(tmp_path)])
    assert len(opened) == 1 and "#token=" in opened[0]


@settings(max_examples=100)
@given(st.integers(min_value=0, max_value=2**24 - 1))
def test_loopback_range_is_loopback(n: int) -> None:
    host = f"127.{n >> 16 & 255}.{n >> 8 & 255}.{n & 255}"
    assert server.is_loopback_host(host)


@pytest.mark.parametrize("host", ["localhost", "::1", "[::1]", "127.0.0.1"])
def test_loopback_names(host: str) -> None:
    assert server.is_loopback_host(host)


@pytest.mark.parametrize("host", ["0.0.0.0", "192.168.1.5", "example.com", "::"])
def test_non_loopback_names(host: str) -> None:
    assert not server.is_loopback_host(host)
