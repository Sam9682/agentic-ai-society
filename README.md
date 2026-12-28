# cli-agentic-society (CAS)

CLI laboratory that compares organizations of agents (single agent, revision, ensemble, pipeline,
hierarchy, swarm, blackboard, market, recursive; A0 to A8) under equal budgets. CAS decides which
graph to run; CAO orchestrates agent sessions; AAP provides platform services. CAS owns
architecture search, the experimental protocol, cognitive policies, instrumentation and reporting.

## Status (exact)

- **Works offline, in mock mode:** manifests and skills validation, benchmark generation, run
  planning, the mock experiment run, status, report, export, cancel, resume, cleanup.
  All data produced in mock mode is fictitious and labeled as such.
- **Real mode is wired to CAO but has not been run against a live server.** `cas experiment run
  --runtime real` builds a `CaoRuntime` from the `cao:` config section and the `CAO_BASE_URL` /
  `CAO_API_TOKEN` environment variables (`runtime/factory.py`). It is covered by unit and contract
  tests only. AAP is not used to launch sessions (audit: no launch path). In the current audit
  (Gate G0 = PARTIAL, see `docs/integration-audit.md`), strict mode blocks the plan because CAO cannot
  enforce token limits or tool policy; use the observational policy. See "Run for real" below.
- **`cas experiment run` does not run search or validation phases.** It executes the phases
  of a manifest as plain run phases. The search engine (`src/cli_agentic_society/search/`) is
  implemented and unit-tested as a library, but no CLI command starts it. `cas search status`
  only reads candidate counts already in the store.
- **The 5,175-run pilot (`experiments/cas_pilot.yaml`) has not been executed.** Only the 3-task
  smoke manifest was run, in mock mode. No result in this repository supports a claim about the
  relative performance of the architectures.
- Real-backend integration tests (`tests/integration`) are opt-in (`CAS_REAL_TESTS=1`) and have not
  been run. Acceptance status per criterion is in `docs/acceptance-report.md`
  (AC03 and AC08 are BLOCKED).

## Install

Requires Python 3.11 or later. Verified on Python 3.14.4 (Linux/WSL) from a clean copy of the
tracked files:

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.lock      # pinned versions
pip install -e . --no-deps
cas --help
```

For development tools (ruff, mypy, pytest, hypothesis): `pip install -e ".[dev]"`.

## Run the mock smoke experiment

No network and no API keys are needed. Every command below was run in a clean copy and exited 0
unless noted.

```bash
cp config/local.example.yaml config/local.yaml     # git-ignored; runtime: mock is explicit
cas doctor                                          # offline preflight; ends with "doctor: ok"
cas architectures validate                          # 9 manifests A0 to A8, each with a hash
cas skills list
cas benchmark build --out /tmp/dataset.yaml         # 60 tasks, deterministic, no hidden answers
cas experiment plan experiments/smoke.yaml         # writes runs/<name>/plan.json, runs nothing
cas experiment run experiments/smoke.yaml          # prints "experiment: exp_<id> (completed)"
cas experiment status exp_<id>
cas experiment report exp_<id>                     # report.json, CSV files, dashboard.html
cas experiment export exp_<id>                     # JSONL, CSV, manifest.json, lineage.json
cas search status exp_<id>                         # empty candidate list: no search was run
```

Observed result of the smoke run: 6/6 runs completed, 2250 tokens consumed (mock), and
"0/6 evaluated runs succeeded". The mock runtime does not solve tasks, so this score carries no
meaning. Reports carry the banner `FICTITIOUS DATA: mock runtime results, not real measurements`.

## Run for real (`--runtime real`)

A real run launches agent sessions through CAO and spends model budget. CAS never falls back to
mock: if something is missing, the command stops with an error and an exit code instead.
Do the steps in order. Steps 1 to 5 spend nothing.

**1. Prerequisites**

- A running CAO server (`cao-server`; CAO needs `tmux` and Python 3.11+). CAO is a separate process,
  CAS only talks HTTP to it. Start it as CAO documents.
- The CAS skills installed in CAO as agent profiles. CAS does not install them (the profile schema
  must be read from your CAO at runtime, `GET /agents/profiles/schema`). `cas skills sync` compiles
  `SKILL.md` folders and profile files into a run directory that you can install with CAO's own
  tooling (`cao profile --help`):
  ```bash
  cas skills sync --dry-run                     # list what would be written
  cas skills sync --run-dir runs/profiles-out   # write them (never to a global location)
  ```
  The smoke manifest needs the skills `solver`, `planner`, `critic` and `aggregator`
  (architectures A0 and A3). Other manifests may need more; `cas skills list` shows all.

  To install a profile from your run directory, use CAO's own tooling. Profile names carry a
  hash suffix, so list the output first:
  ```bash
  ls runs/profiles-out/profiles/
  cao skills add runs/profiles-out/profiles/cas-local-aggregator-6d16641f
  cao install runs/profiles-out/profiles/cas-local-aggregator-6d16641f.md
  ```
  Repeat for each skill your manifest uses. The installed profile name must match the
  `cao.profiles` entry in step 2. Check the exact subcommands with `cao --help`, since they
  depend on your CAO version.
- Provider credentials configured in CAO itself (CAS never sees LLM keys).

**2. Configure CAS** (`config/local.yaml`, git-ignored)

```yaml
runtime: real                    # or leave "mock" and pass --runtime real on each command
policy: policies/observational.yaml   # strict.yaml is refused today (no enforceable token limit)
cao:
  provider: <provider name known to CAO>
  profiles:                      # CAS skill name -> profile installed in CAO
    solver: cas-solver
    planner: cas-planner
    critic: cas-critic
    aggregator: cas-aggregator
  # working_directory: /path/for/agent/sessions   (optional)
  # poll_interval_s: 1.0                          (optional)
  # request_timeout_s: 30.0                       (optional)
