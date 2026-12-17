"""关联声明与数据集范围服务（V1.2 / FR-062～063 内核）。

SpecDD 规格：specs/18-v1.2-specdd.md DP-052 节。
大模型不参与本层：关联只能由用户显式声明，程序校验后入库（Q13=A）。
"""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from datapilot.api.errors import ApiError
from datapilot.domain.models import utc_now_iso
from datapilot.infrastructure.db.connection import connect_metadata, transaction
from datapilot.repositories.relation_repository import RelationRepository

VALID_JOIN_TYPES = ("LEFT", "INNER")
MAX_JOINED_DATASETS = 2  # BR-042：1 主 + ≤2 关联 = ≤3 份数据集

# 类型兼容三类（BR-043）：数值↔数值、日期↔日期、文本↔文本
_TYPE_CLASSES = {
    "number": "number", "numeric": "number", "integer": "number",
    "int": "number", "float": "number", "real": "number",
    "date": "date", "datetime": "date", "timestamp": "date",
    "text": "text", "string": "text", "bool": "text", "boolean": "text",
}


def _type_class(raw: str | None) -> str:
    value = (raw or "").strip().lower()
    return _TYPE_CLASSES.get(value, value or "unknown")


class RelationService:
    """关联声明内核 + 会话/运行数据集范围登记（BR-043/044）。"""

    def __init__(self, metadata_db_path: Path) -> None:
        self._db_path = Path(metadata_db_path)

    @contextmanager
    def _metadata(self) -> Iterator[sqlite3.Connection]:
        with connect_metadata(self._db_path) as connection:
            yield connection

    # ---- 关联声明 -------------------------------------------------------

    def create_relation(
        self,
        *,
        left_dataset_id: str,
        left_field_id: str,
        right_dataset_id: str,
        right_field_id: str,
        join_type: str = "LEFT",
    ) -> dict[str, Any]:
        if join_type not in VALID_JOIN_TYPES:
            raise ApiError(
                422, "RELATION_INVALID",
                f"连接类型仅支持 {'/'.join(VALID_JOIN_TYPES)}",
                {"join_type": join_type},
            )
        if left_dataset_id == right_dataset_id:
            raise ApiError(
                422, "RELATION_INVALID", "不支持同一数据集内部关联（自关联）",
                {"dataset_id": left_dataset_id},
            )

        with self._metadata() as connection:
            with transaction(connection):
                repo = RelationRepository(connection)

                for dataset_id in (left_dataset_id, right_dataset_id):
                    kind = repo.get_dataset_kind(dataset_id)
                    if kind is None:
                        raise ApiError(404, "NOT_FOUND", "数据集不存在",
                                       {"dataset_id": dataset_id})
                    if kind != "business":
                        raise ApiError(
                            422, "RELATION_INVALID",
                            "仅业务数据集之间可声明关联（汇总表/数据字典不参与，BR-019）",
                            {"dataset_id": dataset_id, "kind": kind},
                        )

                left_field = self._require_field(repo, left_field_id, left_dataset_id)
                right_field = self._require_field(repo, right_field_id, right_dataset_id)

                left_class = _type_class(
                    left_field["effective_type"] or left_field["inferred_type"]
                )
                right_class = _type_class(
                    right_field["effective_type"] or right_field["inferred_type"]
                )
                if left_class != right_class:
                    raise ApiError(
                        422, "RELATION_TYPE_MISMATCH",
                        "关联双方字段类型不兼容（仅数值↔数值、日期↔日期、文本↔文本）",
                        {
                            "left_type": left_class,
                            "right_type": right_class,
                        },
                    )

                existing = repo.find_relation_by_fields(left_field_id, right_field_id)
                if existing is not None:
                    raise ApiError(
                        422, "RELATION_DUPLICATE", "相同字段对的关联已存在",
                        {"relation_id": existing["id"]},
                    )

                return repo.insert_relation(
                    left_dataset_id=left_dataset_id,
                    left_field_id=left_field_id,
                    right_dataset_id=right_dataset_id,
                    right_field_id=right_field_id,
                    join_type=join_type,
                    created_at=utc_now_iso(),
                )

    def list_relations(self, dataset_id: str) -> list[dict[str, Any]]:
        with self._metadata() as connection:
            repo = RelationRepository(connection)
            if not repo.dataset_exists(dataset_id):
                raise ApiError(404, "NOT_FOUND", "数据集不存在",
                               {"dataset_id": dataset_id})
            return repo.list_relations(dataset_id)

    def update_relation(
        self, relation_id: str, *, join_type: str, dataset_id: str | None = None
    ) -> dict[str, Any]:
        if join_type not in VALID_JOIN_TYPES:
            raise ApiError(
                422, "RELATION_INVALID",
                f"连接类型仅支持 {'/'.join(VALID_JOIN_TYPES)}",
                {"join_type": join_type},
            )
        with self._metadata() as connection:
            with transaction(connection):
                self._require_owned_relation(connection, relation_id, dataset_id)
                RelationRepository(connection).update_relation_join_type(
                    relation_id, join_type=join_type, updated_at=utc_now_iso()
                )
                updated = RelationRepository(connection).get_relation(relation_id)
                assert updated is not None
                return updated

    def delete_relation(
        self, relation_id: str, *, dataset_id: str | None = None
    ) -> dict[str, Any]:
        with self._metadata() as connection:
            with transaction(connection):
                self._require_owned_relation(connection, relation_id, dataset_id)
                RelationRepository(connection).delete_relation(relation_id)
                return {"relation_id": relation_id, "deleted": True}

    # ---- 范围登记（BR-044）----------------------------------------------

    def register_session_scope(
        self,
        session_id: str,
        primary_dataset_id: str,
        joined: list[tuple[str, str]],
    ) -> list[dict[str, Any]]:
        """登记会话数据集范围（整单替换）。

        joined: [(dataset_id, relation_id)]，relation 必须连接范围内已有数据集。
        """
        if len(joined) > MAX_JOINED_DATASETS:
            raise ApiError(
                422, "SCOPE_LIMIT_EXCEEDED",
                f"一次分析最多 1 个主数据集 + {MAX_JOINED_DATASETS} 个关联数据集（BR-042）",
                {"joined": len(joined)},
            )

        with self._metadata() as connection:
            with transaction(connection):
                repo = RelationRepository(connection)
                if not repo.session_exists(session_id):
                    raise ApiError(404, "NOT_FOUND", "会话不存在",
                                   {"session_id": session_id})
                if not repo.dataset_exists(primary_dataset_id):
                    raise ApiError(404, "NOT_FOUND", "数据集不存在",
                                   {"dataset_id": primary_dataset_id})
                if repo.get_dataset_kind(primary_dataset_id) == "dictionary":
                    raise ApiError(422, "SCOPE_INVALID", "数据字典不能作为分析主数据集",
                                   {"dataset_id": primary_dataset_id})

                scope_ids = [primary_dataset_id]
                rows: list[tuple[str, str, str | None]] = [
                    (primary_dataset_id, "primary", None)
                ]
                for dataset_id, relation_id in joined:
                    if dataset_id in scope_ids:
                        raise ApiError(
                            422, "SCOPE_INVALID", "同一数据集不能重复加入数据范围",
                            {"dataset_id": dataset_id},
                        )
                    if not repo.dataset_exists(dataset_id):
                        raise ApiError(404, "NOT_FOUND", "数据集不存在",
                                       {"dataset_id": dataset_id})
                    if repo.get_dataset_kind(dataset_id) != "business":
                        raise ApiError(
                            422, "SCOPE_INVALID",
                            "仅业务数据集可作为关联数据集（BR-019）",
                            {"dataset_id": dataset_id},
                        )
                    relation = repo.get_relation(relation_id)
                    if relation is None:
                        raise ApiError(
                            422, "SCOPE_INVALID", "关联声明不存在或不可用",
                            {"relation_id": relation_id},
                        )
                    endpoints = {
                        relation["left_dataset_id"], relation["right_dataset_id"]
                    }
                    if dataset_id not in endpoints or not (endpoints - {dataset_id}) & set(scope_ids):
                        raise ApiError(
                            422, "SCOPE_INVALID",
                            "关联未连接到数据范围内已有的数据集，无法加入该关联",
                            {"dataset_id": dataset_id, "relation_id": relation_id},
                        )
                    scope_ids.append(dataset_id)
                    rows.append((dataset_id, "joined", relation_id))

                repo.replace_session_scope(session_id, rows)
                return repo.list_session_scope(session_id)

    def list_session_scope(self, session_id: str) -> list[dict[str, Any]]:
        with self._metadata() as connection:
            return RelationRepository(connection).list_session_scope(session_id)

    def snapshot_run_scope(self, run_id: str, session_id: str) -> list[dict[str, Any]]:
        """把会话范围快照到 run（审计/证据用，BR-044）。"""
        with self._metadata() as connection:
            with transaction(connection):
                repo = RelationRepository(connection)
                if not repo.run_exists(run_id):
                    raise ApiError(404, "NOT_FOUND", "运行记录不存在", {"run_id": run_id})
                if not repo.session_exists(session_id):
                    raise ApiError(404, "NOT_FOUND", "会话不存在",
                                   {"session_id": session_id})
                session_rows = repo.list_session_scope(session_id)
                repo.replace_run_scope(
                    run_id,
                    [(r["dataset_id"], r["role"], r["relation_id"])
                     for r in session_rows],
                )
                return repo.list_run_scope(run_id)

    def list_run_scope(self, run_id: str) -> list[dict[str, Any]]:
        with self._metadata() as connection:
            return RelationRepository(connection).list_run_scope(run_id)

    # ---- 内部工具 -------------------------------------------------------

    @staticmethod
    def _require_owned_relation(
        connection: sqlite3.Connection, relation_id: str, dataset_id: str | None
    ) -> dict[str, Any]:
        """关联不存在或不属于 dataset_id（给定时）→ 404（不泄露存在性）。"""
        relation = RelationRepository(connection).get_relation(relation_id)
        if relation is None or (
            dataset_id is not None
            and dataset_id
            not in (relation["left_dataset_id"], relation["right_dataset_id"])
        ):
            raise ApiError(404, "NOT_FOUND", "关联不存在", {"relation_id": relation_id})
        return relation

    @staticmethod
    def _require_field(
        repo: RelationRepository, field_id: str, dataset_id: str
    ) -> dict[str, Any]:
        field = repo.get_field(field_id)
        if field is None or field["dataset_id"] != dataset_id:
            raise ApiError(
                422, "RELATION_FIELD_NOT_FOUND",
                "字段不存在或不属于该数据集",
                {"field_id": field_id, "dataset_id": dataset_id},
            )
        return field
