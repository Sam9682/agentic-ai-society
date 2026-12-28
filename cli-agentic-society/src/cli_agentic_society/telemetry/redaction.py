"""Redaction of events and logs before persistence (Requirements 10.4, 11.7).

Three layers: key-name rules (value replaced when the key looks sensitive), pattern
rules (well-known token shapes and ``key=value`` assignments in text) and the exact
secret values injected into the process. Private chain-of-thought fields are dropped,
never stored. Raw errors are stored, but only in redacted form.
"""
from __future__ import annotations

import os
import re
from collections.abc import Iterable, Mapping
from typing import Any

REDACTED = "[REDACTED]"

_SENSITIVE_KEY = re.compile(
    r"(pass(word|wd)?|secret|token|api[_-]?key|apikey|auth(orization)?|credential|"
    r"private[_-]?key|access[_-]?key|session[_-]?key|cookie|bearer)",
    re.IGNORECASE,
)
_COT_KEY = re.compile(
    r"^(chain[_-]?of[_-]?thoughts?|cot|reasoning([_-]?(content|trace|tokens?|text))?|"
    r"thinking|thoughts?|scratchpad|inner[_-]?monologue|private[_-]?reasoning)$",
    re.IGNORECASE,
)
_PRIVATE_KEY_BLOCK = re.compile(
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(-----END [A-Z ]*PRIVATE KEY-----|\Z)", re.DOTALL
)
_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]{8,}"),
    re.compile(r"\bsk-[A-Za-z0-9_-]{8,}"),
    re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}"),
    re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}"),
    re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]*"),
    re.compile(r"(?i)\b([a-z][a-z0-9_.-]*://[^\s:/@]+:)[^\s@/]+(@)"),
)
_ASSIGNMENT = re.compile(
    r"""(?ix)
    (?P<key>[A-Za-z0-9_.-]*(?:pass(?:word|wd)?|secret|token|api[_-]?key|apikey|
        authorization|credential|private[_-]?key|access[_-]?key)[A-Za-z0-9_.-]*)
    (?P<sep>["']?\s*[:=]\s*["']?)
    (?P<val>[^\s"',;&]+)
    """
)
_SECRET_ENV_NAME = re.compile(
    r"(?i)(pass(word|wd)?|secret|token|api[_-]?key|credential|private[_-]?key)"
)


def secret_values_from_env(
    env: Mapping[str, str] | None = None, *, min_length: int = 4
) -> list[str]:
    """Collect values of environment variables whose names look sensitive."""
    source = os.environ if env is None else env
    return [
        v for k, v in source.items()
        if v and len(v) >= min_length and _SECRET_ENV_NAME.search(k)
    ]


class Redactor:
    """Redacts strings and nested structures. Pure; safe to share between tasks."""

    def __init__(self, secret_values: Iterable[str] = ()) -> None:
        # Longest first so that a secret containing another is replaced entirely.
        self._secrets = sorted({s for s in secret_values if s}, key=len, reverse=True)

    def with_secrets(self, secret_values: Iterable[str]) -> Redactor:
        return Redactor([*self._secrets, *secret_values])

    def redact_text(self, text: str) -> str:
        out = text
        for secret in self._secrets:
            out = out.replace(secret, REDACTED)
        out = _PRIVATE_KEY_BLOCK.sub(REDACTED, out)
        for pat in _PATTERNS:
            if pat.groups:
                out = pat.sub(lambda m: m.group(1) + REDACTED + m.group(2), out)
            else:
                out = pat.sub(REDACTED, out)
        out = _ASSIGNMENT.sub(
            lambda m: (
                m.group("val") if m.group("val") == REDACTED
                else f"{m.group('key')}{m.group('sep')}{REDACTED}"
            ),
            out,
        )
        # Pattern rules may have re-formed text around a secret; apply exact values again.
        for secret in self._secrets:
            out = out.replace(secret, REDACTED)
        return out

    def redact(self, value: Any) -> Any:
        """Return a redacted deep copy of ``value``; chain-of-thought keys are dropped."""
        if isinstance(value, str):
            return self.redact_text(value)
        if isinstance(value, Mapping):
            result: dict[Any, Any] = {}
            for k, v in value.items():
                if isinstance(k, str):
                    if _COT_KEY.match(k):
                        continue
                    key = self.redact_text(k)
                    sensitive = _SENSITIVE_KEY.search(k) and v is not None
                    result[key] = REDACTED if sensitive else self.redact(v)
                else:
                    result[k] = self.redact(v)
            return result
        if isinstance(value, (list, tuple, set, frozenset)):
            return [self.redact(v) for v in value]
        if isinstance(value, (bytes, bytearray)):
            return self.redact_text(bytes(value).decode("utf-8", errors="replace"))
        return value

    def redact_error(self, error: BaseException | str) -> str:
        """Redacted raw error text (Req 11.7)."""
        text = f"{type(error).__name__}: {error}" if isinstance(error, BaseException) else error
        return self.redact_text(text)

    def redact_event(self, event: Any) -> Any:
        """Redact a ``CASEvent`` payload (and its string fields), returning a copy."""
        data = event.model_dump(mode="python")
        data["payload"] = self.redact(data.get("payload") or {})
        for field in ("source", "request_id", "source_event_id", "external_session_id"):
            if isinstance(data.get(field), str):
                data[field] = self.redact_text(data[field])
        return type(event).model_validate(data)
