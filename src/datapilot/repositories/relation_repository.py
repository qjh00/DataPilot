"""关联声明与数据集范围仓储（V1.2 / FR-062～063）。

仅承载 dataset_relations / session_dataset_scope / run_dataset_scope 的
参数化读写；业务校验全部在 RelationService。
"""

from __future__ import annotations

import sqlite3
import uuid
from typing import Any


class RelationRepository:
    # 名称增强视图：双侧数据集名 + 字段名（仅业务展示，不含内部标识符）
    _NAMED_SELECT = (
        "SELECT r.*,"
        " ld.name AS left_dataset_name, lf.source_name AS left_field_label,"
        " rd.name AS right_dataset_name, rf.source_name AS right_field_label"
        " FROM dataset_relations r"
        " JOIN datasets ld ON ld.id = r.left_dataset_id"
        " JOIN datasets rd ON rd.id = r.right_dataset_id"
        " JOIN dataset_fields lf ON lf.id = r.left_field_id"
        " JOIN dataset_fields rf ON rf.id = r.right_field_id"
    )

    def __init__(self, connection: sqlite3.Connection) -> None:
        self._conn = connection

    # ---- 数据集/字段查询 -------------------------------------------------

    def get_dataset_kind(self, dataset_id: str) -> str | None:
        row = self._conn.execute(
            "SELECT kind FROM datasets WHERE id = ?", (dataset_id,)
        ).fetchone()
        return None if row is None else row["kind"]

    def get_field(self, field_id: str) -> dict[str, Any] | None:
        row = self._conn.execute(
            "SELECT id, dataset_id, inferred_type, effective_type"
            " FROM dataset_fields WHERE id = ?",
            (field_id,),
        ).fetchone()
        return dict(row) if row is not None else None

    def dataset_exists(self, dataset_id: str) -> bool:
        return self.get_dataset_kind(dataset_id) is not None

    def session_exists(self, session_id: str) -> bool:
        row = self._conn.execute(
            "SELECT 1 FROM analysis_sessions WHERE id = ?", (session_id,)
        ).fetchone()
        return row is not None

    def run_exists(self, run_id: str) -> bool:
        row = self._conn.execute(
            "SELECT 1 FROM runs WHERE id = ?", (run_id,)
        ).fetchone()
        return row is not None

    # ---- 关联声明 CRUD --------------------------------------------------

    def find_relation_by_fields(
        self, field_a: str, field_b: str
    ) -> dict[str, Any] | None:
        row = self._conn.execute(
            "SELECT * FROM dataset_relations"
            " WHERE (left_field_id = ? AND right_field_id = ?)"
            "    OR (left_field_id = ? AND right_field_id = ?)",
            (field_a, field_b, field_b, field_a),
        ).fetchone()
        return dict(row) if row is not None else None

    def insert_relation(
        self,
        *,
        left_dataset_id: str,
        left_field_id: str,
        right_dataset_id: str,
        right_field_id: str,
        join_type: str,
        created_at: str,
    ) -> dict[str, Any]:
        relation_id = uuid.uuid4().hex
        self._conn.execute(
            "INSERT INTO dataset_relations (id, left_dataset_id, left_field_id,"
            " right_dataset_id, right_field_id, join_type, created_at, updated_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                relation_id, left_dataset_id, left_field_id,
                right_dataset_id, right_field_id, join_type,
                created_at, created_at,
            ),
        )
        return self.get_relation(relation_id)  # type: ignore[return-value]

    def get_relation(self, relation_id: str) -> dict[str, Any] | None:
        row = self._conn.execute(
            f"{self._NAMED_SELECT} WHERE r.id = ?", (relation_id,)
        ).fetchone()
        return dict(row) if row is not None else None

    def list_relations(self, dataset_id: str) -> list[dict[str, Any]]:
        rows = self._conn.execute(
            f"{self._NAMED_SELECT} WHERE r.left_dataset_id = ? OR r.right_dataset_id = ?"
            " ORDER BY r.created_at, r.id",
            (dataset_id, dataset_id),
        ).fetchall()
        return [dict(r) for r in rows]

    def update_relation_join_type(
        self, relation_id: str, *, join_type: str, updated_at: str
    ) -> None:
        self._conn.execute(
            "UPDATE dataset_relations SET join_type = ?, updated_at = ? WHERE id = ?",
            (join_type, updated_at, relation_id),
        )

    def delete_relation(self, relation_id: str) -> int:
        # 显式置空 scope 引用，保证无论外键开关状态都满足"留痕"口径
        self._conn.execute(
            "UPDATE session_dataset_scope SET relation_id = NULL"
            " WHERE relation_id = ?",
            (relation_id,),
        )
        self._conn.execute(
            "UPDATE run_dataset_scope SET relation_id = NULL WHERE relation_id = ?",
            (relation_id,),
        )
        return self._conn.execute(
            "DELETE FROM dataset_relations WHERE id = ?", (relation_id,)
        ).rowcount

    # ---- 范围登记 -------------------------------------------------------

    def replace_session_scope(
        self, session_id: str, rows: list[tuple[str, str, str | None]]
    ) -> None:
        """整单替换会话范围（rows: (dataset_id, role, relation_id)）。"""
        self._conn.execute(
            "DELETE FROM session_dataset_scope WHERE session_id = ?",
            (session_id,),
        )
        self._conn.executemany(
            "INSERT INTO session_dataset_scope"
            " (session_id, dataset_id, role, relation_id) VALUES (?, ?, ?, ?)",
            [(session_id, ds_id, role, rel_id) for ds_id, role, rel_id in rows],
        )

    def replace_run_scope(
        self, run_id: str, rows: list[tuple[str, str, str | None]]
    ) -> None:
        self._conn.execute(
            "DELETE FROM run_dataset_scope WHERE run_id = ?", (run_id,)
        )
        self._conn.executemany(
            "INSERT INTO run_dataset_scope"
            " (run_id, dataset_id, role, relation_id) VALUES (?, ?, ?, ?)",
            [(run_id, ds_id, role, rel_id) for ds_id, role, rel_id in rows],
        )

    def list_session_scope(self, session_id: str) -> list[dict[str, Any]]:
        rows = self._conn.execute(
            "SELECT session_id, dataset_id, role, relation_id"
            " FROM session_dataset_scope WHERE session_id = ?"
            " ORDER BY role, dataset_id",
            (session_id,),
        ).fetchall()
        return [dict(r) for r in rows]

    def list_run_scope(self, run_id: str) -> list[dict[str, Any]]:
        rows = self._conn.execute(
            "SELECT run_id, dataset_id, role, relation_id"
            " FROM run_dataset_scope WHERE run_id = ?"
            " ORDER BY role, dataset_id",
            (run_id,),
        ).fetchall()
        return [dict(r) for r in rows]