```

Every skill used by the architectures in your manifest needs a `profiles` entry, otherwise the
launch is refused (`no registered CAO profile for skill ...`). Models are chosen in `models:`;
the model is requested at launch and CAO reports whether it was honored.

**3. Set the endpoint and token in the environment** (the CLI does not read `.env` by itself)

```bash
export CAO_BASE_URL=http://127.0.0.1:9889     # http or https only; use your CAO address
export CAO_API_TOKEN=...                      # only if CAO authentication is on
```

Never put these in config files or Git.

**4. Preflight (offline, nothing launched)**

```bash
cas doctor --runtime real
```

It checks the config, audit gate G0 and backend selection. Fix any error before going on.

**5. Plan and read the plan**

```bash
cas experiment plan experiments/smoke.yaml --runtime real
```

This writes `runs/<name>/plan.json` and prints the plan file, the token ceiling, the session limit,
any blockers and the **plan hash** (`sha256:...`). Nothing is executed. If `blockers` is not empty,
the run is refused. A plan directory with the same name is immutable: if an older mock plan is
there, use a different `store.runs_dir` or remove the old directory first.

**6. Run, with the hash you approved**

```bash
cas experiment run experiments/smoke.yaml --runtime real --confirm --plan-hash sha256:<hash from step 5>
```

- `--confirm` is mandatory for real mode. Without it: exit code 4.
- `--plan-hash` must equal the plan CAS rebuilds from the manifest. If the manifest, skills,
  architectures or limits changed since step 5, it refuses to run; plan again.
- The run launches one CAO session per agent request, waits for a JSON result envelope between
  `CAS_RESULT_BEGIN <attempt_id>` and `CAS_RESULT_END <attempt_id>` in the terminal output, then
  stores the result. A missing or malformed envelope becomes a `failed` or `timed_out` result, never
  an invented answer.
- On success it prints `experiment: exp_<id> (completed)`.

**7. After the run**

```bash
cas experiment status exp_<id>
cas experiment report exp_<id>     # report.json, CSV files, dashboard.html
cas experiment export exp_<id>
cas experiment cancel exp_<id>     # stop and terminate its CAO sessions
cas experiment resume exp_<id> --manifest experiments/smoke.yaml   # reconcile, no duplicates
```

Real results carry no "FICTITIOUS DATA" banner. Token usage and cost are `null` with a reason
(`not_exposed_by_runtime`, no price table) because CAO does not expose per-call usage. Reports must
not present them as measured.

**Errors you may meet**

| Message | Exit | Cause and fix |
|---|---|---|
| `real runtime requires --confirm` | 4 | Add `--confirm`. |
| `real runtime needs a 'cao' section in the config` | 2 | Add `cao:` (step 2). |
| `real runtime needs the CAO_BASE_URL environment variable` | 2 | `export CAO_BASE_URL` (step 3). |
| `CAO_BASE_URL must be an http(s) URL` | 2 | Fix the URL. |
| `plan hash does not match plan content` or a hash mismatch | 2 | Re-run `cas experiment plan`, use the new hash. |
| `plan is blocked: strict mode: required capabilities not verified for cao` | 3 or 4 | Use `policies/observational.yaml`. |
| `real runtime unavailable: ... no fallback to mock` | 3 | Audit gate blocked or no verified launch path; see `docs/integration-audit.md`. |
| `no registered CAO profile for skill ...` | varies | Add the skill to `cao.profiles`. |
| `connection error: ...` | varies | CAO is not reachable at `CAO_BASE_URL`. |
| `POST /sessions returned 4xx/5xx` | varies | CAO rejected the launch: check the profile name, provider and token. |
| `CAO messaging tools cannot be constrained ...` | varies | A skill allows `handoff`, `assign` or `send_message`; remove them. |

**Caveats**

- Real runs spend budget. Start with `experiments/smoke.yaml` (6 runs, 3 tasks) and check the plan's
  token ceiling before you confirm. CAS caps launches, wall time and agent count itself, but
  token limits are not enforced by CAO.
- CAS mailbox delivery between agents over CAO is not verified, so architectures that need
  agent-to-agent messaging (swarm, blackboard, market, recursive) may be refused or limited on
  real runs (untested). Start with A0 to A3.
- Sampling parameters such as temperature are not settable through CAO.
- To check the CAO adapter alone against your server, use the opt-in tests:
  `CAS_REAL_TESTS=1 CAS_CAO_URL=... CAS_CAO_PROVIDER=... pytest -m integration` (see
  `tests/integration/test_real_cao.py` for the profile variables).

## Commands

| Command | Purpose |
|---|---|
| `cas doctor [--runtime mock\|real]` | Config, audit gate, backend selection, skills, architectures |
| `cas skills list \| sync` | List or sync skills |
| `cas architectures validate \| show` | Validate or show manifests |
| `cas benchmark build` | Generate the public task manifest |
| `cas experiment plan <manifest>` | Build the immutable plan and hash; executes nothing |
| `cas experiment run <manifest>` | Run the plan (`--runtime real --confirm --plan-hash ...` for real) |
| `cas experiment status \| report \| export <id>` | Read stored results |
| `cas experiment cancel <id>` or `--emergency` | Stop and release sessions and reserved budget |
| `cas experiment resume <id> --manifest <file>` | Reconcile sessions, then continue |
| `cas experiment cleanup [--apply]` | Delete artifacts older than `store.retention_days` |
| `cas search status <id>` | Candidate counts by method and status |

Exit codes: 0 ok, 2 invalid config or unknown id, 3 preflight blocked, 4 budget or security block
(including real mode without `--confirm`), 5 runtime error, 6 interrupted.

## Architecture

```
cli.py (Typer)  ->  engine/experiment.py (plan, run, cancel, resume)
                      |-- engine/planner.py     immutable Run_Plan and hash
                      |-- engine/runner.py      one run: scheduler, mailbox, budget, lifecycle
                      |-- engine/recovery.py    session reconciliation after crash or cancel
                      |-- coordination/         A4 hierarchy, A5 swarm/stigmergy, A6 blackboard,
                      |                         A7 market, A8 recursive
                      |-- evaluator/            sandboxed scoring, KPIs, bootstrap statistics
                      |-- runtime/              base protocol, mock (used), cao and aap (not wired)
                      |-- storage/              SQLite store (WAL), migrations, writer
                      |-- telemetry/            collector, redaction, export
                      |-- reports/              report builder, static dashboard
