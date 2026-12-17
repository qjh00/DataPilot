"""DP-081：AI 评估结论登记仓储（FR-065 / BR-070）。

append-only（只增不改）：只提供 INSERT 与只读查询，不提供 UPDATE/DELETE。
登记为全局实验记录：不绑定业务数据集，不随 FR-007 数据集删除而删除。
与 EvaluationRepository（只读聚合）分离：写路径独立，保持 BR-067 契约清晰。
"""

from __future__ import annotations

import sqlite3
from typing import Any

from datapilot.domain.models import utc_now_iso
from datapilot.infrastructure.db.connection import transaction


class EvalDuplicateError(Exception):
    """同一 eval_run_id 重复登记（BR-070，拒绝导入）。"""

    def __init__(self, eval_run_id: str) -> None:
        super().__init__(f"评估记录已存在: {eval_run_id}")
        self.eval_run_id = eval_run_id


_INSERT_COLUMNS: tuple[str, ...] = (
    "id",
    "generated_at",
    "prompt_id",
    "prompt_version",
    "prompt_hash",
    "model_id",
    "test_set",
    "total_cases",
    "match_count",
    "struct_failure_count",
    "overall_match_rate",
    "outcome_breakdown_json",
    "token_total",
    "elapsed_total_ms",
    "imported_at",
)


class EvalSummaryRepository:
    """评估登记表 eval_summaries 的读写仓储（写仅 INSERT）。"""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self._conn = connection

    def insert_summary(self, record: dict[str, Any]) -> dict[str, Any]:
        """单事务插入一条登记；重复 eval_run_id 抛 EvalDuplicateError（零残留）。"""
        row = dict(record)
        row["imported_at"] = utc_now_iso()
        columns_sql = ", ".join(_INSERT_COLUMNS)
        placeholders = ", ".join("?" for _ in _INSERT_COLUMNS)
        values = [row[column] for column in _INSERT_COLUMNS]
        try:
            with transaction(self._conn) as conn:
                conn.execute(
                    f"INSERT INTO eval_summaries ({columns_sql})"
                    f" VALUES ({placeholders})",
                    values,
                )
        except sqlite3.IntegrityError as exc:
            raise EvalDuplicateError(row["id"]) from exc
        return row

    def count(self) -> int:
        return self._conn.execute(
            "SELECT COUNT(*) AS n FROM eval_summaries"
        ).fetchone()["n"]

    def latest(self) -> dict[str, Any] | None:
        """最近一次登记（generated_at DESC，同时间按 id 降序兜底）。"""
        row = self._conn.execute(
            "SELECT * FROM eval_summaries"
            " ORDER BY generated_at DESC, id DESC LIMIT 1"
        ).fetchone()
        return dict(row) if row else None

    def list_summaries(self, *, limit: int, offset: int) -> list[dict[str, Any]]:
        rows = self._conn.execute(
            "SELECT * FROM eval_summaries"
            " ORDER BY generated_at DESC, id DESC LIMIT ? OFFSET ?",
            (limit, offset),
        ).fetchall()
        return [dict(row) for row in rows]
