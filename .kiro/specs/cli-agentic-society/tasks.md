# Implementation Plan: cli-agentic-society

## Overview

Implementation language: Python 3.11+. The plan builds the offline mock core first (registry, storage, budget, runtime protocol, runner, policies, evaluator, search, statistics), then the real CAO/AAP adapters according to the audit, then the CLI, reports, CI and acceptance report. Property tests use Hypothesis with at least 100 examples and are marked optional. No task launches real agents or spends budget; real-backend tests are opt-in.

## Tasks

- [x] 1. Project scaffold
  - [x] 1.1 Create the `cli-agentic-society` project skeleton
    - Create `pyproject.toml` (Python 3.11+, Pydantic, PyYAML, Typer, pytest, Hypothesis, ruff, mypy), locked dependencies, `.gitignore` (runs/, upstream clones, caches, real .env, hidden tests), `.env.example`, `README.md`, `AGENTS.md`, `SPECIFICATION.md` and the package layout under `src/cli_agentic_society/`
    - Do not overwrite any existing project
    - _Requirements: 2.1, 2.2, 2.3, 2.5, 2.6, 2.7_
  - [x] 1.2 Add configuration loading and shared enums
    - Implement `config.py` (YAML via `safe_load`, explicit runtime mode, policy, model catalog, store paths), `ExitCode` enum (0, 2, 3, 4, 5, 6) and shared ID/time utilities (opaque IDs, UTC ISO 8601)
    - Ship `config/local.example.yaml` and `config/policies/strict.yaml` without secrets or private URLs
    - _Requirements: 2.2, 14.6_

- [ ] 2. Integration audit (Gate G0)
  - [x] 2.1 Perform the audit of CAO and AAP and write `docs/integration-audit.md`
    - Inspect local clones (configurable sibling paths) before any remote copy; record commit SHA, tags, licences, and per-capability status (verified, partial, unavailable) with file path, validation command and strategy
    - Cover launch/cancel, result retrieval, skills, communication, model parameters, telemetry, AAP governance, persistence and dependencies; document deviations; no secrets
    - If access is impossible, record G0 as BLOCKED with the reason and continue with mock-only work
    - _Requirements: 1.1, 1.2, 1.3, 1.4, 1.5, 1.6, 1.7, 1.8_
  - [~] 2.2 Implement backend selection and capability gating
    - Implement `select_backend(config, audit)`: AAP launch path if verified, otherwise CAO with verified AAP services only; no implicit mock fallback; refuse in strict mode when required capabilities are not verified
    - _Requirements: 1.9, 1.10, 5.2, 5.3, 9.6_

- [ ] 3. Domain models and architecture registry
  - [x] 3.1 Implement Pydantic domain models and JSON Schemas
    - Models: Architecture, Limits, nodes/edges, SkillSpec, AgentRequest, AgentHandle, AgentResult, AgentMessage, Usage, CASEvent, PheromoneTrail, RunPlan; export schemas to `schemas/` with `schema_version: 1`
    - _Requirements: 3.1, 5.4, 5.6, 5.9, 6.1, 8.1, 11.1, 11.2_
  - [x] 3.2 Implement the loader and canonical SHA256 hash
    - Load YAML/JSON, canonical JSON serialization, lineage fields (parents, mutation, seed, generation, skill and policy versions)
    - _Requirements: 3.1, 3.2, 3.10_
  - [x] 3.3 Implement the restricted condition AST
    - Parser and evaluator for allowed operators and typed fields only; no `eval`, `exec` or shell; allowlisted function registry for deterministic, memory and router nodes
    - _Requirements: 3.3, 3.4, 3.5_
  - [~] 3.4 Implement architecture validation
    - Unique ids, edge endpoints, reachability, known role/skill/version, positive budgets, bounded cycles with iteration counter, depth limit, message types, tool-policy compatibility, limits not above experiment limits, model/skill/tool reference resolution
    - _Requirements: 3.6, 3.7, 3.8, 3.9_
  - [ ]* 3.5 Write property test for architecture round trip
    - **Property 1: Architecture round trip**
    - **Validates: Requirements 3.1**
  - [ ]* 3.6 Write property test for canonical hash invariance
    - **Property 2: Canonical hash invariance**
    - **Validates: Requirements 3.2**
  - [ ]* 3.7 Write property test for validator rejection of invalid graphs
    - **Property 3: Validator rejects invalid graphs**
    - **Validates: Requirements 3.6, 3.7, 3.8**
  - [ ]* 3.8 Write property test for the condition AST grammar
    - **Property 4: Condition AST accepts only the allowed grammar**
    - **Validates: Requirements 3.4, 3.5**