registry/ + domain/   manifests, skills, validation, typed models
search/               mutation, meta-patch, ranking, engine (library only, no CLI entry)
```

Architectures are YAML files in `architectures/`, validated against the skill registry and the
graph rules (`cas architectures validate`) before any run. Benchmarks live in `benchmarks/`; hidden tests stay outside agent volumes
and outside Git.

## Operations

- **Where data goes:** `runs/` (artifacts, plan, reports) and `runs/cas.sqlite` by default
  (`store.runs_dir`, `store.db_path`). Both are git-ignored.
- **Cancel:** `cas experiment cancel <id>` releases sessions and settles reserved budget. A
  completed experiment is refused (exit 2). `--emergency` cancels every active experiment. If a
  session cannot be released the command exits 5 and prints `unresolved:` or `unreleased:` lines;
  clean those sessions up by hand.
- **Error recovery:** after a crash, run `cas experiment resume <id> --manifest <file>`. It reconciles
  existing sessions first (adopt, cancel or report missing), resets interrupted runs, and does not
  launch duplicate sessions. The plan hash must still match.
- **Cleanup:** set `store.retention_days` in the config, then `cas experiment cleanup` lists
  directories of finished experiments older than that, and `--apply` deletes them. Without the
  setting, nothing happens.
- **Stopped runs:** a budget or security stop prints `stopped: <reason>` and exits 4.
- **Secrets:** keep them in `.env` (copy `.env.example`), never in config files or Git. Telemetry is
  redacted before storage.

## Limits

- Search and validation phases are not runnable from the CLI (see Status). Real execution has not been exercised against a live CAO.
- Cost is reported as unknown: no price table is configured.
- CAO cannot enforce per-run token limits or tool policy, so strict budgets cannot be guaranteed on
  real runs. Mock mode enforces them.
- Mock results are fictitious and say nothing about real agent performance.
- Only the 3-task smoke was executed; the CAS pilot, calibration and ablation manifests were not.
- Integration facts about CAO and AAP come from static inspection of local clones (see
  `docs/integration-audit.md`); runtime behavior was not exercised.

## Develop

```bash
pip install -e ".[dev]"
ruff check src tests && mypy src
pytest -m "not integration"      # last run: 402 passed, 7 deselected
CAS_REAL_TESTS=1 pytest -m integration   # opt-in, real backend, may spend money
```

CI (`.github/workflows/ci.yml`) runs ruff, mypy and the mock-only tests on Python 3.11 and 3.12.

## Rules

- No secrets, tokens, heavy models, `runs/`, upstream clones or hidden tests in Git.
- Do not create or push a remote, or modify upstream projects, without operator authorization.

See `SPECIFICATION.md` for the source specification and `AGENTS.md` for contributor rules.
