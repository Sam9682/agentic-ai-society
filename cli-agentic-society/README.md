# cli-agentic-society (CAS)

CLI laboratory that compares organizations of agents (single agent, revision, ensemble, pipeline,
hierarchy, swarm, blackboard, market, recursive) under equal budgets. CAS decides which graph to
run; CAO orchestrates agent sessions; AAP provides platform services. CAS owns architecture
search, the experimental protocol, cognitive policies, instrumentation and reporting.

Status: project skeleton. The mock runtime, registries, engine and CLI are built task by task
(see `.kiro/specs/cli-agentic-society/tasks.md` in the parent repository).

## Install

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.lock      # pinned versions
pip install -e . --no-deps
cas --help
```

Mock mode needs no network and no API keys. Real mode is selected only with `--runtime real`
plus a config file, and spending requires `--confirm`.

## Develop

```bash
pytest
ruff check . && mypy src
```

## Rules

- No secrets, tokens, heavy models, `runs/`, upstream clones or hidden tests in Git.
- Copy `.env.example` to `.env` for real runs only.
- Do not create or push a remote, or modify upstream projects, without operator authorization.

See `SPECIFICATION.md` for the source specification and `AGENTS.md` for contributor rules.
