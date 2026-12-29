p = "/home/sam/workspace/github/agentic-ai-society/src/cli_agentic_society/cli.py"
s = open(p, encoding="utf-8").read()


def sub(old, new, count=1):
    global s
    assert s.count(old) == count, (old, s.count(old))
    s = s.replace(old, new)


sub(
    "from cli_agentic_society.enums import ExitCode, RuntimeMode\n",
    """from cli_agentic_society.enums import ExitCode, RuntimeMode
from cli_agentic_society.inspection import (
    QueryError,
    architecture_document,
    architecture_rows,
    build_catalog,
    build_report,
    experiment_limits,
    experiment_status_data,
    export_data,
    load_registry,
    open_store,
    require_experiment,
    run_doctor,
    search_status_data,
    stored_record,
    validate_file,
    validate_files,
)
from cli_agentic_society.inspection import resolve_config_path as _resolve_config_path
""",
)

a = s.index("def _config(path: Path")
b = s.index("def _registry(")
s = (
    s[:a]
    + '''def _config(path: Path, runtime: str | None = None) -> Config:
    path, used_example = _resolve_config_path(
        path, DEFAULT_CONFIG, EXAMPLE_CONFIG, PACKAGED_EXAMPLE_CONFIG
    )
    if used_example and runtime is None:
        ui.print_note(
            f"{DEFAULT_CONFIG} not found, using the example config {path} "
            "(runtime comes from that file; pass --runtime to choose explicitly)"
        )
    if runtime is not None and runtime not in {m.value for m in RuntimeMode}:
        _fail(f"unknown runtime {runtime!r} (use mock or real)", ExitCode.INVALID_CONFIG)
    try:
        return load_config(path, runtime=runtime)
    except ConfigError as exc:
        _fail(str(exc), ExitCode.INVALID_CONFIG)


def _fail_query(exc: QueryError) -> NoReturn:
    _fail(exc.message, exc.exit_code)


'''
    + s[b:]
)

a = s.index("def _registry(")
b = s.index("def _echo_json(")
s = (
    s[:a]
    + '''def _registry(skills_dir: Path) -> SkillRegistry:
    try:
        return load_registry(skills_dir)
    except QueryError as exc:
        _fail_query(exc)


def _catalog(cfg: Config, registry: SkillRegistry) -> Catalog:
    return build_catalog(cfg, registry)


def _experiment_limits(cfg: Config, arch: Architecture) -> Limits:
    """Ceilings from the policy. Fields the policy does not define use the candidate's value."""
    return experiment_limits(cfg, arch)


def _validate_file(
    path: Path, cfg: Config, catalog: Catalog
) -> tuple[Architecture | None, list[str]]:
    return validate_file(path, cfg, catalog)


def _open_store(cfg: Config) -> Store:
    try:
        return open_store(cfg)
    except QueryError as exc:
        _fail_query(exc)


'''
    + s[b:]
)
a = s.index("def _require_experiment(")
b = s.index("# ---- init")
s = (
    s[:a]
    + '''def _require_experiment(store: Store, experiment_id: str) -> sqlite3.Row:
    try:
        return require_experiment(store, experiment_id)
    except QueryError as exc:
        _fail_query(exc)


'''
    + s[b:]
)

a = s.index("def _doctor_checks(")
b = s.index("# ---- skills")
s = (
    s[:a]
    + '''def _plain_doctor_line(check: str, status: str, detail: str) -> str:
    if check == "architectures":
        return "architectures: checked"
    if status == "problem":
        return ""
    if check == "config":
        return f"config: ok ({detail})"
    if check == "skills":
        return f"skills: ok ({detail})"
    if check == "note":
        return f"note: {detail}"
    return f"{check}: {detail}"


def _doctor_checks(
    cfg: Config, audit_path: Path, rows: list[tuple[str, str, str]] | None = None
) -> list[str]:
    """Report the preflight checks and return the problems found (empty when ok).

    With ``rows`` (rich mode) the checks are appended as table rows; otherwise they are echoed.
    """
    outcome = run_doctor(cfg, audit_path)
    for c in outcome.checks:
        _doctor_line(rows, c.check, c.status, c.detail, _plain_doctor_line(*astuple(c)))
    if outcome.fatal is not None:
        _fail_query(outcome.fatal)
    return outcome.problems


'''
    + s[b:]
)
sub(
    "import sys\nfrom collections.abc import Callable\n",
    "import sys\nfrom collections.abc import Callable\nfrom dataclasses import astuple\n",
)

