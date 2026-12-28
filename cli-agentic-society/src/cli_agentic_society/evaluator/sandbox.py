"""Subprocess sandbox for evaluating submitted Python code (Requirement 12.4).

The submission runs in a separate interpreter process with:
- a scrubbed environment (no secrets inherited) and an empty temporary working directory;
- no network (socket creation is disabled inside the child, before the code is loaded);
- CPU time, address space, process count, file size and open-file limits (POSIX rlimits),
  plus a wall-clock timeout enforced by the parent that kills the whole process group.

Hidden tests reach the child through stdin only, never through the filesystem. The child
reports results on stdout behind a per-run random nonce the submission cannot know.
Executing the submission is the purpose of this module, so the ``exec`` lives in the
child runner only and nothing here ever executes code in the CAS process itself.
"""
from __future__ import annotations

import json
import os
import secrets
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class SandboxLimits:
    wall_seconds: float = 10.0
    cpu_seconds: int = 5
    memory_bytes: int = 512 * 1024 * 1024
    max_processes: int = 0  # extra processes allowed above the user's current count (RLIMIT_NPROC)
    max_file_bytes: int = 1024 * 1024
    max_open_files: int = 64
    max_output_bytes: int = 1024 * 1024


@dataclass(frozen=True)
class SandboxResult:
    ok: bool  # the runner completed and produced a verdict for every test
    passed: tuple[bool, ...]
    error: str | None = None  # "timeout", "crash", "load_error: ...", "no_result"


_RUNNER = r'''
import json, sys
payload = json.loads(sys.stdin.read())
nonce = payload["nonce"]
out = sys.stdout
sys.stdout = sys.stderr = open("/dev/null" if sys.platform != "win32" else "nul", "w")
import socket
def _blocked(*a, **k):
    raise OSError("network disabled")
socket.socket = _blocked
socket.create_connection = _blocked
socket.getaddrinfo = _blocked
socket.socketpair = _blocked
import builtins
_exec = builtins.exec
ns = {"__name__": "submission"}
def emit(obj):
    out.write("\n" + nonce + json.dumps(obj) + "\n")
    out.flush()
try:
    _exec(compile(payload["source"], "<submission>", "exec"), ns)
    fn = ns[payload["function"]]
except BaseException as exc:
    emit({"load_error": type(exc).__name__ + ": " + str(exc)[:200]})
    raise SystemExit(0)
results = []
for t in payload["tests"]:
    try:
        arg = t["input"]
        results.append(bool(fn(list(arg) if isinstance(arg, list) else arg) == t["expected"]))
    except BaseException:
        results.append(False)
emit({"passed": results})
'''


def _preexec(limits: SandboxLimits) -> None:  # pragma: no cover - runs in the child
    import resource

    os.setsid()
    resource.setrlimit(resource.RLIMIT_CPU, (limits.cpu_seconds, limits.cpu_seconds + 1))
    resource.setrlimit(resource.RLIMIT_AS, (limits.memory_bytes, limits.memory_bytes))
    resource.setrlimit(resource.RLIMIT_FSIZE, (limits.max_file_bytes, limits.max_file_bytes))
    resource.setrlimit(resource.RLIMIT_NOFILE, (limits.max_open_files, limits.max_open_files))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    # RLIMIT_NPROC counts all processes of the user; only apply it when it cannot starve
    # the child of its own interpreter (it is a per-uid cap, so keep it above current use).
    try:
        resource.setrlimit(resource.RLIMIT_NPROC, (_nproc_cap(limits), _nproc_cap(limits)))
    except (ValueError, OSError):
        pass


def _nproc_cap(limits: SandboxLimits) -> int:
    try:
        count = len(os.listdir("/proc"))  # upper bound for processes visible to the user
    except OSError:
        count = 512
    return count + limits.max_processes


def run_python_tests(
    source: str,
    function_name: str,
    tests: list[dict[str, Any]],
    limits: SandboxLimits | None = None,
) -> SandboxResult:
    """Run ``function_name`` from ``source`` against ``tests`` inside the sandbox."""
    lim = limits or SandboxLimits()
    if os.name != "posix":
        return SandboxResult(False, (), "sandbox requires a POSIX system")
    nonce = secrets.token_hex(16)
    payload = json.dumps(
        {"nonce": nonce, "source": source, "function": function_name, "tests": tests}
    )
    env = {"PATH": "/usr/bin:/bin", "PYTHONHASHSEED": "0", "PYTHONDONTWRITEBYTECODE": "1",
           "LANG": "C.UTF-8"}  # fmt: skip
    with tempfile.TemporaryDirectory(prefix="cas-sandbox-") as cwd:
        try:
            proc = subprocess.Popen(
                [sys.executable, "-I", "-S", "-c", _RUNNER],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                cwd=cwd,
                env=env,
                close_fds=True,
                preexec_fn=lambda: _preexec(lim),  # noqa: PLW1509
            )
        except OSError as exc:
            return SandboxResult(False, (), f"crash: cannot start sandbox: {exc}")
        try:
            stdout, _ = proc.communicate(payload.encode("utf-8"), timeout=lim.wall_seconds)
        except subprocess.TimeoutExpired:
            _kill_group(proc)
            proc.communicate()
            return SandboxResult(False, (), "timeout")
        finally:
            _kill_group(proc)
    return _parse(stdout[: lim.max_output_bytes].decode("utf-8", "replace"), nonce, len(tests))


def _kill_group(proc: subprocess.Popen[bytes]) -> None:
    import signal

    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError, OSError):
        pass


def _parse(stdout: str, nonce: str, n_tests: int) -> SandboxResult:
    for line in reversed(stdout.splitlines()):
        if line.startswith(nonce):
            try:
                data = json.loads(line[len(nonce) :])
            except ValueError:
                break
            if "load_error" in data:
                return SandboxResult(False, (), f"load_error: {data['load_error']}")
            passed = data.get("passed")
            if isinstance(passed, list) and len(passed) == n_tests:
                return SandboxResult(True, tuple(bool(p) for p in passed))
            break
    return SandboxResult(False, (), "no_result")
