"""Read-only services for the web API. Functions return data and raise ``QueryError``.

They call the same library code as the CLI (``cli_agentic_society.inspection`` holds the logic
both share). Rules enforced here:

- The runtime comes from the config or an explicit override. When the default
  ``config/local.yaml`` is absent the example config is used, exactly like the CLI, and the
  result says so. There is no fallback to the mock runtime.
- Environment values are never returned: only whether ``CAO_API_TOKEN`` is set and whether
  ``CAO_BASE_URL`` is a valid URL.
- Relative store paths in the config are resolved against the workspace (the CLI resolves them
  against the cwd, which is the workspace for ``cas web``).
- Mock results carry ``fictitious = true``.
"""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from cli_agentic_society import guide
from cli_agentic_society.cli import (
    DEFAULT_AUDIT,
    DEFAULT_CONFIG,
    EXAMPLE_CONFIG,
    PACKAGED_EXAMPLE_CONFIG,
)
from cli_agentic_society.config import Config, ConfigError, load_config
from cli_agentic_society.engine.planner import PlanError, load_manifest
from cli_agentic_society.enums import ExitCode, RuntimeMode
from cli_agentic_society.inspection import (
    QueryError,
    architecture_document,
    architecture_rows,
    build_catalog,
    build_report,
    experiment_status_data,
    export_data,
    load_registry,
    open_store,
    require_experiment,
    resolve_config_path,
    run_doctor,
    search_status_data,
    stored_record,
    validate_files,
)
from cli_agentic_society.storage.store import get_experiment_details, list_experiments
from cli_agentic_society.web import schemas as m
from cli_agentic_society.web.security import PathConfinementError, confine_path

MOCK_NOTE = "mock runtime, data are fictitious"
_ARCH_SUFFIXES = (".yaml", ".yml")
_PHASE_KEYS = ("name", "candidates", "architectures", "task_ids", "replicates", "runs",
               "token_ceiling")


@dataclass(frozen=True)
class LoadedConfig:
    cfg: Config
    path: Path
    is_example: bool
    source: str  # "override", "config" or "example_config"


@dataclass(frozen=True)
class WebContext:
    """What the services need from the app: workspace, config path and runtime override."""

    workspace: Path
    config_path: Path | None
    runtime_override: str | None

    @classmethod
    def from_state(cls, state: Any) -> WebContext:
        return cls(Path(state.workspace), state.config_path, state.runtime_override)

    def _abs(self, path: Path) -> Path:
        return path if path.is_absolute() else self.workspace / path

    def resolve_config(self) -> tuple[Path, bool]:
        """Config file to load and whether it is the example fallback (same rule as the CLI)."""
        raw = self.config_path if self.config_path is not None else DEFAULT_CONFIG
        return resolve_config_path(
            self._abs(raw),
            self._abs(DEFAULT_CONFIG),
            self._abs(EXAMPLE_CONFIG),
            PACKAGED_EXAMPLE_CONFIG,
        )

    def load_config(self, *, absolute: bool = True) -> LoadedConfig:
        """Load the config. With ``absolute=False`` store paths stay as written in the file.

        Plans and runs need that form: the plan hash covers the artifact folder string, so it
        only equals the CLI's hash when paths stay relative to the cwd (the workspace).
        """
        override = self.runtime_override
        if override is not None and override not in {r.value for r in RuntimeMode}:
            raise QueryError(
                f"unknown runtime {override!r} (use mock or real)", ExitCode.INVALID_CONFIG
            )
        path, is_example = self.resolve_config()
        try:
            cfg = load_config(path, runtime=override)
        except ConfigError as exc:
            raise QueryError(str(exc), ExitCode.INVALID_CONFIG) from exc
        source = "override" if override is not None else (
            "example_config" if is_example else "config"
        )
        if not absolute:
            return LoadedConfig(cfg, path, is_example, source)
        store = cfg.store
        updates = {
            k: self._abs(getattr(store, k))
            for k in ("runs_dir", "db_path", "architectures_dir", "skills_dir", "schemas_dir")
        }
        cfg = cfg.model_copy(update={"store": store.model_copy(update=updates)})
        return LoadedConfig(cfg, path, is_example, source)


def _is_fictitious(cfg: Config) -> bool:
    return cfg.runtime == RuntimeMode.MOCK


# ---- session -------------------------------------------------------------------------------


