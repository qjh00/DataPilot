-- DP-070（FR-014 指标版本与审计）：指标变更版本快照表。
-- metric_id 不设外键：单独删除指标保留变更历史（BR-060 / Q6=A）；
-- dataset_id 不设外键：由 delete_dataset_cascade 显式级联清理（覆盖"已单独删除的指标"的历史）。

CREATE TABLE metric_revisions (
    id TEXT PRIMARY KEY,
    metric_id TEXT NOT NULL,
    dataset_id TEXT NOT NULL,
    revision INTEGER NOT NULL CHECK (revision >= 1),
    snapshot_json TEXT NOT NULL,
    change_type TEXT NOT NULL CHECK (change_type IN ('created', 'updated', 'deleted')),
    change_summary TEXT,
    operator TEXT NOT NULL,
    effective_at TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE (metric_id, revision)
);

CREATE INDEX idx_metric_revisions_metric ON metric_revisions(metric_id);
CREATE INDEX idx_metric_revisions_dataset ON metric_revisions(dataset_id);
