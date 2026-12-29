# Integration audit: CAO and AAP (Gate G0)

Task 2.1 of the `cli-agentic-society` spec. Covers requirements 1.1 to 1.8.

## 1. Gate G0 verdict

**G0: PARTIAL (not BLOCKED).** Both local clones were accessible, so no remote copy was needed.

- CAO supports every capability CAS needs for a real run except authoritative per-call token and cost usage.
- AAP does **not** expose a path that launches CAO sessions. A search of the AAP clone for CAO references (`cao`, `cli-agent-orchestrator`) returned no match. The "AAP launch path" is therefore **unavailable**.
- The selection rule for task 2.2 applies: use **CAO for launch**, and use AAP only for the services marked verified below.
- Strict token budgets cannot be verified. Strict mode must refuse a token budget it cannot enforce, and `observational` mode must be explicit (spec sections on budget and the "same strict budget" claim).
- Mock-only work (the offline core) is unaffected and continues.

## 2. Method and evidence level

- Static inspection of local clones: file reading, `git`, `grep`. The upstream projects were **not modified**, and no agent, server, test suite or network call was executed.
- Status definitions:
  - `verified`: the code path, entry point and interface were located in the clone. Runtime behaviour has **not** yet been exercised. The "validation command" column gives the check that promotes it to runtime-confirmed (opt-in, real-backend tests only).
  - `partial`: some of the capability exists, or the evidence is indirect.
  - `unavailable`: not found in the inspected commit.
- No secrets were read or recorded. Environment variable names appear only as names.

## 3. Sources

Clones are located through sibling paths configured in CAS config, not hard-coded. Defaults relative to the workspace parent directory:

| Key | Default sibling path |
|---|---|
| `upstream.cao_path` | `../cli-agent-orchestrator` |
| `upstream.aap_path` | `../agentic-ai-plateform` |

| Item | CAO (`Sam9682/cli-agent-orchestrator`) | AAP (`Sam9682/agentic-ai-plateform`) |
|---|---|---|
| Local path audited | `~/workspace/github/cli-agent-orchestrator` | `~/workspace/github/agentic-ai-plateform` |
| Remote (origin) | `https://github.com/Sam9682/cli-agent-orchestrator.git` | `https://github.com/Sam9682/agentic-ai-plateform.git` |
| Branch | `main` | `main` |
| Commit SHA | `ba4c4fcb7d101691ad3f9fc92117cddd5e8cf240` | `7bfa43dd98f49252bad23873c1e664b1cb4008da` |
| Commit date | 2026-10-31 | 2026-12-10 |
| Tags | none (`git describe` gives only the short SHA `ba4c4fc`) | none (`7bfa43d`) |
| Package version | `cli-agent-orchestrator` 2.5.4 (`pyproject.toml`) | `agentic-ai-plateform` 0.0.2 (`pyproject.toml`) |
| Working tree | clean | clean |
| Python | `>=3.11` | `>=3.10` |

The audit is pinned to these SHAs. Any other SHA requires a re-audit (task 2.2 compares the SHA in config with the audit).

## 4. Licences

| Project | Licence | Consequence |
|---|---|---|
| CAO | Apache-2.0 (`LICENSE`, `pyproject.toml` `license = "Apache-2.0"`, plus `NOTICE`) | Usable as a dependency or service. Keep notices. |
| AAP | `LICENSE.txt` is the **Business Source License 1.1 text with HashiCorp/Terraform parameters** (Licensor HashiCorp, Licensed Work Terraform 1.6.0+, Change License MPL 2.0). `pyproject.toml` points to this file. | **Deviation / open question.** The licensed work named in the file is Terraform, not AAP, so the actual terms for AAP are unclear. CAS must not copy or embed AAP code. It may call AAP only as an external service on infrastructure the user operates. The owner should clarify the licence before any redistribution. |

## 5. Capability matrix

Paths are relative to each clone root. `CAO_API` = `src/cli_agent_orchestrator/api/main.py`.

