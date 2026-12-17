"""DP-114：认证服务（FR-069/070、BR-127/128、SEC-012/014）。

防账号枚举（Q-D114-A 选 A）：账号不存在与口令错误统一 AUTH_INVALID_CREDENTIALS
+ 同文案，账号不存在时也执行一次等价 scrypt 计算（防计时侧信道）；
失败计数与置锁在同一事务原子完成（AR-T25）；登录成功渐进重哈希；
首登强制改密（Q-A3）；口令策略（Q-D114-B 选 A）：用户自设新口令 ≥8 字符且与旧口令不同。
时间全部注入 now 参数（测试可控）。
"""

from __future__ import annotations

import logging
import math
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from datapilot.infrastructure.db.connection import connect_metadata, transaction
from datapilot.services.password_hasher import PasswordHasher
from datapilot.services.session_service import SessionService

AUTH_INVALID_CREDENTIALS = "AUTH_INVALID_CREDENTIALS"
AUTH_LOCKED = "AUTH_LOCKED"
AUTH_DISABLED = "AUTH_DISABLED"
PASSWORD_POLICY = "PASSWORD_POLICY"

INVALID_CREDENTIALS_MESSAGE = "用户名或口令错误"
DISABLED_MESSAGE = "账号已停用"
PASSWORD_POLICY_MESSAGE = "新口令至少 8 个字符，且不能与旧口令相同"
MIN_PASSWORD_LENGTH = 8

DEFAULT_MAX_FAILED_LOGINS = 5
DEFAULT_LOCKOUT_MINUTES = 10

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class LoginOutcome:
    ok: bool
    error_code: str | None = None
    error_message: str | None = None
    locked_remaining_seconds: int | None = None
    user_id: str | None = None
    role: str | None = None
    must_change_password: bool = False
    token: str | None = None  # 明文令牌只在签发返回值出现一次（SEC-013）
    audit_event: dict[str, Any] | None = None  # 可审计事件信息（DP-117 消费，脱敏）


@dataclass(frozen=True)
class ChangePasswordOutcome:
    ok: bool
    error_code: str | None = None
    error_message: str | None = None
    audit_event: dict[str, Any] | None = None


def _iso(now: datetime) -> str:
    return now.isoformat(timespec="seconds")


