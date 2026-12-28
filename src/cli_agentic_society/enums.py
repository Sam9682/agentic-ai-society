"""Shared enums used across CAS."""
from __future__ import annotations

from enum import IntEnum, StrEnum


class ExitCode(IntEnum):
    """Process exit codes of the `cas` CLI (Requirement 14.6)."""

    OK = 0
    INVALID_CONFIG = 2
    PREFLIGHT_BLOCKED = 3
    BUDGET_OR_SECURITY_BLOCK = 4
    RUNTIME_ERROR = 5
    INTERRUPTED = 6


class RuntimeMode(StrEnum):
    """Explicit runtime selection. There is no implicit fallback to mock."""

    MOCK = "mock"
    REAL = "real"


class EnforcementMode(StrEnum):
    """Strict requires verified limit enforcement; observational does not."""

    STRICT = "strict"
    OBSERVATIONAL = "observational"
