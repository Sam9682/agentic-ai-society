"""Pydantic v2 response and request models of the read-only API."""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class _Out(BaseModel):
    model_config = ConfigDict(extra="forbid")


class RuntimeInfo(_Out):
    """Runtime mode with provenance, or null with a reason. Never a silent fallback."""

    mode: str | None
    source: str | None  # "override", "config" or "example_config"
    reason: str | None = None
    config_path: str | None = None
    config_is_example: bool = False
    note: str | None = None
    fictitious: bool = False


class DoctorCheckOut(_Out):
    check: str
    status: str
    detail: str


class DoctorResponse(_Out):
    ok: bool
    runtime: str
    fictitious: bool
    config_path: str
    config_is_example: bool
    checks: list[DoctorCheckOut]
    problems: list[str]
    #: Message of the check that stopped the run (same text as the CLI error), or null.
    fatal: str | None = None
    #: Exit code the CLI would return: 0 ok, 2 invalid config, 3 preflight blocked.
    exit_code: int


class PolicyOut(_Out):
    name: str
    mode: str
    max_total_tokens: int
    max_parallel_agents: int
    forbid_network: bool
    allowed_tools: list[str]
    required_capabilities: list[str]


class ModelOut(_Out):
    ref: str
    backend: str
    name: str


class StoreOut(_Out):
    runs_dir: str
    db_path: str
    architectures_dir: str
    skills_dir: str
    schemas_dir: str
    hidden_tests_configured: bool
    retention_days: int | None


class CaoOut(_Out):
    provider: str
    profiles: dict[str, str]
    poll_interval_s: float
    request_timeout_s: float


class EnvironmentOut(_Out):
    """Only whether the token is set and whether the base URL is valid. No values."""

    cao_api_token_set: bool
    cao_base_url_valid: bool
    cao_base_url_error: str | None


class ConfigResponse(_Out):
    config_path: str
    config_is_example: bool
    runtime: str
    runtime_source: str
    fictitious: bool
    policy: PolicyOut
    models: list[ModelOut]
    default_model: str | None
    store: StoreOut
    cao: CaoOut | None
    environment: EnvironmentOut


class SkillRow(_Out):
    name: str
    version: str
    content_hash: str


class SkillList(_Out):
    skills: list[SkillRow]


class SkillDetail(_Out):
    name: str
    version: str
    content_hash: str
    source_commit: str | None
    path: str
    roles: list[str]
    permissions: list[str]
    input_schema: dict[str, Any]
    output_schema: dict[str, Any]
    body: str


class ArchitectureRowOut(_Out):
    file: str
    name: str
    nodes: str
    coordination: str
    status: str


class ArchitectureList(_Out):
    architectures: list[ArchitectureRowOut]
    architectures_dir: str
    message: str | None = None


class ArchitectureDetail(_Out):
    file: str
    hash: str
    architecture: dict[str, Any]


class ValidateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    #: File names inside the architectures directory. Null or empty means all files.
    files: list[str] | None = None


class ValidationRow(_Out):
    status: str  # "OK" or "INVALID"
    file: str
    hash: str | None
    errors: list[str]


class ValidateResponse(_Out):
    all_valid: bool
    results: list[ValidationRow]


class ExperimentRow(_Out):
    experiment_id: str
    name: str
    state: str
    runtime_mode: str
    fictitious: bool
    created_at: str
    runs: dict[str, int]
    runs_total: int


class ExperimentList(_Out):
    experiments: list[ExperimentRow]
    message: str | None = None


class LedgerRow(_Out):
    dimension: str
    reserved: float | int | None
    consumed: float | int | None
    released: float | int | None


class UsageRow(_Out):
    provenance: str
    records: int
    input_tokens: int | None
    output_tokens: int | None
    cost_real: float | int | None
    cost_estimated: float | int | None


class ExperimentDetail(_Out):
    experiment_id: str
    name: str
    state: str
    created_at: str
    updated_at: str
    runtime_mode: str
    fictitious: bool
    note: str | None
    comparability: str
    manifest_hash: str | None
    plan_hash: str | None
    kind: str | None
    seed: int | None
    dataset: str | None
    rerun_of: str | None
    policy_version: str | None
    isolation: dict[str, Any]
    missing_capabilities: list[str]
    blockers: list[str]
    phases: list[dict[str, Any]]
    runs: dict[str, int]
    runs_planned: int | None
    runs_stored: int
    tokens_per_run: int | None
    token_ceiling: int | None
    max_sessions: int | None
    estimated_cost: float | int | None
    estimated_cost_note: str
    ledger: list[LedgerRow]
    ledger_reason: str | None
    usage: list[UsageRow]
    usage_reason: str | None
    usage_missing_reasons: dict[str, str]
    artifact_dir: str | None
    artifact_dir_exists: bool | None
    events_dir: str


class ExperimentStatus(_Out):
    experiment_id: str
    state: str
    runtime_mode: str
    fictitious: bool
    runs: dict[str, int]


class ExperimentEvents(_Out):
    """Events of ``events.jsonl`` from line ``after``; ``next`` is the offset to ask for next."""

    experiment_id: str
    events: list[dict[str, Any]]
    next: int


class ReportResponse(_Out):
    experiment_id: str
    fictitious: bool
    banner: str | None
    built: bool
    report: dict[str, Any]
    json_path: str
    html_path: str
    csv_files: list[str]