def session_runtime(ctx: WebContext) -> m.RuntimeInfo:
    """Runtime mode with provenance, or null with a reason. Reports the example fallback."""
    if ctx.runtime_override is not None:
        info = m.RuntimeInfo(
            mode=ctx.runtime_override,
            source="override",
            fictitious=ctx.runtime_override == RuntimeMode.MOCK,
        )
        if ctx.config_path is not None:
            path, is_example = ctx.resolve_config()
            info.config_path, info.config_is_example = str(path), is_example
        return info
    if ctx.config_path is None:
        return m.RuntimeInfo(mode=None, source=None, reason="no config file given")
    try:
        lc = ctx.load_config()
    except QueryError as exc:
        return m.RuntimeInfo(mode=None, source=None, reason=exc.message)
    return m.RuntimeInfo(
        mode=str(lc.cfg.runtime),
        source=lc.source,
        config_path=str(lc.path),
        config_is_example=lc.is_example,
        note=(
            f"{DEFAULT_CONFIG} not found, using the example config {lc.path} "
            "(runtime comes from that file; pass --runtime to choose explicitly)"
            if lc.is_example
            else None
        ),
        fictitious=_is_fictitious(lc.cfg),
    )


# ---- doctor and config ---------------------------------------------------------------------


def doctor(ctx: WebContext) -> m.DoctorResponse:
    lc = ctx.load_config()
    outcome = run_doctor(lc.cfg, DEFAULT_AUDIT)
    if outcome.fatal is not None:
        code = int(outcome.fatal.exit_code)
    else:
        code = int(ExitCode.INVALID_CONFIG) if outcome.problems else 0
    return m.DoctorResponse(
        ok=code == 0,
        runtime=str(lc.cfg.runtime),
        fictitious=_is_fictitious(lc.cfg),
        config_path=str(lc.path),
        config_is_example=lc.is_example,
        checks=[m.DoctorCheckOut(check=c.check, status=c.status, detail=c.detail)
                for c in outcome.checks],
        problems=outcome.problems,
        fatal=outcome.fatal.message if outcome.fatal else None,
        exit_code=code,
    )


def config_summary(ctx: WebContext) -> m.ConfigResponse:
    lc = ctx.load_config()
    cfg = lc.cfg
    _, url_error = guide.check_base_url(os.environ.get("CAO_BASE_URL"))
    s = cfg.store
    return m.ConfigResponse(
        config_path=str(lc.path),
        config_is_example=lc.is_example,
        runtime=str(cfg.runtime),
        runtime_source=lc.source,
        fictitious=_is_fictitious(cfg),
        policy=m.PolicyOut(
            name=cfg.policy.name,
            mode=str(cfg.policy.mode),
            max_total_tokens=cfg.policy.max_total_tokens,
            max_parallel_agents=cfg.policy.max_parallel_agents,
            forbid_network=cfg.policy.forbid_network,
            allowed_tools=list(cfg.policy.allowed_tools),
            required_capabilities=list(cfg.policy.required_capabilities),
        ),
        models=[m.ModelOut(ref=k, backend=v.backend, name=v.name)
                for k, v in sorted(cfg.models.items())],
        default_model=cfg.default_model,
        store=m.StoreOut(
            runs_dir=str(s.runs_dir),
            db_path=str(s.db_path),
            architectures_dir=str(s.architectures_dir),
            skills_dir=str(s.skills_dir),
            schemas_dir=str(s.schemas_dir),
            hidden_tests_configured=bool(str(s.hidden_tests_dir)),
            retention_days=s.retention_days,
        ),
        cao=(
            m.CaoOut(
                provider=cfg.cao.provider,
                profiles=dict(cfg.cao.profiles),
                poll_interval_s=cfg.cao.poll_interval_s,
                request_timeout_s=cfg.cao.request_timeout_s,
            )
            if cfg.cao
            else None
        ),
        environment=m.EnvironmentOut(
            cao_api_token_set=bool(os.environ.get(guide.TOKEN_VAR)),
            cao_base_url_valid=url_error is None,
            cao_base_url_error=url_error,
        ),
    )


# ---- skills --------------------------------------------------------------------------------


def skills_list(ctx: WebContext) -> m.SkillList:
    registry = load_registry(ctx.load_config().cfg.store.skills_dir)
    return m.SkillList(
        skills=[m.SkillRow(name=s.name, version=s.version, content_hash=s.content_hash)
                for s in registry.all()]
    )


