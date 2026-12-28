# Acceptance report AC01 to AC14

Task 18.4 of the `cli-agentic-society` spec (requirements 17.5 and 17.7). Criteria text comes from `SPECIFICATION.md` section "Acceptance criteria".

## Read this first

- **Real mode is not validated.** The CAO and AAP adapters (`runtime/cao.py`, `runtime/aap.py`) exist and pass contract-fixture tests, but they are **not wired into `cas experiment run`**. `--runtime real` is refused (exit 3 or 4). No real CAO or AAP session was ever started.
- **Gate G0 is PARTIAL** (`docs/integration-audit.md`). The audit is static inspection of two local clones. No upstream server, test suite or network call was executed.
- **Real-backend tests (`CAS_REAL_TESTS=1`) were not run.** They are skipped by default (7 skipped).
- **The 5,175-run pilot was not executed.** Only the 3-task mock smoke ran. Its score ("0/6 evaluated runs succeeded") is meaningless: the mock runtime does not solve tasks, and all mock data is fictitious.
- **No complete integration is claimed.**
- Status meaning: PASS = verified by the commands below within the stated scope. BLOCKED = cannot be validated because upstream access or wiring is missing. No criterion is FAIL at the time of writing.
- Environment: WSL Ubuntu, Python 3.12.16, project `.venv`. The CLI smoke was run in a temporary copy of the working tree (`tar` copy without `.venv` and `runs/`), reusing the existing venv. It is **not** a fresh `git clone` plus a fresh install. No secrets were read, set or recorded.

## Summary

| AC | Status | Scope of the verdict |
|---|---|---|
| AC01 | PASS | Mock smoke from a copy of the working tree; not a fresh clone or install |
| AC02 | PASS | Static audit of both repos; G0 = PARTIAL |
| AC03 | **BLOCKED** | No real CAO/AAP run; adapters not wired into `run` |
| AC04 | PASS | Mock runtime only; same tasks and seeds A0 vs A3 |
| AC05 | PASS | Manifests and behavior tests |
| AC06 | PASS | Library and mock tests |
| AC07 | PASS | Library level only; no CLI starts the search |
| AC08 | **BLOCKED** | CAS-side events tested in mock; verified CAO/AAP events not available |
| AC09 | PASS | Mock and strict preflight; real cleanup not exercised |
| AC10 | PASS | Engine-level in mock; CAO cannot enforce tool policy (real not validated) |
| AC11 | PASS | Tested with a fake runtime; real sessions not exercised |
| AC12 | PASS | Reports built from mock data |
| AC13 | PASS | Unit tests |
| AC14 | PASS | Local equivalents of CI; hosted CI run not observed; real tests opt-in and not run |

## Commands and outputs

All commands run from `cli-agentic-society/`. Outputs are trimmed to the relevant lines.

### Quality gates (used by AC05 to AC14)

```
$ ruff check src tests
All checks passed!
$ mypy src
Success: no issues found in 71 source files
$ pytest -m "not integration" -q
402 passed, 7 deselected in 57.12s
$ pytest -m integration -q          # CAS_REAL_TESTS not set
7 skipped, 402 deselected in 0.85s
```

### Mock smoke (AC01, AC04, AC12, AC14)

```
$ cp config/local.example.yaml config/local.yaml
$ cas doctor
config: ok (runtime=mock, policy=strict)
audit: g0=partial
backend: mock
note: mock runtime selected explicitly; results are fictitious
skills: ok (8)
doctor: ok                                              exit=0
$ cas architectures validate        # 9 manifests A0 to A8, each "OK <path> sha256:<hash>"   exit=0
$ cas skills list                   # 8 skills, version 1.0.0, each with a hash                exit=0
$ cas benchmark build --out /tmp/dataset.yaml
wrote /tmp/dataset.yaml: 60 tasks, families=logic,python,planning,cloud   exit=0
$ cas experiment plan experiments/smoke.yaml
token ceiling: 48000 (8000 per run)
cost: unknown (no price table configured for the models in use)
missing capabilities: enforced_token_limit, enforced_tool_policy
plan hash: sha256:b7120e5e...5563be5
nothing was executed                                    exit=0
$ cas experiment run experiments/smoke.yaml
note: mock runtime, data are fictitious
experiment: exp_34c043101cc74c259b76782bdd9d7b65 (completed)
execution: 6/6 runs, states={"completed": 6}
score: 0/6 evaluated runs succeeded
tokens consumed: 2250                                   exit=0
$ cas experiment status exp_34c0...   # "fictitious": true, "runtime_mode": "mock", "state": "completed"   exit=0
$ cas experiment report exp_34c0...
FICTITIOUS DATA: mock runtime results, not real measurements
report.json, dashboard.html, csv: agent_activity, communication, costs, gantt, governance,
latency, pareto, performance, rejections, role_durations, search_generations, search_lineage,
swarm_evolution                                         exit=0
$ cas experiment export exp_34c0...
exported to runs/exp_.../export: aap, csv, jsonl, lineage, manifest   exit=0
$ cas search status exp_34c0...     # "candidates": []   (no search was run)   exit=0
```

`comparison.json` of the smoke run shows `"identical_tasks_and_seeds": true`, `n_tasks: 3`, A0 vs A3, mean difference 0.0, CI95 [0.0, 0.0].

### Real mode refusal (AC03, AC09)

```
$ cas experiment run experiments/smoke.yaml --runtime real
error: real runtime requires --confirm                  exit=4
$ cas experiment run experiments/smoke.yaml --runtime real --confirm --plan-hash deadbeef
error: plan hash mismatch: approved deadbeef, current plan sha256:72e7f3c7...; ...   exit=4
```

