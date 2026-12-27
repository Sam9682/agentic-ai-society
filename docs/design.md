# Design Document

## Overview

cli-agentic-society (CAS) is a Python 3.11+ package and CLI (`cas`) that runs experiments comparing organizations of agents. CAS decides which graph to run, CAO orchestrates agent sessions, and AAP provides platform services. CAS owns only architecture search, the experimental protocol, cognitive policies, experiment instrumentation and reporting.

Key decisions:

1. **Ports and adapters.** The engine depends only on the `RuntimeAdapter` protocol. `MockRuntime` is complete and deterministic. `CaoRuntime` and `AapRuntime` are implemented only for capabilities that the Integration Audit (G0) verifies. Missing capabilities cause an explicit refusal in strict mode, never a silent fallback.
2. **Single lifecycle owner.** One component owns each physical session. If AAP wraps CAO, CAS calls AAP and follows the same session id. The mapping `cas_agent_id -> external_session_id` is stored in `integration_sessions`.
3. **Intent journal before side effects.** Every launch writes an intent record before calling upstream. Resume reconciles uncertain sessions before any retry.
4. **Immutable plan and manifest.** `plan` produces a hashed Run_Plan. `run --confirm` authorizes only that plan.
5. **Measurement honesty.** Every usage field is a value with provenance or null with a reason. Estimates never appear as measurements.
6. **Pure core, impure edges.** Budget math, pheromones, validation, mutation, Pareto, bootstrap and KPI formulas are pure functions, which makes them property-testable.
7. **Storage.** SQLite (WAL, one logical writer task) for indexing and aggregates, JSONL append-only for events. Hidden tests live in a separate secure directory outside the agent volume.
8. **Language and libraries.** Python, Pydantic v2, PyYAML (`safe_load`), Typer, asyncio, pytest, Hypothesis, ruff, mypy.

## Architecture

```mermaid
flowchart TD
    CLI[cas CLI] --> EM[ExperimentManager]
    EM --> AR[ArchitectureRegistry]
    EM --> SR[SkillRegistry]
    EM --> SE[SearchEngine]
    EM --> GR[CognitiveGraphRunner]
    GR --> CP[CoordinationPolicies]
    GR --> BC[BudgetController]
    GR --> MS[MemoryStore]
    BC --> RA[RuntimeAdapter]
    RA --> MOCK[MockRuntime]
    RA --> CAO[CaoRuntime]
    RA --> AAP[AapRuntime]
    GR --> TC[TelemetryCollector]
    RA --> TC
    GR --> EV[Evaluator subprocess]
    EV --> TC
    TC --> ST[(Store: SQLite + JSONL)]
    ST --> SE
    ST --> RB[ReportBuilder]
    TC -. verified export .-> AAP
```

Run execution flow:

```mermaid
sequenceDiagram
    participant EM as ExperimentManager
    participant GR as GraphRunner
    participant BC as BudgetController
    participant RA as RuntimeAdapter
    participant TC as Telemetry
    participant EV as Evaluator
    EM->>GR: execute(run)
    GR->>TC: coordination.decision
    GR->>BC: reserve(node budget)
    BC-->>GR: reservation or refusal
    GR->>TC: launch intent journal
    GR->>RA: launch(AgentRequest)
    RA-->>TC: runtime events
    GR->>RA: wait(handle, timeout)
    RA-->>GR: AgentResult
    GR->>BC: reconcile(usage)
    GR->>EV: score(candidate output)
    EV-->>TC: evaluation.completed
```

Package layout follows the source specification (`src/cli_agentic_society/{domain,registry,runtime,engine,coordination,memory,telemetry,evaluator,search,reports,storage}`).

## Components and Interfaces

### Runtime adapter (Req 1, 4, 5, 6, 10)

```python
class RuntimeAdapter(Protocol):
    async def preflight(self, requirements: RunRequirements) -> Capabilities: ...
    async def prepare_skill(self, skill: SkillSpec) -> SkillHandle: ...
    async def launch(self, request: AgentRequest) -> AgentHandle: ...
    async def send(self, handle: AgentHandle, message: AgentMessage) -> None: ...
    async def wait(self, handle: AgentHandle, timeout_ms: int) -> AgentResult: ...
    async def cancel(self, handle: AgentHandle, reason: str) -> None: ...
    async def reconcile(self, handle: AgentHandle) -> ExternalState: ...
    def events(self, handle: AgentHandle) -> AsyncIterator[RuntimeEvent]: ...
```

