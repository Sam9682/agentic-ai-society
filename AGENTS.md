# AGENTS.md

Rules for humans and coding agents working in this repository.

## Scope
- CAS implements architecture search, experimental protocol, cognitive policies, experiment
  instrumentation and reporting. Do not reimplement CAO/AAP features (launch, auth, permissions,
  LLM runtime, observability) that upstream already exposes.
- Do not modify upstream projects or create/push remotes without explicit operator authorization.
- Do not overwrite an existing project directory.

## Safety
- Never commit secrets, tokens, real `.env` files, `runs/`, upstream clones, caches or hidden tests.
- Hidden tests stay outside agent volumes. Never put them in prompts, messages or logs.
- No silent fallback to the mock runtime: `--runtime mock` is explicit.
- Real runs spend budget: require `--confirm` matching the hashed plan. Tests that need a real
  backend run only with `CAS_REAL_TESTS=1`.
- Parse YAML with `safe_load`. Never use `eval`/`exec` or a shell for conditions.

## Conventions
- Python 3.11+, Pydantic v2, Typer, asyncio. Layout: `src/cli_agentic_society/`.
- Pure functions for budget, pheromone, validation, mutation, Pareto, bootstrap and KPIs.
- Tests: pytest + Hypothesis (at least 100 examples per property) in
  `tests/{unit,contract,integration,e2e}`.
- Checks before commit: `uv run ruff check .`, `uv run mypy src`, `uv run pytest`.
- Usage fields are measured values with provenance, or null with a reason. Never present
  estimates as measurements.
- Web UI: backend in `src/cli_agentic_society/web/`, frontend source in `web/frontend/`, built assets
  committed in `web/static/` (`npm run build`). Call library code, never shell out to `cas`. Keep the
  token, Origin and plan-hash checks. Never expose secrets.
