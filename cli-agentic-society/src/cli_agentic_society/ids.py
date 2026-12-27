"""Shared opaque ID and UTC time utilities."""
from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime

_PREFIX_RE = re.compile(r"^[a-z][a-z0-9]{0,15}$")


def new_id(prefix: str) -> str:
    """Return an opaque identifier such as ``run_3f2a...`` (no embedded meaning)."""
    if not _PREFIX_RE.fullmatch(prefix):
        raise ValueError(f"invalid id prefix: {prefix!r}")
    return f"{prefix}_{uuid.uuid4().hex}"


def utc_now() -> datetime:
    """Timezone-aware current UTC time."""
    return datetime.now(UTC)


def to_iso(dt: datetime) -> str:
    """Format a timezone-aware datetime as UTC ISO 8601 with a ``Z`` suffix."""
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise ValueError("naive datetime not allowed; use a timezone-aware value")
    return dt.astimezone(UTC).isoformat(timespec="microseconds").replace("+00:00", "Z")


def parse_iso(value: str) -> datetime:
    """Parse an ISO 8601 timestamp into an aware UTC datetime."""
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        raise ValueError("timestamp has no timezone")
    return dt.astimezone(UTC)


def utc_now_iso() -> str:
    return to_iso(utc_now())
