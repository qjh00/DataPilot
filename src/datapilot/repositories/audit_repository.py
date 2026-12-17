"""DP-117：审计日志仓储（audit_logs，只增不删不改，AR-T23）。

只提供插入与只读查询；**不提供任何 update/delete 方法**，
数据库层由 0014 迁移触发器（BEFORE UPDATE/DELETE → RAISE(ABORT)）硬拒改删。
"""

from __future__ import annotations

import sqlite3
from uuid import uuid4

from ..domain.models import utc_now_iso


class AuditRepository:
    """audit_logs 参数化读写；不自行提交事务，由调用方控制边界。"""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self._connection = connection

    def insert(
        self,
        *,
        actor_user_id: str | None,
        action: str,
        target_type: str | None,
        target_id: str | None,
        result: str,
        detail_json: str | None = None,
    ) -> str:
        record_id = uuid4().hex
        self._connection.execute(
            """
            INSERT INTO audit_logs
                (id, actor_user_id, action, target_type, target_id, result,
                 detail_json, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                record_id,
                actor_user_id,
                action,
                target_type,
                target_id,
                result,
                detail_json,
                utc_now_iso(),
            ),
        )
        return record_id

    @staticmethod
    def _build_where(
        *,
        actor_user_id: str | None,
        action: str | None,
        target_type: str | None,
        target_id: str | None,
        result: str | None,
        created_from: str | None,
        created_to: str | None,
    ) -> tuple[str, list[object]]:
        """拼装 WHERE 子句与参数（全部参数化，防注入；列前缀 a.）。

        created_from/created_to 为 ISO-8601 字符串，与 created_at 文本比较；
        from > to 时返回恒假条件（空结果，不报错）。
        """
        conditions: list[str] = []
        params: list[object] = []
        if actor_user_id is not None:
            conditions.append("a.actor_user_id = ?")
            params.append(actor_user_id)
        if action is not None:
            conditions.append("a.action = ?")
            params.append(action)
        if target_type is not None:
            conditions.append("a.target_type = ?")
            params.append(target_type)
        if target_id is not None:
            conditions.append("a.target_id = ?")
            params.append(target_id)
        if result is not None:
            conditions.append("a.result = ?")
            params.append(result)
        if created_from is not None and created_to is not None and created_from > created_to:
            # 区间反转：恒假，返回空（友好，不抛错）
            return " WHERE 1 = 0", []
        if created_from is not None:
            conditions.append("a.created_at >= ?")
            params.append(created_from)
        if created_to is not None:
            conditions.append("a.created_at <= ?")
            params.append(created_to)
        where = f" WHERE {' AND '.join(conditions)}" if conditions else ""
        return where, params

    def list(
        self,
        *,
        actor_user_id: str | None = None,
        action: str | None = None,
        target_type: str | None = None,
        target_id: str | None = None,
        result: str | None = None,
        created_from: str | None = None,
        created_to: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[dict]:
        """只读查询（DP-119 审计查看 API）；LEFT JOIN users 取 actor_username。

        新增 result/created_from/created_to 可选过滤，其余参数保持向后兼容。
        """
        where, params = self._build_where(
            actor_user_id=actor_user_id, action=action,
            target_type=target_type, target_id=target_id, result=result,
            created_from=created_from, created_to=created_to,
        )
        params.extend((int(limit), int(offset)))
        rows = self._connection.execute(
            "SELECT a.id, a.actor_user_id, a.action, a.target_type, a.target_id,"
            " a.result, a.detail_json, a.created_at,"
            " u.username AS actor_username"
            " FROM audit_logs a"
            " LEFT JOIN users u ON u.id = a.actor_user_id"
            f"{where} ORDER BY a.created_at DESC, a.id DESC LIMIT ? OFFSET ?",
            params,
        ).fetchall()
        return [dict(row) for row in rows]

    def count(
        self,
        *,
        actor_user_id: str | None = None,
        action: str | None = None,
        target_type: str | None = None,
        target_id: str | None = None,
        result: str | None = None,
        created_from: str | None = None,
        created_to: str | None = None,
    ) -> int:
        """同条件计数（供分页 total）。"""
        where, params = self._build_where(
            actor_user_id=actor_user_id, action=action,
            target_type=target_type, target_id=target_id, result=result,
            created_from=created_from, created_to=created_to,
        )
        return self._connection.execute(
            f"SELECT COUNT(*) FROM audit_logs a{where}", params
        ).fetchone()[0]
