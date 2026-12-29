"""Shared fixtures: keep the developer's shell from changing the output format under test."""

from __future__ import annotations

from collections.abc import Iterator

import pytest

_COLOR_ENV = ("CAS_FORCE_COLOR", "NO_COLOR")


@pytest.fixture(scope="session", autouse=True)
def _isolate_terminal_env() -> Iterator[None]:
    """Clear CAS_FORCE_COLOR and NO_COLOR and pin TERM for the whole session.

    Session scope also covers module-scoped fixtures that run CLI commands. Tests that need a
    forced terminal or NO_COLOR set them with their own ``monkeypatch``.
    """
    mp = pytest.MonkeyPatch()
    for name in _COLOR_ENV:
        mp.delenv(name, raising=False)
    mp.setenv("TERM", "xterm")
    try:
        yield
    finally:
        mp.undo()