- `Capabilities` lists verified flags: `enforced_token_limit`, `enforced_tool_policy`, `idempotent_launch`, `structured_result`, `cancel`, `usage_reporting`, `controlled_messaging`, `sandbox`. Strict mode requires the flags named by the policy.
- `select_backend(config, audit)` implements Req 1.9/1.10: AAP launch path if the audit marks it verified, otherwise CAO. There is no implicit mock selection; `--runtime mock` is explicit.
- The adapter enforces tool policy and topology. Skill text is never treated as policy.
- Messaging goes through a `Mailbox` that validates sender identity, run id, edge id, size and sequence. If direct CAO messaging cannot be constrained, that channel is disabled in experimental profiles.

### ArchitectureRegistry (Req 3)

- `load(path) -> Architecture` (Pydantic model, `schema_version: 1`).
- `canonical_hash(arch) -> "sha256:..."` over canonical JSON (sorted keys, no insignificant whitespace, UTF-8, normalized numbers).
- `validate(arch, catalog, experiment_limits) -> list[ValidationError]` checks uniqueness, edge endpoints, reachability, role/skill/version, positive budgets, bounded cycles (every cycle must contain an edge with an iteration counter cap), depth, message types, tool-policy compatibility and that limits do not exceed experiment limits.
- `ConditionAST`: nodes `Field(name: typed)`, `Literal`, `Cmp(op in {==,!=,<,<=,>,>=})`, `And`, `Or`, `Not`. A parser accepts only this grammar. Evaluation is a pure tree walk; there is no `eval`, `exec` or shell.
- Node kinds `deterministic`, `memory` and `router` resolve to an allowlisted function registry.

### SkillRegistry (Req 4)

- Reads `skills/*/SKILL.md` front matter, computes content hash, and stores version, compatible roles, I/O schemas, permissions and source commit.
- `compile(skill, cao_format) -> files` writes profiles into `runs/<exp>/<run>/profiles/` with names `cas-<exp8>-<skill>-<hash8>`. `--dry-run` returns the planned file list only.
- The CAO format comes from the audit, not from assumptions.

### CognitiveGraphRunner and scheduler (Req 7)

- Executes nodes by edge events with a bounded `asyncio.Semaphore(max_parallel_agents)`, step counter and node counter.
- Each node activation goes through: policy decision (traced) → `BudgetController.reserve` → intent journal → `launch` → `wait` → reconcile → route.
- `AgentRequest.public_context` is built from a whitelist `PublicTaskView`. The type has no field for hidden data, which makes hidden-data leakage structurally impossible and testable with canary strings.
- Agent state machine: `pending → reserved → launched → running → {completed, failed, timed_out, cancelled}`. Experiment state machine: `draft → validated → running → {completed, failed, cancelled, blocked}`. Transitions go through one function that checks a transition table and writes the state and event in one DB transaction.

### CoordinationPolicies (Req 7, 8)

Each policy implements `decide(state: PublicState) -> list[Decision]`. Decisions are validated by the BudgetController before application.

- A0–A3: fixed graphs executed by the runner (single, revision, ensemble with deterministic or agent aggregation, pipeline).
- A4: supervisor output is parsed into a `SubtaskPlan`; specialists must belong to a bounded catalogue.
- A5 `StigmergyPolicy`: pure functions
  - `update_strength(s, reward, rho, alpha, max_s) = clip((1-rho)*s + alpha*reward, 0, max_s)`
  - `allocate(remaining, weights, per_trail_cap, explore_share)` uses largest-remainder rounding on integer credits so the total never exceeds `remaining`; excess above the cap is redistributed among uncapped trails; leftover stays unallocated.
  - If no public reward exists, uniform allocation with a flagged `credits_allocated` event.
- A6 `BlackboardPolicy`: typed items with TTL, provenance, public score; deterministic relevance function; read events logged.
- A7 `MarketPolicy`: bids `(request, estimated_benefit, evidence)`; allocation by public marginal value with per-bid and total caps; fictitious credits only.
- A8 `RecursivePolicy`: global counters `executed_nodes`, `depth`, `width`; refusal when any bound is hit.

