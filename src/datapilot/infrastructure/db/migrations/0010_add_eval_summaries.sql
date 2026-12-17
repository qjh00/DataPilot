-- DP-081（FR-065 评估看板）：AI 评估结论登记表（append-only，BR-070）。
-- 全局实验记录：不设业务外键，不随 FR-007 数据集删除而删除。
-- 应用层不提供 UPDATE/DELETE 路径（保留历次可比性）。

CREATE TABLE eval_summaries (
    id            TEXT PRIMARY KEY,          -- eval_run_id
    generated_at  TEXT NOT NULL,             -- 评估产物生成时间（UTC，归一化）
    prompt_id     TEXT NOT NULL,
    prompt_version TEXT NOT NULL,
    prompt_hash   TEXT NOT NULL,
    model_id      TEXT NOT NULL,
    test_set      TEXT NOT NULL,
    total_cases   INTEGER NOT NULL,
    match_count   INTEGER NOT NULL,
    struct_failure_count INTEGER NOT NULL,
    overall_match_rate REAL NOT NULL,
    outcome_breakdown_json TEXT NOT NULL,
    token_total   INTEGER,
    elapsed_total_ms REAL,
    imported_at   TEXT NOT NULL
);

CREATE INDEX idx_eval_summaries_generated ON eval_summaries(generated_at);