- [ ] 4. Skill catalogue
  - [~] 4.1 Write the eight `SKILL.md` files and the SkillRegistry
    - planner, solver, critic, verifier, aggregator, explorer, pheromone, meta-designer; compute content hash and store version, roles, I/O schemas, permissions, source commit
    - _Requirements: 4.1, 4.2_
  - [~] 4.2 Implement skill compilation to the CAO format
    - Compile to the format discovered in the audit into a dedicated run directory with collision-free names; `cas skills sync --dry-run` lists planned changes without installing; no global installation
    - Runtime tool-policy enforcement is delegated to the adapter, not to skill text
    - _Requirements: 4.3, 4.4, 4.5, 4.6_

- [ ] 5. Storage and telemetry
  - [x] 5.1 Implement SQLite store, migrations and the single logical writer
    - Numbered SQL migrations for all tables, `intent_journal`, `schema_migrations`, unique key on (experiment, architecture_hash, task_id, seed, replicate), indexes, append-only JSONL events, separate secure directory for hidden tests
    - _Requirements: 11.8, 11.9, 11.10_
  - [x] 5.2 Implement the TelemetryCollector
    - Normalize events, assign source and `usage_provenance`, null-with-reason usage, deduplicate on stable identifiers, never fabricate events, minimum event type set
    - _Requirements: 11.1, 11.2, 11.3, 11.4, 11.5, 11.6_
  - [x] 5.3 Implement log and event redaction
    - Key-name and pattern rules plus injected secret values; store redacted raw errors; never store private chain-of-thought
    - _Requirements: 10.4, 11.7_
  - [~] 5.4 Implement JSONL, CSV, manifest.json and lineage.json export, plus optional AAP export
    - AAP export only when the audit marks it verified, with the same deduplication keys
    - _Requirements: 11.11, 11.12_
  - [ ]* 5.5 Write property test for event normalization and usage honesty
    - **Property 21: Event normalization and usage honesty**
    - **Validates: Requirements 11.1, 11.2**
  - [ ]* 5.6 Write property test for event deduplication
    - **Property 22: Event ingestion deduplicates**
    - **Validates: Requirements 11.3**
  - [ ]* 5.7 Write property test for export round trip
    - **Property 23: Export round trip**
    - **Validates: Requirements 11.12**
  - [ ]* 5.8 Write property test for redaction
    - **Property 19: Redaction removes secrets**
    - **Validates: Requirements 10.4, 11.7**

- [x] 6. Budget controller
  - [x] 6.1 Implement the BudgetController and ledger
    - Atomic reservation in a `BEGIN IMMEDIATE` transaction, idempotent reconcile on request_id, separate dimensions without nested summing, task and search scopes, refusal on exhaustion, concurrency limit
    - Strict mode refuses unverifiable limits; observational mode labels results
    - _Requirements: 9.1, 9.2, 9.3, 9.4, 9.6, 9.7, 9.8, 9.9_
  - [ ]* 6.2 Write property test for non-over-committing reservations
    - **Property 16: Budget reservations never over-commit**
    - **Validates: Requirements 9.1, 9.4**
  - [ ]* 6.3 Write property test for idempotent non-nested accounting
    - **Property 17: Usage accounting is idempotent and non-nested**
    - **Validates: Requirements 9.2, 9.3, 11.3**
  - [ ]* 6.4 Write property test for independent budget scopes
    - **Property 18: Search budget scopes are independent**
    - **Validates: Requirements 9.8, 9.9**