# architectures validate loop
a = s.index("    bad = 0\n    rich = ui.is_rich()")
b = s.index("    if rich:\n        ui.print_table(\n            \"Architecture validation\"")
s = (
    s[:a]
    + '''    bad = 0
    rich = ui.is_rich()
    rows: list[tuple[str, str, str]] = []
    details: list[str] = []
    for res in validate_files(cfg, catalog, list(files)):
        if not res.ok:
            bad += 1
            if rich:
                rows.append(("INVALID", str(res.path), ""))
                details.extend(res.errors)
            else:
                typer.echo(f"INVALID\\t{res.path}")
                for e in res.errors:
                    typer.echo(f"  {e}", err=True)
        elif rich:
            rows.append(("OK", str(res.path), str(res.hash)))
        else:
            typer.echo(f"OK\\t{res.path}\\t{res.hash}")
'''
    + s[b:]
)

# architectures list
a = s.index("    rows: list[tuple[str, str, str, str, str]] = []\n    for path in files:")
b = s.index("    ui.print_table(\n        \"Architectures\"")
s = (
    s[:a]
    + '''    rows = [
        (r.file, r.name, r.nodes, r.coordination, r.status)
        for r in architecture_rows(cfg, files, catalog)
    ]
'''
    + s[b:]
)

# architectures show
a = s.index("    try:\n        arch = load(path)\n    except ArchitectureLoadError as exc:\n        _fail(str(exc), ExitCode.INVALID_CONFIG)\n    _echo_json(")
b = s.index("# ---- benchmark")
s = (
    s[:a]
    + '''    try:
        document = architecture_document(path)
    except QueryError as exc:
        _fail_query(exc)
    _echo_json(document)


'''
    + s[b:]
)

# stored record
a = s.index("def _stored_record(")
b = s.index("def _show_value(")
s = (
    s[:a]
    + '''def _stored_record(runs_dir: Path, experiment_id: str, manifest_json: str | None) -> dict[str, Any]:
    """The stored manifest/plan record: the snapshot file first, then the database column."""
    return stored_record(runs_dir, experiment_id, manifest_json)


'''
    + s[b:]
)

# status
a = s.index("        exp = _require_experiment(store, experiment_id)\n        runs = store.query(")
b = s.index("        if ui.is_rich():", a)
s = (
    s[:a]
    + '''        try:
            data = experiment_status_data(store, experiment_id)
        except QueryError as exc:
            _fail_query(exc)
        exp = data
        runs = [{"state": k, "n": v} for k, v in data["runs"].items()]
'''
    + s[b:]
)
sub('                    ("state", exp["state"]),\n                    ("runtime", exp["runtime_mode"]),\n                    ("fictitious", str(bool(exp["fictitious"])).lower()),',
    '                    ("state", exp["state"]),\n                    ("runtime", exp["runtime_mode"]),\n                    ("fictitious", str(exp["fictitious"]).lower()),')
a = s.index("        _echo_json(\n            {\n                \"experiment_id\": experiment_id,\n                \"state\": exp[\"state\"]")
b = s.index("def _manager(")
s = s[:a] + "        _echo_json(data)\n\n\n" + s[b:]

# write report
a = s.index("    from cli_agentic_society.reports import ReportBuilder, ReportError\n    target = dest")
b = s.index("    if out[\"report\"].get(\"banner\"):")
s = (
    s[:a]
    + '''    try:
        out = build_report(cfg, experiment_id, dest)
    except QueryError as exc:
        _fail_query(exc)
'''
    + s[b:]
)

# export
a = s.index("    from cli_agentic_society.telemetry.export import ExportError, export_experiment\n    cfg = _config(config)")
b = s.index("    typer.echo(f\"exported to")
s = (
    s[:a]
    + '''    cfg = _config(config)
    try:
        target, result = export_data(cfg, experiment_id, dest)
    except QueryError as exc:
        _fail_query(exc)
'''
    + s[b:]
)

# search status
a = s.index("    with _open_store(cfg) as store:\n        _require_experiment(store, experiment_id)\n        rows = store.query(\n            \"SELECT method")
b = s.index('if __name__ == "__main__":')
s = (
    s[:a]
    + '''    with _open_store(cfg) as store:
        try:
            data = search_status_data(store, experiment_id)
        except QueryError as exc:
            _fail_query(exc)
        _echo_json(data)


'''
    + s[b:]
)
open(p, "w", encoding="utf-8").write(s)
