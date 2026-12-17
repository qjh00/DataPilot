"""DP-114 SessionService 集成测试（TC-114-10～14/16，SEC-013、TC-COL-08/09）。

口径：令牌 secrets.token_urlsafe(32) 明文只出现一次、库中只存 SHA-256 十六进制哈希、
会话 8 小时过期、revoked_at/过期/用户停用任一命中即拒绝、改密/登出/停用吊销全部会话、
登录全流程日志零明文口令/零明文令牌（BR-127）。
"""

from __future__ import annotations

import logging
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from datapilot.infrastructure.db.connection import connect_metadata
from datapilot.infrastructure.db.migrations import apply_migrations
from datapilot.services.auth_service import AuthService
from datapilot.services.password_hasher import PasswordHasher
from datapilot.services.session_service import (
    AUTH_DISABLED,
    SESSION_EXPIRED,
    SESSION_INVALID,
    SessionError,
    SessionService,
)

T0 = datetime(2026, 12, 1, 12, 0, 0, tzinfo=timezone.utc)
TOKEN_PATTERN = re.compile(r"^[A-Za-z0-9_-]{43}$")  # token_urlsafe(32)
HEX64 = re.compile(r"^[0-9a-f]{64}$")
FAST = {"n": 2**10, "r": 8, "p": 1}
PLAIN_PASSWORD = "correct-horse-1"


def _open(tmp_path: Path) -> sqlite3.Connection:
    conn = connect_metadata(tmp_path / "data" / "metadata.db")
    apply_migrations(conn)
    return conn


def _create_user(
    conn: sqlite3.Connection,
    hasher: PasswordHasher,
    *,
    user_id: str = "u1",
    must_change: int = 0,
) -> None:
    encoded = hasher.hash(PLAIN_PASSWORD)
    conn.execute(
        "INSERT INTO users (id, username, password_hash, salt, role, status,"
        " must_change_password, failed_login_count, locked_until, created_at, updated_at)"
        " VALUES (?, 'alice', ?, ?, 'analyst', 'active', ?, 0, NULL, ?, ?)",
        (user_id, encoded, encoded.split("$")[4], must_change,
         T0.isoformat(), T0.isoformat()),
    )
    conn.commit()


def test_issue_stores_only_hash_and_expires_in_8h(tmp_path: Path) -> None:
    """TC-114-11（TC-COL-09）：令牌形态 token_urlsafe(32)；库中仅 64 位十六进制哈希；
    expires_at = now + 8h；库中任何位置无明文令牌。"""
    db_path = tmp_path / "data" / "metadata.db"
    conn = _open(tmp_path)
    try:
        hasher = PasswordHasher(**FAST)
        _create_user(conn, hasher)
        sessions = SessionService(db_path)

        token, session = sessions.issue("u1", T0)

        assert TOKEN_PATTERN.fullmatch(token), token
        row = conn.execute("SELECT * FROM user_sessions").fetchone()
        assert row is not None
        assert row["id"] == session["id"]
        assert HEX64.fullmatch(row["token_hash"])
        assert row["token_hash"] != token
        assert row["expires_at"] == (T0 + timedelta(hours=8)).isoformat()
        dumped = "|".join(str(value) for value in tuple(row))
        assert token not in dumped
    finally:
        conn.close()


def test_validate_success_updates_last_seen(tmp_path: Path) -> None:
    """TC-114-12：validate 通过 → 会话上下文完整；顺带更新 last_seen_at。"""
    db_path = tmp_path / "data" / "metadata.db"
    conn = _open(tmp_path)
    try:
        hasher = PasswordHasher(**FAST)
        _create_user(conn, hasher, must_change=1)
        sessions = SessionService(db_path)
        token, _ = sessions.issue("u1", T0)

        context = sessions.validate(token, T0 + timedelta(minutes=5))

        assert context.user_id == "u1"
        assert context.role == "analyst"
        assert context.status == "active"
        assert context.must_change_password is True
        row = conn.execute("SELECT last_seen_at FROM user_sessions").fetchone()
        assert row["last_seen_at"] == (T0 + timedelta(minutes=5)).isoformat()
    finally:
        conn.close()


def test_validate_expired_session_rejected(tmp_path: Path) -> None:
    """TC-114-12：过期会话 → SESSION_EXPIRED。"""
    db_path = tmp_path / "data" / "metadata.db"
    conn = _open(tmp_path)
    try:
        hasher = PasswordHasher(**FAST)
        _create_user(conn, hasher)
        sessions = SessionService(db_path)
        token, _ = sessions.issue("u1", T0)

        for later in (T0 + timedelta(hours=8), T0 + timedelta(hours=9)):
            try:
                sessions.validate(token, later)
                raise AssertionError("过期会话应被拒绝")
            except SessionError as exc:
                assert exc.code == SESSION_EXPIRED
    finally:
        conn.close()


