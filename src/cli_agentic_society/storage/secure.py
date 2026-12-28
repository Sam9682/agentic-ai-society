"""Secure location for Hidden_Tests and answers (Req 11.10).

The directory must live outside the runs directory (the agent volume), be owned by the
current user with mode 0700 where the OS supports it, and is never created inside it.
"""
from __future__ import annotations

import os
import stat
from pathlib import Path


class SecureDirError(Exception):
    """The hidden-tests directory is unsafe."""


def _is_within(child: Path, parent: Path) -> bool:
    return child == parent or parent in child.parents


def ensure_secure_dir(hidden_dir: Path, *, agent_volumes: list[Path]) -> Path:
    """Create ``hidden_dir`` (mode 0700) and verify it is separate from agent volumes."""
    target = hidden_dir.expanduser().resolve()
    for vol in agent_volumes:
        v = vol.expanduser().resolve()
        if _is_within(target, v) or _is_within(v, target):
            raise SecureDirError(f"hidden tests dir {target} overlaps agent volume {v}")
    target.mkdir(parents=True, exist_ok=True, mode=0o700)
    if os.name == "posix":
        os.chmod(target, 0o700)
        mode = stat.S_IMODE(target.stat().st_mode)
        if mode & 0o077:
            raise SecureDirError(f"hidden tests dir {target} has loose permissions {oct(mode)}")
    return target