- [ ] 7. Runtime protocol, mock runtime and lifecycle
  - [-] 7.1 Define the RuntimeAdapter protocol and Capabilities
    - Operations preflight, prepare_skill, launch, send, wait, cancel, reconcile, events; verified capability flags; model and parameter recording with non-determinism note
    - _Requirements: 5.1, 5.2, 5.9, 5.11_
  - [~] 7.2 Implement the MockRuntime
    - Deterministic scripted agents with fictitious usage clearly labeled, configurable failures, timeouts, crashes and missing usage; selected only explicitly
    - _Requirements: 5.2, 5.3, 5.10_
  - [-] 7.3 Implement state machines, intent journal and session mapping
    - Atomic agent and experiment transitions with events; journal intent before launch; `cas_agent_id -> external_session_id` in `integration_sessions`; cleanup in `finally`
    - _Requirements: 1.11, 5.4, 5.5, 5.7, 5.8, 5.10_
  - [ ]* 7.4 Write property test for legal lifecycle transitions
    - **Property 5: Lifecycle transitions are legal**
    - **Validates: Requirements 5.7, 5.8**
  - [ ]* 7.5 Write property test for single launch and journal-before-launch
    - **Property 6: Single launch per attempt and journal before launch**
    - **Validates: Requirements 5.4, 5.5, 14.8**
  - [ ]* 7.6 Write property test for session mapping and cleanup
    - **Property 7: Session mapping uniqueness and cleanup**
    - **Validates: Requirements 1.11, 5.10**

- [~] 8. Checkpoint - Core foundation
  - Ensure all tests pass, ask the user if questions arise.

- [ ] 9. Mailbox and graph runner
  - [~] 9.1 Implement the controlled Mailbox
    - Validate sender identity, run, edge, sequence, size and hash; reject off-topology messages and oversize messages without truncation; emit message.rejected and policy.violation events; CAS mailbox used when direct CAO messaging cannot be constrained
    - _Requirements: 6.1, 6.2, 6.3, 6.4, 10.8_
  - [~] 9.2 Implement the CognitiveGraphRunner and scheduler
    - Bounded parallelism with semaphore, step and node counters, activation order, decision traced before application, budget reservation before launch, timeout and overrun cancellation, `PublicTaskView` whitelist without hidden data
    - _Requirements: 7.1, 7.2, 7.7, 7.8, 7.9, 9.5_
  - [~] 9.3 Write A0 to A3 architecture manifests
    - `a0_single`, `a1_single_revision`, `a2_ensemble`, `a3_pipeline` in `architectures/`, validated by the registry
    - _Requirements: 3.11, 7.3_
  - [ ]* 9.4 Write property test for off-topology and oversize messages
    - **Property 8: Off-topology messages are rejected unaltered**
    - **Validates: Requirements 6.2, 6.3, 10.8**
  - [ ]* 9.5 Write property test for parallelism and structural bounds
    - **Property 9: Parallelism and structural bounds**
    - **Validates: Requirements 7.1, 7.4**
  - [ ]* 9.6 Write property test for decisions traced before application
    - **Property 10: Decisions are traced before application**
    - **Validates: Requirements 7.2**

- [ ] 10. Coordination policies A4 to A8
  - [~] 10.1 Implement A4 hierarchy
    - Supervisor subtask plan, bounded specialist catalogue, manifest `a4_hierarchy.yaml`
    - _Requirements: 3.11, 7.3_
  - [~] 10.2 Implement A5 stigmergy and pheromones
    - Strength update, weighted allocation with per-trail cap and bounded exploration, uniform fallback with report, public-signal-only rewards, trail events, ablations (uniform, no evaporation, no shared memory), manifest `a5_swarm.yaml`
    - _Requirements: 3.11, 8.1, 8.2, 8.3, 8.4, 8.5, 8.6, 8.7, 8.8_
  - [~] 10.3 Implement A6 blackboard and MemoryStore
    - Typed items with TTL, provenance, public score, traced reads, deterministic relevance, isolation between tasks and architectures, manifest `a6_blackboard.yaml`
    - _Requirements: 3.11, 7.5, 7.7_
  - [~] 10.4 Implement A7 market
    - Structured bids, bounded audited allocation of fictitious credits, manifest `a7_market.yaml`
    - _Requirements: 3.11, 7.6_
  - [~] 10.5 Implement A8 recursive decomposition
    - Global node counter, depth and width bounds, result recomposition, manifest `a8_recursive.yaml`
    - _Requirements: 3.11, 7.4_
  - [ ]* 10.6 Write property test for blackboard TTL and read tracing
    - **Property 11: Blackboard TTL and read tracing**
    - **Validates: Requirements 7.5**
  - [ ]* 10.7 Write property test for market allocation bounds
    - **Property 12: Market allocation never exceeds the pool**
    - **Validates: Requirements 7.6**
  - [ ]* 10.8 Write property test for memory isolation and hidden-data non-leakage
    - **Property 13: Memory isolation and hidden-data non-leakage**
    - **Validates: Requirements 7.7, 7.8, 12.8**
  - [ ]* 10.9 Write property test for the pheromone update formula
    - **Property 14: Pheromone update formula and bounds**
    - **Validates: Requirements 8.2**
  - [ ]* 10.10 Write property test for pheromone allocation conservation
    - **Property 15: Pheromone allocation conserves credits and ignores hidden signals**
    - **Validates: Requirements 8.3, 8.4, 8.5**
  - [~] 10.11 Write one behavior test per family A0 to A8
    - Behavior tests on the mock runtime for each family, plus rejection of invalid graphs and unbounded cycles
    - _Requirements: 7.3, 17.4_