def test_validate_revoked_session_rejected(tmp_path: Path) -> None:
    """TC-114-12：已撤销会话 → SESSION_INVALID。"""
    db_path = tmp_path / "data" / "metadata.db"
    conn = _open(tmp_path)
    try:
        hasher = PasswordHasher(**FAST)
        _create_user(conn, hasher)
        sessions = SessionService(db_path)
        token, session = sessions.issue("u1", T0)

        sessions.revoke_by_token(token, T0)
        try:
            sessions.validate(token, T0 + timedelta(minutes=1))
            raise AssertionError("已撤销会话应被拒绝")
        except SessionError as exc:
            assert exc.code == SESSION_INVALID

        sessions2 = SessionService(db_path)
        token2, session2 = sessions2.issue("u1", T0)
        sessions2.revoke(session2["id"], T0)
        try:
            sessions2.validate(token2, T0 + timedelta(minutes=1))
            raise AssertionError("按会话 ID 撤销后应被拒绝")
        except SessionError as exc:
            assert exc.code == SESSION_INVALID
        assert session["id"] != session2["id"]
    finally:
        conn.close()


def test_validate_unknown_token_rejected(tmp_path: Path) -> None:
    """TC-114-12：未知令牌 → SESSION_INVALID（不泄露内部状态）。"""
    db_path = tmp_path / "data" / "metadata.db"
    conn = _open(tmp_path)
    try:
        SessionService(db_path)
        try:
            SessionService(db_path).validate("no-such-token", T0)
            raise AssertionError("未知令牌应被拒绝")
        except SessionError as exc:
            assert exc.code == SESSION_INVALID
    finally:
        conn.close()


def test_validate_disabled_user_rejected(tmp_path: Path) -> None:
    """TC-114-10：停用后 validate → AUTH_DISABLED（EX-047/049 语义）。"""
    db_path = tmp_path / "data" / "metadata.db"
    conn = _open(tmp_path)
    try:
        hasher = PasswordHasher(**FAST)
        _create_user(conn, hasher)
        sessions = SessionService(db_path)
        token, _ = sessions.issue("u1", T0)

        conn.execute("UPDATE users SET status = 'disabled' WHERE id = 'u1'")
        conn.commit()
        try:
            sessions.validate(token, T0 + timedelta(minutes=1))
            raise AssertionError("停用用户会话应被拒绝")
        except SessionError as exc:
            assert exc.code == AUTH_DISABLED
    finally:
        conn.close()


def test_revoke_all_for_user_invalidates_all_tokens(tmp_path: Path) -> None:
    """TC-114-13：登出/改密/停用语义 = revoke_all_for_user → 全部旧令牌 validate 失败。"""
    db_path = tmp_path / "data" / "metadata.db"
    conn = _open(tmp_path)
    try:
        hasher = PasswordHasher(**FAST)
        _create_user(conn, hasher)
        sessions = SessionService(db_path)
        token1, _ = sessions.issue("u1", T0)
        token2, _ = sessions.issue("u1", T0)

        sessions.revoke_all_for_user("u1", T0)

        for token in (token1, token2):
            try:
                sessions.validate(token, T0 + timedelta(minutes=1))
                raise AssertionError("吊销后旧令牌应被拒绝")
            except SessionError as exc:
                assert exc.code == SESSION_INVALID
    finally:
        conn.close()


def test_first_login_change_password_full_flow(tmp_path: Path) -> None:
    """TC-114-14：首登改密全流程——标记置 1→登录返回标记→改密清标记+旧会话失效。"""
    db_path = tmp_path / "data" / "metadata.db"
    conn = _open(tmp_path)
    try:
        hasher = PasswordHasher(**FAST)
        _create_user(conn, hasher, must_change=1)
        auth = AuthService(db_path, hasher=hasher)
        sessions = SessionService(db_path)

        first = auth.login("alice", PLAIN_PASSWORD, T0)
        assert first.ok and first.must_change_password is True

        changed = auth.change_password("u1", PLAIN_PASSWORD, "brand-new-pass-2", T0)
        assert changed.ok is True
        try:
            sessions.validate(first.token or "", T0 + timedelta(minutes=1))
            raise AssertionError("改密后旧会话应失效")
        except SessionError as exc:
            assert exc.code == SESSION_INVALID

        second = auth.login("alice", "brand-new-pass-2", T0 + timedelta(minutes=2))
        assert second.ok and second.must_change_password is False
        assert sessions.validate(second.token or "", T0 + timedelta(minutes=3)).user_id == "u1"
    finally:
        conn.close()


def test_no_plaintext_secrets_in_logs(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    """TC-114-16（TC-COL-08）：登录全流程后扫日志——零明文口令/零明文令牌。"""
    db_path = tmp_path / "data" / "metadata.db"
    conn = _open(tmp_path)
    try:
        hasher = PasswordHasher(**FAST)
        _create_user(conn, hasher)
        auth = AuthService(db_path, hasher=hasher)
        sessions = SessionService(db_path)

        with caplog.at_level(logging.DEBUG):
            auth.login("alice", "wrong-password-1", T0)  # 失败
            outcome = auth.login("alice", PLAIN_PASSWORD, T0)  # 成功
            token = outcome.token or ""
            sessions.validate(token, T0 + timedelta(minutes=1))
            auth.change_password("u1", PLAIN_PASSWORD, "brand-new-pass-2", T0)
            sessions.revoke_all_for_user("u1", T0)

        assert caplog.records, "应捕获到日志记录"
        for record in caplog.records:
            message = record.getMessage()
            assert PLAIN_PASSWORD not in message
            assert "brand-new-pass-2" not in message
            assert token not in message
    finally:
        conn.close()
