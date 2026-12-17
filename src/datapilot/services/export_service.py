"""DP-016：导出编排服务。

职责：从已有的查询结果和证据导出 CSV + Markdown +（可选）PNG。
不重新查询、不重新渲染图表；任何失败都降级，不改变 run 状态（EX-016）。
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

from datapilot.domain.runs.run_state import RunState
from datapilot.domain.results.row_count_contract import legacy_row_count_fields
from datapilot.infrastructure.db.connection import connect_metadata, transaction
from datapilot.infrastructure.exports.csv_exporter import export as export_csv
from datapilot.infrastructure.exports.markdown_evidence_exporter import (
    QUESTION_REDACTED,
    export as export_markdown,
)
from datapilot.repositories.metadata_repository import MetadataRepository
from datapilot.repositories.run_repository import RunRepository
from datapilot.security.paths import resolve_workspace_path

_LOGGER = logging.getLogger("datapilot.export")

_SUCCESS_STATES = frozenset({RunState.SUCCEEDED, RunState.EMPTY})


def load_export_reference_data(
    repo: MetadataRepository, run: dict[str, Any]
) -> tuple[dict[str, str], dict[str, str], dict[str, dict[str, Any]]]:
    """读取字段业务名和本次运行对应的指标版本，不重新执行查询。"""
    dataset_id = str(run["dataset_id"])
    field_labels = {
        field.id: field.source_name
        for field in repo.list_dataset_fields(dataset_id)
    }
    metrics = repo.list_metrics_for_dataset(dataset_id)
    metric_labels = {metric.metric_id: metric.name for metric in metrics}

    snapshot: dict[str, Any] = {}
    raw_snapshot = run.get("semantic_snapshot_json")
    if raw_snapshot:
        try:
            parsed = json.loads(raw_snapshot) if isinstance(raw_snapshot, str) else raw_snapshot
            if isinstance(parsed, dict):
                snapshot = parsed
        except (json.JSONDecodeError, TypeError):
            snapshot = {}
    snapshot_metrics = {
        str(item.get("metric_id")): item
        for item in snapshot.get("metrics", [])
        if isinstance(item, dict) and item.get("metric_id")
    } if isinstance(snapshot.get("metrics", []), list) else {}

    metric_ids = set(snapshot_metrics)
    raw_intent = run.get("intent_json")
    try:
        intent = json.loads(raw_intent) if isinstance(raw_intent, str) else raw_intent
        if isinstance(intent, dict):
            measurement = intent.get("measure") or intent.get("metric")
            if isinstance(measurement, dict) and measurement.get("metric_id"):
                metric_ids.add(str(measurement["metric_id"]))
    except (json.JSONDecodeError, TypeError):
        pass

    metric_details: dict[str, dict[str, Any]] = {}
    for metric_id in metric_ids:
        snapshot_metric = snapshot_metrics.get(metric_id, {})
        if snapshot_metric.get("name"):
            metric_labels[metric_id] = str(snapshot_metric["name"])
        revision = snapshot_metric.get("revision")
        if revision is None:
            continue
        try:
            revision_number = int(revision)
        except (TypeError, ValueError):
            metric_details[metric_id] = {"revision": revision}
            continue
        revision_row = repo.get_metric_revision(metric_id, revision_number)
        if revision_row is None:
            metric_details[metric_id] = {"revision": revision}
            continue
        try:
            revision_snapshot = json.loads(revision_row["snapshot_json"])
        except (json.JSONDecodeError, TypeError):
            revision_snapshot = {}
        if isinstance(revision_snapshot, dict):
            metric_details[metric_id] = {
                **revision_snapshot,
                "revision": revision_number,
            }
    return field_labels, metric_labels, metric_details


def write_file_atomically(workspace_root: Path, rel_path: str, data: bytes) -> None:
    """受控原子写入（DP-074 共享）：路径边界校验 + 同目录临时文件 + os.replace。

    任何时刻目标文件要么是旧完整版、要么是新完整版；失败清理临时文件不留残留。
    """
    target = resolve_workspace_path(workspace_root, rel_path)
    target.parent.mkdir(parents=True, exist_ok=True)

    import os
    import tempfile

    fd, temp_path_str = tempfile.mkstemp(
        prefix=".tmp-", suffix=".part", dir=str(target.parent)
    )
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temp_path_str, target)
    except BaseException:
        try:
            Path(temp_path_str).unlink()
        except FileNotFoundError:
            pass
        raise


class ExportNotAvailableError(Exception):
    """运行不可导出（状态不对或没有结果）。"""


class ExportService:
    def __init__(
        self,
        *,
        metadata_db_path: Path,
        workspace_root: Path,
    ) -> None:
        self._db = metadata_db_path
        self._exports_dir = workspace_root / "exports"
        self._include_user_question = False

    def set_user_question_visible(self, visible: bool) -> None:
        """由 API 在会话归属校验后设置；默认关闭，避免内部调用意外带出问题。"""
        self._include_user_question = bool(visible)

    def trigger_export(self, run_id: str) -> dict[str, Any]:
        """触发一次导出，返回导出结果 dict。

        Returns:
            {
                "csv_artifact_id": str | None,
                "markdown_artifact_id": str | None,
                "png_artifact_id": str | None,
                "result_hash": str,
                "row_count": int,
                "total_row_count": int,
                "truncated": bool,
            }
        任何 artifact_id 为 None 表示该类型没生成（可能是降级或不存在）。
        """
        # ---- 1. 查 run + table artifact + dataset + png artifact ----
        with connect_metadata(self._db) as conn:
            repo = RunRepository(conn)
            meta_repo = MetadataRepository(conn)

            run = repo.get_run(run_id)
            if run is None:
                raise ExportNotAvailableError(f"运行不存在: {run_id}")
            # 只有 API 已确认会话 owner/admin 时才读取并写入完整问题。
            # 共享数据集的其他用户仍可导出结果，但不能借 Markdown 获得他人提问。
            # 旧记录缺 turn 时保持 None，由导出器显示“未登记”，不猜测。
            if self._include_user_question:
                turn = repo.get_turn(run["turn_id"])
                if turn is not None:
                    run["user_question"] = turn.get("user_question")
            else:
                run["user_question"] = QUESTION_REDACTED

            state = RunState(run["state"])
            if state not in _SUCCESS_STATES:
                raise ExportNotAvailableError(
                    f"运行状态 {state.value} 不可导出"
                )

            table_artifact = repo.get_artifact_by_run_and_kind(run_id, "table")
            if table_artifact is None or not table_artifact.get("schema_json"):
                raise ExportNotAvailableError("结果尚未生成")

            result_dict = json.loads(table_artifact["schema_json"])

            png_artifact = repo.get_artifact_by_run_and_kind(run_id, "chart_png")
            png_artifact_id = png_artifact["id"] if png_artifact else None

            dataset_obj = meta_repo.get_dataset(run["dataset_id"])
            if dataset_obj is None:
                dataset = {"name": f"（未记录的数据集 {run['dataset_id']}）"}
            else:
                # Dataset 是 dataclass，转成 dict 供 markdown_exporter 使用
                import dataclasses
                dataset = dataclasses.asdict(dataset_obj)
            field_labels, metric_labels, metric_details = load_export_reference_data(
                meta_repo, run
            )

        # ---- 2. CSV ----
        csv_artifact_id = self._write_csv(run_id, result_dict)

        # ---- 3. Markdown ----
        md_artifact_id = self._write_markdown(
            run_id, run, dataset, result_dict,
            field_labels, metric_labels, metric_details,
        )

        return {
            "csv_artifact_id": csv_artifact_id,
            "markdown_artifact_id": md_artifact_id,
            "png_artifact_id": png_artifact_id,
            "result_hash": result_dict.get("result_hash", ""),
            "row_count": result_dict.get("row_count", run.get("row_count", 0)),
            "total_row_count": result_dict.get(
                "total_row_count", run.get("total_row_count", 0)
            ),
            "truncated": bool(
                result_dict.get("truncated", run.get("truncated", False))
            ),
            **legacy_row_count_fields(result_dict),
        }

    # ------------------------------------------------------------------
    # 辅助：单类型写入（含重复导出覆盖 + 写盘失败降级）
    # ------------------------------------------------------------------

    def _write_csv(
        self, run_id: str, result_dict: dict[str, Any]
    ) -> str | None:
        """写 CSV；失败返回 None，不影响其他导出。"""
        kind = "csv"
        rel_path = f"exports/{run_id}/result.csv"

        # 先写文件（原子写入），成功后再写 DB
        try:
            csv_bytes = export_csv(result_dict)
            self._write_file_atomically(rel_path, csv_bytes)
        except Exception as exc:  # noqa: BLE001
            _LOGGER.warning(
                "csv_export_failed",
                extra={
                    "event": "csv_export_failed",
                    "run_id": run_id,
                    "error": str(exc),
                    "error_type": type(exc).__name__,
                },
            )
            return None

        # 写 artifact record
        return self._create_artifact_record(
            run_id=run_id,
            kind=kind,
            rel_path=rel_path,
            result_hash=result_dict.get("result_hash", ""),
            row_count=result_dict.get("row_count", 0),
            total_row_count=result_dict.get("total_row_count", 0),
            truncated=result_dict.get("truncated", False),
        )

    def _write_markdown(
        self,
        run_id: str,
        run: dict[str, Any],
        dataset: dict[str, Any],
        result_dict: dict[str, Any],
        field_labels: dict[str, str] | None = None,
        metric_labels: dict[str, str] | None = None,
        metric_details: dict[str, dict[str, Any]] | None = None,
    ) -> str | None:
        """写 Markdown；失败返回 None。"""
        kind = "markdown"
        rel_path = f"exports/{run_id}/evidence.md"

        try:
            md_text = export_markdown(
                run, dataset, result_dict,
                field_labels=field_labels,
                metric_labels=metric_labels,
                metric_details=metric_details,
            )
            self._write_file_atomically(rel_path, md_text.encode("utf-8"))
        except Exception as exc:  # noqa: BLE001
            _LOGGER.warning(
                "markdown_export_failed",
                extra={
                    "event": "markdown_export_failed",
                    "run_id": run_id,
                    "error": str(exc),
                    "error_type": type(exc).__name__,
                },
            )
            return None

        return self._create_artifact_record(
            run_id=run_id,
            kind=kind,
            rel_path=rel_path,
            result_hash=result_dict.get("result_hash", ""),
            row_count=result_dict.get("row_count", 0),
            total_row_count=result_dict.get("total_row_count", 0),
            truncated=result_dict.get("truncated", False),
        )

    # ------------------------------------------------------------------
    # 存储层辅助
    # ------------------------------------------------------------------

    def _write_file_atomically(self, rel_path: str, data: bytes) -> None:
        """原子写入（同目录临时文件 + os.replace）。"""
        write_file_atomically(self._exports_dir.parent, rel_path, data)

    def _create_artifact_record(
        self,
        *,
        run_id: str,
        kind: str,
        rel_path: str,
        result_hash: str,
        row_count: int,
        total_row_count: int,
        truncated: bool,
    ) -> str | None:
        """先删旧记录（UNIQUE 约束），再插入新记录。返回 artifact id。"""
        try:
            with connect_metadata(self._db) as conn:
                with transaction(conn):
                    repo = RunRepository(conn)
                    # 覆盖：删旧的
                    repo.delete_artifacts_by_run_and_kind(run_id, kind)
                    # 插新的（create_result_artifact 会生成 UUID id）
                    # 它不返回 id，所以先查出来
                    existing_id = None
                    repo.create_result_artifact(
                        run_id=run_id,
                        kind=kind,
                        relative_path=rel_path,
                        result_hash=result_hash,
                        row_count=row_count,
                        total_row_count=total_row_count,
                        truncated=truncated,
                        schema_json=None,
                    )
                    # 查新 id
                    row = repo.get_artifact_by_run_and_kind(run_id, kind)
                    if row:
                        return row["id"]
        except Exception as exc:  # noqa: BLE001
            _LOGGER.warning(
                "artifact_record_create_failed",
                extra={
                    "event": "artifact_record_create_failed",
                    "run_id": run_id,
                    "kind": kind,
                    "error": type(exc).__name__,
                },
            )
        return None