- [ ] 11. Benchmarks and evaluator
  - [~] 11.1 Implement task generators with versioned seeds
    - Logic/mathematics, Python function or bug fix, constrained planning, and the synthetic cloud-diagnosis extension; structural deduplication; manifests in `benchmarks/manifests/`
    - _Requirements: 12.1, 12.2, 12.3_
  - [~] 11.2 Implement splits and the FreezeGate
    - Deterministic disjoint search, validation and test splits; block test evaluation until `freeze.json` exists; selection uses validation only
    - _Requirements: 12.2, 12.3, 12.9, 12.10_
  - [~] 11.3 Implement the independent Evaluator
    - Deterministic domain scorers, subprocess sandbox for Python code (no secrets, no network, CPU/memory/time/process limits), hidden tests loaded from the secure directory, planning feasibility before objective, optional labeled LLM judge for secondary metrics only
    - _Requirements: 12.4, 12.5, 12.6, 12.7, 12.8_
  - [ ]* 11.4 Write property test for split reproducibility and disjointness
    - **Property 24: Split reproducibility and disjointness**
    - **Validates: Requirements 12.2, 12.3**
  - [ ]* 11.5 Write property test for evaluator determinism
    - **Property 25: Evaluator determinism**
    - **Validates: Requirements 12.5**

- [ ] 12. Statistics and KPIs
  - [~] 12.1 Implement the paired bootstrap and gain classification
    - Per-task grouping of replicates and seeds, optional stratification, percentile interval, `classify_gain` returning robust, exploratory or inconclusive
    - _Requirements: 16.1, 16.2, 16.3, 16.4_
  - [~] 12.2 Implement KPI functions
    - Success over expected tasks, cost per success (null with zero successes), latency percentiles including timeouts, measurement coverage, no summing across currencies
    - _Requirements: 15.2, 15.3, 15.4_
  - [ ]* 12.3 Write property test for KPI formulas
    - **Property 32: KPI formulas**
    - **Validates: Requirements 15.2, 15.3, 15.4**
  - [ ]* 12.4 Write property test for paired bootstrap behavior
    - **Property 33: Paired bootstrap behavior**
    - **Validates: Requirements 16.2**
  - [ ]* 12.5 Write property test for gain classification
    - **Property 34: Gain classification**
    - **Validates: Requirements 16.3, 16.4**