The README documents that a correct plan hash in real mode exits 3 ("plan is blocked: strict mode: required capabilities not verified for cao"). That exact invocation was not repeated for this report.

## Per-criterion detail

### AC01 PASS (with limits)
Install, `cas doctor`, `cas architectures validate` and the mock smoke ran offline with exit 0 (see above). Limit: this was a copy of the working tree with an existing venv, not a clean clone with a fresh `pip install`. The README states a clean-copy verification of the install on Python 3.14.4; it was not repeated here.

### AC02 PASS
`docs/integration-audit.md` and `.yaml` cover CAO (`ba4c4fc`) and AAP (`7bfa43d`) with commits, capability matrix, blockers and responsibilities. Verdict G0 = PARTIAL: AAP exposes no CAO launch path, and CAO has no authoritative token/cost usage. Evidence level is static; runtime behavior was not exercised. No endpoint is invented.

### AC03 BLOCKED
Requires a real run of at least two roles with versioned skills through the verified CAO/AAP path. Not possible: (1) the real adapters are not wired into `cas experiment run`; (2) no real CAO/AAP server was started or reachable in this validation; (3) the AAP launch path is unavailable in the audited commit. AC03 is **not validated**. The opt-in tests (`tests/integration/test_real_cao.py`) were skipped.

### AC04 PASS (mock)
`experiments/smoke.yaml` runs A0 and A3 on the same 3 tasks and seed 42 under a common token ceiling; `comparison.json` reports `identical_tasks_and_seeds: true`. Test: `tests/e2e/test_mock_e2e.py::test_smoke_a0_vs_a3_report_and_export`. The comparison carries no performance meaning (mock, 0.0 difference).

### AC05 PASS
`cas architectures validate` accepts the manifests (A1 to A8 visible in the trimmed output; A0 is `a0_single.yaml`, used in the smoke plan). Behavior tests: `tests/unit/test_family_behavior.py`, `test_hierarchy.py`, `test_stigmergy.py`, `test_market.py`, `test_recursive.py`; validation of invalid graphs and unbounded cycles: `test_registry_validation.py`. All pass in the 402-test run.

### AC06 PASS
Stigmergy (reinforce, evaporate, credit redistribution, bounded exploration), blackboard, market and recursive limits: `tests/unit/test_stigmergy.py`, `test_market.py`, `test_recursive.py`, `test_family_behavior.py`. Mock/library level.

### AC07 PASS (library only)
`tests/unit/test_mutation.py`, `test_meta_patch.py`, `test_search_engine.py`, `test_search_ranking.py`, `test_experiment.py` cover validity gating, equal ceilings, seeded lineage and Pareto archive. No CLI command launches search (`cas search status` returned an empty candidate list), so the criterion is verified for the library, not for an end-to-end search run.

### AC08 BLOCKED
CAS events, correlation to a run and "unavailable" cost display are tested in mock (`test_telemetry_collector.py`, `test_report_builder.py`; the plan prints "cost: unknown"). The criterion also requires verified CAO/AAP events correlated to a run without double counting. No real CAO/AAP events were collected, and the audit marks usage data as unavailable. The real half is not validated.

### AC09 PASS (mock and preflight)
`tests/unit/test_budget.py` (`test_concurrent_reservations_never_exceed_limit`, `test_reserve_refuses_over_limit_and_reconcile_releases`, `test_strict_preflight_refuses_unverified`, concurrency limit tests, a property test), plus `test_lifecycle.py` and `test_recovery.py` for cancel and cleanup. In strict real mode the plan lists `missing capabilities: enforced_token_limit, enforced_tool_policy` and is refused. Cleanup of real sessions was not exercised.

### AC10 PASS (engine level, mock)
`tests/unit/test_runner.py::test_public_task_view_drops_hidden_keys`, `test_redaction.py`, `test_meta_patch.py`, `test_mailbox.py` and `test_runner.py` cover hidden tests kept out of worker views, redaction, off-topology messages and meta-agent limits. Limit: CAO cannot enforce tool policy (audit), so tool restriction on real sessions is not validated.

### AC11 PASS (fake runtime)
`tests/unit/test_recovery.py` covers cancel, adopting finished sessions, a missing session, uncertain launch blocking resume, resume without new run rows, and emergency stop. These use a fake runtime. Resume against real CAO sessions was not exercised.

### AC12 PASS (mock data)
The smoke report contains `report.json`, `dashboard.html` and the CSV set listed above (performance, costs, latency, agent activity, communication, pareto, search lineage). Tests: `test_report_builder.py`, `test_dashboard.py`, `test_export.py`. Coverage of real events is not covered. Report is labeled fictitious.

### AC13 PASS
`test_bench_splits.py` (reproducible splits; `test_gate_blocks_until_freeze`), `test_bench_generators.py`, `test_evaluator.py`, `test_stats.py` (paired bootstrap on small examples).

### AC14 PASS (local equivalents)
`ruff`, `mypy` and the mock-only `pytest` suite pass locally with no network and no spending. `.github/workflows/ci.yml` runs the same checks in mock mode on Python 3.11 and 3.12; **a hosted CI run was not observed** for this report. Real-backend tests are opt-in (`CAS_REAL_TESTS=1`) and were not run. The README states its limits and exact status.

## Open items

1. Wire the CAO adapter into `cas experiment run`, then run the opt-in tests and an AC03 smoke against a real CAO server. This unblocks AC03 and the real half of AC08.
2. Resolve the AAP launch path and licence questions raised in the audit.
3. Add a CLI entry point for search to validate AC07 end to end.
4. Re-run AC01 from a fresh `git clone` with a fresh install.
5. Confirm a green hosted CI run for AC14.
6. The 5,175-run pilot, calibration and ablation manifests are still not executed.
