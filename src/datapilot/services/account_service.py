"""DP-118 账号管理服务（FR-070、BR-129、SEC-013、EX-049）。

- 创建/列表/角色分配/停用/启用/重置密码；权限由 API 层 RbacGuard 把关（仅管理员）。
- 账号不删除只停用（BR-129）；停用/重置即吊销全部会话（SEC-013）。
- EX-049（Q-D118-C A）：停用即终止 owner 名下非终态 run（转 FAILED +
  ACCOUNT_DISABLED 事件）；PENDING_CLARIFICATION 按状态机口径保留、不可再恢复。
- user.* 审计走敏感档同事务 fail-closed（DEC-20261211-110 Q-D118-A）：
  审计写失败抛 AuditWriteError → 整体回滚、拒绝操作。
- 自我保护 + 最后一个管理员保护（Q-D118-D A）：禁停用/改角色自己；
  禁停用/降级最后一个管理员（防团队锁死）。
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from ..api.errors import ApiError
from ..domain.runs.run_state import RunState
from ..infrastructure.db.connection import connect_metadata, transaction
from ..repositories.run_repository import RunRepository
from .audit_service import (
    ACTION_USER_CREATE,
    ACTION_USER_DISABLE,
    ACTION_USER_ENABLE,
    ACTION_USER_PASSWORD_RESET,
    ACTION_USER_ROLE_UPDATE,
    AuditService,
)
from .password_hasher import PasswordHasher
from .session_service import SessionContext, SessionService

MIN_PASSWORD_LENGTH = 8
USERNAME_PATTERN = re.compile(r"^[A-Za-z0-9_.\-]{3,32}$")
ROLES = ("admin", "analyst", "viewer")

# EX-049：停用即终止的执行中状态（PENDING_CLARIFICATION 状态机无 →FAILED 迁移，
# 保留原状且因停用不可再恢复，DEC-20261211-110 Q-D118-C）
_TERMINATABLE_STATES = (
    RunState.CREATED.value,
    RunState.PARSING.value,
    RunState.GENERATING.value,
    RunState.VALIDATING.value,
    RunState.EXECUTING.value,
    RunState.VERIFYING.value,
)

_USER_PUBLIC_COLUMNS = (
    "id AS user_id, username, role, status, must_change_password,"
    " created_at, updated_at"
)


def _iso(now: datetime) -> str:
    return now.isoformat(timespec="seconds")


def _validate_username(username: str) -> None:
    if not USERNAME_PATTERN.match(username):
        raise ApiError(
            400, "USERNAME_INVALID",
            "用户名需 3~32 位字母/数字/下划线/点/短横线",
        )


def _validate_password(password: str) -> None:
    if len(password) < MIN_PASSWORD_LENGTH:
        raise ApiError(
            400, "PASSWORD_POLICY",
            f"口令至少 {MIN_PASSWORD_LENGTH} 个字符",
        )


def _validate_role(role: str) -> None:
    if role not in ROLES:
        raise ApiError(400, "ROLE_INVALID", "角色只能是 admin/analyst/viewer")


class AccountService:
    """账号管理内核（05 §20.2）；actor 只接受服务端会话身份（SEC-016）。"""

    def __init__(
        self,
        metadata_db_path: Path,
        *,
        hasher: PasswordHasher | None = None,
        session_service: SessionService | None = None,
    ) -> None:
        self._db_path = metadata_db_path
        self._hasher = hasher or PasswordHasher()
        self._sessions = session_service or SessionService(metadata_db_path)

    # ---- 查询 -----------------------------------------------------------

    def list_users(self, actor: SessionContext) -> list[dict[str, Any]]:
        with connect_metadata(self._db_path) as conn:
            rows = conn.execute(
                f"SELECT {_USER_PUBLIC_COLUMNS} FROM users ORDER BY created_at, id"
            ).fetchall()
        return [dict(row) for row in rows]

    # ---- 账号管理（全部敏感档审计同事务）--------------------------------

    def create_user(
        self,
        actor: SessionContext,
        *,
        username: str,
        password: str,
        role: str,
        now: datetime,
    ) -> dict[str, Any]:
        _validate_username(username)
        _validate_password(password)
        _validate_role(role)
        user_id = uuid4().hex
        encoded = self._hasher.hash(password)
        created_at = _iso(now)
        with connect_metadata(self._db_path) as conn:
            with transaction(conn):
                exists = conn.execute(
                    "SELECT 1 FROM users WHERE username = ?", (username,)
                ).fetchone()
                if exists is not None:
                    raise ApiError(409, "USERNAME_TAKEN", "用户名已存在")
                conn.execute(
                    "INSERT INTO users (id, username, password_hash, salt, role,"
                    " status, must_change_password, failed_login_count,"
                    " locked_until, created_at, updated_at)"
                    " VALUES (?, ?, ?, ?, ?, 'active', 1, 0, NULL, ?, ?)",
                    (user_id, username, encoded, encoded.split("$")[4], role,
                     created_at, created_at),
                )
                AuditService.record_in_transaction(
                    conn,
                    actor,
                    action=ACTION_USER_CREATE,
                    result="success",
                    target_type="user",
                    target_id=user_id,
                    detail={"username": username, "role": role},
                )
        return {
            "user_id": user_id,
            "username": username,
            "role": role,
            "status": "active",
            "must_change_password": True,
            "created_at": created_at,
            "updated_at": created_at,
        }

    def bootstrap_first_admin(
        self,
        *,
        username: str,
        password: str,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        """DP-131：仅在 users 表完全为空时创建首个管理员。

        哈希在事务外完成，避免慢 scrypt 长时间占用写锁；检查总数、插入和
        审计在同一 BEGIN IMMEDIATE 事务内，保证并发初始化只有一个成功者。
        已有任意状态的用户都拒绝，绝不执行更新、重置或提权。
        """
        _validate_username(username)
        _validate_password(password)
        if now is None:
            now = datetime.now(timezone.utc)
        user_id = uuid4().hex
        encoded = self._hasher.hash(password)
        created_at = _iso(now)

        with connect_metadata(self._db_path) as conn:
            with transaction(conn, immediate=True):
                count = int(
                    conn.execute("SELECT COUNT(*) AS n FROM users").fetchone()["n"]
                )
                if count != 0:
                    raise ApiError(
                        409,
                        "BOOTSTRAP_ADMIN_EXISTS",
                        "已存在用户，首个管理员初始化只能在空用户库执行",
                    )
                conn.execute(
                    "INSERT INTO users (id, username, password_hash, salt, role,"
                    " status, must_change_password, failed_login_count,"
                    " locked_until, created_at, updated_at)"
                    " VALUES (?, ?, ?, ?, 'admin', 'active', 1, 0, NULL, ?, ?)",
                    (user_id, username, encoded, encoded.split("$")[4],
                     created_at, created_at),
                )
                AuditService.record_in_transaction(
                    conn,
                    None,
                    action=ACTION_USER_CREATE,
                    result="success",
                    target_type="user",
                    target_id=user_id,
                    detail={"username": username, "role": "admin"},
                )

        return {
            "user_id": user_id,
            "username": username,
            "role": "admin",
            "status": "active",
            "must_change_password": True,
            "created_at": created_at,
            "updated_at": created_at,
        }

    def update_role(
        self,
        actor: SessionContext,
        *,
        user_id: str,
        role: str,
        now: datetime,
    ) -> dict[str, Any]:
        _validate_role(role)
        with connect_metadata(self._db_path) as conn:
            with transaction(conn):
                row = self._get_user(conn, user_id)
                if user_id == actor.user_id:
                    raise ApiError(
                        400, "SELF_MANAGEMENT_FORBIDDEN", "不能修改自己的角色"
                    )
                if row["role"] == "admin" and role != "admin" and self._admin_count(conn) <= 1:
                    raise ApiError(409, "LAST_ADMIN_PROTECTED", "至少保留一个管理员")
                conn.execute(
                    "UPDATE users SET role = ?, updated_at = ? WHERE id = ?",
                    (role, _iso(now), user_id),
                )
                AuditService.record_in_transaction(
                    conn,
                    actor,
                    action=ACTION_USER_ROLE_UPDATE,
                    result="success",
                    target_type="user",
                    target_id=user_id,
                    detail={"old_role": row["role"], "new_role": role},
                )
        return self._public_row(row, now, role=role)

    def disable_user(
        self,
        actor: SessionContext,
        *,
        user_id: str,
        now: datetime,
    ) -> dict[str, Any]:
        with connect_metadata(self._db_path) as conn:
            with transaction(conn):
                row = self._get_user(conn, user_id)
                if user_id == actor.user_id:
                    raise ApiError(
                        400, "SELF_MANAGEMENT_FORBIDDEN", "不能停用自己的账号"
                    )
                if row["role"] == "admin" and self._admin_count(conn) <= 1:
                    raise ApiError(409, "LAST_ADMIN_PROTECTED", "至少保留一个管理员")
                conn.execute(
                    "UPDATE users SET status = 'disabled', updated_at = ? WHERE id = ?",
                    (_iso(now), user_id),
                )
                self._sessions.revoke_all_for_user(user_id, now, connection=conn)
                terminated = self._terminate_runs(conn, user_id)
                AuditService.record_in_transaction(
                    conn,
                    actor,
                    action=ACTION_USER_DISABLE,
                    result="success",
                    target_type="user",
                    target_id=user_id,
                    detail={"terminated_runs": terminated},
                )
        return self._public_row(row, now, status="disabled")

    def enable_user(
        self,
        actor: SessionContext,
        *,
        user_id: str,
        now: datetime,
    ) -> dict[str, Any]:
        with connect_metadata(self._db_path) as conn:
            with transaction(conn):
                row = self._get_user(conn, user_id)
                conn.execute(
                    "UPDATE users SET status = 'active', updated_at = ? WHERE id = ?",
                    (_iso(now), user_id),
                )
                AuditService.record_in_transaction(
                    conn,
                    actor,
                    action=ACTION_USER_ENABLE,
                    result="success",
                    target_type="user",
                    target_id=user_id,
                    detail={},
                )
        return self._public_row(row, now, status="active")

    def reset_password(
        self,
        actor: SessionContext,
        *,
        user_id: str,
        new_password: str,
        now: datetime,
    ) -> dict[str, Any]:
        _validate_password(new_password)
        encoded = self._hasher.hash(new_password)
        with connect_metadata(self._db_path) as conn:
            with transaction(conn):
                row = self._get_user(conn, user_id)
                conn.execute(
                    "UPDATE users SET password_hash = ?, salt = ?,"
                    " must_change_password = 1, failed_login_count = 0,"
                    " locked_until = NULL, updated_at = ? WHERE id = ?",
                    (encoded, encoded.split("$")[4], _iso(now), user_id),
                )
                self._sessions.revoke_all_for_user(user_id, now, connection=conn)
                AuditService.record_in_transaction(
                    conn,
                    actor,
                    action=ACTION_USER_PASSWORD_RESET,
                    result="success",
                    target_type="user",
                    target_id=user_id,
                    detail={},
                )
        return self._public_row(row, now, must_change_password=True)

    # ---- 内部 -----------------------------------------------------------

    @staticmethod
    def _get_user(conn, user_id: str):
        row = conn.execute(
            "SELECT * FROM users WHERE id = ?", (user_id,)
        ).fetchone()
        if row is None:
            raise ApiError(404, "USER_NOT_FOUND", "账号不存在")
        return row

    @staticmethod
    def _admin_count(conn) -> int:
        row = conn.execute(
            "SELECT COUNT(*) AS n FROM users WHERE role = 'admin'"
        ).fetchone()
        return int(row["n"])

    def _terminate_runs(self, conn, user_id: str) -> int:
        """EX-049：终止 owner 名下执行中 run；返回终止数量。"""
        placeholders = ", ".join("?" for _ in _TERMINATABLE_STATES)
        rows = conn.execute(
            "SELECT r.id AS id, r.state AS state FROM runs r"
            " JOIN datasets d ON d.id = r.dataset_id"
            f" WHERE d.owner_user_id = ? AND r.state IN ({placeholders})",
            (user_id, *_TERMINATABLE_STATES),
        ).fetchall()
        repo = RunRepository(conn)
        for row in rows:
            current = RunState(row["state"])
            repo.update_run_fields(
                row["id"],
                error_code="ACCOUNT_DISABLED",
                error_detail="账号已停用，运行终止",
            )
            repo.transition_state(row["id"], current.value, RunState.FAILED.value)
            repo.append_event(
                run_id=row["id"],
                sequence=repo.next_event_sequence(row["id"]),
                event_type="run.terminated",
                from_state=current.value,
                to_state=RunState.FAILED.value,
                message_code="ACCOUNT_DISABLED",
                payload={},
            )
        return len(rows)

    @staticmethod
    def _public_row(row, now: datetime, **overrides) -> dict[str, Any]:
        result = {
            "user_id": row["id"],
            "username": row["username"],
            "role": row["role"],
            "status": row["status"],
            "must_change_password": bool(row["must_change_password"]),
            "created_at": row["created_at"],
            "updated_at": _iso(now),
        }
        result.update(overrides)
        return result
