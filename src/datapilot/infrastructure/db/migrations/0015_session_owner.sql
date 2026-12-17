-- REM-05：会话创建人。存量行保持 NULL，不按数据集 owner 猜测归属。
-- 普通用户仅可访问自己的会话；管理员可核查全部（应用层同时校验数据集可见性）。
ALTER TABLE analysis_sessions ADD COLUMN created_by TEXT REFERENCES users(id) ON DELETE SET NULL;

CREATE INDEX idx_analysis_sessions_creator_updated
    ON analysis_sessions(created_by, updated_at DESC);