### BudgetController (Req 9)

- Ledger rows: `reservation_id, run_id, scope (task|search), dimension, reserved, consumed, released, request_id`.
- `reserve()` runs in a single SQLite `BEGIN IMMEDIATE` transaction and checks `sum(reserved - released) + new <= limit` per dimension (tokens, llm_calls, wall_ms, concurrency). Concurrent reservations serialize on that transaction.
- `reconcile(reservation_id, request_id, usage)` is idempotent on `request_id`.
- Dimensions are stored separately (`input`, `output`, `cached`, `reasoning`, tool calls, GPU-ms, cost real, cost estimated). `total_billable_tokens` is computed with documented rules, for example `cached` is a subset of `input` and is not added.
- Strict mode: `preflight` fails with exit code 4 if `enforced_token_limit` is not verified. Observational mode tags the experiment `comparability = "observational"` and reports carry that label.
- Search scope has its own ledger limit. When exhausted, reservations are refused and the stop policy cancels remaining sessions.

### TelemetryCollector (Req 11)

- `ingest(raw_event, source) -> CASEvent | None` normalizes, assigns provenance, and deduplicates using the key `(source, source_event_id)` or `(request_id, event_type)`. Duplicates return `None`.
- `Usage` is a model with each numeric field `Optional[int]`, a `missing_reason` per null field and a `usage_provenance` enum.
- Redaction runs before persistence on every text field using key-name and pattern rules plus the exact secret values injected into the process.
- Events are appended to `runs/<exp>/events.jsonl` and indexed by the single writer task into SQLite.
- AAP export is activated only when the audit marks it verified, uses the same deduplication keys and is a no-op otherwise.

### Evaluator (Req 12)

- Domain evaluators are pure functions `(task, output) -> Score` for logic and planning. The Python-code evaluator runs in a subprocess (container when available, otherwise `resource` limits plus empty env, no network namespace where supported) with CPU, memory, time and process limits and a minimal filesystem.
- Hidden tests are loaded by the evaluator process from the secure directory and never mounted in agent volumes.
- Planning: feasibility check first, then objective compared with a threshold frozen in the benchmark manifest.
- The split assigner is a pure function of `(dataset_version, seed, structural_hash)`. A `FreezeGate` refuses test-split evaluation until a `freeze.json` with the selected configurations exists.

### SearchEngine (Req 13)

- Genome is the Architecture model, so all operators produce or reject valid Architectures.
- Operators: `add_node`, `remove_node`, `add_edge`, `remove_edge`, `change_role`, `change_policy`, `redistribute_credits`, `change_threshold`. `repair()` applies deterministic documented fixes (for example drop dangling edges), otherwise rejects.
- `RandomSearch` and `EvolutionarySearch` share a `SearchBudget` and a `max_proposals` cap. All randomness comes from a `random.Random(seed)` passed explicitly.
- `pareto_update(archive, candidate)` keeps non-dominated points by (success↑, mean_cost↓, p95↓). Ranking uses the key `(-success, mean_cost, p95, n_nodes + n_edges, hash)`.
- Shortlist (3 per method) and final selection rules are written to `freeze.json` before any test access. Search cost is recorded in the search ledger and shown in reports.
- Meta-agent (optional): proposes an RFC 6902 JSON Patch. A validator allows only paths under `/nodes`, `/edges`, `/coordination` and denies `/limits` increases and protected paths. The patched Architecture must pass the normal validator.

### Statistics and KPIs (Req 15, 16)

- `paired_bootstrap(per_task_a, per_task_b, n_resamples, seed, confidence)` resamples tasks (replicates and seeds averaged per task first, optional stratification) and returns the mean difference with a percentile interval.
- `classify_gain(diff_ci, comparable, coverage, cost_ratio, thresholds)` returns `robust | exploratory | inconclusive`.
- KPI functions: `success_rate = successes / expected_tasks`, `cost_per_success` (null if zero successes), `latency_percentile` including timeouts at real duration, `coverage = observed_usage / expected_usage`. Currencies are never summed across different codes.

### CLI and ExperimentManager (Req 14)

