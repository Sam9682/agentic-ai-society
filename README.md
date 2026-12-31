# cli-agentic-society (CAS)

CLI laboratory that compares organizations of agents (single agent, revision, ensemble, pipeline,
hierarchy, swarm, blackboard, market, recursive; A0 to A8) under equal budgets. CAS decides which
graph to run; CAO orchestrates agent sessions; AAP provides platform services. CAS owns
architecture search, the experimental protocol, cognitive policies, instrumentation and reporting.

## Install

CAS is installed with [uv](https://docs.astral.sh/uv/). It requires Python 3.11 or later. If no
suitable interpreter is found, uv downloads and provisions one.

Install the tool:

```bash
uv tool install git+https://github.com/Sam9682/agentic-ai-society.git
cas --help
```

This puts the `cas` command on your PATH. Dependency versions are resolved fresh, not taken from
`uv.lock`. To pin a branch or tag, append `@<ref>` to the URL.

Then create a workspace and check it:

```bash
cas init <dir>                                    # refuses an existing non-empty directory
cd <dir>
cp config/local.example.yaml config/local.yaml
cas doctor --runtime mock
```

Run every `cas` command from the workspace directory. `experiments/`, `runs/` and
`config/local.yaml` are yours: edit or delete them freely. `cas init` copies `experiments/`,
`architectures/`, `skills/`, `schemas/`, `tasks/`, `benchmarks/manifests/`, `config/policies/` and
`config/local.example.yaml`, whose `architectures_dir`, `skills_dir`, `schemas_dir` and
`tasks_dir` point at the workspace copies. See [Task texts](#task-texts-tasks) for `tasks/`. `cas init .` works in an empty current directory. The integration audit
stays inside the package (`src/cli_agentic_society/data/`).

For development, clone the repository and use the locked versions:

```bash
git clone https://github.com/Sam9682/agentic-ai-society.git
cd agentic-ai-society
uv sync --locked --extra dev   # creates .venv with locked runtime and dev dependencies
uv run cas --help              # run cas inside the project environment
```

`uv.lock` is the authoritative source of pinned versions. `requirements.lock` is kept as a
secondary file for pip users only and may lag behind `uv.lock`.

## Run for real (`--runtime real`)

A real run launches agent sessions through CAO and spends model budget. CAS never falls back to
mock: if something is missing, the command stops with an error and an exit code instead.

### Guided run

`cas experiment launch` walks you through the steps below in a fixed order: prerequisites,
configuration, environment, preflight, plan, confirmed run and post-run actions. It needs an
interactive terminal (otherwise it exits 2) and reuses the same code as `cas doctor`,
`cas experiment plan` and `cas experiment run`.

```bash
cas experiment launch experiments/smoke.yaml --runtime real
```

- It prints the list of steps and says which ones spend budget. Only the run step does.
- Each step prints passed, failed or skipped. A step starts only after the previous one passed.
- It shows the plan and its hash. To start a real run you must type the plan hash. There is no
  flag to skip this prompt, and it never falls back to mock.
- It reads `CAO_BASE_URL` and `CAO_API_TOKEN` from the environment, prints only whether the token
  is set, and does not read a `.env` file or write secrets anywhere.
- Declining a prompt stops the guide with exit 0. Ctrl+C exits 6.

The manual steps below are the non-interactive reference, for scripts and CI.

### Manual steps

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
- CAS mailbox delivery between agents goes through `POST /terminals/{id}/input`, which is
  implemented from static audit evidence and not exercised against a live CAO. Architectures that
  need agent-to-agent messaging (swarm, blackboard, market, recursive) are untested on real runs.
  Start with A0 to A3.
- Sampling parameters such as temperature are not settable through CAO.
- To check the CAO adapter alone against your server, use the opt-in tests:
  `CAS_REAL_TESTS=1 CAS_CAO_URL=... CAS_CAO_PROVIDER=... uv run pytest -m integration` (see
  `tests/integration/test_real_cao.py` for the profile variables).

## Web UI
`cas web` starts a local web server and a single-page UI that offers the same functions as the
`cas` commands: doctor, experiments (plan, run, cancel, resume, cleanup, report, export), the guided
run wizard, skills, architectures, benchmark build and workspace init. The backend calls the same
library code as the CLI; it never shells out to `cas`.
```bash
cas web --no-open                 # prints http://127.0.0.1:8765/#token=...
cas web --runtime mock            # explicit mock runtime, results labelled fictitious
cas web --background               # detached server; state in .cas/web.json, log in .cas/web.log (POSIX)
cas web --stop                     # stop the background server
```
Security model:
- Binds to `127.0.0.1` by default. A non-loopback `--host` prints a warning and needs `--allow-remote`.
- Every state-changing request needs the per-start random token (sent as a header, printed in the
  startup URL) and a same-origin `Origin` header. There is no CORS wildcard.
- A real run is refused unless the request carries the hash of the plan that was computed and shown,
  and the UI makes the operator type it (same rule as `--confirm`). The runtime comes from the config
  or an explicit mock choice, never a silent fallback.
- No secrets are exposed (only whether `CAO_API_TOKEN` is set), and no hidden tests or task fields.
  Request paths are confined to the workspace.

Dev workflow. Node is only needed to change the UI. Built assets in
`src/cli_agentic_society/web/static/` are committed, so `uv tool install git+...` works without Node.
```bash
cd src/cli_agentic_society/web/frontend
npm install
npm run dev        # Vite dev server, proxies the API to the backend started with `cas web`
npm test           # Vitest
npm run build      # writes ../static; commit the result
```

## Status (exact)

- **Works offline, in mock mode:** manifests and skills validation, benchmark generation, run
  planning, the mock experiment run, status, report, export, cancel, resume, cleanup.
  All data produced in mock mode is fictitious and labeled as such.
- **Guided launch:** `cas experiment launch <manifest>` is an interactive command that walks through
  prerequisites, config, environment, preflight, plan and a confirmed run. It reuses `doctor`,
  `experiment plan` and `experiment run`, and a real run still needs the typed plan hash.
- **Real mode is wired to CAO but has not been run against a live server.** `cas experiment run
  --runtime real` builds a `CaoRuntime` from the `cao:` config section and the `CAO_BASE_URL` /
  `CAO_API_TOKEN` environment variables (`runtime/factory.py`). It is covered by unit and contract
  tests only. AAP is not used to launch sessions (audit: no launch path). In the current audit
  (Gate G0 = PARTIAL, see `docs/integration-audit.md`), strict mode blocks the plan because CAO cannot
  enforce token limits or tool policy; use the observational policy. See "Run for real" below.
- **Task delivery is implemented but not exercised live.** `CaoRuntime.launch` sends the task
  prompt, and `send` sends mailbox messages, over `POST /terminals/{id}/input`. This comes from
  static audit evidence of upstream `main` (`cao.terminal_input`), not from a live CAO. Earlier real
  runs scored 0% because the task was never sent to the agent.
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

## Run the mock smoke experiment

No network and no API keys are needed. Run the commands from your workspace directory (see
Install; `cas init <dir>` creates `experiments/`, `skills/`, `schemas/` and `config/`). Every command below was run in a
clean copy and exited 0 unless noted.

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

## Configuration reference (`config/local.yaml`)

`config/local.yaml` is git-ignored. Start from `config/local.example.yaml` (mock) or
`config/local.example2.yaml` (real, with CAO profiles). The file is parsed with `yaml.safe_load`
and validated strictly: an unknown key is an error (exit code 2). Never put secrets or URLs in it.

```yaml
schema_version: 1
runtime: mock
policy: policies/observational.yaml
default_model: mock-small
models:
  mock-small:
    backend: mock
    name: mock-small
    parameters: {temperature: 0.0}
store:
  runs_dir: runs
  db_path: runs/cas.sqlite
  # architectures_dir, skills_dir and schemas_dir default to the packaged data;
  # `cas init` sets them to the workspace copies (architectures, skills, schemas)
  hidden_tests_dir: ~/.cas/hidden_tests
  retention_days: 30
upstream_paths:
  cao: ../cli-agent-orchestrator
  aap: ../agentic-ai-plateform
cao:
  provider: kiro_cli
  profiles: {solver: cas-solver, critic: cas-critic}
  working_directory: /tmp/cas-sessions
  poll_interval_s: 1.0
  request_timeout_s: 30.0
```

### Top-level keys

| Key | Required | Default | Meaning |
|---|---|---|---|
| `schema_version` | no | `1` | Config format version. Only `1` is accepted. |
| `runtime` | yes (file or `--runtime`) | none | `mock` or `real`. No default and no fallback: the `--runtime` flag overrides the file value. `mock` produces fictitious data; `real` launches CAO sessions and spends budget. |
| `policy` | yes | none | Security and budget policy. Either a path to a policy file (relative to the config file, for example `policies/observational.yaml`) or an inline mapping with the fields below. |
| `default_model` | no | `null` | Key of an entry in `models`, used when an agent does not name a model. If set, it must exist in `models`, otherwise the load fails. |
| `models` | no | `{}` | Model catalog: map of `model_ref` to a model entry. Architectures and manifests refer to these keys. |
| `store` | no | see below | Local paths used by CAS. |
| `upstream_paths` | no | `{}` | Map of name (`cao`, `aap`) to a local clone path, used only by the integration audit (`cas doctor`). CAS never modifies these projects. |
| `cao` | real runtime only | `null` | Non-secret CAO settings. Required with `--runtime real`. |

### `policy` (file or inline)

| Field | Default | Meaning |
|---|---|---|
| `name` | required | Label of the policy. |
| `mode` | `strict` | `strict` refuses to run unless the backend can enforce the limits listed in `required_capabilities`. `observational` runs without that guarantee and only records. With the current CAO audit (G0 = PARTIAL), `strict` blocks the plan. |
| `required_capabilities` | `[]` | Backend capabilities that must be verified in strict mode (`enforced_token_limit`, `enforced_tool_policy` in `strict.yaml`). |
| `allowed_tools` | `[]` | Tools agents may use. Empty means none are granted. |
| `max_total_tokens` | required, > 0 | Token ceiling for the whole run, used for the budget and the plan. |
| `max_parallel_agents` | `1` | Maximum number of agents running at the same time. Must be > 0. |
| `forbid_network` | `true` | Agents may not use the network. |

Shipped policies: `config/policies/strict.yaml` and `config/policies/observational.yaml` (both
100000 tokens, 4 parallel agents, network forbidden).

### `models.<model_ref>`

| Field | Required | Meaning |
|---|---|---|
| `backend` | yes | Backend that serves the model (`mock` in the examples, `cao` or `aap`). |
| `name` | yes | Model name sent to the backend. With CAO the model is requested at launch and CAO reports whether it was honored. |
| `parameters` | no | Free-form mapping, for example `temperature`. Sampling parameters are not settable through CAO. |

### `store`

All paths are relative to the working directory unless absolute.

| Field | Default | Meaning |
|---|---|---|
| `runs_dir` | `runs` | Plans, artifacts, reports and exports. Git-ignored. |
| `db_path` | `runs/cas.sqlite` | SQLite store (WAL mode). |
| `architectures_dir` | packaged `data/architectures` | A0 to A8 manifests. `cas init` also copies them to `architectures/`, and its example config points there. |
| `skills_dir` | packaged `data/skills` | `SKILL.md` folders. `cas init` also copies them to `skills/`, and its example config points there. |
| `schemas_dir` | packaged `data/schemas` | JSON schemas used for validation. `cas init` also copies them to `schemas/`, and its example config points there. |
| `tasks_dir` | packaged `data/tasks` | Task wording templates (`.txt`). `cas init` also copies them to `tasks/`, and its example config points there. See [Task texts](#task-texts-tasks). |
| `hidden_tests_dir` | `~/.cas/hidden_tests` | Hidden tests. Keep it outside `runs_dir`, outside Git and never mounted in agent volumes. |
| `retention_days` | `null` | Age in days after which `cas experiment cleanup --apply` deletes artifacts of finished experiments. Must be > 0. `null` keeps everything. |

### `cao` (real runtime)

The CAO base URL and token are not config keys. Set `CAO_BASE_URL` (required) and `CAO_API_TOKEN`
(optional) in the environment.

| Field | Required | Default | Meaning |
|---|---|---|---|
| `provider` | yes | none | Provider name known to CAO. |
| `profiles` | yes, at least one | none | Map of CAS skill name to the profile already installed in CAO. Every skill used by your architectures needs an entry, otherwise the launch is refused. CAS does not install profiles. |
| `working_directory` | no | `null` | Working directory for agent sessions. |
| `poll_interval_s` | no | `1.0` | Seconds between polls of CAO for session output. Must be > 0. |
| `request_timeout_s` | no | `30.0` | Timeout in seconds for each HTTP request to CAO. Must be > 0. |

## Task texts (`tasks/`)

The wording of benchmark tasks lives in plain UTF-8 `.txt` files, not in Python. The packaged
defaults are in `src/cli_agentic_society/data/tasks/`; `cas init` copies them to `<workspace>/tasks/`.
Edit the workspace copy to change what agents are asked. Each file holds one paragraph; one
trailing newline is removed. Use `{name}` for a placeholder, and `{{` and `}}` for literal braces.
Every placeholder listed for a file is required, and no other name is allowed. Attribute access,
indexing, format specs and unbalanced braces are rejected.

| File | Placeholders | Used for |
|---|---|---|
| `logic.txt` | `expression` | logic, all difficulties |
| `logic_modulo_note.txt` | none | logic difficulty 3, appended after one space |
| `python_multiples.txt` | `k` | python `multiples` |
| `python_digit.txt` | `d` | python `digit` |
| `python_clamp.txt` | `lo`, `hi` | python `clamp` |
| `python_affine.txt` | `s`, `m`, `c`, `mod` | python `affine` |
| `python_bugfix_prefix.txt` | none | python `bugfix`, prepended followed by one space |
| `planning.txt` | `workers` | planning |
| `cloud.txt` | `fault_types`, `remediations` | cloud |

Placeholders carry public values only. Hidden answers, tests and reference code are never
available, and task ids, structure keys and hidden parts do not depend on the wording. With the
packaged files unchanged, generated tasks and their `public_hash` are identical to earlier versions.
The `Solve the following task. TASK: ...` wrapper of the CAO runtime is not editable.

`cas benchmark build` reads the directory from `--tasks-dir`, else from the `store.tasks_dir` of
`--config`, else `./tasks` if it exists, else the packaged files. It records `task_templates_hash`
in the manifest. A missing file, empty file or bad placeholder stops the build with exit code 2 and
names the file.

**Drift check.** Before a run, `cas experiment` rebuilds each task from `store.tasks_dir` and
compares its `public_hash` with the manifest, also for older manifests without
`task_templates_hash`. If you edit the texts after building the manifest, the run stops before
starting, with exit code 2 and the first differing task id. Rebuild the manifest with
`cas benchmark build` to use the new wording, or restore the old text.

## Commands

| Command | Purpose |
|---|---|
| `cas web [--host 127.0.0.1] [--port 8765] [--runtime mock\|real] [--allow-remote] [--open\|--no-open] [--background\|-d] [--stop]` | Start the local web UI; prints a URL with a per-start token (`#token=...`); non-loopback host needs `--allow-remote` |
| `cas doctor [--runtime mock\|real]` | Config, audit gate, backend selection, skills, architectures |
| `cas skills list \| sync` | List or sync skills |
| `cas skills show <name>` | Show one skill |
| `cas architectures validate \| show` | Validate or show manifests |
| `cas architectures list` | List the packaged architectures |
| `cas benchmark build [--tasks-dir <dir>] [--config <file>]` | Generate the public task manifest from the task texts; prints the directory used |
| `cas experiment plan <manifest>` | Build the immutable plan and hash; executes nothing |
| `cas experiment launch <manifest> [--config <file>] [--runtime mock\|real]` | Guided interactive run: checks, plan review, approval by plan hash, post-run actions |
| `cas experiment run <manifest>` | Run the plan (`--runtime real --confirm --plan-hash ...` for real) |
| `cas experiment list` | List stored experiments |
| `cas experiment show <id>` | Show one stored experiment |
| `cas experiment status \| report \| export <id>` | Read stored results |
| `cas experiment cancel <id>` or `--emergency` | Stop and release sessions and reserved budget |
| `cas experiment resume <id> --manifest <file>` | Reconcile sessions, then continue |
| `cas experiment cleanup [--apply]` | Delete artifacts older than `store.retention_days` |
| `cas search status <id>` | Candidate counts by method and status |

**Output.** In a terminal, `cas` prints colors and bordered tables. When output is piped or
redirected it prints plain tab-separated text, so scripts keep working. `NO_COLOR=1` or
`TERM=dumb` forces plain output. `CAS_FORCE_COLOR=1` forces the rich output (for screenshots
and tests).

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

Packaged data lives in `src/cli_agentic_society/data/{skills,architectures,schemas,benchmarks,experiments,config}`
and `data/integration-audit.yaml`. Architectures are YAML files (packaged default, or the
`architectures/` copy made by `cas init`; skills and schemas likewise), validated against the skill registry and the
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
- A prompt may not exceed 8000 URL-encoded characters (the message travels in the query string).
  This is a CAS limit, not a measured CAO limit; larger prompts are refused, not truncated.
- Earlier real runs scored 0% because the task was never sent; task delivery is now implemented
  but has not been exercised against a live CAO.
- Cost is reported as unknown: no price table is configured.
- CAO cannot enforce per-run token limits or tool policy, so strict budgets cannot be guaranteed on
  real runs. Mock mode enforces them.
- Mock results are fictitious and say nothing about real agent performance.
- Only the 3-task smoke was executed; the CAS pilot, calibration and ablation manifests were not.
- Integration facts about CAO and AAP come from static inspection of local clones (see
  `docs/integration-audit.md`); runtime behavior was not exercised.

## Develop

Run from the repository root, which then acts as the workspace (its `experiments/`, `config/` and
`runs/` are used).

```bash
uv sync --extra dev
uv run ruff check . && uv run mypy src
uv run pytest -m "not integration"      # unit, contract, integration (offline) and e2e tests
CAS_REAL_TESTS=1 uv run pytest -m integration   # opt-in, real backend, may spend money
```

CI (`.github/workflows/ci.yml`) runs ruff, mypy and the mock-only tests on Python 3.11 and 3.12.

## Rules

- No secrets, tokens, heavy models, `runs/`, upstream clones or hidden tests in Git.
- Do not create or push a remote, or modify upstream projects, without operator authorization.

See `SPECIFICATION.md` for the source specification and `AGENTS.md` for contributor rules.
