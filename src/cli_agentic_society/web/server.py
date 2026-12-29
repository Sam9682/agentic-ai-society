"""Run the CAS web app with uvicorn (``cas web``).

Token hand-off to the UI (note for the frontend):
    ``cas web`` prints ``http://<host>:<port>/#token=<token>``. The token is in the URL
    *fragment*, which browsers never send to the server, so it stays out of access logs and
    ``Referer`` headers. The UI must read ``location.hash`` (``#token=...``) on load, fall back to
    the query string (``?token=...``), store the value in ``sessionStorage``, send it as the
    ``X-CAS-Token`` header, and then remove it from the address bar with ``history.replaceState``.
"""

from __future__ import annotations

import ipaddress

from fastapi import FastAPI

LOOPBACK_NAMES = frozenset({"localhost"})


def is_loopback_host(host: str) -> bool:
    """True for ``localhost`` and loopback IP literals (127.0.0.0/8, ::1)."""
    name = host.strip().strip("[]").lower()
    if name in LOOPBACK_NAMES:
        return True
    try:
        return ipaddress.ip_address(name).is_loopback
    except ValueError:
        return False


def build_url(host: str, port: int, token: str) -> str:
    """Startup URL with the token in the fragment (see module docstring)."""
    shown = host.strip("[]")
    if ":" in shown:
        shown = f"[{shown}]"
    if shown in {"0.0.0.0", "[::]"}:
        shown = "127.0.0.1"
    return f"http://{shown}:{port}/#token={token}"


def serve(app: FastAPI, host: str, port: int) -> None:
    """Run uvicorn in the foreground until it stops. Tests replace this function."""
    import uvicorn

    config = uvicorn.Config(app, host=host, port=port, log_level="warning", access_log=False)
    uvicorn.Server(config).run()
