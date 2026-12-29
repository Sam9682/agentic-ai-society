"""Machine-readable Integration Audit (Requirements 1.2, 1.6).

Mirrors the capability rows of ``docs/integration-audit.md``. Loaded from
``data/integration-audit.yaml`` (packaged) with ``yaml.safe_load``. Unknown capability
keys are treated as unavailable.
"""
from __future__ import annotations

from enum import StrEnum
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from cli_agentic_society.config import ConfigError
from cli_agentic_society.domain.runtime import CAPABILITY_FLAGS


class AuditStatus(StrEnum):
    VERIFIED = "verified"
    PARTIAL = "partial"
    UNAVAILABLE = "unavailable"


class GateG0(StrEnum):
    VERIFIED = "verified"
    PARTIAL = "partial"
    BLOCKED = "blocked"


class AuditBackend(StrEnum):
    CAO = "cao"
    AAP = "aap"


class AuditEntry(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    key: str  # e.g. "cao.launch", "aap.launch", "aap.telemetry"
    backend: AuditBackend
    status: AuditStatus
    evidence: str = ""
    validation_command: str = ""
    strategy: str = ""
    # Runtime Capabilities flags this entry verifies for its backend.
    grants: tuple[str, ...] = ()
    # True for AAP services usable next to a CAO launch (telemetry, audit export...).
    service: bool = False


class IntegrationAudit(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: int = 1
    g0: GateG0
    cao_sha: str | None = None
    aap_sha: str | None = None
    entries: tuple[AuditEntry, ...] = Field(default_factory=tuple)

    def status(self, key: str) -> AuditStatus:
        for e in self.entries:
            if e.key == key:
                return e.status
        return AuditStatus.UNAVAILABLE

    def verified(self, key: str) -> bool:
        return self.status(key) is AuditStatus.VERIFIED

    def verified_grants(self, backend: AuditBackend) -> frozenset[str]:
        out: set[str] = set()
        for e in self.entries:
            if e.backend is backend and e.status is AuditStatus.VERIFIED:
                out.update(e.grants)
        return frozenset(out)

    def verified_services(self, backend: AuditBackend) -> tuple[str, ...]:
        return tuple(
            e.key for e in self.entries
            if e.backend is backend and e.service and e.status is AuditStatus.VERIFIED
        )


def load_audit(path: str | Path) -> IntegrationAudit:
    p = Path(path)
    try:
        data = yaml.safe_load(p.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise ConfigError([f"cannot load audit {p}: {exc}"]) from exc
    if not isinstance(data, dict):
        raise ConfigError([f"{p}: top-level value must be a mapping"])
    try:
        audit = IntegrationAudit.model_validate(data)
    except ValidationError as exc:
        raise ConfigError([str(e["msg"]) for e in exc.errors()]) from exc
    bad = [g for e in audit.entries for g in e.grants if g not in CAPABILITY_FLAGS]
    if bad:
        raise ConfigError([f"unknown capability flags in audit: {sorted(set(bad))}"])
    return audit