def skill_show(ctx: WebContext, name: str) -> m.SkillDetail:
    registry = load_registry(ctx.load_config().cfg.store.skills_dir)
    if name not in registry.names():
        raise QueryError(
            f"unknown skill: {name!r}; available: {', '.join(registry.names())}",
            ExitCode.INVALID_CONFIG,
            "not_found",
        )
    spec = registry.get(name)
    return m.SkillDetail(
        name=spec.name,
        version=spec.version,
        content_hash=spec.content_hash,
        source_commit=spec.source_commit,
        path=str(registry.path(name)),
        roles=list(spec.roles),
        permissions=list(spec.permissions),
        input_schema=spec.input_schema,
        output_schema=spec.output_schema,
        body=registry.body(name),
    )


# ---- architectures -------------------------------------------------------------------------


def _arch_file(arch_dir: Path, name: str) -> Path:
    """A file inside the architectures directory, or a not-found error."""
    unknown = QueryError(f"unknown architecture file: {name}", ExitCode.INVALID_CONFIG, "not_found")
    if "/" in name or "\\" in name or not name.endswith(_ARCH_SUFFIXES):
        raise unknown
    try:
        path = confine_path(arch_dir, name)
    except PathConfinementError as exc:
        raise unknown from exc
    if not path.is_file():
        raise unknown
    return path


def architectures_list(ctx: WebContext) -> m.ArchitectureList:
    cfg = ctx.load_config().cfg
    arch_dir = cfg.store.architectures_dir
    files = sorted(arch_dir.glob("*.yaml"))
    if not files:
        return m.ArchitectureList(
            architectures=[],
            architectures_dir=str(arch_dir),
            message=f"no architecture files found in {arch_dir}",
        )
    catalog = build_catalog(cfg, load_registry(cfg.store.skills_dir))
    return m.ArchitectureList(
        architectures=[
            m.ArchitectureRowOut(file=r.file, name=r.name, nodes=r.nodes,
                                 coordination=r.coordination, status=r.status)
            for r in architecture_rows(cfg, files, catalog)
        ],
        architectures_dir=str(arch_dir),
    )


def architecture_show(ctx: WebContext, name: str) -> m.ArchitectureDetail:
    arch_dir = ctx.load_config().cfg.store.architectures_dir
    doc = architecture_document(_arch_file(arch_dir, name))
    return m.ArchitectureDetail(file=name, hash=doc["hash"], architecture=doc["architecture"])


def architectures_validate(ctx: WebContext, names: list[str] | None) -> m.ValidateResponse:
    cfg = ctx.load_config().cfg
    arch_dir = cfg.store.architectures_dir
    catalog = build_catalog(cfg, load_registry(cfg.store.skills_dir))
    files = (
        [_arch_file(arch_dir, n) for n in names]
        if names
        else sorted(arch_dir.glob("*.yaml"))
    )
    if not files:
        raise QueryError("no architecture files found", ExitCode.INVALID_CONFIG)
    results = validate_files(cfg, catalog, files)
    return m.ValidateResponse(
        all_valid=all(r.ok for r in results),
        results=[
            m.ValidationRow(status="OK" if r.ok else "INVALID", file=r.path.name,
                            hash=r.hash, errors=r.errors)
            for r in results
        ],
    )


# ---- experiments ---------------------------------------------------------------------------


def experiments_list(ctx: WebContext) -> m.ExperimentList:
    cfg = ctx.load_config().cfg
    rows = list_experiments(cfg.store.db_path)
    if not rows:
        return m.ExperimentList(
            experiments=[], message=f"no experiments found (store: {cfg.store.db_path})"
        )
    return m.ExperimentList(
        experiments=[
            m.ExperimentRow(
                experiment_id=r["experiment_id"],
                name=r["name"],
                state=r["state"],
                runtime_mode=r["runtime_mode"],
                fictitious=bool(r["fictitious"]) or r["runtime_mode"] == RuntimeMode.MOCK,
                created_at=r["created_at"],
                runs=r["runs"],
                runs_total=sum(r["runs"].values()),
            )
            for r in rows
        ]
    )