- Typer app; exit codes 0/2/3/4/5/6 are defined in one `ExitCode` enum.
- `plan` computes sessions and ceilings from the manifest (for the pilot: 3,600 + 1,125 + 450 = 5,175 runs, 41.4M tokens) and writes `plan.json` with its SHA256. `run --runtime real` without `--confirm` exits with code 4 and prints the plan summary. `run --confirm` verifies that the plan hash matches the manifest.
- `resume` loads the journal, calls `reconcile` for every uncertain session, adopts or cancels it, and relaunches only attempts whose journal shows no launched session.
- Real mode is selected only by the `--runtime real` flag and a config file; no import-time side effects.

### ReportBuilder (Req 15)

- Generates a static self-contained HTML file (inline JSON, inline JS/SVG, no external requests), plus CSV and JSON. Mock experiments carry a visible "FICTITIOUS DATA" banner.

## Data Models

Core Pydantic models (all with `schema_version: int = 1`, JSON Schema exported to `schemas/`):

- `Architecture{id, version, family, description, model_ref, entrypoints, outputs, limits, memory, nodes[], edges[], coordination}`; `Limits{max_nodes, max_steps, max_revision_rounds, total_tokens, max_llm_calls, timeout_ms, max_parallel_agents}`.
- `SkillSpec{name, version, content_hash, roles, input_schema, output_schema, permissions, source_commit}`.
- `AgentRequest`, `AgentHandle{external_session_id, cas_agent_id}`, `AgentResult{status, output, artifact_refs, external_session_id, usage?, provenance, error?}`, `AgentMessage`.
- `Usage{input_tokens?, output_tokens?, cached_tokens?, reasoning_tokens?, cost?, currency?, usage_provenance, missing_reasons}`.
- `CASEvent` as in the source specification section 7.1.
- `PheromoneTrail{trail_id, parent_id, hypothesis_hash, evidence_refs, strength, last_epoch, status, allocated_credits}`.
- `RunPlan{plan_hash, manifest_hash, versions, tasks, max_sessions, token_ceiling, missing_capabilities, artifact_dir}`.

SQLite tables: `experiments, architecture_versions, skills, tasks, runs, agent_runs, messages, usage_records, events, evaluations, search_candidates, artifacts, budget_ledger, integration_sessions`, plus `intent_journal` and `schema_migrations`. Unique key on `runs(experiment_id, architecture_hash, task_id, seed, replicate)`. Indexes on timestamp, experiment_id, architecture_hash and agent_id. Migrations are numbered SQL files applied in order.

## Error Handling

| Situation | Behavior |
|---|---|
| Invalid config or manifest | Exit code 2, field-level messages |
| Preflight capability missing in strict mode | Exit code 3 with the missing capability named |
| Budget or security block, missing `--confirm` | Exit code 4 |
| Runtime error (upstream failure, connection) | Exit code 5; session reconciled and cancelled |
| Interruption (SIGINT, emergency stop) | Cancel sessions, flush journal, exit code 6 |
| Timeout or budget overrun in a run | Cancel agent, mark `timed_out`, release reservation, continue experiment |
| Upstream gives no usage | Store nulls with reason; no estimate shown as measured |
| Duplicate or invalid candidate | Log rejection reason, count against proposal cap |
| Off-topology message or forbidden tool | Reject, emit `policy.violation`, mark run for exclusion from search ranking |
| Access to CAO/AAP impossible | Gate G0 BLOCKED, mock-only work continues, AC03 reported BLOCKED |

A low score never changes the exit code. Cleanup runs in `finally` blocks and in the resume path.

## Testing Strategy

Dual approach: example/integration tests plus property-based tests with **Hypothesis**, each property run with at least 100 examples (`settings(max_examples=100)` minimum). Each property test carries the tag `# Feature: cli-agentic-society, Property N: <title>`.

- **Unit (pytest):** canonicalization, graph validation cases, reservation, KPI formulas, mutation, redaction.
- **Property (Hypothesis):** Properties 1–34 below, one test per property.
- **Contract:** redacted fixtures taken from real CAO/AAP schemas (launch, message, result, cancel, missing usage); written after the audit.
- **Integration (opt-in via `CAS_REAL_TESTS=1`):** real backend, profiles and skills, connection error, timeout, cleanup, permissions.
- **E2E mock:** 3-task smoke, A0 vs A3 comparison, mutation, export, with fictitious data labeled.
- **Examples/smoke:** CLI exit codes, plan output (5,175 runs), scaffold, A0–A8 manifest validation and one behavior test per family, no-silent-fallback, strict-mode refusal, dry-run, report contents.
- **CI:** mock only, ruff and mypy, no network and no spending.

