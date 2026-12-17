-- DP-106（FR-068 周报/月报生成）：报告记录表。
-- 槽位结果以 JSON 快照存 slots_json（DEC-20261210-85：≤5 槽位、无独立索引需求，
-- 沿用 runs.intent_json 既有模式）。
-- 删除数据集级联删除报告记录（BR-120）；报告文件由上层补偿清理。

CREATE TABLE reports (
    id              TEXT PRIMARY KEY,
    dataset_id      TEXT NOT NULL REFERENCES datasets(id) ON DELETE CASCADE,
    data_version    INTEGER NOT NULL CHECK (data_version >= 1),
    period_type     TEXT NOT NULL CHECK (period_type IN ('week', 'month')),
    period_start    TEXT NOT NULL,
    period_end      TEXT NOT NULL,
    time_field_id   TEXT,
    status          TEXT NOT NULL CHECK (status IN ('GENERATING', 'SUCCEEDED', 'EMPTY', 'FAILED')),
    slots_json      TEXT,
    artifacts_json  TEXT,
    prompt_id       TEXT,
    prompt_version  TEXT,
    prompt_hash     TEXT,
    report_hash     TEXT,
    created_at      TEXT NOT NULL,
    completed_at    TEXT,
    duration_ms     INTEGER,
    error_code      TEXT,
    error_detail    TEXT
);

CREATE INDEX idx_reports_dataset ON reports(dataset_id);
