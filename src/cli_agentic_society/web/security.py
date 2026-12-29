"""Security helpers for the web layer: token check, Origin check, path confinement.

Policy (documented decision):
- ``/health`` is open (liveness only, no data).
- Every ``/api`` route, GET included, requires the per-start token in ``X-CAS-Token``. Reads can
  expose experiment data, so they are protected too.
- Non-GET ``/api`` requests also require an ``Origin`` header equal to the request's own origin
  (same-origin). A missing ``Origin`` on a state-changing request is refused: browsers always
  send it, and refusing closes the cross-site form-post path. No CORS is enabled.
- Tokens are compared with ``secrets.compare_digest``.
"""

from __future__ import annotations

import secrets
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import HTTPException, Request, status

TOKEN_HEADER = "X-CAS-Token"
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


def generate_token() -> str:
    """Return a fresh random token (one per server start)."""
    return secrets.token_urlsafe(32)


def token_matches(expected: str, supplied: str | None) -> bool:
    """Constant-time comparison. An empty expected token never matches."""
    if not expected or supplied is None:
        return False
    return secrets.compare_digest(expected.encode("utf-8"), supplied.encode("utf-8"))


def origin_is_same(origin: str | None, host: str | None) -> bool:
    """True when ``origin`` is an http(s) origin whose authority equals the ``Host`` header."""
    if not origin or not host:
        return False
    parts = urlsplit(origin)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        return False
    if parts.path not in ("", "/") or parts.query or parts.fragment:
        return False
    return parts.netloc.lower() == host.lower()


async def require_token(request: Request) -> None:
    """FastAPI dependency: reject requests without the valid token header."""
    expected: str = request.app.state.token
    if not token_matches(expected, request.headers.get(TOKEN_HEADER)):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "missing or invalid token")


async def require_same_origin(request: Request) -> None:
    """FastAPI dependency: non-GET requests must come from the same origin."""
    if request.method in SAFE_METHODS:
        return
    if not origin_is_same(request.headers.get("origin"), request.headers.get("host")):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "cross-origin request refused")


class PathConfinementError(ValueError):
    """Raised when a request path would leave the workspace."""


def confine_path(workspace: Path, raw: str) -> Path:
    """Resolve ``raw`` (relative to ``workspace``) and ensure the result stays inside it.

    Rejects empty values, NUL bytes, ``..`` segments, and absolute paths outside the workspace.
    Symlinks are resolved before the containment check.
    """
    if not raw or "\x00" in raw:
        raise PathConfinementError("invalid path")
    candidate = Path(raw)
    if ".." in candidate.parts or ".." in raw.replace("\\", "/").split("/"):
        raise PathConfinementError("path must not contain '..'")
    root = workspace.resolve()
    resolved = (candidate if candidate.is_absolute() else root / candidate).resolve()
    if not resolved.is_relative_to(root):
        raise PathConfinementError("path is outside the workspace")
    return resolved
