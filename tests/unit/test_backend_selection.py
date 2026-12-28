from pathlib import Path

import pytest

from cli_agentic_society.config import Config, PolicyConfig
from cli_agentic_society.enums import EnforcementMode, ExitCode, RuntimeMode
from cli_agentic_society.runtime.audit import (
    AuditBackend,
    AuditEntry,
    AuditStatus,
    GateG0,
    IntegrationAudit,
    load_audit,
)
from cli_agentic_society.runtime.selection import (
    BackendSelectionError,
    LaunchBackend,
    select_backend,
)

ROOT = Path(__file__).resolve().parents[2]


def _cfg(runtime=RuntimeMode.REAL, mode=EnforcementMode.STRICT, required=()):
    return Config(
        runtime=runtime,
        policy=PolicyConfig(
            name="t", mode=mode, required_capabilities=tuple(required), max_total_tokens=10
        ),
    )


def _entry(key, backend, status, grants=(), service=False):
    return AuditEntry(
        key=key, backend=backend, status=status, grants=tuple(grants), service=service
    )


def _audit(*entries, g0=GateG0.PARTIAL):
    return IntegrationAudit(g0=g0, entries=tuple(entries))


V, P, U = AuditStatus.VERIFIED, AuditStatus.PARTIAL, AuditStatus.UNAVAILABLE
CAO, AAP = AuditBackend.CAO, AuditBackend.AAP


def test_shipped_audit_selects_cao_without_aap_services():
    audit = load_audit(ROOT / "docs" / "integration-audit.yaml")
    sel = select_backend(_cfg(mode=EnforcementMode.OBSERVATIONAL), audit)
    assert sel.launch_backend is LaunchBackend.CAO
    assert sel.aap_services == ()
    assert sel.capabilities.cancel and sel.capabilities.idempotent_launch
    assert not sel.capabilities.enforced_token_limit
    assert sel.strict_budget_compatible is False


def test_shipped_audit_refused_in_strict_mode():
    audit = load_audit(ROOT / "docs" / "integration-audit.yaml")
    with pytest.raises(BackendSelectionError) as ei:
        select_backend(_cfg(), audit)
    assert ei.value.exit_code is ExitCode.BUDGET_OR_SECURITY_BLOCK
    assert "enforced_token_limit" in ei.value.missing


def test_aap_launch_preferred_when_verified():
    audit = _audit(
        _entry("aap.launch", AAP, V, ["enforced_token_limit"]),
        _entry("cao.launch", CAO, V),
        _entry("aap.telemetry", AAP, V, service=True),
    )
    sel = select_backend(_cfg(), audit)
    assert sel.launch_backend is LaunchBackend.AAP
    assert sel.aap_services == ()  # no second CAO session
    assert sel.strict_budget_compatible


def test_cao_with_only_verified_aap_services():
    audit = _audit(
        _entry("aap.launch", AAP, U),
        _entry("cao.launch", CAO, V, ["enforced_token_limit"]),
        _entry("aap.telemetry", AAP, V, service=True),
        _entry("aap.governance", AAP, P, service=True),
    )
    sel = select_backend(_cfg(), audit)
    assert sel.launch_backend is LaunchBackend.CAO
    assert sel.aap_services == ("aap.telemetry",)


def test_aap_services_do_not_grant_capabilities_to_cao():
    audit = _audit(
        _entry("cao.launch", CAO, V),
        _entry("aap.governance", AAP, V, ["enforced_tool_policy"], service=True),
    )
    sel = select_backend(
        _cfg(mode=EnforcementMode.OBSERVATIONAL, required=["enforced_tool_policy"]), audit
    )
    assert not sel.capabilities.enforced_tool_policy
    assert sel.missing_capabilities == ("enforced_tool_policy",)


def test_no_launch_path_fails_without_mock_fallback():
    with pytest.raises(BackendSelectionError) as ei:
        select_backend(_cfg(), _audit(_entry("cao.launch", CAO, P)))
    assert ei.value.exit_code is ExitCode.PREFLIGHT_BLOCKED


def test_g0_blocked_fails_even_if_entries_verified():
    audit = _audit(_entry("cao.launch", CAO, V, ["enforced_token_limit"]), g0=GateG0.BLOCKED)
    with pytest.raises(BackendSelectionError):
        select_backend(_cfg(), audit)


def test_strict_always_requires_token_limit_even_if_unlisted():
    audit = _audit(_entry("cao.launch", CAO, V))
    with pytest.raises(BackendSelectionError) as ei:
        select_backend(_cfg(required=[]), audit)
    assert ei.value.missing == ("enforced_token_limit",)


def test_unknown_required_capability_is_config_error():
    audit = _audit(_entry("cao.launch", CAO, V))
    with pytest.raises(BackendSelectionError) as ei:
        select_backend(_cfg(mode=EnforcementMode.OBSERVATIONAL, required=["bogus"]), audit)
    assert ei.value.exit_code is ExitCode.INVALID_CONFIG


def test_mock_only_when_explicit():
    sel = select_backend(_cfg(runtime=RuntimeMode.MOCK), _audit(g0=GateG0.BLOCKED))
    assert sel.launch_backend is LaunchBackend.MOCK
    assert not sel.strict_budget_compatible


def test_load_audit_rejects_unknown_grant(tmp_path):
    from cli_agentic_society.config import ConfigError

    p = tmp_path / "a.yaml"
    p.write_text(
        "g0: partial\nentries:\n"
        "  - {key: cao.launch, backend: cao, status: verified, grants: [x]}\n"
    )
    with pytest.raises(ConfigError):
        load_audit(p)