def _int_or_none(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _str_or_none(value: Any) -> str | None:
    return None if value is None else str(value)


def experiment_show(ctx: WebContext, experiment_id: str) -> m.ExperimentDetail:
    cfg = ctx.load_config().cfg
    exp = get_experiment_details(cfg.store.db_path, experiment_id)
    if exp is None:
        raise QueryError(
            f"unknown experiment: {experiment_id} (store: {cfg.store.db_path})",
            ExitCode.INVALID_CONFIG,
            "not_found",
        )
    record = stored_record(cfg.store.runs_dir, experiment_id, exp["manifest_json"])
    manifest = record.get("manifest") or {}
    plan = record.get("plan") or {}
    mock = exp["runtime_mode"] == RuntimeMode.MOCK
    versions = plan.get("versions") or {}
    runs = exp["runs"]
    cost = plan.get("estimated_cost")
    reason = plan.get("cost_reason")
    artifact = plan.get("artifact_dir")
    phases = [
        {k: ph.get(k) for k in _PHASE_KEYS if k in ph}
        for ph in (plan.get("phases") or [])
        if isinstance(ph, dict)
    ]
    return m.ExperimentDetail(
        experiment_id=exp["experiment_id"],
        name=exp["name"],
        state=exp["state"],
        created_at=exp["created_at"],
        updated_at=exp["updated_at"],
        runtime_mode=exp["runtime_mode"],
        fictitious=bool(exp["fictitious"]) or mock,
        note=MOCK_NOTE if mock else None,
        comparability=exp["comparability"],
        manifest_hash=exp["manifest_hash"],
        plan_hash=exp["plan_hash"],
        kind=_str_or_none(manifest.get("kind") or plan.get("kind")),
        seed=_int_or_none(manifest.get("seed")),
        dataset=_str_or_none(manifest.get("dataset")),
        rerun_of=_str_or_none(record.get("rerun_of")),
        policy_version=_str_or_none(versions.get("policy")),
        isolation=dict(plan.get("isolation") or {}),
        missing_capabilities=[str(x) for x in plan.get("missing_capabilities") or []],
        blockers=[str(x) for x in plan.get("blockers") or []],
        phases=phases,
        runs=runs,
        runs_planned=_int_or_none(plan.get("total_runs")),
        runs_stored=sum(runs.values()),
        tokens_per_run=_int_or_none(plan.get("tokens_per_run")),
        token_ceiling=_int_or_none(plan.get("token_ceiling")),
        max_sessions=_int_or_none(plan.get("max_sessions")),
        estimated_cost=cost if isinstance(cost, (int, float)) else None,
        estimated_cost_note=(
            f"null (reason: {reason})" if cost is None else "estimate, not measured"
        ),
        ledger=[m.LedgerRow(**r) for r in exp["ledger"]],
        ledger_reason=None if exp["ledger"] else "no ledger entries",
        usage=[m.UsageRow(**r) for r in exp["usage"]],
        usage_reason=(
            None if exp["usage"] else "no usage records stored for this experiment"
        ),
        usage_missing_reasons=exp["usage_missing_reasons"],
        artifact_dir=_str_or_none(artifact),
        artifact_dir_exists=None if artifact is None else Path(str(artifact)).is_dir(),
        events_dir=str(cfg.store.runs_dir / experiment_id),
    )


def experiment_status(ctx: WebContext, experiment_id: str) -> m.ExperimentStatus:
    cfg = ctx.load_config().cfg
    with open_store(cfg) as store:
        data = experiment_status_data(store, experiment_id)
    data["fictitious"] = data["fictitious"] or data["runtime_mode"] == RuntimeMode.MOCK
    return m.ExperimentStatus(**data)


_EXPERIMENT_ID_RE = re.compile(r"^[A-Za-z0-9_-]+$")


def experiment_events(
    ctx: WebContext, experiment_id: str, after: int = 0, limit: int = 500
) -> m.ExperimentEvents:
    """Events of the experiment JSONL from line ``after`` (at most ``limit``).

    Only complete lines are returned: a line still being written is picked up by the next call.
    """
    if not _EXPERIMENT_ID_RE.match(experiment_id):
        raise QueryError(f"invalid experiment id: {experiment_id}", ExitCode.INVALID_CONFIG)
    cfg = ctx.load_config().cfg
    path = cfg.store.runs_dir / experiment_id / "events.jsonl"
    events: list[dict[str, Any]] = []
    if path.is_file():
        with path.open("r", encoding="utf-8") as fh:
            for index, raw in enumerate(fh):
                if not raw.endswith("\n") or len(events) >= limit:
                    break
                if index < after:
                    continue
                try:
                    parsed = json.loads(raw)
                except json.JSONDecodeError:
                    parsed = {"event_type": "unparseable", "raw": raw.rstrip("\n")}
                events.append(parsed if isinstance(parsed, dict) else {"value": parsed})
    return m.ExperimentEvents(
        experiment_id=experiment_id, events=events, next=after + len(events)
    )


def _fictitious_of(cfg: Config, experiment_id: str) -> bool:
    exp = get_experiment_details(cfg.store.db_path, experiment_id)
    return bool(exp and (exp["fictitious"] or exp["runtime_mode"] == RuntimeMode.MOCK))


def _report_response(
    cfg: Config, experiment_id: str, report: dict[str, Any], json_path: Path, html_path: Path,
    csv_files: list[str], built: bool,
) -> m.ReportResponse:
    return m.ReportResponse(
        experiment_id=experiment_id,
        fictitious=bool(report.get("fictitious")) or _fictitious_of(cfg, experiment_id),
        banner=report.get("banner"),
        built=built,
        report=report,
        json_path=str(json_path),
        html_path=str(html_path),
        csv_files=csv_files,
    )


def report_read(ctx: WebContext, experiment_id: str) -> m.ReportResponse:
    """The stored report of an experiment, without building anything."""
    cfg = ctx.load_config().cfg
    with open_store(cfg) as store:
        require_experiment(store, experiment_id)
    folder = cfg.store.runs_dir / experiment_id / "report"
    path = folder / "report.json"
    try:
        report = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        report = None
    if not isinstance(report, dict):
        raise QueryError(
            f"no report built for experiment {experiment_id}; build it first",
            ExitCode.INVALID_CONFIG,
            "not_found",
        )
    csv_files = sorted(p.name for p in folder.glob("*.csv"))
    return _report_response(
        cfg, experiment_id, report, path, folder / "dashboard.html", csv_files, True
    )


def report_build(ctx: WebContext, experiment_id: str) -> m.ReportResponse:
    """Build and write the report to the default location (never a request-supplied path)."""
    cfg = ctx.load_config().cfg
    out = build_report(cfg, experiment_id, None)
    return _report_response(
        cfg, experiment_id, out["report"], Path(out["json"]), Path(out["html"]),
        sorted(out["csv"]), True,
    )


def experiment_export(ctx: WebContext, experiment_id: str) -> m.ExportResponse:
    """Write the export to the default location and list the files (as ``experiment export``)."""
    cfg = ctx.load_config().cfg
    target, result = export_data(cfg, experiment_id, None)
    return m.ExportResponse(
        experiment_id=experiment_id,
        fictitious=_fictitious_of(cfg, experiment_id),
        dir=str(target),
        files=sorted(result),
    )


def search_status(ctx: WebContext, experiment_id: str) -> m.SearchStatus:
    cfg = ctx.load_config().cfg
    with open_store(cfg) as store:
        data = search_status_data(store, experiment_id)
    return m.SearchStatus(**data)


# ---- manifests -----------------------------------------------------------------------------


def manifests_list(ctx: WebContext) -> m.ManifestList:
    """Manifest files in ``<workspace>/experiments``. Files that resolve outside it are skipped."""
    root = ctx.workspace / "experiments"
    if not root.is_dir():
        return m.ManifestList(
            manifests=[], directory=str(root), message=f"no experiments directory at {root}"
        )
    resolved_root = root.resolve()
    rows: list[m.ManifestRow] = []
    for path in sorted([*root.glob("*.yaml"), *root.glob("*.yml")]):
        if not path.resolve().is_relative_to(resolved_root) or not path.is_file():
            continue
        try:
            manifest, digest = load_manifest(path)
        except PlanError as exc:
            rows.append(m.ManifestRow(file=path.name, valid=False, error=str(exc)))
            continue
        rows.append(
            m.ManifestRow(
                file=path.name,
                valid=True,
                name=manifest.name,
                kind=manifest.kind,
                dataset=manifest.dataset,
                seed=manifest.seed,
                phases=len(manifest.phases),
                manifest_hash=digest,
            )
        )
    return m.ManifestList(manifests=rows, directory=str(root))
