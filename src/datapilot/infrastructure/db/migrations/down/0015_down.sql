-- REM-05 DOWN：移除 created_by，保留全部会话及轮次。
-- 先删除依赖该列的索引；SQLite >= 3.35 支持 DROP COLUMN。
-- 不重建/删除父表，避免在外键开启时误触发 conversation_turns 级联删除。
DROP INDEX IF EXISTS idx_analysis_sessions_creator_updated;
ALTER TABLE analysis_sessions DROP COLUMN created_by;
