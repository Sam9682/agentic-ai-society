"""Backend selection and capability gating (Requirements 1.9, 1.10, 5.2, 5.3, 9.6).

Rules:
* ``runtime: mock`` is honoured only because it was chosen explicitly.
* ``runtime: real`` never falls back to mock. If no real launch path is verified,
  selection fails.
* AAP launches sessions only if the audit marks ``aap.launch`` verified; otherwise CAO
  launches (``cao.launch`` must be verified) and AAP is used only for services the audit
  marks verified.
* Capability flags come from verified audit entries of the launch backend only. AAP
  services never grant flags for CAO sessions.
* Strict mode refuses when a required capability, or an enforced token limit, is not
  verified. Observational mode proceeds and marks the result not strict-budget comparable.
"""
from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, ConfigDict

from cli_agentic_society.config import Config
from cli_agentic_society.domain.runtime import Capabilities
from cli_agentic_society.enums import EnforcementMode, ExitCode, RuntimeMode
from cli_agentic_society.runtime.audit import AuditBackend, GateG0, IntegrationAudit

# Strict mode always requires this (Req 9.6), whether or not the policy lists it.
STRICT_ALWAYS_REQUIRED = ("enforced_token_limit",)


class LaunchBackend(StrEnum):
    MOCK = "mock"
    CAO = "cao"
    AAP = "aap"


class BackendSelectionError(Exception):
    """Selection refused. No fallback is attempted."""

    def __init__(self, message: str, exit_code: ExitCode, missing: tuple[str, ...] = ()) -> None:
        super().__init__(message)
        self.exit_code = exit_code
        self.missing = missing


class BackendSelection(BaseModel):
    model_config = ConfigDict(frozen=True)

    launch_backend: LaunchBackend
    aap_services: tuple[str, ...] = ()
    capabilities: Capabilities
    missing_capabilities: tuple[str, ...] = ()
    # False when observational mode accepted unverified limits (Req 9.7).
    strict_budget_compatible: bool = True
    notes: tuple[str, ...] = ()


def select_backend(config: Config, audit: IntegrationAudit) -> BackendSelection:
    if config.runtime is RuntimeMode.MOCK:
        return BackendSelection(
            launch_backend=LaunchBackend.MOCK,
            capabilities=Capabilities(backend="mock"),
            strict_budget_compatible=False,
            notes=("mock runtime selected explicitly; results are fictitious",),
        )

    if audit.g0 is GateG0.BLOCKED:
        raise BackendSelectionError(
            "real runtime unavailable: integration audit gate G0 is BLOCKED; "
            "no fallback to mock (use --runtime mock explicitly)",
            ExitCode.PREFLIGHT_BLOCKED,
        )

    if audit.verified("aap.launch"):
        backend, audit_backend = LaunchBackend.AAP, AuditBackend.AAP
        services: tuple[str, ...] = ()  # sessions go through AAP; no second CAO session
    elif audit.verified("cao.launch"):
        backend, audit_backend = LaunchBackend.CAO, AuditBackend.CAO
        services = audit.verified_services(AuditBackend.AAP)
    else:
        raise BackendSelectionError(
            "real runtime unavailable: no verified launch path (aap.launch, cao.launch); "
            "no fallback to mock",
            ExitCode.PREFLIGHT_BLOCKED,
        )

    grants = audit.verified_grants(audit_backend)
    caps = Capabilities(backend=backend.value, **{g: True for g in grants})

    policy = config.policy
    required = list(policy.required_capabilities)
    strict = policy.mode is EnforcementMode.STRICT
    if strict:
        required += [c for c in STRICT_ALWAYS_REQUIRED if c not in required]
    try:
        missing = tuple(caps.missing(required))
    except ValueError as exc:
        raise BackendSelectionError(str(exc), ExitCode.INVALID_CONFIG) from exc

    if missing and strict:
        raise BackendSelectionError(
            f"strict mode: required capabilities not verified for {backend.value}: "
            f"{', '.join(missing)}",
            ExitCode.BUDGET_OR_SECURITY_BLOCK,
            missing,
        )

    notes: tuple[str, ...] = ()
    if missing:
        notes = (
            "observational mode: unverified capabilities "
            f"({', '.join(missing)}); not comparable under 'equal strict budget'",
        )
    elif not strict and "enforced_token_limit" not in grants:
        notes = ("observational mode: token limit not enforced",)
    token_enforced = caps.enforced_token_limit
    return BackendSelection(
        launch_backend=backend,
        aap_services=services,
        capabilities=caps,
        missing_capabilities=missing,
        strict_budget_compatible=strict and token_enforced and not missing,
        notes=notes,
    )