## Correctness Properties

### Property 1: Architecture round trip

*For any* valid Architecture, serializing it to YAML or JSON and loading it again yields an equal Architecture.

**Validates: Requirements 3.1**

### Property 2: Canonical hash invariance

*For any* valid Architecture and any reordering of mapping keys or insignificant whitespace in its serialization, the canonical hash is identical, and *for any* two Architectures that differ in a semantic field the hashes differ.

**Validates: Requirements 3.2**

### Property 3: Validator rejects invalid graphs

*For any* valid Architecture and any single injected defect (duplicate node id, dangling edge, unreachable output, unknown role or skill, non-positive budget, unbounded cycle, limit above experiment limit), the validator rejects the result with an error naming the defect, and *for any* generated valid Architecture it accepts it.

**Validates: Requirements 3.6, 3.7, 3.8**

### Property 4: Condition AST accepts only the allowed grammar

*For any* condition expression containing a construct outside the allowed operators and typed fields, the parser rejects it, and *for any* expression inside the grammar, evaluation is deterministic and total.

**Validates: Requirements 3.4, 3.5**

### Property 5: Lifecycle transitions are legal

*For any* sequence of requested agent or experiment state transitions, the final state is reachable using only transitions in the documented table, and illegal requests are rejected without changing state.

**Validates: Requirements 5.7, 5.8**

### Property 6: Single launch per attempt and journal before launch

*For any* run schedule with injected failures, crashes and resumes, each attempt_id has at most one upstream launch, and each launch is preceded by its intent journal entry.

**Validates: Requirements 5.4, 5.5, 14.8**

### Property 7: Session mapping uniqueness and cleanup

*For any* completed, failed or cancelled run on the mock runtime, each cas_agent_id maps to exactly one external_session_id and no session remains live.

**Validates: Requirements 1.11, 5.10**

### Property 8: Off-topology messages are rejected unaltered

*For any* message whose edge, run, or sender identity does not match the declared topology, the mailbox rejects it and emits a rejection event, and *for any* message exceeding its size budget it is rejected rather than truncated.

**Validates: Requirements 6.2, 6.3, 10.8**

### Property 9: Parallelism and structural bounds

*For any* architecture and mock run, concurrent active agents never exceed max_parallel_agents, and for recursive architectures executed nodes, depth and width never exceed their configured maxima.

**Validates: Requirements 7.1, 7.4**

### Property 10: Decisions are traced before application

*For any* run, each coordination decision event precedes the launch or allocation it causes in the event order.

**Validates: Requirements 7.2**

### Property 11: Blackboard TTL and read tracing

*For any* sequence of writes, reads and clock advances, an item past its TTL is never returned, and each read produces a memory.read event.

**Validates: Requirements 7.5**

### Property 12: Market allocation never exceeds the pool

*For any* set of bids and pool size, total allocated credits is at most the pool and each allocation respects its cap.

**Validates: Requirements 7.6**

### Property 13: Memory isolation and hidden-data non-leakage

*For any* two runs on different tasks or architectures, no memory item written by one is readable by the other, and *for any* run containing hidden canary strings in Hidden_Tests, no AgentRequest or AgentMessage contains a canary.

**Validates: Requirements 7.7, 7.8, 12.8**

### Property 14: Pheromone update formula and bounds

*For any* strength, reward in [0,1] and valid parameters, the updated strength equals clip((1-rho)·s + alpha·r, 0, max_strength), stays within [0, max_strength], and with zero reward never increases.

**Validates: Requirements 8.2**

### Property 15: Pheromone allocation conserves credits and ignores hidden signals

*For any* trail set and remaining credits, total allocated credits is at most remaining credits, each trail respects its cap and the exploration floor, allocations follow the weight ordering, and changing the hidden score leaves allocations unchanged.

**Validates: Requirements 8.3, 8.4, 8.5**

### Property 16: Budget reservations never over-commit

