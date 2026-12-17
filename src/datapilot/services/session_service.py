"""DP-114：会话服务（FR-069、SEC-013 / TC-COL-09）。

令牌 secrets.token_urlsafe(32)（256 位熵），明文只在签发返回值出现一次；
库中只存 SHA-256 十六进制 64 位哈希；过期/已撤销/用户停用任一命中即拒绝；
validate 顺带更新 last_seen_at；登出/改密/停用即吊销（revoked_at 置值）。
"""

from __future__ import annotations

import hashlib
import secrets
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from uuid import uuid4

from datapilot.infrastructure.db.connection import connect_metadata, transaction

SESSION_INVALID = "SESSION_INVALID"
SESSION_EXPIRED = "SESSION_EXPIRED"
AUTH_DISABLED = "AUTH_DISABLED"

DEFAULT_SESSION_TTL_HOURS = 8


class SessionError(Exception):
    """会话校验失败；code ∈ {SESSION_INVALID, SESSION_EXPIRED, AUTH_DISABLED}。"""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class SessionContext:
    session_id: str
    user_id: str
    role: str
    status: str
    must_change_password: bool


def _token_hash(token: str) -> str:
    """令牌指纹：只存 SHA-256 十六进制 64 位（TC-COL-09 库中无明文令牌）。"""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _iso(now: datetime) -> str:
    return now.isoformat(timespec="seconds")


class SessionService:
    def __init__(
        self,
        metadata_db_path: Path,
        *,
        session_ttl_hours: int = DEFAULT_SESSION_TTL_HOURS,
    ) -> None:
        self._db_path = metadata_db_path
        self._ttl_hours = session_ttl_hours

    def issue(
        self,
        user_id: str,
        now: datetime,
        *,
        connection: sqlite3.Connection | None = None,
    ) -> tuple[str, dict[str, str]]:
        """签发会话：返回明文令牌（只出现这一次）与会话行摘要。"""
        token = secrets.token_urlsafe(32)
        session_id = uuid4().hex
        expires_at = _iso(now + timedelta(hours=self._ttl_hours))

        def _insert(conn: sqlite3.Connection) -> None:
            conn.execute(
                "INSERT INTO user_sessions (id, user_id, token_hash, expires_at, created_at)"
                " VALUES (?, ?, ?, ?, ?)",
                (session_id, user_id, _token_hash(token), expires_at, _iso(now)),
            )

        if connection is None:
            with connect_metadata(self._db_path) as conn:
                with transaction(conn):
                    _insert(conn)
        else:
            _insert(connection)
        return token, {"id": session_id, "user_id": user_id, "expires_at": expires_at}

    def validate(
        self,
        token: str,
        now: datetime,
        *,
        connection: sqlite3.Connection | None = None,
    ) -> SessionContext:
        """校验令牌并顺带更新 last_seen_at；过期/撤销/停用分别拒绝。"""

        def _run(conn: sqlite3.Connection) -> SessionContext:
            row = conn.execute(
                "SELECT s.id AS session_id, s.expires_at, s.revoked_at, s.user_id,"
                "       u.role, u.status, u.must_change_password"
                " FROM user_sessions s JOIN users u ON u.id = s.user_id"
                " WHERE s.token_hash = ?",
                (_token_hash(token) if token else "",),
            ).fetchone()
            if row is None:
                raise SessionError(SESSION_INVALID)
            if row["revoked_at"] is not None:
                raise SessionError(SESSION_INVALID)
            if datetime.fromisoformat(row["expires_at"]) <= now:
                raise SessionError(SESSION_EXPIRED)
            if row["status"] != "active":
                raise SessionError(AUTH_DISABLED)
            conn.execute(
                "UPDATE user_sessions SET last_seen_at = ? WHERE id = ?",
                (_iso(now), row["session_id"]),
            )
            return SessionContext(
                session_id=row["session_id"],
                user_id=row["user_id"],
                role=row["role"],
                status=row["status"],
                must_change_password=bool(row["must_change_password"]),
            )

        if connection is None:
            with connect_metadata(self._db_path) as conn:
                with transaction(conn):
                    return _run(conn)
        return _run(connection)

    def revoke(
        self,
        session_id: str,
        now: datetime,
        *,
        connection: sqlite3.Connection | None = None,
    ) -> None:
        """按会话 ID 撤销（置 revoked_at，幂等）。"""

        def _run(conn: sqlite3.Connection) -> None:
            conn.execute(
                "UPDATE user_sessions SET revoked_at = ? WHERE id = ? AND revoked_at IS NULL",
                (_iso(now), session_id),
            )

        self._with_connection(connection, _run)

    def revoke_by_token(
        self,
        token: str,
        now: datetime,
        *,
        connection: sqlite3.Connection | None = None,
    ) -> None:
        """按明文令牌撤销（登出场景）。"""

        def _run(conn: sqlite3.Connection) -> None:
            conn.execute(
                "UPDATE user_sessions SET revoked_at = ?"
                " WHERE token_hash = ? AND revoked_at IS NULL",
                (_iso(now), _token_hash(token) if token else ""),
            )

        self._with_connection(connection, _run)

    def revoke_all_for_user(
        self,
        user_id: str,
        now: datetime,
        *,
        connection: sqlite3.Connection | None = None,
    ) -> None:
        """吊销该用户全部有效会话（登出/改密/停用即失效，SEC-013）。"""

        def _run(conn: sqlite3.Connection) -> None:
            conn.execute(
                "UPDATE user_sessions SET revoked_at = ?"
                " WHERE user_id = ? AND revoked_at IS NULL",
                (_iso(now), user_id),
            )

        self._with_connection(connection, _run)

    def _with_connection(self, connection, run) -> None:
        if connection is None:
            with connect_metadata(self._db_path) as conn:
                with transaction(conn):
                    run(conn)
        else:
            run(connection)
