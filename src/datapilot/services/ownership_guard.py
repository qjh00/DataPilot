"""DP-115：数据集归属/共享可见性判定（BR-124/125，可见 ≠ 可改）。

可见 = admin 或 owner 或 visibility='team'；可写 = admin 或 owner（BR-124）。
visibility 为 NULL（存量/应用层漏写）视同 private（DEC-20261210-100 失败安全：
漏写只会更封闭，不会泄露）；dataset 不存在按不可见处理（Q-D115-A 404 口径）。
只做单目标判定，列表过滤穿透归 DP-116 仓储层。
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from datapilot.infrastructure.db.connection import connect_metadata
from datapilot.services.session_service import SessionContext


class OwnershipGuard:
    def __init__(self, metadata_db_path: Path) -> None:
        self._db_path = metadata_db_path

    def check_visible(self, actor: SessionContext, dataset_id: str) -> bool:
        row = self._load(dataset_id)
        if row is None:
            return False
        if actor.role == "admin" or row["owner_user_id"] == actor.user_id:
            return True
        return row["visibility"] == "team"

    def check_writable(self, actor: SessionContext, dataset_id: str) -> bool:
        row = self._load(dataset_id)
        if row is None:
            return False
        return actor.role == "admin" or row["owner_user_id"] == actor.user_id

    def check_session_access(self, actor: SessionContext, session_id: str) -> bool:
        """REM-05：创建者或管理员，且数据集仍可见；存量空归属不猜测授权。"""
        with connect_metadata(self._db_path) as conn:
            row = conn.execute(
                "SELECT dataset_id, created_by FROM analysis_sessions WHERE id=?",
                (session_id,),
            ).fetchone()
        if row is None or not self.check_visible(actor, row["dataset_id"]):
            return False
        return actor.role == "admin" or row["created_by"] == actor.user_id

    def check_run_question_access(self, actor: SessionContext, run_id: str) -> bool:
        """完整提问正文仅限该 run 所属会话的创建者/管理员。

        运行结果仍按数据集可见性共享；缺少 turn/session 关联时失败关闭，
        不把“查不到归属”解释成可见。导出创建与 artifact 下载共用此判定。
        """
        with connect_metadata(self._db_path) as conn:
            row = conn.execute(
                "SELECT t.session_id AS session_id FROM runs r"
                " JOIN conversation_turns t ON t.id = r.turn_id"
                " WHERE r.id = ?",
                (run_id,),
            ).fetchone()
        if row is None or not row["session_id"]:
            return False
        return self.check_session_access(actor, row["session_id"])

    # DP-116：目标→dataset 归属解析（run/report/artifact/metric/session）。
    # 对象不存在 / 孤儿行 → None（调用方映射 404，与不可见同口径防存在性探测）。
    _RESOLVE_SQL: dict[str, str] = {
        "run": "SELECT dataset_id FROM runs WHERE id = ?1",
        "report": "SELECT dataset_id FROM reports WHERE id = ?1",
        # 指标硬删但变更历史保留（BR-060）：历史查询按原数据集归属解析
        "metric": (
            "SELECT dataset_id FROM metrics WHERE id = ?1"
            " UNION SELECT dataset_id FROM metric_revisions WHERE metric_id = ?1"
            " LIMIT 1"
        ),
        "session": "SELECT dataset_id FROM analysis_sessions WHERE id = ?1",
        # artifact 二跳：result_artifacts → runs → dataset（BR-125 可见性跟随数据集）
        "artifact": (
            "SELECT r.dataset_id AS dataset_id FROM result_artifacts a"
            " JOIN runs r ON r.id = a.run_id WHERE a.id = ?1"
        ),
    }

    def resolve_target_dataset(self, target_type: str, target_id: str) -> str | None:
        sql = self._RESOLVE_SQL.get(target_type)
        if sql is None:
            return None
        with connect_metadata(self._db_path) as conn:
            row = conn.execute(sql, (target_id,)).fetchone()
        return row["dataset_id"] if row is not None else None

    def _load(self, dataset_id: str) -> sqlite3.Row | None:
        with connect_metadata(self._db_path) as conn:
            return conn.execute(
                "SELECT owner_user_id, visibility FROM datasets WHERE id = ?",
                (dataset_id,),
            ).fetchone()