*For any* sequence of concurrent reservation requests, the sum of granted reservations in each dimension never exceeds its limit, and requests that would exceed it are refused.

**Validates: Requirements 9.1, 9.4**

### Property 17: Usage accounting is idempotent and non-nested

*For any* usage report, applying the same request_id any number of times changes the ledger exactly once, and cached tokens are never added on top of input tokens in totals.

**Validates: Requirements 9.2, 9.3, 11.3**

### Property 18: Search budget scopes are independent

*For any* interleaving of task-scope and search-scope reservations, exhausting one scope never changes the available amount of the other, and once the search scope is exhausted new search reservations are refused.

**Validates: Requirements 9.8, 9.9**

### Property 19: Redaction removes secrets

*For any* event or log payload containing configured secret values, the persisted form contains none of them.

**Validates: Requirements 10.4, 11.7**

### Property 20: Meta-agent patches cannot touch protected state

*For any* JSON Patch containing a path under protected areas or raising a limit above the experiment limits, validation rejects it, and *for any* accepted patch the patched Architecture passes the validator.

**Validates: Requirements 10.7, 13.12**

### Property 21: Event normalization and usage honesty

*For any* raw event, the normalized CAS_Event validates against the schema, serializes and parses back to an equal value, and every null usage field has a missing reason, with Usage_Provenance in the allowed set.

**Validates: Requirements 11.1, 11.2**

### Property 22: Event ingestion deduplicates

*For any* event stream with arbitrary duplicates and reorderings, ingestion yields one stored event per stable identifier.

**Validates: Requirements 11.3**

### Property 23: Export round trip

*For any* stored experiment, exporting to JSONL and importing the file reproduces the stored events.

**Validates: Requirements 11.12**

### Property 24: Split reproducibility and disjointness

*For any* dataset version and seed, building the splits twice yields identical splits, the splits are pairwise disjoint by structural hash, and no two tasks in the dataset share a structural hash.

**Validates: Requirements 12.2, 12.3**

### Property 25: Evaluator determinism

*For any* task and output, evaluating twice yields the same score.

**Validates: Requirements 12.5**

### Property 26: Test split not used in search or selection

*For any* search run, the task ids in all search and selection inputs are disjoint from the test split.

**Validates: Requirements 12.10, 13.9**

### Property 27: Candidates are valid and unique

*For any* seed and search method, every produced Candidate passes the validator, no two Candidates share a hash, and the number of proposals never exceeds the proposal cap.

**Validates: Requirements 13.1, 13.4, 13.5, 13.6**

### Property 28: Mutation output is valid or rejected

*For any* valid parent and any mutation operator, the result is either a valid Architecture within experiment limits or an explicit rejection.

**Validates: Requirements 3.8, 13.3**

### Property 29: Search methods share ceilings and are reproducible

*For any* seed, random and evolutionary searches consume at most the same global ceiling, and rerunning with the same seed yields identical lineage.

**Validates: Requirements 13.2, 13.10, 3.10**

### Property 30: Ranking order and Pareto archive

*For any* set of scored Candidates, ranking follows (success desc, mean cost, p95, simplicity, hash), and no archive member is dominated by another archive member, with every excluded non-violating Candidate dominated by some member.

**Validates: Requirements 13.7, 13.8, 13.9**

### Property 31: Mock rerun determinism

*For any* manifest and seed, running twice on the mock runtime yields identical results and event sequences (excluding timestamps and ids).

**Validates: Requirements 14.9**

### Property 32: KPI formulas

*For any* set of run outcomes with missing tasks, success rate equals successes over expected tasks, cost per success is null when there are zero successes, latency percentiles include timed-out runs at their real duration, and costs in different currencies are never summed.

**Validates: Requirements 15.2, 15.3, 15.4**

### Property 33: Paired bootstrap behavior

*For any* paired per-task scores, identical arms give an interval containing zero, adding a constant to one arm shifts the interval by that constant, and the interval is deterministic for a fixed seed.

**Validates: Requirements 16.2**

### Property 34: Gain classification

*For any* interval, comparability flag, coverage and cost ratio, the label is robust only when the interval excludes zero, measurements are comparable, coverage is sufficient and the gain and cost thresholds hold, otherwise exploratory or inconclusive.

**Validates: Requirements 16.3, 16.4**
