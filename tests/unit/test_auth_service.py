"""DP-114 AuthService 单元测试（TC-114-04～10/15，BR-127/128、SEC-012/014、AR-T25）。

口径：防账号枚举（统一 AUTH_INVALID_CREDENTIALS + 等价 scrypt 计算，Q-D114-A 选 A）、
失败计数与置锁同事务原子完成（5 次锁 10 分钟）、锁到期自动恢复、渐进重哈希、
首登改密标记、口令策略（Q-D114-B 选 A：≥8 字符且与旧口令不同）。
"""

from __future__ import annotations

import sqlite3
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

from datapilot.config import Settings
from datapilot.infrastructure.db.connection import connect_metadata
from datapilot.infrastructure.db.migrations import apply_migrations
from datapilot.services.auth_service import (
    AUTH_DISABLED,
    AUTH_INVALID_CREDENTIALS,
    AUTH_LOCKED,
    PASSWORD_POLICY,
    AuthService,
)
from datapilot.services.password_hasher import PasswordHasher

T0 = datetime(2026, 12, 1, 12, 0, 0, tzinfo=timezone.utc)
UNIFIED_MESSAGE = "用户名或口令错误"

# 测试用小参数（N=2^10）：scrypt 正确性与 N 无关，小参数让并发回归速度可控。
FAST = {"n": 2**10, "r": 8, "p": 1}


class CountingHasher(PasswordHasher):
    """记录 verify 调用次数，用于证明防计时侧信道的等价 scrypt 计算真实发生。"""

    def __init__(self, **kwargs: int) -> None:
        super().__init__(**kwargs)
        self.verify_calls = 0

    def verify(self, password: str, encoded: str) -> bool:  # type: ignore[override]
        self.verify_calls += 1
        return super().verify(password, encoded)


def _open(tmp_path: Path) -> sqlite3.Connection:
    conn = connect_metadata(tmp_path / "data" / "metadata.db")
    apply_migrations(conn)
    return conn


def _create_user(
    conn: sqlite3.Connection,
    hasher: PasswordHasher,
    *,
    user_id: str = "u1",
    username: str = "alice",
    password: str = "correct-horse-1",
    role: str = "analyst",
    status: str = "active",
    must_change: int = 0,
) -> str:
    encoded = hasher.hash(password)
    salt = encoded.split("$")[4]
    conn.execute(
        "INSERT INTO users (id, username, password_hash, salt, role, status,"
        " must_change_password, failed_login_count, locked_until, created_at, updated_at)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, 0, NULL, ?, ?)",
        (user_id, username, encoded, salt, role, status, must_change,
         T0.isoformat(), T0.isoformat()),
    )
    conn.commit()
    return encoded


def _user_row(conn: sqlite3.Connection, user_id: str = "u1") -> sqlite3.Row:
    row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    assert row is not None
    return row


def test_login_success_clears_counter_and_issues_session(tmp_path: Path) -> None:
    """TC-114-05：登录成功 → 计数清零、签发会话、返回 must_change_password。"""
    conn = _open(tmp_path)
    try:
        hasher = PasswordHasher(**FAST)
        _create_user(conn, hasher)
        conn.execute("UPDATE users SET failed_login_count = 3 WHERE id = 'u1'")
        conn.commit()
        auth = AuthService(tmp_path / "data" / "metadata.db", hasher=hasher)

        outcome = auth.login("alice", "correct-horse-1", T0)

        assert outcome.ok is True
        assert outcome.error_code is None
        assert outcome.user_id == "u1"
        assert outcome.role == "analyst"
        assert outcome.must_change_password is False
        assert outcome.token  # 明文令牌只在签发返回值出现一次
        row = _user_row(conn)
        assert row["failed_login_count"] == 0
        assert row["locked_until"] is None
        session = conn.execute("SELECT * FROM user_sessions").fetchone()
        assert session is not None
        assert outcome.audit_event is not None
        assert outcome.audit_event["result"] == "success"
    finally:
        conn.close()


def test_login_success_returns_must_change_flag(tmp_path: Path) -> None:
    """TC-114-05/14：must_change_password=1 → 登录返回改密标记。"""
    conn = _open(tmp_path)
    try:
        hasher = PasswordHasher(**FAST)
        _create_user(conn, hasher, must_change=1)
        auth = AuthService(tmp_path / "data" / "metadata.db", hasher=hasher)

        outcome = auth.login("alice", "correct-horse-1", T0)

        assert outcome.ok is True
        assert outcome.must_change_password is True
    finally:
        conn.close()


