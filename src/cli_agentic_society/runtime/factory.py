"""Real-runtime wiring: builds the ``RuntimeFactory`` that gives the engine a CAO adapter.

Nothing here runs on import. The factory is built only for ``--runtime real``; it never
returns a mock. Inputs:

* ``config.cao`` (non-secret): ``provider`` and the ``profiles`` map (skill -> profile that is
  already installed in CAO), optional ``working_directory`` and timing values.
* environment (endpoint and secret): ``CAO_BASE_URL`` (required, http or https) and
  ``CAO_API_TOKEN`` (optional bearer token). The token is never stored or logged.

CAS launches through CAO only. If the audit selects another launch backend, the factory
refuses instead of substituting one.
"""
from __future__ import annotations

import os
import urllib.parse
from collections.abc import Callable, Mapping
from pathlib import Path

from cli_agentic_society.config import Config, ConfigError
from cli_agentic_society.data import AUDIT_PATH
from cli_agentic_society.enums import ExitCode
from cli_agentic_society.runtime.audit import IntegrationAudit, load_audit
from cli_agentic_society.runtime.base import RuntimeAdapter
from cli_agentic_society.runtime.cao import CaoRuntime, UrllibCaoTransport
from cli_agentic_society.runtime.selection import (
    BackendSelection,
    BackendSelectionError,
    LaunchBackend,
)

ENV_URL = "CAO_BASE_URL"
ENV_TOKEN = "CAO_API_TOKEN"  # noqa: S105 - variable name, not a secret
DEFAULT_AUDIT = AUDIT_PATH

RuntimeFactory = Callable[[BackendSelection], RuntimeAdapter]


class RuntimeWiringError(ConfigError):
    """Real-runtime settings are missing or invalid (exit code 2)."""

    exit_code = ExitCode.INVALID_CONFIG


def _base_url(env: Mapping[str, str]) -> str:
    url = (env.get(ENV_URL) or "").strip()
    if not url:
        raise RuntimeWiringError(
            [f"real runtime needs the {ENV_URL} environment variable (CAO endpoint)"]
        )
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise RuntimeWiringError([f"{ENV_URL} must be an http(s) URL"])
    return url


def build_runtime_factory(
    config: Config,
    *,
    env: Mapping[str, str] | None = None,
    audit: IntegrationAudit | None = None,
    audit_path: Path = DEFAULT_AUDIT,
) -> RuntimeFactory:
    """Return a factory for ``select_backend`` results.

    Settings are checked when the engine asks for the runtime, after backend selection, so
    audit and strict-mode refusals keep their own exit codes. Missing or invalid settings
    raise :class:`RuntimeWiringError` before any session is launched.
    """
    environ = os.environ if env is None else env

    def factory(selection: BackendSelection) -> RuntimeAdapter:
        if selection.launch_backend is not LaunchBackend.CAO:
            raise BackendSelectionError(
                f"launch backend {selection.launch_backend.value!r} has no adapter wiring; "
                "only CAO is wired",
                ExitCode.PREFLIGHT_BLOCKED,
            )
        cao = config.cao
        if cao is None:
            raise RuntimeWiringError(
                ["real runtime needs a 'cao' section in the config (provider, profiles)"]
            )
        url = _base_url(environ)
        token = environ.get(ENV_TOKEN) or None
        loaded = audit if audit is not None else load_audit(audit_path)
        return CaoRuntime(
            UrllibCaoTransport(url, token, cao.request_timeout_s),
            loaded,
            provider=cao.provider,
            profiles=cao.profiles,
            working_directory=cao.working_directory,
            models={ref: m.name for ref, m in config.models.items()},
            poll_interval_s=cao.poll_interval_s,
        )

    return factory