class AuthService:
    def __init__(
        self,
        metadata_db_path: Path,
        *,
        hasher: PasswordHasher | None = None,
        session_service: SessionService | None = None,
        max_failed_logins: int = DEFAULT_MAX_FAILED_LOGINS,
        lockout_minutes: int = DEFAULT_LOCKOUT_MINUTES,
    ) -> None:
        self._db_path = metadata_db_path
        self._hasher = hasher or PasswordHasher()
        self._sessions = session_service or SessionService(metadata_db_path)
        self._max_failed_logins = max_failed_logins
        self._lockout_minutes = lockout_minutes
        # 防计时侧信道（SEC-014）：账号不存在时对固定串执行一次等价 scrypt 校验，
        # 让"账号不存在"与"口令错误"的响应耗时一致。
        self._dummy_encoded = self._hasher.hash("datapilot-dummy-password")

    def login(self, username: str, password: str, now: datetime) -> LoginOutcome:
        with connect_metadata(self._db_path) as conn:
            with transaction(conn):
                row = conn.execute(
                    "SELECT * FROM users WHERE username = ?", (username,)
                ).fetchone()
                if row is None:
                    self._hasher.verify(password, self._dummy_encoded)
                    return self._login_fail(
                        None, username, AUTH_INVALID_CREDENTIALS, INVALID_CREDENTIALS_MESSAGE
                    )
                if row["status"] != "active":
                    return self._login_fail(row["id"], username, AUTH_DISABLED, DISABLED_MESSAGE)
                locked = self._check_locked(conn, row, now)
                if locked is not None:
                    return locked
                if not self._hasher.verify(password, row["password_hash"]):
                    return self._register_failure(conn, row, username, now)
                return self._finish_login(conn, row, username, password, now)

    def change_password(
        self,
        user_id: str,
        old_password: str,
        new_password: str,
        now: datetime,
        *,
        allow_must_change_without_old: bool = False,
    ) -> ChangePasswordOutcome:
        # 口令策略（Q-D114-B 选 A）：只作用于用户自设口令（首登改密/改密）
        if len(new_password) < MIN_PASSWORD_LENGTH or new_password == old_password:
            return ChangePasswordOutcome(
                ok=False,
                error_code=PASSWORD_POLICY,
                error_message=PASSWORD_POLICY_MESSAGE,
                audit_event=self._change_fail_event(user_id, PASSWORD_POLICY),
            )
        with connect_metadata(self._db_path) as conn:
            with transaction(conn):
                row = conn.execute(
                    "SELECT * FROM users WHERE id = ?", (user_id,)
                ).fetchone()
                if row is None:
                    return ChangePasswordOutcome(
                        ok=False,
                        error_code=AUTH_INVALID_CREDENTIALS,
                        error_message=INVALID_CREDENTIALS_MESSAGE,
                        audit_event=self._change_fail_event(user_id, AUTH_INVALID_CREDENTIALS),
                    )
                if row["status"] != "active":
                    return ChangePasswordOutcome(
                        ok=False,
                        error_code=AUTH_DISABLED,
                        error_message=DISABLED_MESSAGE,
                        audit_event=self._change_fail_event(user_id, AUTH_DISABLED),
                    )
                # 前端隐藏旧口令输入框不是授权依据：会话与数据库都必须仍处于首登态。
                can_skip_old = (
                    allow_must_change_without_old
                    and bool(row["must_change_password"])
                    and not old_password
                )
                if not can_skip_old and not self._hasher.verify(
                    old_password, row["password_hash"]
                ):
                    return ChangePasswordOutcome(
                        ok=False,
                        error_code=AUTH_INVALID_CREDENTIALS,
                        error_message=INVALID_CREDENTIALS_MESSAGE,
                        audit_event=self._change_fail_event(user_id, AUTH_INVALID_CREDENTIALS),
                    )
                if can_skip_old and self._hasher.verify(
                    new_password, row["password_hash"]
                ):
                    return ChangePasswordOutcome(
                        ok=False,
                        error_code=PASSWORD_POLICY,
                        error_message=PASSWORD_POLICY_MESSAGE,
                        audit_event=self._change_fail_event(user_id, PASSWORD_POLICY),
                    )
                encoded = self._hasher.hash(new_password)
                conn.execute(
                    "UPDATE users SET password_hash = ?, salt = ?,"
                    " must_change_password = 0, updated_at = ? WHERE id = ?",
                    (encoded, encoded.split("$")[4], _iso(now), user_id),
                )
                self._sessions.revoke_all_for_user(user_id, now, connection=conn)
        logger.info("改密成功: user_id=%s，全部旧会话已吊销", user_id)
        return ChangePasswordOutcome(
            ok=True,
            audit_event={
                "action": "auth.password_change",
                "result": "success",
                "actor_user_id": user_id,
                "detail": {},
            },
        )

    # ---- 登录内部步骤（同一事务内调用） --------------------------------

    def _check_locked(
        self, conn: sqlite3.Connection, row: sqlite3.Row, now: datetime
    ) -> LoginOutcome | None:
        if row["locked_until"] is None:
            return None
        locked_until = datetime.fromisoformat(row["locked_until"])
        if locked_until > now:
            remaining = math.ceil((locked_until - now).total_seconds())
            return self._login_fail(
                row["id"],
                row["username"],
                AUTH_LOCKED,
                f"账号已锁定，请 {remaining} 秒后重试",
                locked_remaining_seconds=remaining,
            )
        # 锁到期自动恢复（BR-128）：清零计数与锁，继续正常校验
        conn.execute(
            "UPDATE users SET failed_login_count = 0, locked_until = NULL, updated_at = ?"
            " WHERE id = ?",
            (_iso(now), row["id"]),
        )
        return None

    def _register_failure(
        self, conn: sqlite3.Connection, row: sqlite3.Row, username: str, now: datetime
    ) -> LoginOutcome:
        """失败计数 +1 与置锁在同一事务原子完成（AR-T25 并发不绕过阈值）。"""
        new_count = conn.execute(
            "UPDATE users SET failed_login_count = failed_login_count + 1,"
            " updated_at = ? WHERE id = ? RETURNING failed_login_count",
            (_iso(now), row["id"]),
        ).fetchone()[0]
        locked_remaining = None
        if new_count >= self._max_failed_logins:
            conn.execute(
                "UPDATE users SET locked_until = ? WHERE id = ?",
                (_iso(now + timedelta(minutes=self._lockout_minutes)), row["id"]),
            )
            locked_remaining = self._lockout_minutes * 60
        return self._login_fail(
            row["id"],
            username,
            AUTH_INVALID_CREDENTIALS,
            INVALID_CREDENTIALS_MESSAGE,
            locked_remaining_seconds=locked_remaining,
        )

    def _finish_login(
        self,
        conn: sqlite3.Connection,
        row: sqlite3.Row,
        username: str,
        password: str,
        now: datetime,
    ) -> LoginOutcome:
        conn.execute(
            "UPDATE users SET failed_login_count = 0, locked_until = NULL, updated_at = ?"
            " WHERE id = ?",
            (_iso(now), row["id"]),
        )
        encoded = row["password_hash"]
        if self._hasher.needs_rehash(encoded):
            # 渐进重哈希（BR-127）：以当前策略重算并原子更新，用户无感
            encoded = self._hasher.hash(password)
            conn.execute(
                "UPDATE users SET password_hash = ?, salt = ?, updated_at = ? WHERE id = ?",
                (encoded, encoded.split("$")[4], _iso(now), row["id"]),
            )
        token, _ = self._sessions.issue(row["id"], now, connection=conn)
        logger.info("登录成功: user_id=%s must_change_password=%s", row["id"], bool(row["must_change_password"]))
        return LoginOutcome(
            ok=True,
            user_id=row["id"],
            role=row["role"],
            must_change_password=bool(row["must_change_password"]),
            token=token,
            audit_event={
                "action": "auth.login",
                "result": "success",
                "actor_user_id": row["id"],
                "detail": {"username": username},
            },
        )

    def _login_fail(
        self,
        user_id: str | None,
        username: str,
        code: str,
        message: str,
        *,
        locked_remaining_seconds: int | None = None,
    ) -> LoginOutcome:
        logger.warning(
            "登录失败: username=%s error_code=%s locked_remaining_seconds=%s",
            username, code, locked_remaining_seconds,
        )
        return LoginOutcome(
            ok=False,
            error_code=code,
            error_message=message,
            locked_remaining_seconds=locked_remaining_seconds,
            audit_event={
                "action": "auth.login",
                "result": "fail",
                "actor_user_id": user_id,
                "detail": {"username": username, "error_code": code},
            },
        )

    def _change_fail_event(self, user_id: str, code: str) -> dict[str, Any]:
        logger.warning("改密失败: user_id=%s error_code=%s", user_id, code)
        return {
            "action": "auth.password_change",
            "result": "fail",
            "actor_user_id": user_id,
            "detail": {"error_code": code},
        }
