-- 0001_initial: core tables for CAS (Req 11.8).
-- All timestamps are UTC ISO 8601 text. JSON columns hold canonical JSON text.

CREATE TABLE experiments (
    experiment_id   TEXT PRIMARY KEY,
    name            TEXT NOT NULL,
    runtime_mode    TEXT NOT NULL,
    comparability   TEXT NOT NULL DEFAULT 'strict',
    state           TEXT NOT NULL DEFAULT 'draft',
    manifest_hash   TEXT,
    plan_hash       TEXT,
    manifest_json   TEXT,
    fictitious      INTEGER NOT NULL DEFAULT 0 CHECK (fictitious IN (0, 1)),
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL
);

CREATE TABLE architecture_versions (
    architecture_hash TEXT PRIMARY KEY,
    architecture_id   TEXT NOT NULL,
    version           TEXT NOT NULL,
    family            TEXT,
    parent_hash       TEXT,
    spec_json         TEXT NOT NULL,
    created_at        TEXT NOT NULL
);

CREATE TABLE skills (
    skill_name     TEXT NOT NULL,
    version        TEXT NOT NULL,
    content_hash   TEXT NOT NULL,
    roles_json     TEXT NOT NULL DEFAULT '[]',
    permissions_json TEXT NOT NULL DEFAULT '{}',
    source_commit  TEXT,
    spec_json      TEXT NOT NULL,
    created_at     TEXT NOT NULL,
    PRIMARY KEY (skill_name, version, content_hash)
);

CREATE TABLE tasks (
    task_id          TEXT NOT NULL,
    dataset_version  TEXT NOT NULL,
    domain           TEXT NOT NULL,
    split            TEXT NOT NULL CHECK (split IN ('dev', 'search', 'selection', 'test')),
    structural_hash  TEXT NOT NULL,
    public_json      TEXT NOT NULL,
    created_at       TEXT NOT NULL,
    PRIMARY KEY (task_id, dataset_version)
);
-- Hidden tests and answers are NEVER stored here (Req 11.10).

CREATE TABLE runs (
    run_id            TEXT PRIMARY KEY,
    experiment_id     TEXT NOT NULL REFERENCES experiments (experiment_id),
    architecture_hash TEXT NOT NULL,
    task_id           TEXT NOT NULL,
    seed              INTEGER NOT NULL,
    replicate         INTEGER NOT NULL,
    state             TEXT NOT NULL DEFAULT 'pending',
    started_at        TEXT,
    finished_at       TEXT,
    duration_ms       INTEGER,
    error_json        TEXT,
    excluded_from_ranking INTEGER NOT NULL DEFAULT 0 CHECK (excluded_from_ranking IN (0, 1)),
    UNIQUE (experiment_id, architecture_hash, task_id, seed, replicate)
);

CREATE TABLE agent_runs (
    cas_agent_id      TEXT PRIMARY KEY,
    run_id            TEXT NOT NULL REFERENCES runs (run_id),
    node_id           TEXT NOT NULL,
    attempt_id        TEXT NOT NULL,
    attempt           INTEGER NOT NULL DEFAULT 1,
    role              TEXT,
    state             TEXT NOT NULL DEFAULT 'pending',
    external_session_id TEXT,
    started_at        TEXT,
    finished_at       TEXT,
    duration_ms       INTEGER,
    error_json        TEXT,
    UNIQUE (attempt_id)
);

-- Message metadata only (sizes and hashes), not bodies of hidden data.
CREATE TABLE messages (
    message_id    TEXT PRIMARY KEY,
    run_id        TEXT NOT NULL REFERENCES runs (run_id),
    edge_id       TEXT,
    sender_id     TEXT NOT NULL,
    receiver_id   TEXT,
    message_type  TEXT NOT NULL,
    sequence      INTEGER NOT NULL,
    size_bytes    INTEGER NOT NULL,
    content_hash  TEXT NOT NULL,
    status        TEXT NOT NULL DEFAULT 'accepted',
    reject_reason TEXT,
    created_at    TEXT NOT NULL
);

CREATE TABLE usage_records (
    request_id         TEXT PRIMARY KEY,
    run_id             TEXT NOT NULL REFERENCES runs (run_id),
    cas_agent_id       TEXT,
    input_tokens       INTEGER,
    output_tokens      INTEGER,
    cached_tokens      INTEGER,
    reasoning_tokens   INTEGER,
    tool_calls         INTEGER,
    gpu_ms             INTEGER,
    cost_real          REAL,
    cost_estimated     REAL,
    currency           TEXT,
    usage_provenance   TEXT NOT NULL
        CHECK (usage_provenance IN ('measured', 'reported', 'estimated', 'unavailable')),
    missing_reasons_json TEXT NOT NULL DEFAULT '{}',
    created_at         TEXT NOT NULL
);

-- Index of the append-only JSONL events (Req 11.9). The JSONL file is the source of truth.
CREATE TABLE events (
    event_id          TEXT PRIMARY KEY,
    schema_version    INTEGER NOT NULL DEFAULT 1,
    event_type        TEXT NOT NULL,
    timestamp         TEXT NOT NULL,
    experiment_id     TEXT NOT NULL,
    run_id            TEXT,
    architecture_hash TEXT,
    task_id           TEXT,
    seed              INTEGER,
    agent_id          TEXT,
    node_id           TEXT,
    attempt           INTEGER,
    trace_id          TEXT,
    source            TEXT NOT NULL,
    source_event_id   TEXT,
    request_id        TEXT,
    duration_ms       INTEGER,
    payload_json      TEXT NOT NULL,
    jsonl_path        TEXT NOT NULL,
    jsonl_offset      INTEGER NOT NULL,
    seq               INTEGER NOT NULL
);

CREATE TABLE evaluations (
    evaluation_id  TEXT PRIMARY KEY,
    run_id         TEXT NOT NULL REFERENCES runs (run_id),
    evaluator      TEXT NOT NULL,
    split          TEXT,
    success        INTEGER CHECK (success IN (0, 1)),
    score          REAL,
    details_json   TEXT NOT NULL DEFAULT '{}',
    created_at     TEXT NOT NULL,
    UNIQUE (run_id, evaluator)
);

CREATE TABLE search_candidates (
    candidate_id      TEXT PRIMARY KEY,
    experiment_id     TEXT NOT NULL REFERENCES experiments (experiment_id),
    method            TEXT NOT NULL,
    architecture_hash TEXT NOT NULL,
    parent_hash       TEXT,
    operator          TEXT,
    generation        INTEGER NOT NULL DEFAULT 0,
    status            TEXT NOT NULL DEFAULT 'proposed',
    reject_reason     TEXT,
    score_json        TEXT,
    created_at        TEXT NOT NULL,
    UNIQUE (experiment_id, method, architecture_hash)
);

CREATE TABLE artifacts (
    artifact_id   TEXT PRIMARY KEY,
    experiment_id TEXT NOT NULL REFERENCES experiments (experiment_id),
    run_id        TEXT,
    kind          TEXT NOT NULL,
    path          TEXT NOT NULL,
    sha256        TEXT NOT NULL,
    size_bytes    INTEGER NOT NULL,
    created_at    TEXT NOT NULL
);

CREATE TABLE budget_ledger (
    ledger_id      INTEGER PRIMARY KEY AUTOINCREMENT,
    reservation_id TEXT NOT NULL,
    experiment_id  TEXT NOT NULL REFERENCES experiments (experiment_id),
    run_id         TEXT,
    scope          TEXT NOT NULL CHECK (scope IN ('task', 'search')),
    dimension      TEXT NOT NULL,
    reserved       INTEGER NOT NULL DEFAULT 0 CHECK (reserved >= 0),
    consumed       INTEGER NOT NULL DEFAULT 0 CHECK (consumed >= 0),
    released       INTEGER NOT NULL DEFAULT 0 CHECK (released >= 0),
    request_id     TEXT,
    created_at     TEXT NOT NULL,
    updated_at     TEXT NOT NULL,
    UNIQUE (reservation_id, dimension)
);

CREATE TABLE integration_sessions (
    cas_agent_id        TEXT PRIMARY KEY,
    backend             TEXT NOT NULL,
    external_session_id TEXT,
    attempt_id          TEXT NOT NULL,
    state               TEXT NOT NULL DEFAULT 'intended',
    owner               TEXT NOT NULL DEFAULT 'cas',
    created_at          TEXT NOT NULL,
    updated_at          TEXT NOT NULL
);

-- Intent recorded before every upstream side effect (Req 5.4, 5.5).
CREATE TABLE intent_journal (
    intent_id    INTEGER PRIMARY KEY AUTOINCREMENT,
    attempt_id   TEXT NOT NULL,
    experiment_id TEXT NOT NULL,
    run_id       TEXT,
    cas_agent_id TEXT,
    action       TEXT NOT NULL,
    status       TEXT NOT NULL DEFAULT 'intended'
        CHECK (status IN ('intended', 'launched', 'completed', 'failed', 'cancelled', 'uncertain')),
    detail_json  TEXT NOT NULL DEFAULT '{}',
    created_at   TEXT NOT NULL,
    updated_at   TEXT NOT NULL,
    UNIQUE (attempt_id, action)
);

-- Indexes (timestamp, experiment_id, architecture_hash, agent_id) plus dedup keys.
CREATE INDEX idx_events_timestamp ON events (timestamp);
CREATE INDEX idx_events_experiment ON events (experiment_id, seq);
CREATE INDEX idx_events_run ON events (run_id);
CREATE INDEX idx_events_arch ON events (architecture_hash);
CREATE INDEX idx_events_agent ON events (agent_id);
CREATE INDEX idx_events_type ON events (event_type);
CREATE UNIQUE INDEX uq_events_source ON events (source, source_event_id)
    WHERE source_event_id IS NOT NULL;
CREATE UNIQUE INDEX uq_events_request ON events (request_id, event_type)
    WHERE request_id IS NOT NULL;

CREATE INDEX idx_runs_experiment ON runs (experiment_id);
CREATE INDEX idx_runs_arch ON runs (architecture_hash);
CREATE INDEX idx_runs_task ON runs (task_id);
CREATE INDEX idx_agent_runs_run ON agent_runs (run_id);
CREATE INDEX idx_agent_runs_session ON agent_runs (external_session_id);
CREATE INDEX idx_messages_run ON messages (run_id);
CREATE INDEX idx_usage_run ON usage_records (run_id);
CREATE INDEX idx_usage_agent ON usage_records (cas_agent_id);
CREATE INDEX idx_eval_run ON evaluations (run_id);
CREATE INDEX idx_candidates_arch ON search_candidates (architecture_hash);
CREATE INDEX idx_artifacts_experiment ON artifacts (experiment_id);
CREATE INDEX idx_ledger_scope ON budget_ledger (experiment_id, scope, dimension);
CREATE INDEX idx_sessions_external ON integration_sessions (external_session_id);
CREATE INDEX idx_journal_status ON intent_journal (status);
CREATE INDEX idx_journal_experiment ON intent_journal (experiment_id);
CREATE INDEX idx_tasks_split ON tasks (dataset_version, split);
CREATE UNIQUE INDEX uq_tasks_structural ON tasks (dataset_version, structural_hash);
