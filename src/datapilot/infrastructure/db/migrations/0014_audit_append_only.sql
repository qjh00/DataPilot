-- 0014：audit_logs 只增硬保证（AR-T23 "数据库双向"，DEC-20261210-108 Q-D117-C 选 A）
-- 触发器（trigger，满足条件自动执行的数据库守卫）：任何 UPDATE/DELETE 直接 ABORT。

CREATE TRIGGER audit_logs_no_update
BEFORE UPDATE ON audit_logs
BEGIN
    SELECT RAISE(ABORT, 'audit_logs is append-only');
END;

CREATE TRIGGER audit_logs_no_delete
BEFORE DELETE ON audit_logs
BEGIN
    SELECT RAISE(ABORT, 'audit_logs is append-only');
END;
