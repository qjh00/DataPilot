"""DP-008：会话与轮次服务。

负责创建分析会话（校验数据集就绪且可查询）和提交轮次（带 client_turn_id
幂等键）。并发提交同一幂等键时，依靠 runs.client_turn_id UNIQUE 约束兜底。
"""

from __future__ import annotations

import json
import sqlite3
import uuid
from pathlib import Path
from typing import Any

from datapilot.infrastructure.db.connection import connect_metadata, transaction
from datapilot.repositories.metadata_repository import MetadataRepository
from datapilot.repositories.relation_repository import RelationRepository
from datapilot.repositories.run_repository import RunRepository


class DatasetNotFoundError(Exception):
    pass


class DatasetNotReadyError(Exception):
    pass


class DatasetNotQueryableError(Exception):
    pass


class SessionNotFoundError(Exception):
    pass


class SessionBusyError(Exception):
    """执行中禁止切换。"""


class _TurnIdConflict(Exception):
    """内部信号：client_turn_id 并发冲突，需回查。"""


class ConversationService:
    def __init__(self, metadata_db_path: Path) -> None:
        self._db_path = metadata_db_path

    def create_session(self, dataset_id: str, created_by: str | None = None) -> str:
        with connect_metadata(self._db_path) as conn:
            with transaction(conn):
                meta = MetadataRepository(conn)
                dataset = meta.get_dataset(dataset_id)
                if dataset is None:
                    raise DatasetNotFoundError(dataset_id)
                if dataset.status != "ready":
                    raise DatasetNotReadyError(dataset_id)
                if dataset.kind == "dictionary":
                    raise DatasetNotQueryableError(dataset_id)
                return RunRepository(conn).create_session(dataset_id, created_by=created_by)

    def get_session(self, session_id: str) -> dict[str, Any] | None:
        with connect_metadata(self._db_path) as conn:
            return RunRepository(conn).get_session(session_id)

    def submit_turn(
        self,
        session_id: str,
        question: str,
        client_turn_id: str,
        reset_context: bool = True,
    ) -> tuple[str, bool]:
        """提交一轮提问。返回 (run_id, is_new)。

        幂等键命中返回原 run_id 且 is_new=False，不重复创建 turn/run。
        UI11 起默认不读取上一成功 run；只有调用方显式要求继承时才传 false。
        reset_context 只写入本次 turn 的初始上下文标记，不是会话设置；
        幂等重放即使携带不同请求体，也不会更新原 turn。
        """
        try:
            return self._try_create_turn(
                session_id,
                question,
                client_turn_id,
                reset_context=reset_context,
            )
        except _TurnIdConflict:
            with connect_metadata(self._db_path) as conn:
                existing = RunRepository(conn).get_run_by_client_turn_id(
                    client_turn_id
                )
            if existing is not None:
                return existing["id"], False
            raise

    def _try_create_turn(
        self,
        session_id: str,
        question: str,
        client_turn_id: str,
        reset_context: bool = True,
    ) -> tuple[str, bool]:
        with connect_metadata(self._db_path) as conn:
            with transaction(conn):
                repo = RunRepository(conn)
                existing = repo.get_run_by_client_turn_id(client_turn_id)
                if existing is not None:
                    return existing["id"], False

                session = repo.get_session(session_id)
                if session is None:
                    raise SessionNotFoundError(session_id)
                meta = MetadataRepository(conn)
                dataset = meta.get_dataset(session["dataset_id"])
                if dataset is None or dataset.status != "ready":
                    raise DatasetNotReadyError(session["dataset_id"])

                sequence = repo.next_turn_sequence(session_id)
                # 仅记录布尔控制位，不存问题原文/意图；编排后与实际上下文合并。
                initial_context = json.dumps(
                    {"reset_context": reset_context}, ensure_ascii=False
                )
                turn_id = repo.create_turn(
                    session_id, sequence, question, initial_context
                )
                run_id = uuid.uuid4().hex
                try:
                    repo.create_run(
                        run_id=run_id,
                        turn_id=turn_id,
                        dataset_id=session["dataset_id"],
                        data_version=dataset.data_version,
                        client_turn_id=client_turn_id,
                    )
                except sqlite3.IntegrityError:
                    # 并发下另一请求已用同 client_turn_id 创建；事务回滚后回查
                    raise _TurnIdConflict from None
                repo.append_event(
                    run_id=run_id,
                    sequence=1,
                    event_type="run.created",
                    from_state=None,
                    to_state="CREATED",
                    message_code=None,
                    payload={},
                )
                # DP-056：会话数据集范围快照到 run（BR-044）。
                # 无登记范围时不写快煄行（历史 run 零迁移承诺）。
                rel_repo = RelationRepository(conn)
                scope_rows = rel_repo.list_session_scope(session_id)
                if scope_rows:
                    rel_repo.replace_run_scope(
                        run_id,
                        [
                            (r["dataset_id"], r["role"], r["relation_id"])
                            for r in scope_rows
                        ],
                    )
                return run_id, True

    def switch_dataset(self, session_id: str, new_dataset_id: str) -> dict[str, Any]:
        """切换会话到另一个数据集。

        隔离保证：
        - 执行中（有 CREATED/PARSING/.../VERIFYING run）禁止切换
        - run 创建时固化 dataset_id + data_version，旧 run 不受影响
        - 清空旧数据集上下文（session.context_snapshot_json 置 NULL）
        """
        from datapilot.api.errors import ApiError

        with connect_metadata(self._db_path) as conn:
            with transaction(conn):
                repo = RunRepository(conn)
                meta = MetadataRepository(conn)

                session = repo.get_session(session_id)
                if session is None:
                    raise ApiError(404, "SESSION_NOT_FOUND", "会话不存在")

                if session["dataset_id"] == new_dataset_id:
                    raise ApiError(409, "SAME_DATASET", "已在该数据集上，无需切换")

                target = meta.get_dataset(new_dataset_id)
                if target is None:
                    raise ApiError(404, "DATASET_NOT_FOUND", "目标数据集不存在")
                if target.status != "ready":
                    raise ApiError(409, "DATASET_NOT_READY", "目标数据集尚未就绪")
                if target.kind == "dictionary":
                    raise ApiError(409, "DATASET_NOT_QUERYABLE", "数据字典不可查询")

                if repo.has_running_run(session_id):
                    raise ApiError(
                        409,
                        "SESSION_BUSY",
                        "当前有运行中的查询，无法切换数据集",
                    )

                repo.update_session_dataset(session_id, new_dataset_id)

                # 清空旧 turn 的上下文快照（避免下一轮 prompt 混入旧条件）
                try:
                    conn.execute(
                        "UPDATE conversation_turns SET context_snapshot_json = NULL"
                        " WHERE session_id = ? AND context_snapshot_json IS NOT NULL",
                        (session_id,),
                    )
                except sqlite3.Error:
                    pass  # 清理失败不阻塞切换

                return repo.get_session(session_id) or {}
