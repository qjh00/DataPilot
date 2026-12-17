from __future__ import annotations

import sqlite3
from uuid import uuid4

from ..domain.metrics.metric_definition import MetricDefinition, MetricStatus
from ..domain.models import (
    Dataset,
    DatasetField,
    DatasetKind,
    DatasetStatus,
    ResultArtifact,
    SourceFile,
    utc_now_iso,
)
from ..services.session_service import SessionContext
from .visibility import visibility_condition


def _kind_value(kind: str | DatasetKind) -> str:
    return kind.value if isinstance(kind, DatasetKind) else str(kind)


def _status_value(status: str | DatasetStatus) -> str:
    return status.value if isinstance(status, DatasetStatus) else str(status)


class MetadataRepository:
    """元数据参数化读写；不自行提交事务，由调用方控制边界。"""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self._connection = connection

    def create_source_file(
        self,
        *,
        original_name: str,
        stored_relative_path: str,
        size_bytes: int,
        mime_type: str,
        sha256: str,
    ) -> SourceFile:
        record_id = uuid4().hex
        created_at = utc_now_iso()
        self._connection.execute(
            """
            INSERT INTO source_files
                (id, original_name, stored_relative_path, size_bytes, mime_type,
                 sha256, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                record_id,
                original_name,
                stored_relative_path,
                size_bytes,
                mime_type,
                sha256,
                created_at,
            ),
        )
        return SourceFile(
            id=record_id,
            original_name=original_name,
            stored_relative_path=stored_relative_path,
            size_bytes=size_bytes,
            mime_type=mime_type,
            sha256=sha256,
            created_at=created_at,
        )

    def get_source_file(self, source_file_id: str) -> SourceFile | None:
        row = self._connection.execute(
            "SELECT * FROM source_files WHERE id = ?", (source_file_id,)
        ).fetchone()
        return self._row_to_source_file(row) if row else None

    def create_dataset(
        self,
        *,
        source_file_id: str,
        name: str,
        kind: str | DatasetKind,
        status: str | DatasetStatus,
        sheet_name: str | None = None,
        row_count: int | None = None,
        column_count: int | None = None,
        internal_table_name: str | None = None,
        data_version: int = 1,
        owner_user_id: str | None = None,
        visibility: str | None = None,
    ) -> Dataset:
        record_id = uuid4().hex
        now = utc_now_iso()
        kind_value = _kind_value(kind)
        status_value = _status_value(status)

        self._connection.execute(
            """
            INSERT INTO datasets
                (id, source_file_id, name, kind, sheet_name, status, row_count,
                 column_count, internal_table_name, data_version,
                 owner_user_id, visibility, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                record_id,
                source_file_id,
                name,
                kind_value,
                sheet_name,
                status_value,
                row_count,
                column_count,
                internal_table_name,
                data_version,
                owner_user_id,
                visibility,
                now,
                now,
            ),
        )
        return Dataset(
            id=record_id,
            source_file_id=source_file_id,
            name=name,
            kind=kind_value,
            sheet_name=sheet_name,
            status=status_value,
            row_count=row_count,
            column_count=column_count,
            internal_table_name=internal_table_name,
            data_version=data_version,
            created_at=now,
            updated_at=now,
            owner_user_id=owner_user_id,
            visibility=visibility,
        )

    def get_dataset(self, dataset_id: str) -> Dataset | None:
        row = self._connection.execute(
            "SELECT * FROM datasets WHERE id = ?", (dataset_id,)
        ).fetchone()
        return self._row_to_dataset(row) if row else None

    def list_datasets(self, actor: SessionContext) -> list[Dataset]:
        """DP-116：actor 必传（Q-D116-A 选 A），仅返回可见数据集（05 §20.4）。"""
        condition, params = visibility_condition(actor)
        rows = self._connection.execute(
            f"SELECT * FROM datasets d WHERE {condition}"
            " ORDER BY d.created_at DESC, d.id DESC",
            params,
        ).fetchall()
        return [self._row_to_dataset(row) for row in rows]

    def add_dataset_field(
        self,
        dataset_id: str,
        *,
        ordinal: int,
        source_name: str,
        internal_name: str,
        inferred_type: str,
        missing_count: int = 0,
        non_null_count: int = 0,
        sample_values_json: str | None = None,
        is_queryable: bool = True,
        effective_type: str | None = None,
        type_source: str = "inferred",
        original_inferred_type: str | None = None,
        type_updated_at: str | None = None,
    ) -> DatasetField:
        record_id = uuid4().hex
        resolved_effective = (
            effective_type if effective_type is not None else inferred_type
        )
        self._connection.execute(
            """
            INSERT INTO dataset_fields
                (id, dataset_id, ordinal, source_name, internal_name,
                 inferred_type, effective_type, type_source, original_inferred_type,
                 type_updated_at, missing_count, non_null_count,
                 sample_values_json, is_queryable)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                record_id,
                dataset_id,
                ordinal,
                source_name,
                internal_name,
                inferred_type,
                resolved_effective,
                type_source,
                original_inferred_type,
                type_updated_at,
                missing_count,
                non_null_count,
                sample_values_json,
                int(is_queryable),
            ),
        )
        return DatasetField(
            id=record_id,
            dataset_id=dataset_id,
            ordinal=ordinal,
            source_name=source_name,
            internal_name=internal_name,
            inferred_type=inferred_type,
            effective_type=resolved_effective,
            missing_count=missing_count,
            non_null_count=non_null_count,
            sample_values_json=sample_values_json,
            is_queryable=is_queryable,
            type_source=type_source,
            original_inferred_type=original_inferred_type,
            type_updated_at=type_updated_at,
        )

    # ---- DP-030 字段类型手动修正 ----------------------------------------

    def update_field_type(
        self,
        field_id: str,
        *,
        effective_type: str,
        original_inferred_type: str,
        type_updated_at: str,
    ) -> None:
        """手动修正生效类型：inferred_type 保持不变（审计口径），只更新生效类型。"""
        self._connection.execute(
            """
            UPDATE dataset_fields
            SET effective_type = ?, type_source = 'manual',
                original_inferred_type = ?, type_updated_at = ?
            WHERE id = ?
            """,
            (effective_type, original_inferred_type, type_updated_at, field_id),
        )

    def list_dataset_fields(self, dataset_id: str) -> list[DatasetField]:
        rows = self._connection.execute(
            "SELECT * FROM dataset_fields WHERE dataset_id = ? ORDER BY ordinal",
            (dataset_id,),
        ).fetchall()
        return [self._row_to_dataset_field(row) for row in rows]

    def get_result_artifact(self, artifact_id: str) -> ResultArtifact | None:
        row = self._connection.execute(
            "SELECT * FROM result_artifacts WHERE id = ?", (artifact_id,)
        ).fetchone()
        return self._row_to_result_artifact(row) if row else None

    # ---- DP-011 替换数据 ---------------------------------------------------

    def increment_data_version(
        self, dataset_id: str, new_internal_table_name: str
    ) -> int:
        row = self._connection.execute(
            "SELECT data_version FROM datasets WHERE id = ?", (dataset_id,)
        ).fetchone()
        old_version = int(row["data_version"]) if row else 0
        self._connection.execute(
            "UPDATE datasets"
            " SET internal_table_name = ?, data_version = data_version + 1,"
            " updated_at = datetime('now')"
            " WHERE id = ?",
            (new_internal_table_name, dataset_id),
        )
        return old_version

    def mark_dataset_loading(self, dataset_id: str) -> None:
        self._connection.execute(
            "UPDATE datasets SET status = 'loading', updated_at = datetime('now')"
            " WHERE id = ?",
            (dataset_id,),
        )

    def mark_dataset_ready(self, dataset_id: str) -> None:
        self._connection.execute(
            "UPDATE datasets SET status = 'ready', updated_at = datetime('now')"
            " WHERE id = ?",
            (dataset_id,),
        )

    def clear_dataset_fields(self, dataset_id: str) -> None:
        self._connection.execute(
            "DELETE FROM dataset_fields WHERE dataset_id = ?", (dataset_id,)
        )

    def update_dataset_counts(
        self, dataset_id: str, *, row_count: int, column_count: int,
        sheet_name: str | None = None,
    ) -> None:
        sets = ["row_count = ?", "column_count = ?"]
        args: list[Any] = [row_count, column_count]
        if sheet_name is not None:
            sets.append("sheet_name = ?")
            args.append(sheet_name)
        sets.append("updated_at = datetime('now')")
        args.append(dataset_id)
        self._connection.execute(
            f"UPDATE datasets SET {', '.join(sets)} WHERE id = ?", args
        )

    @staticmethod
    def _row_to_source_file(row: sqlite3.Row) -> SourceFile:
        return SourceFile(
            id=row["id"],
            original_name=row["original_name"],
            stored_relative_path=row["stored_relative_path"],
            size_bytes=row["size_bytes"],
            mime_type=row["mime_type"],
            sha256=row["sha256"],
            created_at=row["created_at"],
        )

    @staticmethod
    def _row_to_dataset(row: sqlite3.Row) -> Dataset:
        return Dataset(
            id=row["id"],
            source_file_id=row["source_file_id"],
            name=row["name"],
            kind=row["kind"],
            sheet_name=row["sheet_name"],
            status=row["status"],
            row_count=row["row_count"],
            column_count=row["column_count"],
            internal_table_name=row["internal_table_name"],
            data_version=row["data_version"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            owner_user_id=row["owner_user_id"],
            visibility=row["visibility"],
        )

    # ---- DP-123：归属用户名批量解析 + 共享可见性写 --------------------------

    def list_owner_usernames(
        self, dataset_ids: list[str]
    ) -> dict[str, str | None]:
        """批量 LEFT JOIN users 解析 dataset_id → owner_username（无 N+1）。

        owner 被删 / owner_user_id 为 NULL → None；不在入参中的数据集不出现在结果里。
        全部参数化，不拼接用户输入（防注入）。
        """
        if not dataset_ids:
            return {}
        placeholders = ", ".join("?" for _ in dataset_ids)
        rows = self._connection.execute(
            f"SELECT d.id AS dataset_id, u.username AS owner_username"
            f" FROM datasets d LEFT JOIN users u ON u.id = d.owner_user_id"
            f" WHERE d.id IN ({placeholders})",
            list(dataset_ids),
        ).fetchall()
        return {row["dataset_id"]: row["owner_username"] for row in rows}

    def update_visibility(self, dataset_id: str, visibility: str) -> None:
        """写 visibility 并刷新 updated_at；调用方负责事务边界。

        不存在的数据集为 no-op（不抛错，由调用方鉴权层以 404 兜底）。
        """
        self._connection.execute(
            "UPDATE datasets SET visibility = ?, updated_at = ? WHERE id = ?",
            (visibility, utc_now_iso(), dataset_id),
        )

    def update_dataset_name(self, dataset_id: str, name: str) -> None:
        """仅更新显示名称与 updated_at；调用方负责事务边界。

        内部表、数据版本、字段、源文件与分析结果均不在此 SQL 的更新范围内。
        """
        self._connection.execute(
            "UPDATE datasets SET name = ?, updated_at = ? WHERE id = ?",
            (name, utc_now_iso(), dataset_id),
        )

    @staticmethod
    def _row_to_dataset_field(row: sqlite3.Row) -> DatasetField:
        return DatasetField(
            id=row["id"],
            dataset_id=row["dataset_id"],
            ordinal=row["ordinal"],
            source_name=row["source_name"],
            internal_name=row["internal_name"],
            inferred_type=row["inferred_type"],
            # 兜底：旧版本代码在 0006 迁移后写入的行 effective_type 可能为 NULL，
            # 此时按"未修正 = 推断类型"语义回落（持久层边界的数据容错）
            effective_type=row["effective_type"] or row["inferred_type"],
            missing_count=row["missing_count"],
            non_null_count=row["non_null_count"],
            sample_values_json=row["sample_values_json"],
            is_queryable=bool(row["is_queryable"]),
            type_source=row["type_source"],
            original_inferred_type=row["original_inferred_type"],
            type_updated_at=row["type_updated_at"],
        )

    @staticmethod
    def _row_to_result_artifact(row: sqlite3.Row) -> ResultArtifact:
        return ResultArtifact(
            id=row["id"],
            run_id=row["run_id"],
            kind=row["kind"],
            relative_path=row["relative_path"],
            schema_json=row["schema_json"],
            result_hash=row["result_hash"],
            row_count=row["row_count"],
            total_row_count=row["total_row_count"],
            truncated=bool(row["truncated"]),
            created_at=row["created_at"],
        )

    # ---- DP-012 metrics ----------------------------------------------------

    def create_metric(
        self,
        *,
        dataset_id: str,
        name: str,
        description: str | None,
        definition_json: str,
        field_id: str,
        aggregation: str,
        time_field_id: str | None = None,
        status: str | MetricStatus = MetricStatus.ACTIVE,
        operator: str = "本地用户",
    ) -> MetricDefinition:
        record_id = uuid4().hex
        now = utc_now_iso()
        status_value = status.value if isinstance(status, MetricStatus) else str(status)
        self._connection.execute(
            """
            INSERT INTO metrics
                (id, dataset_id, name, description, definition_json, aggregation,
                 time_field_id, status, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                record_id,
                dataset_id,
                name,
                description,
                definition_json,
                aggregation,
                time_field_id,
                status_value,
                now,
                now,
            ),
        )
        metric = MetricDefinition(
            metric_id=record_id,
            dataset_id=dataset_id,
            name=name,
            description=description,
            definition_json=definition_json,
            field_id=field_id,
            aggregation=aggregation,
            time_field_id=time_field_id,
            status=status_value,
            created_at=now,
            updated_at=now,
        )
        # DP-070（FR-014 / BR-059）：创建写 v1 版本快照
        self._record_metric_revision(
            metric, change_type="created", change_summary="创建指标", operator=operator
        )
        return metric

    def get_metric(self, metric_id: str) -> MetricDefinition | None:
        row = self._connection.execute(
            "SELECT * FROM metrics WHERE id = ?", (metric_id,)
        ).fetchone()
        return self._row_to_metric(row) if row else None

    def list_metrics_for_dataset(
        self, dataset_id: str, *, active_only: bool = False
    ) -> list[MetricDefinition]:
        if active_only:
            rows = self._connection.execute(
                "SELECT * FROM metrics"
                " WHERE dataset_id = ? AND status = 'active'"
                " ORDER BY name",
                (dataset_id,),
            ).fetchall()
        else:
            rows = self._connection.execute(
                "SELECT * FROM metrics WHERE dataset_id = ? ORDER BY name",
                (dataset_id,),
            ).fetchall()
        return [self._row_to_metric(r) for r in rows]

    def update_metric(
        self,
        metric_id: str,
        *,
        name: str | None = None,
        description: str | None = None,
        definition_json: str | None = None,
        field_id: str | None = None,
        aggregation: str | None = None,
        time_field_id: str | None = None,
        status: str | MetricStatus | None = None,
        operator: str = "本地用户",
    ) -> MetricDefinition | None:
        """原子更新：只写提供的字段，其他保持不变。返回更新后的完整对象。"""
        before = self.get_metric(metric_id)
        sets: list[str] = []
        args: list[Any] = []
        if name is not None:
            sets.append("name = ?")
            args.append(name)
        if description is not None:
            sets.append("description = ?")
            args.append(description)
        if definition_json is not None:
            sets.append("definition_json = ?")
            args.append(definition_json)
        if field_id is not None:
            sets.append("aggregation = ?")  # field_id 与 definition_json 同步更新
            args.append(aggregation)  # type: ignore[arg-type]  # 必须一起更新
        if aggregation is not None:
            sets.append("aggregation = ?")
            args.append(aggregation)
        if time_field_id is not None:
            sets.append("time_field_id = ?")
            args.append(time_field_id)
        if status is not None:
            status_value = status.value if isinstance(status, MetricStatus) else str(status)
            sets.append("status = ?")
            args.append(status_value)
        if not sets:
            return before
        sets.append("updated_at = datetime('now')")
        args.append(metric_id)
        self._connection.execute(
            f"UPDATE metrics SET {', '.join(sets)} WHERE id = ?",
            args,
        )
        after = self.get_metric(metric_id)
        # DP-070（FR-014 / BR-059）：实际发生变化才写版本快照；无变化不产生新版本
        if before is not None and after is not None:
            summary = self._change_summary(before, after)
            if summary is not None:
                self._record_metric_revision(
                    after,
                    change_type="updated",
                    change_summary=summary,
                    operator=operator,
                )
        return after

    def delete_metric(self, metric_id: str, *, operator: str = "本地用户") -> None:
        before = self.get_metric(metric_id)
        self._connection.execute("DELETE FROM metrics WHERE id = ?", (metric_id,))
        # DP-070（FR-014 / BR-060 / Q6=A）：删除写「已删除」标记版本，历史保留
        if before is not None:
            self._record_metric_revision(
                before,
                change_type="deleted",
                change_summary="删除指标（历史保留）",
                operator=operator,
            )

    def has_metric_with_name(self, dataset_id: str, name: str) -> bool:
        row = self._connection.execute(
            "SELECT 1 FROM metrics WHERE dataset_id = ? AND name = ? LIMIT 1",
            (dataset_id, name),
        ).fetchone()
        return row is not None

    # ---- DP-070（FR-014）指标版本与审计 ------------------------------------

    def list_metric_revisions(self, metric_id: str) -> list[dict[str, Any]]:
        """按版本号倒序返回变更历史（新版本在前）。"""
        rows = self._connection.execute(
            "SELECT * FROM metric_revisions WHERE metric_id = ?"
            " ORDER BY revision DESC",
            (metric_id,),
        ).fetchall()
        return [dict(row) for row in rows]

    def get_metric_revision(
        self, metric_id: str, revision: int
    ) -> dict[str, Any] | None:
        row = self._connection.execute(
            "SELECT * FROM metric_revisions WHERE metric_id = ? AND revision = ?",
            (metric_id, revision),
        ).fetchone()
        return dict(row) if row else None

    def list_metric_current_revisions(self, dataset_id: str) -> dict[str, int]:
        """DP-073：返回数据集各指标当前版本号 {metric_id: max(revision)}。"""
        rows = self._connection.execute(
            "SELECT metric_id, MAX(revision) AS rev FROM metric_revisions"
            " WHERE dataset_id = ? GROUP BY metric_id",
            (dataset_id,),
        ).fetchall()
        return {row["metric_id"]: int(row["rev"]) for row in rows}

    def list_metric_revisions_in_range(
        self, *, dataset_ids: list[str], start: str, end: str
    ) -> list[dict[str, Any]]:
        """DP-074：按数据集 + effective_at 闭区间返回指标变更记录（时间升序）。"""
        if not dataset_ids:
            return []
        placeholders = ", ".join("?" for _ in dataset_ids)
        rows = self._connection.execute(
            f"SELECT * FROM metric_revisions"
            f" WHERE dataset_id IN ({placeholders})"
            f" AND effective_at >= ? AND effective_at <= ?"
            f" ORDER BY effective_at, revision",
            (*dataset_ids, start, end),
        ).fetchall()
        return [dict(row) for row in rows]

    def _record_metric_revision(
        self,
        metric: MetricDefinition,
        *,
        change_type: str,
        change_summary: str | None,
        operator: str,
    ) -> None:
        row = self._connection.execute(
            "SELECT COALESCE(MAX(revision), 0) AS max_rev"
            " FROM metric_revisions WHERE metric_id = ?",
            (metric.metric_id,),
        ).fetchone()
        now = utc_now_iso()
        self._connection.execute(
            """
            INSERT INTO metric_revisions
                (id, metric_id, dataset_id, revision, snapshot_json,
                 change_type, change_summary, operator, effective_at, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                uuid4().hex,
                metric.metric_id,
                metric.dataset_id,
                int(row["max_rev"]) + 1,
                self._metric_snapshot_json(metric),
                change_type,
                change_summary,
                operator,
                now,
                now,
            ),
        )

    @staticmethod
    def _metric_snapshot_json(metric: MetricDefinition) -> str:
        import json as _json

        try:
            definition: Any = _json.loads(metric.definition_json)
        except Exception:
            definition = metric.definition_json
        return _json.dumps(
            {
                "name": metric.name,
                "description": metric.description,
                "definition": definition,
                "aggregation": metric.aggregation,
                "time_field_id": metric.time_field_id,
                "status": metric.status,
            },
            ensure_ascii=False,
        )

    @staticmethod
    def _change_summary(before: MetricDefinition, after: MetricDefinition) -> str | None:
        labels: list[str] = []
        if before.name != after.name:
            labels.append("名称")
        if before.description != after.description:
            labels.append("说明")
        if (
            before.definition_json != after.definition_json
            or before.aggregation != after.aggregation
        ):
            labels.append("定义")
        if before.time_field_id != after.time_field_id:
            labels.append("时间字段")
        if before.status != after.status:
            labels.append("状态")
        if not labels:
            return None
        return "修改：" + "、".join(labels)

    @staticmethod
    def _row_to_metric(row: sqlite3.Row) -> MetricDefinition:
        # 从 definition_json 解出 field_id / aggregation
        import json as _json
        try:
            parsed = _json.loads(row["definition_json"])
            field_id = parsed.get("field_id", "")
            aggregation = parsed.get("aggregation", row["aggregation"])
        except Exception:
            field_id = ""
            aggregation = row["aggregation"]
        return MetricDefinition(
            metric_id=row["id"],
            dataset_id=row["dataset_id"],
            name=row["name"],
            description=row["description"],
            definition_json=row["definition_json"],
            field_id=field_id,
            aggregation=aggregation,
            time_field_id=row["time_field_id"],
            status=row["status"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )
