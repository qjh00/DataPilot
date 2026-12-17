CREATE TABLE source_files (
    id TEXT PRIMARY KEY,
    original_name TEXT NOT NULL,
    stored_relative_path TEXT NOT NULL UNIQUE,
    size_bytes INTEGER NOT NULL CHECK (size_bytes >= 0),
    mime_type TEXT NOT NULL,
    sha256 TEXT NOT NULL CHECK (length(sha256) = 64),
    created_at TEXT NOT NULL
);

CREATE TABLE datasets (
    id TEXT PRIMARY KEY,
    source_file_id TEXT NOT NULL REFERENCES source_files(id) ON DELETE RESTRICT,
    name TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('business', 'summary', 'dictionary')),
    sheet_name TEXT,
    status TEXT NOT NULL,
    row_count INTEGER,
    column_count INTEGER,
    internal_table_name TEXT UNIQUE,
    data_version INTEGER NOT NULL DEFAULT 1 CHECK (data_version >= 1),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE dataset_fields (
    id TEXT PRIMARY KEY,
    dataset_id TEXT NOT NULL REFERENCES datasets(id) ON DELETE CASCADE,
    ordinal INTEGER NOT NULL CHECK (ordinal >= 0),
    source_name TEXT NOT NULL,
    internal_name TEXT NOT NULL,
    inferred_type TEXT NOT NULL,
    missing_count INTEGER NOT NULL DEFAULT 0 CHECK (missing_count >= 0),
    non_null_count INTEGER NOT NULL DEFAULT 0 CHECK (non_null_count >= 0),
    sample_values_json TEXT,
    is_queryable INTEGER NOT NULL DEFAULT 1 CHECK (is_queryable IN (0, 1)),
    UNIQUE (dataset_id, ordinal),
    UNIQUE (dataset_id, internal_name)
);

CREATE TABLE metrics (
    id TEXT PRIMARY KEY,
    dataset_id TEXT NOT NULL REFERENCES datasets(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    description TEXT,
    definition_json TEXT NOT NULL,
    aggregation TEXT NOT NULL,
    time_field_id TEXT REFERENCES dataset_fields(id) ON DELETE SET NULL,
    status TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (dataset_id, name)
);

CREATE TABLE analysis_sessions (
    id TEXT PRIMARY KEY,
    dataset_id TEXT NOT NULL REFERENCES datasets(id) ON DELETE RESTRICT,
    status TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    ended_at TEXT
);

CREATE TABLE conversation_turns (
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL REFERENCES analysis_sessions(id) ON DELETE RESTRICT,
    sequence INTEGER NOT NULL CHECK (sequence >= 1),
    user_question TEXT NOT NULL,
    context_snapshot_json TEXT,
    clarification_round INTEGER NOT NULL DEFAULT 0 CHECK (clarification_round >= 0),
    created_at TEXT NOT NULL,
    UNIQUE (session_id, sequence)
);

CREATE TABLE runs (
    id TEXT PRIMARY KEY,
    turn_id TEXT NOT NULL REFERENCES conversation_turns(id) ON DELETE RESTRICT,
    dataset_id TEXT NOT NULL REFERENCES datasets(id) ON DELETE RESTRICT,
    data_version INTEGER NOT NULL,
    state TEXT NOT NULL,
    attempt_count INTEGER NOT NULL DEFAULT 0 CHECK (attempt_count >= 0),
    intent_json TEXT,
    semantic_snapshot_json TEXT,
    prompt_id TEXT,
    prompt_version TEXT,
    prompt_hash TEXT,
    executed_sql TEXT,
    row_count INTEGER,
    total_row_count INTEGER,
    truncated INTEGER NOT NULL DEFAULT 0 CHECK (truncated IN (0, 1)),
    started_at TEXT,
    completed_at TEXT,
    duration_ms INTEGER,
    error_code TEXT,
    error_detail TEXT,
    client_turn_id TEXT NOT NULL UNIQUE
);

CREATE TABLE run_events (
    id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
    sequence INTEGER NOT NULL CHECK (sequence >= 1),
    event_type TEXT NOT NULL,
    from_state TEXT,
    to_state TEXT,
    message_code TEXT,
    payload_json TEXT,
    created_at TEXT NOT NULL,
    UNIQUE (run_id, sequence)
);

CREATE TABLE result_artifacts (
    id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL REFERENCES runs(id) ON DELETE RESTRICT,
    kind TEXT NOT NULL,
    relative_path TEXT NOT NULL,
    schema_json TEXT,
    result_hash TEXT,
    row_count INTEGER,
    total_row_count INTEGER,
    truncated INTEGER NOT NULL DEFAULT 0 CHECK (truncated IN (0, 1)),
    created_at TEXT NOT NULL,
    UNIQUE (run_id, relative_path)
);

CREATE INDEX idx_datasets_source_file ON datasets(source_file_id);
CREATE INDEX idx_dataset_fields_dataset ON dataset_fields(dataset_id);
CREATE INDEX idx_metrics_dataset ON metrics(dataset_id);
CREATE INDEX idx_sessions_dataset ON analysis_sessions(dataset_id);
CREATE INDEX idx_turns_session ON conversation_turns(session_id);
CREATE INDEX idx_runs_turn ON runs(turn_id);
CREATE INDEX idx_runs_dataset ON runs(dataset_id);
CREATE INDEX idx_run_events_run ON run_events(run_id);
CREATE INDEX idx_artifacts_run ON result_artifacts(run_id);
