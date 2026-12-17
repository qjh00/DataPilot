"""上传会话与数据集查询仓储。"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from typing import Any
from uuid import uuid4

from ..domain.models import (
    Dataset,
    DatasetField,
    SourceFile,
    UploadSession,
    utc_now_iso,
)
from ..services.session_service import SessionContext
from .metadata_repository import MetadataRepository


@dataclass(frozen=True, slots=True)
class DatasetBundle:
    dataset: Dataset
    source_file: SourceFile
    fields: list[DatasetField]
    upload_session: UploadSession | None


class DatasetRepository:
    """上传会话和数据集组合查询；不自行提交事务。"""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self._connection = connection
        self._metadata = MetadataRepository(connection)

    def create_upload_session(
        self,
        *,
        source_file_id: str,
        status: str = "parsing",
        format: str = "csv",
        sheet_name: str | None = None,
    ) -> UploadSession:
        record_id = uuid4().hex
        now = utc_now_iso()
        self._connection.execute(
            """
            INSERT INTO upload_sessions
                (id, source_file_id, status, format, encoding, delimiter,
                 headers_json, row_count, column_count, duplicate_row_count,
                 preview_json, quality_json, dataset_id, error_code,
                 error_detail, sheet_name, created_at, updated_at)
            VALUES (?, ?, ?, ?, NULL, NULL, NULL, NULL, NULL, NULL,
                    NULL, NULL, NULL, NULL, NULL, ?, ?, ?)
            """,
            (record_id, source_file_id, status, format, sheet_name, now, now),
        )
        return self.get_upload_session(record_id)  # type: ignore[return-value]

    def get_upload_session(self, upload_id: str) -> UploadSession | None:
        row = self._connection.execute(
            "SELECT * FROM upload_sessions WHERE id = ?", (upload_id,)
        ).fetchone()
        return self._row_to_upload_session(row) if row else None

    def mark_upload_ready(
        self,
        upload_id: str,
        *,
        encoding: str,
        delimiter: str,
        headers_json: str,
        row_count: int,
        column_count: int,
        duplicate_row_count: int,
        preview_json: str,
        quality_json: str,
        sheet_name: str | None = None,
    ) -> UploadSession:
        now = utc_now_iso()
        sets = [
            "status = 'ready'",
            "encoding = ?",
            "delimiter = ?",
            "headers_json = ?",
            "row_count = ?",
            "column_count = ?",
            "duplicate_row_count = ?",
            "preview_json = ?",
            "quality_json = ?",
            "error_code = NULL",
            "error_detail = NULL",
        ]
        args: list[Any] = [
            encoding,
            delimiter,
            headers_json,
            row_count,
            column_count,
            duplicate_row_count,
            preview_json,
            quality_json,
        ]
        if sheet_name is not None:
            sets.append("sheet_name = ?")
            args.append(sheet_name)
        sets.append("updated_at = ?")
        args.append(now)
        args.append(upload_id)
        self._connection.execute(
            f"UPDATE upload_sessions SET {', '.join(sets)} WHERE id = ?",
            args,
        )
        return self.get_upload_session(upload_id)  # type: ignore[return-value]

    def mark_upload_awaiting_sheet(
        self, upload_id: str
    ) -> UploadSession:
        now = utc_now_iso()
        self._connection.execute(
            """
            UPDATE upload_sessions
            SET status = 'awaiting_sheet_selection',
                error_code = NULL, error_detail = NULL,
                updated_at = ?
            WHERE id = ?
            """,
            (now, upload_id),
        )
        return self.get_upload_session(upload_id)  # type: ignore[return-value]

    def mark_upload_failed(
        self, upload_id: str, *, error_code: str, error_detail: str
    ) -> UploadSession:
        now = utc_now_iso()
        self._connection.execute(
            """
            UPDATE upload_sessions
            SET status = 'failed', error_code = ?, error_detail = ?,
                updated_at = ?
            WHERE id = ?
            """,
            (error_code, error_detail, now, upload_id),
        )
        return self.get_upload_session(upload_id)  # type: ignore[return-value]

    def mark_upload_confirmed(
        self, upload_id: str, *, dataset_id: str
    ) -> UploadSession:
        now = utc_now_iso()
        self._connection.execute(
            """
            UPDATE upload_sessions
            SET status = 'confirmed', dataset_id = ?, error_code = NULL,
                error_detail = NULL, updated_at = ?
            WHERE id = ?
            """,
            (dataset_id, now, upload_id),
        )
        return self.get_upload_session(upload_id)  # type: ignore[return-value]

    def list_ready_datasets(self, actor: SessionContext) -> list[Dataset]:
        """DP-116：actor 必传，仅返回 actor 可见的就绪数据集（05 §20.4）。"""
        return [
            dataset
            for dataset in self._metadata.list_datasets(actor)
            if dataset.status == "ready"
        ]

    def get_dataset_bundle(self, dataset_id: str) -> DatasetBundle | None:
        dataset = self._metadata.get_dataset(dataset_id)
        if dataset is None:
            return None

        source_file = self._metadata.get_source_file(dataset.source_file_id)
        if source_file is None:
            return None

        row = self._connection.execute(
            """
            SELECT * FROM upload_sessions
            WHERE dataset_id = ?
            ORDER BY created_at DESC
            LIMIT 1
            """,
            (dataset_id,),
        ).fetchone()

        return DatasetBundle(
            dataset=dataset,
            source_file=source_file,
            fields=self._metadata.list_dataset_fields(dataset_id),
            upload_session=self._row_to_upload_session(row) if row else None,
        )

    # ---- DP-047 删除数据集（FR-007） ---------------------------------------

    def list_artifact_paths_for_dataset(self, dataset_id: str) -> list[str]:
        """该数据集全部 run 的结果产物相对路径（含 table:// 协议项，由调用方过滤）。"""
        rows = self._connection.execute(
            """
            SELECT a.relative_path AS relative_path
            FROM result_artifacts a
            JOIN runs r ON r.id = a.run_id
            WHERE r.dataset_id = ?
            ORDER BY a.created_at, a.id
            """,
            (dataset_id,),
        ).fetchall()
        return [row["relative_path"] for row in rows]

    def delete_dataset_cascade(
        self, *, dataset_id: str, source_file_id: str
    ) -> dict[str, int]:
        """按外键依赖逆序删除数据集及全部派生元数据（BR-037）。

        调用方负责事务（单事务原子，BR-039）；仅删元数据，
        文件与分析表由 DatasetService 补偿清理。
        """
        run_scope = "(SELECT id FROM runs WHERE dataset_id = ?)"
        session_scope = "(SELECT id FROM analysis_sessions WHERE dataset_id = ?)"
        steps: list[tuple[str, str, tuple]] = [
            # V1.2 BR-045：范围与关联级联清理（先于 runs/sessions/datasets 删除）
            ("run_dataset_scope",
             f"DELETE FROM run_dataset_scope WHERE dataset_id = ?"
             f" OR run_id IN {run_scope}", (dataset_id, dataset_id)),
            ("session_dataset_scope",
             f"DELETE FROM session_dataset_scope WHERE dataset_id = ?"
             f" OR session_id IN {session_scope}", (dataset_id, dataset_id)),
            ("dataset_relations",
             "DELETE FROM dataset_relations WHERE left_dataset_id = ?"
             " OR right_dataset_id = ?", (dataset_id, dataset_id)),
            ("result_artifacts",
             f"DELETE FROM result_artifacts WHERE run_id IN {run_scope}", (dataset_id,)),
            ("feedback",
             f"DELETE FROM feedback WHERE run_id IN {run_scope}", (dataset_id,)),
            ("run_events",
             f"DELETE FROM run_events WHERE run_id IN {run_scope}", (dataset_id,)),
            ("runs", "DELETE FROM runs WHERE dataset_id = ?", (dataset_id,)),
            ("conversation_turns",
             f"DELETE FROM conversation_turns WHERE session_id IN {session_scope}",
             (dataset_id,)),
            ("analysis_sessions",
             "DELETE FROM analysis_sessions WHERE dataset_id = ?", (dataset_id,)),
            ("metric_revisions",
             "DELETE FROM metric_revisions WHERE dataset_id = ?", (dataset_id,)),
            ("metrics", "DELETE FROM metrics WHERE dataset_id = ?", (dataset_id,)),
            ("dataset_fields",
             "DELETE FROM dataset_fields WHERE dataset_id = ?", (dataset_id,)),
            ("datasets", "DELETE FROM datasets WHERE id = ?", (dataset_id,)),
            ("upload_sessions",
             "DELETE FROM upload_sessions WHERE source_file_id = ?",
             (source_file_id,)),
            ("source_files", "DELETE FROM source_files WHERE id = ?", (source_file_id,)),
        ]
        counts: dict[str, int] = {}
        for name, sql, params in steps:
            counts[name] = self._connection.execute(sql, params).rowcount
        return counts

    @staticmethod
    def _row_to_upload_session(row: sqlite3.Row) -> UploadSession:
        return UploadSession(
            id=row["id"],
            source_file_id=row["source_file_id"],
            status=row["status"],
            format=row["format"],
            encoding=row["encoding"],
            delimiter=row["delimiter"],
            headers_json=row["headers_json"],
            row_count=row["row_count"],
            column_count=row["column_count"],
            duplicate_row_count=row["duplicate_row_count"],
            preview_json=row["preview_json"],
            quality_json=row["quality_json"],
            dataset_id=row["dataset_id"],
            error_code=row["error_code"],
            error_detail=row["error_detail"],
            sheet_name=row["sheet_name"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )
