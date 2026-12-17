"""DP-118 AccountService 单元测试（TC-118-09/13/14/17/19/22 服务层口径）。

口径：创建账号（scrypt 自描述串存储、首登强制改密、审计同事务）、重置密码清零解锁、
停用即吊销会话 + 终止非终态 run（EX-049，Q-D118-C A）、自我保护与最后一个管理员保护
（Q-D118-D A）、敏感档审计写失败整体回滚（Q-D118-A，fail-closed）。
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import pytest

from datapilot.api.errors import ApiError
from datapilot.infrastructure.db.connection import connect_metadata
from datapilot.infrastructure.db.migrations import apply_migrations
from datapilot.repositories.audit_repository import AuditRepository
from datapilot.services.account_service import AccountService
from datapilot.services.audit_service import AuditWriteError
from datapilot.services.password_hasher import PasswordHasher
from datapilot.services.session_service import SessionContext, SessionService

FAST = {"n": 2**10, "r": 8, "p": 1}
T0 = datetime(2026, 12, 1, 12, 0, 0, tzinfo=timezone.utc)
PLAIN = "correct-horse-1"


def _db(tmp_path: Path) -> Path:
    db_path = tmp_path / "data" / "metadata.db"
    conn = connect_metadata(db_path)
    try:
        apply_migrations(conn)
    finally:
        conn.close()
    return db_path


def _actor(user_id: str = "adm-1", role: str = "admin") -> SessionContext:
    return SessionContext(
        session_id="s-1", user_id=user_id, role=role,
        status="active", must_change_password=False,
    )


def _seed_user(
    db_path: Path,
    *,
    user_id: str,
    username: str,
    password: str = PLAIN,
    role: str = "analyst",
    status: str = "active",
    must_change: int = 0,
    failed: int = 0,
    locked_until: str | None = None,
) -> None:
    encoded = PasswordHasher(**FAST).hash(password)
    conn = connect_metadata(db_path)
    try:
        conn.execute(
            "INSERT INTO users (id, username, password_hash, salt, role, status,"
            " must_change_password, failed_login_count, locked_until,"
            " created_at, updated_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                user_id, username, encoded, encoded.split("$")[4], role, status,
                must_change, failed, locked_until,
                T0.isoformat(), T0.isoformat(),
            ),
        )
        conn.commit()
    finally:
        conn.close()


def _user_row(db_path: Path, user_id: str) -> dict:
    conn = connect_metadata(db_path)
    try:
        row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        assert row is not None, user_id
        return dict(row)
    finally:
        conn.close()


def _audit_rows(db_path: Path, action: str) -> list[dict]:
    conn = connect_metadata(db_path)
    try:
        return [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM audit_logs WHERE action = ?", (action,)
            )
        ]
    finally:
        conn.close()


def _seed_actor(db_path: Path) -> None:
    """铺底：审计 actor 外键要求 users 行真实存在（同 TC-117 铺底口径）。"""
    _seed_user(db_path, user_id="adm-1", username="root", role="admin")


def _seed_runs(db_path: Path, owner_id: str, states: dict[str, str]) -> None:
    """铺底：owner 名下数据集 + 若干 run（含中间态与挂起澄清态）。"""
    conn = connect_metadata(db_path)
    try:
        conn.execute(
            "INSERT OR IGNORE INTO source_files (id, original_name,"
            " stored_relative_path, size_bytes, mime_type, sha256, created_at)"
            " VALUES ('sf-u1','o.csv','data/o.csv',1,'text/csv',?, ?)",
            ("a" * 64, T0.isoformat()),
        )
        conn.execute(
            "INSERT INTO datasets (id, source_file_id, name, kind, status,"
            " created_at, updated_at, owner_user_id, visibility)"
            " VALUES ('ds-u1','sf-u1','数据U1','business','ready', ?, ?, ?, 'private')",
            (T0.isoformat(), T0.isoformat(), owner_id),
        )
        conn.execute(
            "INSERT INTO analysis_sessions (id, dataset_id, status, created_at, updated_at)"
            " VALUES ('as-u1','ds-u1','active', ?, ?)",
            (T0.isoformat(), T0.isoformat()),
        )
        conn.execute(
            "INSERT INTO conversation_turns (id, session_id, sequence, user_question,"
            " clarification_round, created_at) VALUES ('ct-u1','as-u1',1,'问',0, ?)",
            (T0.isoformat(),),
        )
        for run_id, state in states.items():
            conn.execute(
                "INSERT INTO runs (id, turn_id, dataset_id, data_version, state,"
                " client_turn_id) VALUES (?, 'ct-u1', 'ds-u1', 1, ?, ?)",
                (run_id, state, f"client-{run_id}"),
            )
        conn.commit()
    finally:
        conn.close()


def _run_row(db_path: Path, run_id: str) -> dict:
    conn = connect_metadata(db_path)
    try:
        row = conn.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()
        assert row is not None, run_id
        return dict(row)
    finally:
        conn.close()


# ---- 创建账号（TC-118-09/14 服务层）---------------------------------------


def test_create_user_scrypt_forced_change_and_audit(tmp_path: Path) -> None:
    """创建账号：scrypt 自描述串、盐一致、首登强制改密、敏感档审计同事务落行；
    明文口令不出现在 users/audit 任何列。"""
    db_path = _db(tmp_path)
    _seed_actor(db_path)
    service = AccountService(db_path, hasher=PasswordHasher(**FAST))

    created = service.create_user(
        _actor(), username="bob", password="initial-pass-1",
        role="analyst", now=T0,
    )

    row = _user_row(db_path, created["user_id"])
    assert row["username"] == "bob"
    assert row["role"] == "analyst"
    assert row["password_hash"].startswith("scrypt$")
    assert row["salt"] == row["password_hash"].split("$")[4]
    assert row["must_change_password"] == 1
    assert "initial-pass-1" not in str(row)

    rows = _audit_rows(db_path, "user.create")
    assert len(rows) == 1
    assert rows[0]["result"] == "success"
    assert rows[0]["actor_user_id"] == "adm-1"
    assert rows[0]["target_id"] == created["user_id"]
    assert "initial-pass-1" not in (rows[0]["detail_json"] or "")


def test_create_user_duplicate_username_rejected(tmp_path: Path) -> None:
    db_path = _db(tmp_path)
    _seed_actor(db_path)
    service = AccountService(db_path, hasher=PasswordHasher(**FAST))
    service.create_user(_actor(), username="bob", password=PLAIN, role="viewer", now=T0)

    with pytest.raises(ApiError) as exc:
        service.create_user(_actor(), username="bob", password=PLAIN, role="viewer", now=T0)
    assert exc.value.code == "USERNAME_TAKEN"
    assert exc.value.status_code == 409


def test_create_user_policy_and_format_rejected(tmp_path: Path) -> None:
    db_path = _db(tmp_path)
    _seed_actor(db_path)
    service = AccountService(db_path, hasher=PasswordHasher(**FAST))

    with pytest.raises(ApiError) as exc:
        service.create_user(_actor(), username="bob", password="short", role="viewer", now=T0)
    assert exc.value.code == "PASSWORD_POLICY"

    with pytest.raises(ApiError) as exc:
        service.create_user(_actor(), username="a b!", password=PLAIN, role="viewer", now=T0)
    assert exc.value.code == "USERNAME_INVALID"

    with pytest.raises(ApiError) as exc:
        service.create_user(_actor(), username="eve", password=PLAIN, role="hacker", now=T0)
    assert exc.value.code == "ROLE_INVALID"


# ---- 重置密码（TC-118-13 服务层）-----------------------------------------


def test_reset_password_clears_lock_revokes_sessions(tmp_path: Path) -> None:
    db_path = _db(tmp_path)
    _seed_actor(db_path)
    _seed_user(
        db_path, user_id="u-bob", username="bob",
        failed=5, locked_until="2099-01-01T00:00:00+00:00",
    )
    sessions = SessionService(db_path, session_ttl_hours=8)
    token_old, _ = sessions.issue("u-bob", T0)
    service = AccountService(
        db_path, hasher=PasswordHasher(**FAST), session_service=sessions,
    )

    service.reset_password(
        _actor(), user_id="u-bob", new_password="brand-new-pass", now=T0,
    )

    row = _user_row(db_path, "u-bob")
    assert row["must_change_password"] == 1
    assert row["failed_login_count"] == 0
    assert row["locked_until"] is None
    assert row["password_hash"].startswith("scrypt$")

    # 旧会话全部失效（SEC-013）
    from datapilot.services.session_service import SESSION_INVALID, SessionError

    with pytest.raises(SessionError) as exc:
        sessions.validate(token_old, T0)
    assert exc.value.code == SESSION_INVALID

    rows = _audit_rows(db_path, "user.password.reset")
    assert len(rows) == 1 and rows[0]["result"] == "success"
    assert "brand-new-pass" not in (rows[0]["detail_json"] or "")


# ---- 停用即会话失效 + 运行终止（TC-118-19，EX-049）------------------------


def test_disable_user_revokes_sessions_and_terminates_runs(tmp_path: Path) -> None:
    db_path = _db(tmp_path)
    _seed_actor(db_path)
    _seed_user(db_path, user_id="u-bob", username="bob")
    _seed_runs(db_path, "u-bob", {"run-exec": "EXECUTING", "run-clar": "PENDING_CLARIFICATION"})
    sessions = SessionService(db_path)
    token, _ = sessions.issue("u-bob", T0)
    service = AccountService(
        db_path, hasher=PasswordHasher(**FAST), session_service=sessions,
    )

    service.disable_user(_actor(), user_id="u-bob", now=T0)

    assert _user_row(db_path, "u-bob")["status"] == "disabled"
    # 会话全部吊销
    from datapilot.services.session_service import SessionError

    with pytest.raises(SessionError):
        sessions.validate(token, T0)
    # 执行中 run 终止为 FAILED 并留事件（Q-D118-C A）
    run = _run_row(db_path, "run-exec")
    assert run["state"] == "FAILED"
    assert run["error_code"] == "ACCOUNT_DISABLED"
    conn = connect_metadata(db_path)
    try:
        events = conn.execute(
            "SELECT * FROM run_events WHERE run_id = 'run-exec'"
        ).fetchall()
    finally:
        conn.close()
    assert any(e["message_code"] == "ACCOUNT_DISABLED" for e in events)
    # 挂起澄清 run 按状态机口径保留（不可再恢复）
    assert _run_row(db_path, "run-clar")["state"] == "PENDING_CLARIFICATION"
    # 名下数据保留（BR-129）
    conn = connect_metadata(db_path)
    try:
        assert conn.execute("SELECT COUNT(*) FROM datasets").fetchone()[0] == 1
    finally:
        conn.close()
    rows = _audit_rows(db_path, "user.disable")
    assert len(rows) == 1 and rows[0]["result"] == "success"


# ---- 自我保护与最后一个管理员保护（TC-118-22，Q-D118-D A）-----------------


def test_disable_and_demote_self_forbidden(tmp_path: Path) -> None:
    db_path = _db(tmp_path)
    _seed_user(db_path, user_id="adm-1", username="root", role="admin")
    service = AccountService(db_path, hasher=PasswordHasher(**FAST))

    with pytest.raises(ApiError) as exc:
        service.disable_user(_actor("adm-1"), user_id="adm-1", now=T0)
    assert exc.value.code == "SELF_MANAGEMENT_FORBIDDEN"
    assert exc.value.status_code == 400

    with pytest.raises(ApiError) as exc:
        service.update_role(_actor("adm-1"), user_id="adm-1", role="viewer", now=T0)
    assert exc.value.code == "SELF_MANAGEMENT_FORBIDDEN"

    row = _user_row(db_path, "adm-1")
    assert row["status"] == "active" and row["role"] == "admin"


def test_last_admin_protected(tmp_path: Path) -> None:
    """最后一个管理员不可被停用/降级（不变式；actor 行被直接降级的铺底
    构造出"目标是最后一个管理员"的判定场景）。"""
    db_path = _db(tmp_path)
    _seed_user(db_path, user_id="adm-1", username="root", role="admin")
    _seed_user(db_path, user_id="adm-2", username="root2", role="admin")
    conn = connect_metadata(db_path)
    try:
        conn.execute("UPDATE users SET role = 'analyst' WHERE id = 'adm-1'")
        conn.commit()
    finally:
        conn.close()
    service = AccountService(db_path, hasher=PasswordHasher(**FAST))

    with pytest.raises(ApiError) as exc:
        service.disable_user(_actor("adm-1"), user_id="adm-2", now=T0)
    assert exc.value.code == "LAST_ADMIN_PROTECTED"
    assert exc.value.status_code == 409

    with pytest.raises(ApiError) as exc:
        service.update_role(_actor("adm-1"), user_id="adm-2", role="viewer", now=T0)
    assert exc.value.code == "LAST_ADMIN_PROTECTED"

    assert _user_row(db_path, "adm-2")["status"] == "active"


# ---- 敏感档审计 fail-closed（TC-118-17 服务层，Q-D118-A）------------------


def test_sensitive_audit_failure_rolls_back_create(tmp_path: Path, monkeypatch) -> None:
    db_path = _db(tmp_path)
    _seed_actor(db_path)
    service = AccountService(db_path, hasher=PasswordHasher(**FAST))

    def _boom(*args, **kwargs):
        raise RuntimeError("injected audit failure")

    monkeypatch.setattr(AuditRepository, "insert", _boom)

    with pytest.raises(AuditWriteError):
        service.create_user(_actor(), username="bob", password=PLAIN, role="viewer", now=T0)

    conn = connect_metadata(db_path)
    try:
        count = conn.execute(
            "SELECT COUNT(*) FROM users WHERE id != 'adm-1'"
        ).fetchone()[0]
    finally:
        conn.close()
    assert count == 0  # 无副作用残留：账号未创建


# ---- 列表无敏感字段（TC-118-05 契约）--------------------------------------


def test_list_users_without_secrets(tmp_path: Path) -> None:
    db_path = _db(tmp_path)
    _seed_user(db_path, user_id="u-bob", username="bob")
    service = AccountService(db_path, hasher=PasswordHasher(**FAST))

    users = service.list_users(_actor())

    assert any(u["username"] == "bob" for u in users)
    for u in users:
        assert "password_hash" not in u and "salt" not in u