| # | Capability | Backend | Status | Evidence (file path) | Validation command | CAS strategy |
|---|---|---|---|---|---|---|
| 1 | Launch an agent session | CAO | verified | `CAO_API` `POST /sessions` (params `agent_profile`, `provider`, `session_name`, `working_directory`, `allowed_tools`, `model`, `use_worktree`, `idempotency_key`, `resume_session_id`); CLI `src/cli_agent_orchestrator/cli/commands/launch.py`; script `cao`, `cao-server` in `pyproject.toml` | `cao-server` then `curl -X POST "$CAO_URL/sessions?agent_profile=<p>&provider=<prov>"` (opt-in, real backend) | `CaoAdapter.launch` calls `POST /sessions` with an `idempotency_key` derived from the run key. One session per agent request. |
| 2 | Launch via AAP | AAP | **unavailable** | No CAO reference anywhere in the AAP clone. AAP agent lifecycle (`src/routes/aro_agent_routes.py`, `src/aro/lifecycle_service.py`) targets Kiro (ACP) and SHAI runtimes, and `src/aro/adapters/` contains only `__init__.py`. | `grep -rIn -i "cli-agent-orchestrator" <aap_path>` | Do not call AAP for launch. Use CAO. No second CAO session in parallel. |
| 3 | Cancel / stop | CAO | verified | `CAO_API` `DELETE /sessions/{session_name}` (admin scope), `POST /terminals/{terminal_id}/exit` (provider exit command) | `curl -X DELETE "$CAO_URL/sessions/<name>"` on a throwaway session | Cancel = `exit` then `DELETE /sessions`, then poll until the session is gone. Record the outcome as an event. Requires an admin-scope token when auth is on. |
| 3b | Cancel | AAP | partial | `src/routes/aro_task_routes.py` `POST /tasks/<id>/cancel`, `src/execution_policy.py` `CancelToken`. Applies to AAP's own tasks, not CAO sessions. | n/a | Not used for CAO runs. |
| 4 | Result retrieval | CAO | partial | `CAO_API` `GET /terminals/{id}/output` (`mode`: full or last), `GET /terminals/{id}/output/range`, `GET /sessions/{name}/terminals`, `GET /terminals/{id}`, `GET /events`, `GET /events/history`. Output is **terminal text**, not a structured result. | `curl "$CAO_URL/terminals/<id>/output?mode=last"` | `AgentResult` is parsed from terminal output using a mandatory JSON envelope in the skill/prompt. A parse failure yields a `failed` result with the raw redacted text, never invented content. Completion detected from terminal status and events. |
| 5 | Skills / profiles | CAO | verified | Profile API `GET/POST/PUT/DELETE /agents/profiles`, `POST /agents/profiles/install`, `POST /agents/profiles/validate`; `src/cli_agent_orchestrator/utils/skills.py`, `utils/skill_injection.py`; `GET /skills/{name}`, `POST /settings/skill-dirs`; plugin machinery `src/cli_agent_orchestrator/agent_plugins/`; skills dirs `skills/`, `agent-plugin/cao/skills/`; skill files are `<name>/SKILL.md` | `cao profile --help`; `curl "$CAO_URL/agents/profiles/schema"` | Compile CAS skills into `SKILL.md` folders plus profiles inside a **run-scoped directory**, register via `settings/skill-dirs` or the agent-plugin installer, no global install. Exact front matter must be read from `GET /agents/profiles/schema` at runtime (not hard-coded). `cas skills sync --dry-run` lists planned writes only. |
| 6 | Agent communication | CAO | verified | `src/cli_agent_orchestrator/mcp_server/server.py` tools `handoff` (line ~332), `assign` (~642), `assign_elastic` (~776), `send_message` (~926); inbox model `models/inbox.py`; `POST /sessions/{name}/...` routes in `CAO_API` | `cao-mcp-server` tool listing | CAO direct messaging cannot be constrained to a CAS graph from the outside. Per spec: forbid the CAO messaging tools for experimental profiles (`allowed_tools` excludes them) and use the CAS controlled mailbox, carried over a verified transport (terminal input `POST /terminals/{id}/input`). |
| 7 | Model parameter | CAO | partial | `model` query parameter on `POST /sessions`; `Terminal.model` and `Terminal.model_honored` in `models/terminal.py`; `ProviderManager.provider_class(p).honors_model()` in `services/terminal_service.py`; profile field `model` in `models/agent_profile.py`; free-form provider options in the profile | Launch with `model=<id>`, then `GET /terminals/{id}` and read `model_honored` | Always request the model, then **read `model_honored`**. If it is false, record `model_requested != model_effective`, mark the run `model_unverified`, and refuse in strict mode. Temperature and similar sampling parameters are not exposed at launch: treat as **unavailable** and record them as not controlled. |
| 8 | Telemetry (CAO) | CAO | partial | `src/cli_agent_orchestrator/telemetry/` (`otel.py`, `spans.py`, `metrics.py`, `semconv.py`): OpenTelemetry GenAI instrumentation, behind the optional `[otel]` extra and `OTEL_SDK_DISABLED=false`. Events through `GET /events`, `/events/history` and the `event_log_publisher` builtin plugin. No code found that returns per-session token counts through the REST API. Provider adapters parse terminal text for usage-limit messages only. | `pip install "cli-agent-orchestrator[otel]"` and run with an OTLP console exporter, then inspect spans for `gen_ai.usage.*` | Collect lifecycle events from `/events`. Take token usage from OTel spans only if present, with `usage_provenance="otel"`. Otherwise store `null` with reason `not_exposed_by_runtime`. Never estimate silently. Estimates, if any, carry `provenance="estimated"`. |
| 9 | Telemetry (AAP) | AAP | partial | `src/routes/telemetry_routes.py`: `POST /telemetry/events` (per-agent ingest tokens via `POST /agents/<id>/telemetry-tokens`), `src/obs/telemetry_ingest.py`, `src/obs/obs_cost.py`, `migration/add_agent_cost_records.sql`, `migration/add_agent_events.sql` | Create an ingest token, then `curl -X POST /telemetry/events` with a test event (opt-in, against a dev AAP) | Optional export of CAS events (task 5.4) to this endpoint, only once the event schema is confirmed at runtime and the user enables it. The AAP agent id model is an integer id bound to AAP-managed agents, so CAS needs a registered AAP agent to export. Dedup key stays the CAS event id. |
| 10 | AAP governance (policy, approvals, audit) | AAP | verified (service exists) / partial (fit) | `src/zaf/policy_engine.py`, `src/zaf/mcp_gateway.py`, `src/zaf/approval_service.py`, `src/routes/zaf_governance_routes.py` (`POST /policies`, `POST /evaluate`, `GET /decisions`, `GET /approvals`), `src/abf/mcp_governance.py` (`McpGovernance.call`), `src/abf/audit_chain.py` (`/governance/audit/verify`, `/seal`), `src/authz.py` (tenant and role decorators). Docs: `docs/agent_runtime_orchestrator.md`. The enforcement applies to agents that AAP launches and to the MCP gateway, **not** to CAO-launched sessions. | `curl -X POST /api/.../evaluate` with a sample action against a dev instance | Not an enforcement point for CAO sessions. CAS enforces its own tool policy through CAO `allowed_tools`. AAP `evaluate` may be used for optional decision logging, and `audit/verify` for optional audit integrity checks. Never claim AAP enforcement on CAO runs. |
| 11 | Quotas / budgets | CAO / AAP | **unavailable** (for tokens) | CAO: only `CAO_MAX_TERMINALS` (terminal count cap, `models/terminal.py`). AAP: deadline from task budget in `src/aro/agent_worker.py`, no token quota found. | `grep -rn -i "max_tokens\|token_budget" <paths>` | CAS caps launches, wall-clock time and agent count itself. Token or cost budgets are not enforceable through CAO or AAP: strict mode refuses a token budget, `observational` mode is explicit and excluded from "equal strict budget" claims. A provider gateway with limits would have to be verified separately. |
| 12 | Authentication | CAO | verified | OAuth 2.1 scopes `SCOPE_READ`, `SCOPE_WRITE`, `SCOPE_ADMIN` (`src/cli_agent_orchestrator/security/auth.py`), `GET /.well-known/oauth-protected-resource`; default off per the dependency comments in `pyproject.toml` | `curl "$CAO_URL/health"` | Token read from an environment variable named in config, never stored. Delete requires admin scope. |
| 13 | Persistence | CAO | verified | SQLAlchemy dependency, services under `src/cli_agent_orchestrator/services/`, `clients/`, `agent_store/`; memory API (`GET /terminals/{id}/memory-context`, `settings/memory`) | `cao info` | CAS persists its own state in its SQLite store and treats CAO as non-authoritative: no CAS data is kept only in CAO. Disable or isolate CAO memory features for experiments so runs do not leak state into each other (open point, check at runtime). |
| 14 | Persistence | AAP | verified | PostgreSQL (`src/database_postgres.py`, `migration/*.sql`, `docker-compose.yml`, `Dockerfile.postgres`) | n/a | CAS never reads or writes the AAP database directly. Only AAP's HTTP API is used. |
| 15 | Dependencies | CAO | verified | `pyproject.toml`: fastapi, fastmcp, mcp, pydantic >= 2.10.6, sqlalchemy, uvicorn, libtmux (`>=0.51.0,<0.62.1`), pyjwt, jinja2, pyyaml, others; **requires `tmux`** (`tmux-install.sh`); `uv.lock` present; Linux/macOS | `uv sync` in a throwaway copy, `tmux -V` | Run CAO as a separate process or container. Do **not** import CAO in the CAS process, and do not add CAO's dependency set to CAS. Talk HTTP only. Document tmux as a prerequisite. |
| 16 | Dependencies | AAP | partial | `requirements.txt`, `pyproject.toml`, Flask, PostgreSQL, Docker, Traefik, SSH-managed servers, see `docs/DEPLOYMENT_GUIDE.md` | n/a | Heavy platform. Optional only, never required for CAS tests. |

