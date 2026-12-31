"""``web.background`` State_File, liveness, stop and tail helpers. No server is started."""

from __future__ import annotations

import os
import socket
import stat
import subprocess
import sys
from pathlib import Path

import pytest

from cli_agentic_society.web import background as bg
from cli_agentic_society.web.background import StateError, StopOutcome, WebState

STATE = WebState(
    pid=12345,
    host="127.0.0.1",
    port=8765,
    url="http://127.0.0.1:8765/#token=abc",
    workspace="/ws",
    started_at="2026-12-31T10:00:00Z",
)


def _closed_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _dead_pid() -> int:
    proc = subprocess.Popen([sys.executable, "-c", "pass"])  # noqa: S603
    proc.wait()
    return proc.pid


def _write_raw(ws: Path, text: str) -> None:
    p = bg.state_path(ws)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)


def test_state_round_trip_and_modes(tmp_path: Path) -> None:
    bg.write_state(tmp_path, STATE)
    assert bg.read_state(tmp_path) == STATE
    assert stat.S_IMODE(bg.state_path(tmp_path).stat().st_mode) == 0o600
    assert stat.S_IMODE(bg.state_path(tmp_path).parent.stat().st_mode) == 0o700


def test_read_state_absent(tmp_path: Path) -> None:
    assert bg.read_state(tmp_path) is None


@pytest.mark.parametrize(
    "text",
    [
        "not json",
        "[]",
        "{}",
        '{"pid": "1", "host": "h", "port": 1, "url": "u", "workspace": "w", "started_at": "t"}',
        '{"pid": 1, "host": "h", "port": true, "url": "u", "workspace": "w", "started_at": "t"}',
        '{"pid": 1, "host": 5, "port": 1, "url": "u", "workspace": "w", "started_at": "t"}',
    ],
)
def test_read_state_invalid(tmp_path: Path, text: str) -> None:
    _write_raw(tmp_path, text)
    with pytest.raises(StateError):
        bg.read_state(tmp_path)


def test_is_alive_dead_pid(tmp_path: Path) -> None:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        s.listen()
        port = s.getsockname()[1]
        st = WebState(_dead_pid(), "127.0.0.1", port, "u", str(tmp_path), "t")
        assert not bg.is_alive(st)


def test_is_alive_closed_port(tmp_path: Path) -> None:
    st = WebState(os.getpid(), "127.0.0.1", _closed_port(), "u", str(tmp_path), "t")
    assert not bg.is_alive(st)


def test_is_alive_true(tmp_path: Path) -> None:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        s.listen()
        st = WebState(os.getpid(), "127.0.0.1", s.getsockname()[1], "u", str(tmp_path), "t")
        assert bg.is_alive(st)


def test_stop_no_state(tmp_path: Path) -> None:
    assert bg.stop(tmp_path) is StopOutcome.NOT_RUNNING


def test_stop_stale_state_removed(tmp_path: Path) -> None:
    bg.write_state(tmp_path, WebState(_dead_pid(), "127.0.0.1", _closed_port(), "u", "w", "t"))
    assert bg.stop(tmp_path) is StopOutcome.NOT_RUNNING
    assert not bg.state_path(tmp_path).exists()


def test_stop_malformed_state_does_not_signal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    signals: list[tuple[int, int]] = []
    monkeypatch.setattr(os, "kill", lambda pid, sig: signals.append((pid, sig)))
    _write_raw(tmp_path, "garbage")
    with pytest.raises(StateError):
        bg.stop(tmp_path)
    assert signals == []
    assert bg.state_path(tmp_path).exists()


def test_tail(tmp_path: Path) -> None:
    log = tmp_path / "x.log"
    log.write_text("\n".join(f"l{i}" for i in range(30)) + "\n")
    assert bg.tail(log, 3) == "l27\nl28\nl29"
    assert len(bg.tail(log).splitlines()) == 20
    assert bg.tail(log, 0) == ""
    assert bg.tail(tmp_path / "missing.log") == ""
