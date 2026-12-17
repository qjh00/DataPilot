-- 0014 回滚：撤除 audit_logs 只增触发器（审计行内容不删）。
DROP TRIGGER IF EXISTS audit_logs_no_update;
DROP TRIGGER IF EXISTS audit_logs_no_delete;