def test_login_triggers_progressive_rehash(tmp_path: Path) -> None:
    """TC-114-04：存旧参数串登录成功 → 渐进重哈希为当前策略参数（用户无感）。"""
    conn = _open(tmp_path)
    try:
        old_hasher = PasswordHasher(**FAST)
        current_hasher = PasswordHasher(n=2**11, r=8, p=1)
        old_encoded = _create_user(conn, old_hasher)
        auth = AuthService(tmp_path / "data" / "metadata.db", hasher=current_hasher)

        outcome = auth.login("alice", "correct-horse-1", T0)

        assert outcome.ok is True
        row = _user_row(conn)
        assert row["password_hash"] != old_encoded
        assert row["password_hash"].split("$")[1] == "2048"  # 当前策略参数
        assert row["salt"] == row["password_hash"].split("$")[4]
        assert current_hasher.verify("correct-horse-1", row["password_hash"]) is True
    finally:
        conn.close()


def test_nonexistent_user_and_wrong_password_indistinguishable(tmp_path: Path) -> None:
    """TC-114-06：账号不存在 vs 口令错误 → 同错误码同文案，且均执行等价 scrypt 计算。"""
    conn = _open(tmp_path)
    try:
        hasher = CountingHasher(**FAST)
        _create_user(conn, hasher)
        auth = AuthService(tmp_path / "data" / "metadata.db", hasher=hasher)

        missing = auth.login("nobody", "any-password-1", T0)
        wrong = auth.login("alice", "wrong-password-1", T0)

        assert missing.error_code == wrong.error_code == AUTH_INVALID_CREDENTIALS
        assert missing.error_message == wrong.error_message == UNIFIED_MESSAGE
        assert missing.ok is wrong.ok is False
        # 防计时侧信道：账号不存在时也执行了一次等价 scrypt 计算
        assert hasher.verify_calls == 2
        # 仅账号存在时才累加失败计数
        assert _user_row(conn)["failed_login_count"] == 1
    finally:
        conn.close()


def test_lockout_on_fifth_failure(tmp_path: Path) -> None:
    """TC-114-07：第 4 次失败不锁；第 5 次失败同事务置锁 locked_until=now+10min。"""
    conn = _open(tmp_path)
    try:
        hasher = PasswordHasher(**FAST)
        _create_user(conn, hasher)
        auth = AuthService(tmp_path / "data" / "metadata.db", hasher=hasher)

        for _ in range(4):
            assert auth.login("alice", "wrong-password-1", T0).error_code == AUTH_INVALID_CREDENTIALS
        assert _user_row(conn)["locked_until"] is None

        fifth = auth.login("alice", "wrong-password-1", T0)
        assert fifth.error_code == AUTH_INVALID_CREDENTIALS
        row = _user_row(conn)
        assert row["failed_login_count"] == 5
        expected = (T0 + timedelta(minutes=10)).isoformat()
        assert row["locked_until"] == expected
        assert fifth.locked_remaining_seconds == 600
    finally:
        conn.close()


def test_locked_period_rejects_with_remaining_seconds(tmp_path: Path) -> None:
    """TC-114-08：锁定期内尝试（口令正确也拒绝）→ AUTH_LOCKED + 剩余秒数。"""
    conn = _open(tmp_path)
    try:
        hasher = PasswordHasher(**FAST)
        _create_user(conn, hasher)
        auth = AuthService(tmp_path / "data" / "metadata.db", hasher=hasher)
        for _ in range(5):
            auth.login("alice", "wrong-password-1", T0)

        outcome = auth.login("alice", "correct-horse-1", T0 + timedelta(minutes=1))

        assert outcome.error_code == AUTH_LOCKED
        assert outcome.ok is False
        assert outcome.locked_remaining_seconds == 540  # 10min - 1min
    finally:
        conn.close()


def test_lock_expiry_auto_recovers_and_clears_counter(tmp_path: Path) -> None:
    """TC-114-08：锁到期后尝试 → 自动恢复且计数清零（假时钟前进 11 分钟）。"""
    conn = _open(tmp_path)
    try:
        hasher = PasswordHasher(**FAST)
        _create_user(conn, hasher)
        auth = AuthService(tmp_path / "data" / "metadata.db", hasher=hasher)
        for _ in range(5):
            auth.login("alice", "wrong-password-1", T0)

        outcome = auth.login("alice", "correct-horse-1", T0 + timedelta(minutes=11))

        assert outcome.ok is True
        row = _user_row(conn)
        assert row["failed_login_count"] == 0
        assert row["locked_until"] is None
    finally:
        conn.close()


