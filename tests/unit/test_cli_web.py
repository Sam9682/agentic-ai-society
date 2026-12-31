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
from cli_agentic_society.web import background as bg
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
    ((web_app, host, port),) = calls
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


# --- --background / --stop (cas-web-background) ---------------------------------------------


def _state(pid: int = 4242, url: str = "http://127.0.0.1:8765/#token=old") -> bg.WebState:
    return bg.WebState(
        pid=pid,
        host="127.0.0.1",
        port=8765,
        url=url,
        workspace=str(ROOT),
        started_at="2026-01-01T00:00:00Z",
    )


class Bg:
    def __init__(self) -> None:
        self.start_calls: list[tuple[Any, list[str], str, bg.WebState]] = []
        self.removed = 0
        self.existing: bg.WebState | None = None
        self.alive = True
        self.start_error: Exception | None = None


@pytest.fixture
def fake_bg(monkeypatch: pytest.MonkeyPatch) -> Bg:
    f = Bg()

    def start(ws: Any, argv: list[str], env_token: str, state: bg.WebState) -> bg.WebState:
        f.start_calls.append((ws, argv, env_token, state))
        if f.start_error is not None:
            raise f.start_error
        return bg.WebState(**{**state.__dict__, "pid": 777})

    def remove(_ws: Any) -> None:
        f.removed += 1

    monkeypatch.setattr(bg, "start", start)
    monkeypatch.setattr(bg, "read_state", lambda _ws: f.existing)
    monkeypatch.setattr(bg, "is_alive", lambda _s: f.alive)
    monkeypatch.setattr(bg, "remove_state", remove)
    return f


def test_background_with_stop_exits_2(fake_bg: Bg, tmp_path: Path) -> None:
    result = runner.invoke(app, ["web", "--background", "--stop", "--config", _cfg(tmp_path)])
    assert result.exit_code == 2
    assert fake_bg.start_calls == []


@pytest.mark.parametrize("flag", ["--background", "--stop"])
def test_non_posix_exits_2(
    flag: str, fake_bg: Bg, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    stops: list[Any] = []
    monkeypatch.setattr(bg, "stop", lambda ws: stops.append(ws))
    monkeypatch.setattr("cli_agentic_society.cli.os.name", "nt")
    result = runner.invoke(app, ["web", flag, "--config", _cfg(tmp_path)])
    assert result.exit_code == 2
    assert "not supported" in result.output
    assert fake_bg.start_calls == [] and stops == []


def test_background_bad_config_exits_2_before_spawn(fake_bg: Bg, tmp_path: Path) -> None:
    result = runner.invoke(app, ["web", "-d", "--config", str(tmp_path / "missing.yaml")])
    assert result.exit_code == 2
    assert fake_bg.start_calls == []


def test_background_non_loopback_needs_allow_remote(fake_bg: Bg, tmp_path: Path) -> None:
    result = runner.invoke(
        app, ["web", "--background", "--host", "0.0.0.0", "--config", _cfg(tmp_path)]
    )
    assert result.exit_code == 2
    assert "--allow-remote" in result.output
    assert fake_bg.start_calls == []


def test_background_already_running_prints_url_and_pid(fake_bg: Bg, tmp_path: Path) -> None:
    fake_bg.existing = _state(pid=4242)
    result = runner.invoke(app, ["web", "--background", "--config", _cfg(tmp_path)])
    assert result.exit_code == 0, result.output
    flat = result.output.replace("\n", "")
    assert "http://127.0.0.1:8765/#token=old" in flat and "4242" in flat
    assert fake_bg.start_calls == [] and fake_bg.removed == 0


def test_background_stale_state_is_replaced(fake_bg: Bg, tmp_path: Path) -> None:
    fake_bg.existing = _state()
    fake_bg.alive = False
    result = runner.invoke(app, ["web", "--background", "--config", _cfg(tmp_path)])
    assert result.exit_code == 0, result.output
    assert fake_bg.removed == 1
    assert len(fake_bg.start_calls) == 1


def test_background_success_output_and_token_not_in_argv(fake_bg: Bg, tmp_path: Path) -> None:
    result = runner.invoke(
        app,
        ["web", "-d", "--port", "9123", "--config", _cfg(tmp_path), "--runtime", "mock"],
    )
    assert result.exit_code == 0, result.output
    ((_, argv, env_token, initial),) = fake_bg.start_calls
    flat = result.output.replace("\n", "")
    assert f"http://127.0.0.1:9123/#token={env_token}" in flat
    assert "777" in flat and "web.log" in flat
    assert env_token and not any(env_token in a for a in argv)
    assert "--no-open" in argv and argv[argv.index("--port") + 1] == "9123"
    assert argv[argv.index("--runtime") + 1] == "mock"
    assert "--allow-remote" not in argv
    assert initial.port == 9123


def test_background_allow_remote_forwarded(fake_bg: Bg, tmp_path: Path) -> None:
    result = runner.invoke(
        app,
        ["web", "-d", "--host", "0.0.0.0", "--allow-remote", "--config", _cfg(tmp_path)],
    )
    assert result.exit_code == 0, result.output
    assert "--allow-remote" in fake_bg.start_calls[0][1]


def test_background_opens_browser_only_with_open(
    fake_bg: Bg, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    opened: list[str] = []
    monkeypatch.setattr(
        "cli_agentic_society.cli._open_browser_quietly", lambda url: opened.append(url) or True
    )
    runner.invoke(app, ["web", "-d", "--config", _cfg(tmp_path)])
    assert opened == []
    runner.invoke(app, ["web", "-d", "--open", "--config", _cfg(tmp_path)])
    assert len(opened) == 1 and "#token=" in opened[0]


def test_background_start_error_exits_5(fake_bg: Bg, tmp_path: Path) -> None:
    fake_bg.start_error = bg.BackgroundStartError("port 8765 in use")
    result = runner.invoke(app, ["web", "-d", "--config", _cfg(tmp_path)])
    assert result.exit_code == 5
    assert "8765" in result.output


@pytest.mark.parametrize(
    ("outcome", "text"),
    [
        (bg.StopOutcome.NOT_RUNNING, "no background web UI is running"),
        (bg.StopOutcome.STOPPED, "stopped"),
        (bg.StopOutcome.KILLED, "stopped"),
    ],
)
def test_stop_outcomes(outcome: bg.StopOutcome, text: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(bg, "stop", lambda _ws: outcome)
    result = runner.invoke(app, ["web", "--stop"])
    assert result.exit_code == 0, result.output
    assert text in result.output


def test_stop_state_error_exits_5(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(_ws: Any) -> None:
        raise bg.StateError("cannot parse web.json")

    monkeypatch.setattr(bg, "stop", boom)
    result = runner.invoke(app, ["web", "--stop"])
    assert result.exit_code == 5
    assert "web.json" in result.output


def test_help_mentions_background_and_stop() -> None:
    result = runner.invoke(app, ["web", "--help"])
    assert result.exit_code == 0
    assert "--background" in result.output and "-d" in result.output
    assert "--stop" in result.output


def test_foreground_unchanged_does_not_touch_background(
    calls: list[Any], fake_bg: Bg, tmp_path: Path
) -> None:
    result = runner.invoke(app, ["web", "--config", _cfg(tmp_path), "--runtime", "mock"])
    assert result.exit_code == 0, result.output
    assert len(calls) == 1 and fake_bg.start_calls == []