- [ ] 13. Search engine
  - [~] 13.1 Implement mutation operators and deterministic repair
    - Add/remove node and edge, change role, change policy, redistribute credits, change threshold or depth; repair by documented rules or reject
    - _Requirements: 13.1, 13.3, 13.4_
  - [~] 13.2 Implement random and evolutionary search
    - Shared global ceiling, seeded RNG, hash deduplication, rejection logging, proposal cap, lineage recording, search cost accounting
    - _Requirements: 13.2, 13.5, 13.6, 13.10, 13.11_
  - [~] 13.3 Implement ranking, Pareto archive and shortlist and final selection rules
    - Ordering by success, mean cost, p95, simplicity, hash; exclude violations and incompatible measurements; write rules to `freeze.json` before test access
    - _Requirements: 13.7, 13.8, 13.9, 13.11_
  - [~] 13.4 Implement the meta-designer JSON Patch validator
    - Allow only restricted paths, deny protected paths and limit increases, re-validate the patched Architecture, separate budget, no hidden-solution access
    - _Requirements: 10.7, 13.12_
  - [ ]* 13.5 Write property test for protected-state patches
    - **Property 20: Meta-agent patches cannot touch protected state**
    - **Validates: Requirements 10.7, 13.12**
  - [ ]* 13.6 Write property test for test-split isolation in search
    - **Property 26: Test split not used in search or selection**
    - **Validates: Requirements 12.10, 13.9**
  - [ ]* 13.7 Write property test for valid and unique candidates
    - **Property 27: Candidates are valid and unique**
    - **Validates: Requirements 13.1, 13.4, 13.5, 13.6**
  - [ ]* 13.8 Write property test for mutation validity
    - **Property 28: Mutation output is valid or rejected**
    - **Validates: Requirements 3.8, 13.3**
  - [ ]* 13.9 Write property test for shared ceilings and reproducible lineage
    - **Property 29: Search methods share ceilings and are reproducible**
    - **Validates: Requirements 13.2, 13.10, 3.10**
  - [ ]* 13.10 Write property test for ranking and Pareto archive
    - **Property 30: Ranking order and Pareto archive**
    - **Validates: Requirements 13.7, 13.8, 13.9**

- [ ] 14. Real adapters (scoped to the audit)
  - [~] 14.1 Implement CaoRuntime for verified capabilities only
    - Launch, wait via the reliable result channel, cancel, reconcile, events and usage mapping according to `docs/integration-audit.md`; unverified capabilities raise explicit refusals; no endpoint is assumed
    - _Requirements: 1.6, 1.10, 5.1, 5.6, 5.9_
  - [~] 14.2 Implement AapRuntime for verified capabilities only
    - AAP launch path when verified, governance and telemetry services, same session id followed through; no second CAO session
    - _Requirements: 1.6, 1.9, 5.1, 10.1, 10.2_
  - [~] 14.3 Add contract tests from redacted real fixtures
    - Launch, message, result, cancel and missing usage fixtures taken from audited schemas
    - _Requirements: 5.6, 5.9, 17.1_
  - [~] 14.4 Add opt-in integration tests (`CAS_REAL_TESTS=1`)
    - Two roles with versioned skills, result retrieval, session termination, connection error, timeout, cleanup and permissions; mark AC03 BLOCKED if upstream is inaccessible
    - _Requirements: 17.3, 17.7_

- [~] 15. Checkpoint - Engine, search and adapters
  - Ensure all tests pass, ask the user if questions arise.

- [ ] 16. CLI and experiment manager
  - [~] 16.1 Implement the `cas` CLI
    - Subcommands doctor, skills list/sync, architectures validate/show, benchmark build, experiment plan/run/status/cancel/resume/report/export, search status; exit codes via `ExitCode`; no real mode on import, install or tests
    - _Requirements: 14.1, 14.5, 14.6_
  - [~] 16.2 Implement `plan` and the immutable Run_Plan
    - List versions, tasks, maximum sessions, token ceiling, costs when known, missing capabilities, isolation and artifact folder; hash the plan; compute the pilot plan (5,175 runs, 41.4M tokens) without executing; provide smoke, cas_pilot and ablations manifests, the 3-task smoke and the 30-task calibration batch
    - _Requirements: 14.2, 14.10, 14.11_
  - [~] 16.3 Implement `run` with `--confirm` and the ExperimentManager
    - Verify plan hash and authorize only the approved ceiling; refuse real mode without `--confirm`; separate execution status from scientific score; rerun from immutable manifest recording versions and randomness; compare architectures on identical tasks and seeds; evaluate the final test once after freezing
    - _Requirements: 14.3, 14.4, 14.7, 14.9, 16.1, 16.5, 16.6, 16.7_
  - [~] 16.4 Implement `cancel`, `status` and `resume`
    - Reconcile existing external sessions, adopt or cancel, never launch duplicates silently, reach a terminal state with resources released, emergency stop and retention
    - _Requirements: 10.9, 14.8_
  - [ ]* 16.5 Write property test for mock rerun determinism
    - **Property 31: Mock rerun determinism**
    - **Validates: Requirements 14.9**
  - [~] 16.6 Write CLI example tests for exit codes and refusal paths
    - Exit codes 0/2/3/4/5/6, missing `--confirm`, strict-mode refusal, no silent mock fallback, low-score completed experiment returns 0
    - _Requirements: 5.3, 9.6, 14.4, 14.6, 14.7_

