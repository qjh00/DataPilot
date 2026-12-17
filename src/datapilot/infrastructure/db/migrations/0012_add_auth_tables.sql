-- DP-113（V2.0 权限与协作，DEC-20261210-100）：权限协作三表 + datasets 归属/共享列。
-- users：三角色直接落列（BR-129 账号不删除只停用，无删除通路）。
-- user_sessions：只存令牌 SHA-256 哈希（SEC-013），8 小时过期，revoked_at 置值即失效。
-- audit_logs：只增不删（无 updated_at），actor 可空（登录失败无会话身份）。
-- datasets：owner_user_id/visibility 两列可空，NULL=存量未标记（Q-D113-A 选 A）。
-- 先建 users 再 ALTER 加 REFERENCES 列（顺序保证外键真实生效，已实测）。

CREATE TABLE users (
    id                   TEXT PRIMARY KEY,
    username             TEXT NOT NULL UNIQUE,
    password_hash        TEXT NOT NULL,
    salt                 TEXT NOT NULL,
    role                 TEXT NOT NULL CHECK (role IN ('admin', 'analyst', 'viewer')),
    status               TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'disabled')),
    must_change_password INTEGER NOT NULL DEFAULT 0 CHECK (must_change_password IN (0, 1)),
    failed_login_count   INTEGER NOT NULL DEFAULT 0 CHECK (failed_login_count >= 0),
    locked_until         TEXT,
    created_at           TEXT NOT NULL,
    updated_at           TEXT NOT NULL
);

CREATE TABLE user_sessions (
    id           TEXT PRIMARY KEY,
    user_id      TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    token_hash   TEXT NOT NULL UNIQUE CHECK (length(token_hash) = 64),
    expires_at   TEXT NOT NULL,
    revoked_at   TEXT,
    created_at   TEXT NOT NULL,
    last_seen_at TEXT
);

CREATE TABLE audit_logs (
    id             TEXT PRIMARY KEY,
    actor_user_id  TEXT REFERENCES users(id) ON DELETE RESTRICT,
    action         TEXT NOT NULL,
    target_type    TEXT,
    target_id      TEXT,
    result         TEXT NOT NULL CHECK (result IN ('success', 'fail', 'pending')),
    detail_json    TEXT,
    created_at     TEXT NOT NULL
);

ALTER TABLE datasets ADD COLUMN owner_user_id TEXT REFERENCES users(id) ON DELETE SET NULL;
ALTER TABLE datasets ADD COLUMN visibility TEXT CHECK (visibility IN ('private', 'team'));

CREATE INDEX idx_user_sessions_user    ON user_sessions(user_id);
CREATE INDEX idx_user_sessions_expires ON user_sessions(expires_at);
CREATE INDEX idx_audit_actor           ON audit_logs(actor_user_id);
CREATE INDEX idx_audit_created         ON audit_logs(created_at);
CREATE INDEX idx_users_role            ON users(role);
CREATE INDEX idx_datasets_owner        ON datasets(owner_user_id);
