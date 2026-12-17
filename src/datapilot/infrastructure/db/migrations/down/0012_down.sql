-- DP-113：0012 DOWN——整列整表撤销，既有行内容不丢（AR-T24）。
-- 先撤 datasets 两列（含索引），再撤子表，最后撤 users（外键顺序）。

DROP INDEX IF EXISTS idx_datasets_owner;
ALTER TABLE datasets DROP COLUMN visibility;
ALTER TABLE datasets DROP COLUMN owner_user_id;
DROP TABLE IF EXISTS audit_logs;
DROP TABLE IF EXISTS user_sessions;
DROP TABLE IF EXISTS users;