- [ ] 17. Reports
  - [~] 17.1 Implement the ReportBuilder
    - JSON and CSV outputs plus data model for all KPIs: performance with IC95, costs and missing share, agent activity, communication graph, Gantt, Pareto, latency, swarm evolution, search lineage and rejections, governance and AAP sync
    - _Requirements: 15.1, 15.2, 15.3, 15.5, 15.6, 15.7, 15.8_
  - [~] 17.2 Implement the static self-contained HTML dashboard
    - Filters by experiment, family, domain, model and status; visible fictitious-data banner for mock; no external requests
    - _Requirements: 15.1, 15.9, 15.10_

- [ ] 18. CI, documentation and acceptance
  - [~] 18.1 Add the CI workflow
    - Mock-only pytest, ruff and mypy; no network, no spending; real tests opt-in
    - _Requirements: 17.2, 17.3, 17.9_
  - [~] 18.2 Write README and docs
    - Verified install and run commands, architecture, operations (cleanup, error recovery), limits and exact status; do not claim the pilot was executed
    - _Requirements: 2.4, 17.6, 17.8_
  - [~] 18.3 Write end-to-end mock tests
    - 3-task smoke from a clean clone without network, A0 vs A3 comparison, mutation and export, fictitious data labeled
    - _Requirements: 2.4, 17.1, 17.4_
  - [~] 18.4 Write `docs/acceptance-report.md`
    - PASS, FAIL or BLOCKED for AC01 to AC14 with commands and relevant outputs and no secrets; mark criteria BLOCKED when upstream access is missing
    - _Requirements: 17.5, 17.7_

- [~] 19. Final checkpoint
  - Ensure all tests pass, ask the user if questions arise.

## Notes

- Tasks marked `*` are optional property tests and can be skipped for a faster MVP; each maps to exactly one design property.
- Priority is A0 and A3 with real agents before complex variants; the mock core tests logic at no cost.
- Never run the real pilot from CI or installation; the operator approves the budget through `plan` and `--confirm`.
- Upstream CAO and AAP are never modified by these tasks.

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1.1"] },
    { "id": 1, "tasks": ["1.2", "2.1"] },
    { "id": 2, "tasks": ["3.1", "5.1"] },
    { "id": 3, "tasks": ["3.2", "3.3", "5.2", "5.3", "6.1", "7.1", "7.3"] },
    { "id": 4, "tasks": ["2.2", "3.4", "4.1", "5.4", "5.8", "6.2", "6.3", "6.4", "7.2", "7.4"] },
    { "id": 5, "tasks": ["3.5", "3.6", "3.7", "3.8", "4.2", "5.5", "5.6", "5.7", "7.5", "7.6"] },
    { "id": 6, "tasks": ["8"] },
    { "id": 7, "tasks": ["9.1", "11.1", "12.1", "12.2", "13.4", "14.1", "14.2"] },
    { "id": 8, "tasks": ["9.2", "9.4", "11.2", "11.3", "12.3", "12.4", "12.5", "13.5", "14.3"] },
    { "id": 9, "tasks": ["9.3", "9.5", "9.6", "10.1", "10.2", "10.3", "10.4", "10.5", "11.4", "11.5", "13.1", "13.3", "14.4"] },
    { "id": 10, "tasks": ["10.6", "10.7", "10.8", "10.9", "10.10", "10.11", "13.2", "13.8", "13.10"] },
    { "id": 11, "tasks": ["13.6", "13.7", "13.9"] },
    { "id": 12, "tasks": ["15"] },
    { "id": 13, "tasks": ["16.1", "17.1"] },
    { "id": 14, "tasks": ["16.2", "17.2"] },
    { "id": 15, "tasks": ["16.3"] },
    { "id": 16, "tasks": ["16.4", "16.5", "16.6"] },
    { "id": 17, "tasks": ["18.1", "18.2", "18.3"] },
    { "id": 18, "tasks": ["18.4"] },
    { "id": 19, "tasks": ["19"] }
  ]
}
```
