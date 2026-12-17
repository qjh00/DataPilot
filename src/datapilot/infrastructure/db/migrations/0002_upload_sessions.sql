CREATE TABLE upload_sessions (
    id TEXT PRIMARY KEY,
    source_file_id TEXT NOT NULL REFERENCES source_files(id) ON DELETE RESTRICT,
    status TEXT NOT NULL,
    format TEXT NOT NULL,
    encoding TEXT,
    delimiter TEXT,
    headers_json TEXT,
    row_count INTEGER,
    column_count INTEGER,
    duplicate_row_count INTEGER,
    preview_json TEXT,
    quality_json TEXT,
    dataset_id TEXT REFERENCES datasets(id) ON DELETE SET NULL,
    error_code TEXT,
    error_detail TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX idx_upload_sessions_status ON upload_sessions(status);
CREATE INDEX idx_upload_sessions_source_file ON upload_sessions(source_file_id);
CREATE INDEX idx_upload_sessions_dataset ON upload_sessions(dataset_id);
