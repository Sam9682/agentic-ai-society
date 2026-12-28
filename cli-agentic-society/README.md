# cli-agentic-society (CAS)

CLI laboratory that compares organizations of agents (single agent, revision, ensemble, pipeline,
hierarchy, swarm, blackboard, market, recursive; A0 to A8) under equal budgets. CAS decides which
graph to run; CAO orchestrates agent sessions; AAP provides platform services. CAS owns
architecture search, the experimental protocol, cognitive policies, instrumentation and reporting.

## Status (exact)

- **Works offline, in mock mode:** manifests and skills validation, benchmark generation, run
  planning, the mock experiment run, status, report, export, cancel, resume, cleanup.
  All data produced in mock mode is fictitious and labeled as such.
- **Real mode does not run.** The CAO and AAP adapters exist as modules (`runtime/cao.py`,
  `runtime/aap.py`) and are tested against contract fixtures, but they are **not wired into
  `cas experiment run`**. With `--runtime real`, the command is refused with exit code 3. In the
  current audit (Gate G0 = PARTIAL, see `docs/integration-audit.md`) strict mode also blocks the plan,
  because CAO cannot enforce token limits or tool policy.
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

Real mode, for the record (nothing is spent): `cas experiment run experiments/smoke.yaml
--runtime real --confirm --plan-hash <hash from plan>` exits with code 3
(`plan is blocked: strict mode: required capabilities not verified for cao: ...`). Without
`--confirm` it exits with code 4.
The same-name plan directory is immutable: a real plan and a mock plan for the same manifest cannot
share `runs/`; use a separate `runs_dir` or remove the old directory.

## Commands

| Command | Purpose |
|---|---|
| `cas doctor [--runtime mock\|real]` | Config, audit gate, backend selection, skills, architectures |
| `cas skills list \| sync` | List or sync skills |
| `cas architectures validate \| show` | Validate or show manifests |
| `cas benchmark build` | Generate the public task manifest |
| `cas experiment plan <manifest>` | Build the immutable plan and hash; executes nothing |
| `cas experiment run <manifest>` | Run the plan (mock only today) |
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

- Real execution, search and validation phases are not runnable from the CLI (see Status).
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
