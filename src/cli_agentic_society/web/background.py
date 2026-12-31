"""Background process support for ``cas web``: State_File and log helpers.

This module returns data and never prints; the CLI is responsible for output.
"""

from __future__ import annotations

import contextlib
import json
import os
import signal
import socket
import subprocess
import tempfile
import time
from dataclasses import asdict, dataclass, replace
from enum import Enum
from pathlib import Path

STATE_DIR = ".cas"
STATE_NAME = "web.json"
LOG_NAME = "web.log"
STARTUP_TIMEOUT_S = 15.0
STOP_TIMEOUT_S = 10.0


@dataclass(frozen=True)
class WebState:
    """Recorded description of a running background web server."""

    pid: int
    host: str
    port: int
    url: str
    workspace: str
    started_at: str  # ISO 8601 UTC


class StateError(Exception):
    """Raised when the State_File exists but cannot be parsed."""


def state_path(workspace: Path) -> Path:
    """Return the State_File path for ``workspace``."""
    return workspace / STATE_DIR / STATE_NAME


def log_path(workspace: Path) -> Path:
    """Return the Log_File path for ``workspace``."""
    return workspace / STATE_DIR / LOG_NAME


def read_state(workspace: Path) -> WebState | None:
    """Read the State_File; return None if absent, raise StateError if invalid."""
    path = state_path(workspace)
    try:
        raw = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise StateError(f"cannot read {path}: {exc}") from exc
    try:
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise TypeError("top-level value is not an object")
        pid, port = data["pid"], data["port"]
        if (
            isinstance(pid, bool)
            or isinstance(port, bool)
            or not isinstance(pid, int)
            or not isinstance(port, int)
        ):
            raise TypeError("pid and port must be integers")
        strs = {k: data[k] for k in ("host", "url", "workspace", "started_at")}
        if not all(isinstance(v, str) for v in strs.values()):
            raise TypeError("host, url, workspace and started_at must be strings")
        return WebState(pid=pid, port=port, **strs)
    except (ValueError, KeyError, TypeError) as exc:
        raise StateError(f"invalid state file {path}: {exc}") from exc


def write_state(workspace: Path, state: WebState) -> None:
    """Write the State_File atomically with mode 0600 in a 0700 ``.cas`` dir."""
    path = state_path(workspace)
    directory = path.parent
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=directory, prefix=".web-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(asdict(state), fh)
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


def remove_state(workspace: Path) -> None:
    """Delete the State_File if present."""
    with contextlib.suppress(FileNotFoundError):
        state_path(workspace).unlink()


class BackgroundStartError(Exception):
    """Raised when the background server fails to start; message has the log tail."""


class StopOutcome(Enum):
    """Result of :func:`stop`."""

    NOT_RUNNING = "not_running"
    STOPPED = "stopped"
    KILLED = "killed"


def _connect_host(host: str) -> str:
    return "127.0.0.1" if host in ("0.0.0.0", "::", "") else host  # noqa: S104


def _port_open(host: str, port: int) -> bool:
    try:
        with socket.create_connection((_connect_host(host), port), timeout=0.5):
            return True
    except OSError:
        return False


def _pid_exists(pid: int) -> bool:
    if pid <= 0:
        return False
    # Reap the pid if it is our own zombie child, so the check below is accurate.
    with contextlib.suppress(ChildProcessError, OSError):
        os.waitpid(pid, os.WNOHANG)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def is_alive(state: WebState) -> bool:
    """Return True if the pid exists and host:port accepts TCP connections."""
    return _pid_exists(state.pid) and _port_open(state.host, state.port)


def _terminate(proc: subprocess.Popen[bytes]) -> None:
    if proc.poll() is not None:
        return
    with contextlib.suppress(ProcessLookupError):
        proc.terminate()
    try:
        proc.wait(timeout=STOP_TIMEOUT_S)
    except subprocess.TimeoutExpired:
        with contextlib.suppress(ProcessLookupError):
            proc.kill()
        proc.wait()


def start(workspace: Path, argv: list[str], env_token: str, state: WebState) -> WebState:
    """Spawn a detached server, record its pid and wait until it accepts connections.

    ``state`` supplies host, port, url, workspace and started_at; its pid is
    replaced by the child pid. Raises BackgroundStartError on early exit or timeout.
    """
    log = log_path(workspace)
    log.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    env = {**os.environ, "CAS_WEB_TOKEN": env_token}
    with open(log, "ab") as log_fh:
        proc = subprocess.Popen(  # noqa: S603
            argv,
            start_new_session=True,
            stdin=subprocess.DEVNULL,
            stdout=log_fh,
            stderr=log_fh,
            env=env,
            cwd=workspace,
        )
    new_state = replace(state, pid=proc.pid)
    try:
        write_state(workspace, new_state)
    except BaseException:
        _terminate(proc)
        raise

    deadline = time.monotonic() + STARTUP_TIMEOUT_S
    while True:
        code = proc.poll()
        if code is not None:
            remove_state(workspace)
            raise BackgroundStartError(
                f"web server exited with code {code} before accepting connections "
                f"on port {state.port}\n{tail(log)}"
            )
        if _port_open(state.host, state.port):
            return new_state
        if time.monotonic() >= deadline:
            _terminate(proc)
            remove_state(workspace)
            raise BackgroundStartError(
                f"web server did not accept connections on port {state.port} "
                f"within {STARTUP_TIMEOUT_S:g}s\n{tail(log)}"
            )
        time.sleep(0.2)


def _wait_gone(pid: int, timeout: float) -> bool:
    deadline = time.monotonic() + timeout
    while _pid_exists(pid):
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.1)
    return True


def stop(workspace: Path, timeout: float = STOP_TIMEOUT_S) -> StopOutcome:
    """Stop the background server; StateError propagates without signaling."""
    state = read_state(workspace)
    if state is None:
        return StopOutcome.NOT_RUNNING
    if not is_alive(state):
        remove_state(workspace)
        return StopOutcome.NOT_RUNNING
    try:
        os.kill(state.pid, signal.SIGTERM)
    except ProcessLookupError:
        remove_state(workspace)
        return StopOutcome.STOPPED
    if _wait_gone(state.pid, timeout):
        remove_state(workspace)
        return StopOutcome.STOPPED
    with contextlib.suppress(ProcessLookupError):
        os.kill(state.pid, signal.SIGKILL)
    _wait_gone(state.pid, 2.0)
    remove_state(workspace)
    return StopOutcome.KILLED


def tail(path: Path, lines: int = 20) -> str:
    """Return the last ``lines`` lines of ``path``, or "" if unreadable."""
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    if lines <= 0:
        return ""
    return "\n".join(text.splitlines()[-lines:])
