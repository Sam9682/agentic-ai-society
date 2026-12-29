"""Pure logic of the guided run (`cas experiment launch`).

No I/O, no subprocess, no network. Prompts and echoes live in `cli.py`.
"""
from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum

from cli_agentic_society.domain.architecture import Architecture
from cli_agentic_society.enums import ExitCode


class StepOutcome(StrEnum):
    PASSED = "passed"
    FAILED = "failed"
    SKIPPED = "skipped"


@dataclass(frozen=True)
class StepResult:
    step: int
    name: str
    outcome: StepOutcome
    exit_code: ExitCode = ExitCode.OK
    message: str = ""


# Fixed order, numbered 1..7 in the guide.
STEP_NAMES: tuple[str, ...] = (
    "prerequisites",
    "configuration",
    "environment",
    "preflight",
    "plan",
    "run",
    "post-run",
)

# Step numbers (1-based) that spend model budget.
SPENDS_BUDGET: frozenset[int] = frozenset({6})

TOKEN_VAR = "CAO_API_TOKEN"

# scheme://authority, where authority has no whitespace, control chars or path/query/fragment.
_URL_RE = re.compile(
    r"^(?P<scheme>[A-Za-z][A-Za-z0-9+.\-]*)://(?P<authority>[^/?#]*)(?P<rest>.*)$", re.DOTALL
)
_BAD_CHARS_RE = re.compile(r"[\s\x00-\x1f\x7f]")


def used_skills(manifest_archs: Iterable[Architecture]) -> frozenset[str]:
    """Skill names referenced by any node of the given architectures."""
    return frozenset(
        skill for arch in manifest_archs for node in arch.nodes for skill in node.skills
    )


def missing_profiles(used: Iterable[str], profiles: Mapping[str, str]) -> list[str]:
    """Used skills with no entry in `cao.profiles`: sorted, without duplicates."""
    return sorted({skill for skill in used if skill not in profiles})


def check_base_url(value: str | None) -> tuple[str | None, str | None]:
    """Validate `CAO_BASE_URL`. Returns `(url, None)` or `(None, error)`."""
    if value is None or value == "":
        return None, "CAO_BASE_URL is not set. Run: export CAO_BASE_URL=http://host:port"
    if _BAD_CHARS_RE.search(value):
        return None, "CAO_BASE_URL must not contain whitespace or control characters"
    match = _URL_RE.match(value)
    if match is None or match.group("scheme").lower() not in ("http", "https"):
        return None, "CAO_BASE_URL must be an http or https URL"
    authority = match.group("authority")
    hostport = authority.rpartition("@")[2]
    if hostport.startswith("["):
        end = hostport.find("]")
        host = hostport[1:end] if end > 1 else ""
        port = hostport[end + 1 :] if end > 1 else ""
        if port and not (port.startswith(":") and (port[1:] == "" or port[1:].isdigit())):
            return None, "CAO_BASE_URL has an invalid port"
    else:
        host, sep, port = hostport.partition(":")
        if sep and not (port == "" or (port.isascii() and port.isdigit())):
            return None, "CAO_BASE_URL has an invalid port"
    if not host:
        return None, "CAO_BASE_URL has no host"
    return value, None


def describe_token(env: Mapping[str, str]) -> str:
    """Report whether the token is set, never its value."""
    return f"{TOKEN_VAR}: set" if env.get(TOKEN_VAR) else f"{TOKEN_VAR}: not set"


def approval_matches(typed: str, plan_hash: str) -> bool:
    """True only when the typed text, stripped of surrounding whitespace, equals the plan hash."""
    return typed.strip() == plan_hash


def run_steps(steps: Sequence[Callable[[], StepResult]]) -> list[StepResult]:
    """Run steps in order and stop after the first FAILED one.

    Exceptions raised by a step are not caught here.
    """
    results: list[StepResult] = []
    for step in steps:
        result = step()
        results.append(result)
        if result.outcome is StepOutcome.FAILED:
            break
    return results