### 5.1 Addendum: `cao.terminal_input` (task delivery)

| Capability | Backend | Status | Evidence | Validation command | CAS strategy |
|---|---|---|---|---|---|
| Terminal input | CAO | verified | `CAO_API` `POST /terminals/{terminal_id}/input`. Query parameters: `message` (required), `sender_id`, `orchestration_type`, `refuse_if_waiting` (optional). Returns JSON with `success` and a `dispatch_boundary`. Errors: 404 unknown terminal, 409 input blocked (identity not verified or terminal busy), 500 failure. Needs the write scope. | `curl -X POST "$CAO_URL/terminals/<id>/input?message=..."` (opt-in, real backend) | Deliver the task prompt and mailbox messages through terminal input. |

Evidence level: this entry comes from static inspection of upstream `main` on 2026-12-29. It does **not** come from the pinned `cao_sha` (`ba4c4fc`), so the route may differ at that commit. Runtime behavior has not been exercised: no request was sent to a live CAO. The entry grants no capability flag, because none of the existing flags describes terminal input. Row 6 (agent communication) already names `POST /terminals/{id}/input` as the CAS mailbox transport and does not contradict this note, so it is unchanged.

## 6. Deviations from the specification

1. **No AAP launch path.** The spec's preferred model ("AAP wraps CAO, call AAP for session creation") does not hold at this commit. CAS uses CAO for launch (spec fallback).
2. **AAP governance does not cover CAO sessions.** The spec lists AAP for authentication, quotas, isolation and tool policy. Those apply to AAP-managed Kiro/SHAI agents only. CAS tool policy rests on CAO `allowed_tools` plus CAS adapter checks.
3. **No structured result API in CAO.** Results are terminal text. CAS imposes a JSON output envelope and parses it.
4. **No token usage over the REST API of CAO.** Usage is `null` with a reason unless OTel provides it. Strict token budgets are therefore not verifiable.
5. **Sampling parameters** (temperature and similar) are not settable at launch. Only `model`, whose application is reported through `model_honored`.
6. **AAP licence file mismatch** (Terraform BSL text). See section 4.
7. **Skill format** is read from CAO at runtime rather than fixed in CAS, as the spec requires. CAO skills are `SKILL.md` folders and this matches the CAS source format, but front matter and installation target must be confirmed through `GET /agents/profiles/schema` before a real run.
8. **Upstream awslabs repository** was not consulted, per the spec.

## 7. Items to confirm at runtime (opt-in, real backend)

- `model_honored` behaviour per provider.
- Whether OTel spans carry `gen_ai.usage.*` for the providers actually used.
- Output envelope parse reliability per provider.
- Isolation of CAO memory between runs.
- AAP `telemetry/events` payload schema and agent registration requirements.

These checks require a running CAO server and may spend budget. They are not run by default or in CI.

## 8. Effect on later tasks

- Task 2.2 `select_backend`: AAP launch is `unavailable`, so select **CAO with verified AAP services only**. In this audit no AAP service is verified at runtime, so the selection is CAO alone until the section 7 checks pass. No implicit mock fallback.
- Strict mode: refuse when the token budget or model honouring cannot be verified for the chosen provider.
- Machine-readable audit data for `select_backend(config, audit)` should mirror the `#` rows above (capability, backend, status, evidence path, validation command, SHA). The format is for task 2.2 to define.
