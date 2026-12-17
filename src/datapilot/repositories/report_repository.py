"""FR-068：reports 表仓储（DP-110）。

与 MetadataRepository 同构：方法接收 sqlite3.Connection，参数化 SQL，返回 dict。
slots_json / artifacts_json 原样存取（结构由 service 层约定）。
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from datapilot.repositories.visibility import visibility_condition
from datapilot.services.session_service import SessionContext


class ReportRepository:
    def __init__(self, connection: sqlite3.Connection) -> None:
        self._connection = connection

    def create_report(
        self,
        *,
        report_id: str,
        dataset_id: str,
        data_version: int,
        period_type: str,
        period_start: str,
        period_end: str,
        time_field_id: str | None,
        status: str,
        created_at: str,
    ) -> None:
        self._connection.execute(
            """
            INSERT INTO reports
                (id, dataset_id, data_version, period_type, period_start,
                 period_end, time_field_id, status, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                report_id,
                dataset_id,
                data_version,
                period_type,
                period_start,
                period_end,
                time_field_id,
                status,
                created_at,
            ),
        )

    def finalize_report(
        self,
        report_id: str,
        *,
        status: str,
        slots_json: str | None,
        artifacts_json: str | None,
        prompt_id: str | None,
        prompt_version: str | None,
        prompt_hash: str | None,
        report_hash: str | None,
        completed_at: str,
        duration_ms: int,
        error_code: str | None,
        error_detail: str | None,
    ) -> bool:
        cursor = self._connection.execute(
            """
            UPDATE reports
               SET status = ?, slots_json = ?, artifacts_json = ?,
                   prompt_id = ?, prompt_version = ?, prompt_hash = ?,
                   report_hash = ?, completed_at = ?, duration_ms = ?,
                   error_code = ?, error_detail = ?
             WHERE id = ?
            """,
            (
                status,
                slots_json,
                artifacts_json,
                prompt_id,
                prompt_version,
                prompt_hash,
                report_hash,
                completed_at,
                duration_ms,
                error_code,
                error_detail,
                report_id,
            ),
        )
        return cursor.rowcount == 1

    def get_report(self, report_id: str) -> dict[str, Any] | None:
        row = self._connection.execute(
            "SELECT * FROM reports WHERE id = ?", (report_id,)
        ).fetchone()
        return dict(row) if row else None

    def list_reports(
        self,
        actor: SessionContext,
        *,
        dataset_id: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[int, list[dict[str, Any]]]:
        """DP-116：actor 必传，仅返回可见数据集的报告（05 §20.4）。"""
        visibility_sql, visibility_params = visibility_condition(actor)
        where = f"WHERE {visibility_sql}"
        params: list[Any] = list(visibility_params)
        if dataset_id:
            where += " AND reports.dataset_id = ?"
            params.append(dataset_id)
        total = self._connection.execute(
            f"SELECT COUNT(*) AS count FROM reports"
            f" JOIN datasets d ON d.id = reports.dataset_id {where}",
            params,
        ).fetchone()["count"]
        rows = self._connection.execute(
            f"""
            SELECT reports.* FROM reports
            JOIN datasets d ON d.id = reports.dataset_id
            {where}
             ORDER BY reports.created_at DESC, reports.id DESC
             LIMIT ? OFFSET ?
            """,
            (*params, limit, offset),
        ).fetchall()
        return total, [dict(row) for row in rows]

    def list_artifact_paths_for_dataset(self, dataset_id: str) -> list[str]:
        """该数据集全部报告产物的相对路径（数据集删除补偿清理用，BR-120）。"""
        rows = self._connection.execute(
            "SELECT artifacts_json FROM reports WHERE dataset_id = ?", (dataset_id,)
        ).fetchall()
        paths: list[str] = []
        for row in rows:
            raw = row["artifacts_json"]
            if not raw:
                continue
            try:
                artifacts = json.loads(raw)
            except ValueError:
                continue
            if isinstance(artifacts, list):
                paths.extend(a["relative_path"] for a in artifacts if a.get("relative_path"))
        return paths

    def count_reports_for_dataset(self, dataset_id: str) -> int:
        return self._connection.execute(
            "SELECT COUNT(*) AS count FROM reports WHERE dataset_id = ?",
            (dataset_id,),
        ).fetchone()["count"]