def test_concurrent_failed_logins_do_not_bypass_threshold(tmp_path: Path) -> None:
    """TC-114-09 / AR-T25：并发 6 线程失败登录，计数+置锁原子，阈值不被绕过。"""
    db_path = tmp_path / "data" / "metadata.db"
    conn = _open(tmp_path)
    try:
        hasher = PasswordHasher(**FAST)
        _create_user(conn, hasher)

        barrier = threading.Barrier(6)
        errors: list[BaseException] = []

        def _fail_login() -> None:
            try:
                barrier.wait(timeout=10)
                local_auth = AuthService(db_path, hasher=PasswordHasher(**FAST))
                outcome = local_auth.login("alice", "wrong-password-1", T0)
                # 并发下后到线程可能命中已置锁状态（AUTH_LOCKED）——两者都证明阈值未被绕过
                assert outcome.error_code in (AUTH_INVALID_CREDENTIALS, AUTH_LOCKED)
            except BaseException as exc:  # noqa: BLE001 - 收集线程异常
                errors.append(exc)

        threads = [threading.Thread(target=_fail_login) for _ in range(6)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=30)

        assert not errors, f"并发线程异常: {errors}"
        row = _user_row(conn)
        assert row["failed_login_count"] >= 5  # 阈值不被并发绕过
        assert row["locked_until"] is not None  # 必须已置锁
    finally:
        conn.close()


def test_disabled_account_login_rejected(tmp_path: Path) -> None:
    """TC-114-10：停用账号登录 → AUTH_DISABLED（EX-047/049 语义）。"""
    conn = _open(tmp_path)
    try:
        hasher = PasswordHasher(**FAST)
        _create_user(conn, hasher, status="disabled")
        auth = AuthService(tmp_path / "data" / "metadata.db", hasher=hasher)

        outcome = auth.login("alice", "correct-horse-1", T0)

        assert outcome.error_code == AUTH_DISABLED
        assert outcome.ok is False
    finally:
        conn.close()


def test_password_policy_rejects_weak_or_reused(tmp_path: Path) -> None:
    """TC-114-15（Q-D114-B 选 A）：空/过短/与旧口令相同 → PASSWORD_POLICY；合规通过。"""
    conn = _open(tmp_path)
    try:
        hasher = PasswordHasher(**FAST)
        _create_user(conn, hasher)
        auth = AuthService(tmp_path / "data" / "metadata.db", hasher=hasher)

        for weak in ("", "1234567", "correct-horse-1"):  # 空 / 7 字符 / 与旧口令相同
            outcome = auth.change_password("u1", "correct-horse-1", weak, T0)
            assert outcome.error_code == PASSWORD_POLICY, weak
            assert outcome.ok is False

        outcome = auth.change_password("u1", "correct-horse-1", "brand-new-pass-2", T0)
        assert outcome.ok is True
    finally:
        conn.close()


def test_change_password_revokes_all_sessions_and_clears_flag(tmp_path: Path) -> None:
    """TC-114-13/14：改密成功 → 清首登标记 + 吊销该用户全部会话（SEC-013）。"""
    conn = _open(tmp_path)
    try:
        hasher = PasswordHasher(**FAST)
        _create_user(conn, hasher, must_change=1)
        auth = AuthService(tmp_path / "data" / "metadata.db", hasher=hasher)
        first = auth.login("alice", "correct-horse-1", T0)
        second = auth.login("alice", "correct-horse-1", T0)

        outcome = auth.change_password("u1", "correct-horse-1", "brand-new-pass-2", T0)

        assert outcome.ok is True
        row = _user_row(conn)
        assert row["must_change_password"] == 0
        assert hasher.verify("brand-new-pass-2", row["password_hash"]) is True
        revoked = conn.execute(
            "SELECT revoked_at FROM user_sessions WHERE user_id = 'u1'"
        ).fetchall()
        assert len(revoked) == 2
        assert all(item["revoked_at"] is not None for item in revoked)
        assert first.token and second.token  # 旧令牌已全部失效（validate 见集成测试）
    finally:
        conn.close()


def test_change_password_rejects_wrong_old_password_and_disabled_user(tmp_path: Path) -> None:
    """异常边界：旧口令错误 → AUTH_INVALID_CREDENTIALS；停用账号改密 → AUTH_DISABLED。"""
    conn = _open(tmp_path)
    try:
        hasher = PasswordHasher(**FAST)
        _create_user(conn, hasher)
        auth = AuthService(tmp_path / "data" / "metadata.db", hasher=hasher)

        wrong = auth.change_password("u1", "not-the-old-one", "brand-new-pass-2", T0)
        assert wrong.error_code == AUTH_INVALID_CREDENTIALS

        conn.execute("UPDATE users SET status = 'disabled' WHERE id = 'u1'")
        conn.commit()
        disabled = auth.change_password("u1", "correct-horse-1", "brand-new-pass-2", T0)
        assert disabled.error_code == AUTH_DISABLED
    finally:
        conn.close()


def test_settings_auth_defaults() -> None:
    """配置三参数进 Settings（可配置）：默认 5 次 / 10 分钟 / 8 小时（BR-128/TS-20）。"""
    settings = Settings(_env_file=None)  # 隔离开发者本地 .env
    assert settings.auth_max_failed_logins == 5
    assert settings.auth_lockout_minutes == 10
    assert settings.auth_session_ttl_hours == 8