class ExportResponse(_Out):
    experiment_id: str
    fictitious: bool
    dir: str
    files: list[str]


class SearchCandidateCount(_Out):
    method: str
    status: str
    count: int


class SearchStatus(_Out):
    experiment_id: str
    candidates: list[SearchCandidateCount]


class ManifestRow(_Out):
    file: str
    valid: bool
    name: str | None = None
    kind: str | None = None
    dataset: str | None = None
    seed: int | None = None
    phases: int | None = None
    manifest_hash: str | None = None
    error: str | None = None


class ManifestList(_Out):
    manifests: list[ManifestRow]
    directory: str
    message: str | None = None


# ---- mutating API ---------------------------------------------------------------------------


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class InitRequest(_In):
    directory: str


class InitResponse(_Out):
    directory: str
    created: list[str]
    next_steps: list[str]


class SkillsSyncRequest(_In):
    #: Dry-run is the default. false writes the compiled files under runs/local/local.
    dry_run: bool = True


class SkillsSyncItem(_Out):
    action: str
    path: str


class SkillsSyncResponse(_Out):
    dry_run: bool
    items: list[SkillsSyncItem]
    message: str | None = None


class BenchmarkBuildRequest(_In):
    seed: int = 0
    per_cell: int = Field(default=5, ge=1, le=1000)
    #: The target is always benchmarks/manifests/dataset.yaml; an existing file needs this.
    overwrite: bool = False


class BenchmarkBuildResponse(_Out):
    path: str
    #: Public task text written next to the manifest (``<stem>.tasks.jsonl``).
    tasks_path: str
    tasks: int
    families: list[str]


class PlanRequest(_In):
    manifest: str
    #: mock or real. Null keeps the runtime of the server (override or config).
    runtime: Literal["mock", "real"] | None = None


class PlanResponse(_Out):
    manifest_name: str
    kind: str
    runtime: str
    fictitious: bool
    note: str | None = None
    tasks: int
    phases: list[dict[str, Any]]
    total_runs: int
    max_sessions: int
    tokens_per_run: int
    token_ceiling: int
    estimated_cost: float | None
    cost_reason: str | None
    missing_capabilities: list[str]
    blockers: list[str]
    isolation: dict[str, Any]
    artifact_dir: str
    plan_file: str
    plan_hash: str
    executed: bool = False


class RunRequest(_In):
    manifest: str
    plan_hash: str
    #: Required and explicit: there is no default runtime for a run.
    runtime: Literal["mock", "real"]
    #: Real mode only: the plan hash typed by the operator. Must equal plan_hash.
    confirm_hash: str | None = None


class ResumeRequest(_In):
    manifest: str
    runtime: Literal["mock", "real"]
    #: Real mode only: the stored plan hash of the experiment, typed by the operator.
    confirm_hash: str | None = None


class JobStarted(_Out):
    job_id: str
    kind: str
    experiment_id: str | None
    state: str
    fictitious: bool
    note: str | None = None


class RecoveryOut(_Out):
    experiment_id: str
    state: str
    adopted: int
    cancelled: int
    missing: int
    runs_cancelled: int
    runs_reset: int
    reservations_settled: int
    unresolved: list[str]
    unreleased: list[str]
    clean: bool


class CancelResponse(_Out):
    experiment_id: str
    stopped_jobs: list[str]
    reports: list[RecoveryOut]
    #: Same meaning as the CLI exit code: 0 ok, 5 when sessions could not be released.
    exit_code: int
    message: str | None = None


class CleanupRequest(_In):
    #: Dry-run by default; apply must be given explicitly to delete.
    apply: bool = False


class CleanupResponse(_Out):
    applied: bool
    retention_days: int | None
    paths: list[str]
    deleted: int | None
    message: str


# ---- guided launch wizard ---------------------------------------------------------------------


class LaunchRequest(_In):
    manifest: str
    #: Explicit and required, like a run: the wizard never picks a runtime.
    runtime: Literal["mock", "real"]
    #: prerequisites (real): every external prerequisite confirmed. approval (mock): yes.
    acknowledged: bool = False
    #: approval and run: the hash of the plan shown by the plan step.
    plan_hash: str | None = None
    #: approval and run, real mode only: the plan hash typed by the operator.
    confirm_hash: str | None = None


class PostRunRequest(_In):
    experiment_id: str
    runtime: Literal["mock", "real"]


class LaunchStep(_Out):
    step: int
    name: str
    #: passed, failed or skipped (same values as the guided CLI).
    outcome: str
    #: Same meaning as the CLI exit code of the failing step; 0 when not failed.
    exit_code: int
    message: str
    #: True when the operator declined (CLI: exit 0, "cancelled by the operator").
    cancelled: bool = False
    spends_budget: bool = False
    fictitious: bool = False
    note: str | None = None
    data: dict[str, Any] = Field(default_factory=dict)
    job: JobStarted | None = None


class LaunchStepList(_Out):
    steps: list[str]
    spends_budget: list[str]


class LaunchCheckResponse(_Out):
    """Steps prerequisites to plan, stopped after the first failed step."""

    ok: bool
    exit_code: int
    stopped_at: str | None
    steps: list[LaunchStep]
