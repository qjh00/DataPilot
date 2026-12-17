"""数据集上传、注册和预览服务。"""

from __future__ import annotations

import io
import json
import logging
import tempfile
from contextlib import contextmanager
from pathlib import Path
from typing import Any, BinaryIO, Iterator
from uuid import uuid4

from ..api.errors import ApiError
from ..config import Settings
from ..domain.field_types import convert_column
from ..domain.metrics.metric_definition import (
    MetricDefinitionV2,
    MetricValidationError,
    parse_definition,
)
from ..domain.models import Dataset, DatasetField, SourceFile, UploadSession, utc_now_iso
from ..infrastructure.analytics.sqlite_catalog import AnalyticsCatalog
from ..infrastructure.db.connection import connect_metadata, transaction
from ..infrastructure.datasources.mysql_source import (
    MysqlConnectionConfig,
    MysqlSource,
    MysqlSourceError,
    write_snapshot_csv,
)
from ..infrastructure.parsing.csv_parser import (
    CsvInspectionError,
    iter_csv_rows,
    inspect_csv,
)
from ..infrastructure.parsing.excel_parser import (
    ExcelInspectionError,
    ExcelInspection,
    WorksheetInfo,
    iter_excel_rows,
    inspect_excel,
    list_worksheets,
)
from ..infrastructure.storage.file_storage import FileStorage, StorageError
from ..repositories.dataset_repository import DatasetBundle, DatasetRepository
from ..repositories.metadata_repository import MetadataRepository
from ..repositories.report_repository import ReportRepository
from ..repositories.run_repository import RunRepository
from .metric_validation_service import validate_for_save
from .session_service import SessionContext
from ..security.paths import WorkspacePaths

logger = logging.getLogger(__name__)

UPLOAD_INTERNAL_KEY_CSV = "source.csv"
FORMAT_CSV = "csv"
FORMAT_EXCEL = "excel"
EXCEL_EXTENSIONS = {".xlsx", ".xlsm"}
CSV_EXTENSIONS = {".csv"}


def normalize_dataset_name(name: str) -> str:
    """复用导入名称规则：trim 后 1~100 字符，拒绝 ord<32 控制字符。"""
    clean_name = name.strip()
    if (
        not clean_name
        or len(clean_name) > 100
        or any(ord(character) < 32 for character in clean_name)
    ):
        raise ApiError(
            422,
            "DATASET_NAME_INVALID",
            "数据集名称必须为 1 到 100 个可显示字符",
        )
    return clean_name


class UploadLimitExceeded(ValueError):
    """上传流超过允许字节数。"""


class LimitedReader:
    def __init__(self, stream: BinaryIO, limit_bytes: int) -> None:
        self._stream = stream
        self._limit_bytes = limit_bytes
        self.total_read = 0

    def read(self, size: int = -1) -> bytes:
        chunk = self._stream.read(size)
        if chunk:
            self.total_read += len(chunk)
            if self.total_read > self._limit_bytes:
                raise UploadLimitExceeded("文件超过大小限制")
        return chunk


class DatasetService:
    """上传、确认、详情和预览的确定性编排。"""

    def __init__(
        self,
        settings: Settings,
        paths: WorkspacePaths,
        storage: FileStorage,
    ) -> None:
        self._settings = settings
        self._paths = paths
        self._storage = storage
        self._metadata_path = paths.data / "metadata.db"
        self._catalog = AnalyticsCatalog(paths.data / "analytics.db")

    @contextmanager
    def _metadata_connection(self):
        connection = connect_metadata(self._metadata_path)
        try:
            yield connection
        finally:
            connection.close()

    @contextmanager
    def _analytics_connection(self):
        connection = self._catalog.connect()
        try:
            yield connection
        finally:
            connection.close()

    def create_upload(
        self, file_name: str, content_type: str, stream: BinaryIO
    ) -> dict[str, Any]:
        safe_name = Path(file_name or "upload.csv").name
        suffix = Path(safe_name).suffix.lower()

        if suffix in CSV_EXTENSIONS:
            format_hint = FORMAT_CSV
            internal_key = UPLOAD_INTERNAL_KEY_CSV
        elif suffix in EXCEL_EXTENSIONS:
            format_hint = FORMAT_EXCEL
            internal_key = f"source{suffix}"
        elif suffix == ".xls":
            raise ApiError(
                400,
                "UNSUPPORTED_FILE",
                "不支持 .xls 旧格式，请转存为 .xlsx",
                {"supported_extensions": [".csv", ".xlsx", ".xlsm"]},
            )
        else:
            raise ApiError(
                400,
                "UNSUPPORTED_FILE",
                "当前只支持 CSV 和 Excel 文件",
                {"supported_extensions": [".csv", ".xlsx", ".xlsm"]},
            )

        upload_id = uuid4().hex
        relative_key = f"data/uploads/{upload_id}/{internal_key}"
        max_upload_bytes = self._settings.max_upload_bytes
        limited = LimitedReader(stream, max_upload_bytes)

        try:
            stored = self._storage.save_stream(relative_key, limited)
        except UploadLimitExceeded as exc:
            raise ApiError(
                413,
                "FILE_TOO_LARGE",
                f"文件超过大小限制（{max_upload_bytes} 字节）",
                {"limit_bytes": max_upload_bytes},
            ) from exc
        except StorageError as exc:
            raise ApiError(400, "UNSUPPORTED_FILE", str(exc)) from exc

        source_file: SourceFile | None = None
        upload: UploadSession | None = None
        try:
            with self._metadata_connection() as connection:
                with transaction(connection, immediate=True):
                    source_file = MetadataRepository(connection).create_source_file(
                        original_name=safe_name,
                        stored_relative_path=stored.relative_path,
                        size_bytes=stored.size_bytes,
                        mime_type=content_type or "text/plain",
                        sha256=stored.sha256,
                    )
                    upload = DatasetRepository(connection).create_upload_session(
                        source_file_id=source_file.id,
                        format=format_hint,
                    )
        except Exception as exc:
            self._safe_delete(relative_key)
            raise ApiError(
                500, "INTERNAL_ERROR", "上传登记失败"
            ) from exc

        assert source_file is not None
        assert upload is not None

        stored_path = self._storage.resolve(stored.relative_path)

        if format_hint == FORMAT_CSV:
            return self._finalize_csv_upload(
                upload=upload, source_file=source_file,
                stored_path=stored_path, relative_key=relative_key,
            )
        else:
            return self._finalize_excel_upload(
                upload=upload, source_file=source_file,
                stored_path=stored_path,
            )

    def _finalize_csv_upload(
        self, *, upload: UploadSession, source_file: SourceFile,
        stored_path: Path, relative_key: str,
    ) -> dict[str, Any]:
        try:
            inspection = inspect_csv(
                stored_path,
                max_bytes=self._settings.max_upload_bytes,
                max_rows=self._settings.max_rows,
                preview_rows=self._settings.preview_rows,
            )
        except CsvInspectionError as exc:
            self._mark_failed(upload.id, exc.code, exc.message)
            raise self._csv_api_error(exc, upload.id) from exc
        except Exception as exc:
            self._mark_failed(upload.id, "INTERNAL_ERROR", "解析失败")
            raise ApiError(500, "INTERNAL_ERROR", "CSV 解析失败") from exc

        self._mark_upload_ready_from_inspection(upload.id, inspection, format_hint=FORMAT_CSV)
        return self.get_upload(upload.id)

    def _finalize_excel_upload(
        self, *, upload: UploadSession, source_file: SourceFile,
        stored_path: Path,
    ) -> dict[str, Any]:
        try:
            sheets = list_worksheets(stored_path)
        except ExcelInspectionError as exc:
            self._mark_failed(upload.id, exc.code, exc.message)
            raise self._excel_api_error(exc, upload.id) from exc
        except Exception as exc:
            self._mark_failed(upload.id, "INTERNAL_ERROR", "Excel 读取失败")
            raise ApiError(500, "INTERNAL_ERROR", "Excel 读取失败") from exc

        # 单工作表直接选；多工作表进入 awaiting_sheet_selection
        if len(sheets) == 1:
            return self._parse_excel_and_mark_ready(
                upload_id=upload.id, stored_path=stored_path,
                sheet_name=sheets[0].name, source_file=source_file,
            )
        else:
            with self._metadata_connection() as connection:
                with transaction(connection, immediate=True):
                    DatasetRepository(connection).mark_upload_awaiting_sheet(upload.id)
            return self.get_upload(upload.id)

    def _parse_excel_and_mark_ready(
        self, *, upload_id: str, stored_path: Path, sheet_name: str,
        source_file: SourceFile,
    ) -> dict[str, Any]:
        try:
            inspection = inspect_excel(
                stored_path, sheet_name,
                max_bytes=self._settings.max_upload_bytes,
                max_rows=self._settings.max_rows,
                preview_rows=self._settings.preview_rows,
            )
        except ExcelInspectionError as exc:
            self._mark_failed(upload_id, exc.code, exc.message)
            raise self._excel_api_error(exc, upload_id) from exc
        except Exception as exc:
            self._mark_failed(upload_id, "INTERNAL_ERROR", "Excel 解析失败")
            raise ApiError(500, "INTERNAL_ERROR", "Excel 解析失败") from exc

        self._mark_upload_ready_from_excel(upload_id, inspection)
        return self.get_upload(upload_id)

    def _mark_upload_ready_from_inspection(
        self, upload_id: str, inspection, *, format_hint: str,
        sheet_name: str | None = None,
    ) -> None:
        quality = {
            "columns": [
                {
                    "name": column.name,
                    "inferred_type": column.inferred_type,
                    "non_null_count": column.non_null_count,
                    "missing_count": column.missing_count,
                    "missing_rate": column.missing_rate,
                    "sample_values": column.sample_values,
                }
                for column in inspection.columns
            ],
            "duplicate_row_count": inspection.duplicate_row_count,
        }
        preview = {
            "columns": inspection.headers,
            "rows": inspection.preview_rows,
            "returned_row_count": len(inspection.preview_rows),
            "total_row_count": inspection.row_count,
            "truncated": inspection.preview_truncated,
        }
        try:
            with self._metadata_connection() as connection:
                with transaction(connection, immediate=True):
                    kwargs = dict(
                        encoding=inspection.encoding if format_hint == FORMAT_CSV else "utf-8",
                        delimiter=inspection.delimiter if format_hint == FORMAT_CSV else "\t",
                        headers_json=json.dumps(inspection.headers, ensure_ascii=False),
                        row_count=inspection.row_count,
                        column_count=inspection.column_count,
                        duplicate_row_count=inspection.duplicate_row_count,
                        preview_json=json.dumps(preview, ensure_ascii=False),
                        quality_json=json.dumps(quality, ensure_ascii=False),
                    )
                    if sheet_name is not None:
                        kwargs["sheet_name"] = sheet_name
                    DatasetRepository(connection).mark_upload_ready(upload_id, **kwargs)
        except Exception as exc:
            self._mark_failed(upload_id, "INTERNAL_ERROR", "保存解析结果失败")
            raise ApiError(500, "INTERNAL_ERROR", "保存解析结果失败") from exc

    def _mark_upload_ready_from_excel(
        self, upload_id: str, inspection: ExcelInspection,
    ) -> None:
        self._mark_upload_ready_from_inspection(
            upload_id, inspection,
            format_hint=FORMAT_EXCEL,
            sheet_name=inspection.worksheet_name,
        )

    # ---------- 新增：Excel 工作表枚举和选择 ----------

    def list_worksheets(self, upload_id: str) -> list[dict[str, Any]]:
        upload, source_file = self._get_upload_with_source(upload_id)
        if upload.format != FORMAT_EXCEL:
            raise ApiError(409, "INVALID_FORMAT", "只有 Excel 文件才有工作表")
        stored_path = self._storage.resolve(source_file.stored_relative_path)
        try:
            sheets = list_worksheets(stored_path)
        except ExcelInspectionError as exc:
            raise self._excel_api_error(exc, upload_id) from exc
        return [
            {
                "name": sheet.name,
                "row_count": sheet.row_count,
                "column_count": sheet.column_count,
                "hidden": sheet.hidden,
            }
            for sheet in sheets
        ]

    def select_sheet(self, upload_id: str, sheet_name: str) -> dict[str, Any]:
        clean = sheet_name.strip()
        if not clean:
            raise ApiError(422, "INVALID_SHEET_NAME", "工作表名称不能为空")
        upload, source_file = self._get_upload_with_source(upload_id)
        if upload.format != FORMAT_EXCEL:
            raise ApiError(409, "INVALID_FORMAT", "只有 Excel 文件支持选择工作表")
        if upload.status not in ("awaiting_sheet_selection", "ready"):
            raise ApiError(
                409,
                "UPLOAD_NOT_READY",
                "当前上传状态不支持选择工作表",
                {"status": upload.status},
            )
        stored_path = self._storage.resolve(source_file.stored_relative_path)
        return self._parse_excel_and_mark_ready(
            upload_id=upload_id, stored_path=stored_path,
            sheet_name=clean, source_file=source_file,
        )

    def _get_upload_with_source(
        self, upload_id: str
    ) -> tuple[UploadSession, SourceFile]:
        with self._metadata_connection() as connection:
            upload = DatasetRepository(connection).get_upload_session(upload_id)
            if upload is None:
                raise ApiError(404, "UPLOAD_NOT_FOUND", "上传不存在")
            source_file = MetadataRepository(connection).get_source_file(
                upload.source_file_id
            )
            if source_file is None:
                raise ApiError(500, "INTERNAL_ERROR", "上传来源文件记录缺失")
            return upload, source_file

    def _excel_api_error(
        self, error: ExcelInspectionError, upload_id: str
    ) -> ApiError:
        status_by_code = {
            "UNSUPPORTED_FILE": 400,
            "FILE_TOO_LARGE": 413,
            "FILE_TOO_MANY_ROWS": 422,
            "EMPTY_FILE": 422,
            "INVALID_HEADER": 422,
            "EXCEL_PARSE_ERROR": 422,
            "EXCEL_CORRUPTED": 422,
            "EXCEL_SHEET_NOT_FOUND": 422,
        }
        details = dict(error.details)
        details["upload_id"] = upload_id
        return ApiError(
            status_by_code.get(error.code, 422),
            error.code,
            error.message,
            details,
        )

    def get_upload(self, upload_id: str) -> dict[str, Any]:
        with self._metadata_connection() as connection:
            repository = DatasetRepository(connection)
            upload = repository.get_upload_session(upload_id)
            if upload is None:
                raise ApiError(404, "UPLOAD_NOT_FOUND", "上传不存在")
            source_file = MetadataRepository(connection).get_source_file(
                upload.source_file_id
            )
            if source_file is None:
                raise ApiError(500, "INTERNAL_ERROR", "上传来源文件记录缺失")
            return self._upload_view(upload, source_file)

    def confirm_upload(
        self, upload_id: str, name: str, *, owner_user_id: str
    ) -> dict[str, Any]:
        """确认上传并注册数据集（DP-116：owner_user_id 必传，owner=创建者、默认私有）。"""
        clean_name = normalize_dataset_name(name)

        with self._metadata_connection() as connection:
            repository = DatasetRepository(connection)
            upload = repository.get_upload_session(upload_id)
            if upload is None:
                raise ApiError(404, "UPLOAD_NOT_FOUND", "上传不存在")
            if upload.status == "confirmed":
                raise ApiError(
                    409, "UPLOAD_ALREADY_CONFIRMED", "该上传已确认"
                )
            if upload.status != "ready":
                raise ApiError(
                    409, "UPLOAD_NOT_READY", "上传尚未就绪或已失败"
                )
            source_file = MetadataRepository(connection).get_source_file(
                upload.source_file_id
            )
            if source_file is None:
                raise ApiError(500, "INTERNAL_ERROR", "上传来源文件记录缺失")

        headers = json.loads(upload.headers_json or "[]")
        quality = json.loads(upload.quality_json or "{}")
        column_count = int(upload.column_count or 0)
        row_count = int(upload.row_count or 0)
        internal_table = f"ds_{uuid4().hex}"

        try:
            with self._analytics_connection() as connection:
                connection.execute("BEGIN IMMEDIATE")
                try:
                    self._catalog.create_table(
                        connection, internal_table, column_count
                    )
                    imported_rows = 0
                    stored_path = self._storage.resolve(source_file.stored_relative_path)
                    if upload.format == FORMAT_EXCEL:
                        assert upload.sheet_name, "Excel 上传必须关联工作表"
                        row_iter = iter_excel_rows(
                            stored_path,
                            sheet_name=upload.sheet_name,
                            headers=headers,
                        )
                    else:
                        row_iter = iter_csv_rows(
                            stored_path,
                            encoding=upload.encoding or "utf-8",
                            delimiter=upload.delimiter or ",",
                            headers=headers,
                        )
                    for rows in row_iter:
                        self._catalog.insert_rows(
                            connection, internal_table, rows, column_count
                        )
                        imported_rows += len(rows)
                    if imported_rows != row_count:
                        raise ValueError("导入行数与校验行数不一致")
                    connection.commit()
                except Exception:
                    connection.rollback()
                    raise
        except Exception as exc:
            self._mark_failed(upload_id, "INTERNAL_ERROR", "数据导入失败")
            raise ApiError(500, "INTERNAL_ERROR", "数据导入失败") from exc

        try:
            with self._metadata_connection() as connection:
                with transaction(connection, immediate=True):
                    metadata = MetadataRepository(connection)
                    dataset = metadata.create_dataset(
                        source_file_id=source_file.id,
                        name=clean_name,
                        kind="business",
                        status="ready",
                        row_count=row_count,
                        column_count=column_count,
                        internal_table_name=internal_table,
                        data_version=1,
                        # DP-116：owner=创建者、默认私有（FR-072，DEC-20261210-97）
                        owner_user_id=owner_user_id,
                        visibility="private",
                    )
                    for index, column in enumerate(quality.get("columns", [])):
                        metadata.add_dataset_field(
                            dataset.id,
                            ordinal=index,
                            source_name=column["name"],
                            internal_name=f"c_{index}",
                            inferred_type=column["inferred_type"],
                            missing_count=column["missing_count"],
                            non_null_count=column["non_null_count"],
                            sample_values_json=json.dumps(
                                column["sample_values"], ensure_ascii=False
                            ),
                            is_queryable=True,
                        )
                    DatasetRepository(connection).mark_upload_confirmed(
                        upload_id, dataset_id=dataset.id
                    )
        except Exception as exc:
            self._drop_table(internal_table)
            self._mark_failed(upload_id, "INTERNAL_ERROR", "数据集注册失败")
            raise ApiError(500, "INTERNAL_ERROR", "数据集注册失败") from exc

        return {
            "dataset_id": dataset.id,
            "name": dataset.name,
            "status": dataset.status,
            "row_count": dataset.row_count,
            "column_count": dataset.column_count,
            "data_version": dataset.data_version,
            "created_at": dataset.created_at,
        }

    @staticmethod
    def _normalize_visibility(value: str | None) -> str:
        """DB visibility NULL（存量漏写）归一化为 private，前端不感知 NULL 语义。"""
        return value or "private"

    def list_datasets(self, actor: SessionContext) -> list[dict[str, Any]]:
        with self._metadata_connection() as connection:
            datasets = DatasetRepository(connection).list_ready_datasets(actor)
            owner_names = MetadataRepository(connection).list_owner_usernames(
                [d.id for d in datasets]
            )
            return [
                {
                    "dataset_id": dataset.id,
                    "name": dataset.name,
                    "kind": dataset.kind,
                    "row_count": dataset.row_count,
                    "column_count": dataset.column_count,
                    "status": dataset.status,
                    "updated_at": dataset.updated_at,
                    # DP-123：归属与共享（FR-072 / UX P-01 列表标签）
                    "owner_user_id": dataset.owner_user_id,
                    "owner_username": owner_names.get(dataset.id),
                    "visibility": self._normalize_visibility(dataset.visibility),
                }
                for dataset in datasets
            ]

    def get_dataset(self, dataset_id: str) -> dict[str, Any]:
        with self._metadata_connection() as connection:
            bundle = DatasetRepository(connection).get_dataset_bundle(dataset_id)
            if bundle is None:
                raise ApiError(404, "DATASET_NOT_FOUND", "数据集不存在")
            owner_names = MetadataRepository(connection).list_owner_usernames([dataset_id])
            return self._dataset_view(bundle, owner_names.get(dataset_id))

    def set_visibility(self, dataset_id: str, visibility: str) -> dict[str, Any]:
        """切换数据集共享可见性（FR-072 私有↔团队共享）。

        鉴权由 API 层 `require_access(write=True)` 兜底（owner 或 admin），服务不重复判。
        返回含 `previous_visibility` 的视图，供 API 层写审计 detail（from/to）；
        切到与当前相同的值为幂等 no-op——不写库、不记审计。
        不存在的数据集抛 404（与不可见同码，防存在性探测）。
        """
        with self._metadata_connection() as connection:
            bundle = DatasetRepository(connection).get_dataset_bundle(dataset_id)
            if bundle is None:
                raise ApiError(404, "DATASET_NOT_FOUND", "数据集不存在")
            previous = self._normalize_visibility(bundle.dataset.visibility)
            owner_user_id = bundle.dataset.owner_user_id
            if previous == visibility:
                names = MetadataRepository(connection).list_owner_usernames([dataset_id])
                return {
                    "dataset_id": dataset_id,
                    "visibility": previous,
                    "owner_user_id": owner_user_id,
                    "owner_username": names.get(dataset_id),
                    "previous_visibility": previous,
                }
            with transaction(connection, immediate=True):
                MetadataRepository(connection).update_visibility(dataset_id, visibility)
            names = MetadataRepository(connection).list_owner_usernames([dataset_id])
            return {
                "dataset_id": dataset_id,
                "visibility": visibility,
                "owner_user_id": owner_user_id,
                "owner_username": names.get(dataset_id),
                "previous_visibility": previous,
            }

    def rename_dataset(self, dataset_id: str, name: str) -> dict[str, Any]:
        """仅修改显示名称；同名（含 trim 后同名）幂等且不写 updated_at。

        API 层已完成 DATASET_MANAGE 与 owner/admin 写权限校验；这里再处理
        不存在记录的 404。返回列表同款安全投影及 previous_name 供审计判断。
        """
        clean_name = normalize_dataset_name(name)
        with self._metadata_connection() as connection:
            metadata = MetadataRepository(connection)
            dataset = metadata.get_dataset(dataset_id)
            if dataset is None:
                raise ApiError(404, "DATASET_NOT_FOUND", "数据集不存在")
            previous_name = dataset.name
            if previous_name != clean_name:
                with transaction(connection, immediate=True):
                    metadata.update_dataset_name(dataset_id, clean_name)
                dataset = metadata.get_dataset(dataset_id)
                if dataset is None:  # 同一短连接内不应发生；失败安全兜底
                    raise ApiError(404, "DATASET_NOT_FOUND", "数据集不存在")
            owner_names = metadata.list_owner_usernames([dataset_id])
            return {
                "dataset_id": dataset.id,
                "name": dataset.name,
                "kind": dataset.kind,
                "status": dataset.status,
                "row_count": dataset.row_count,
                "column_count": dataset.column_count,
                "updated_at": dataset.updated_at,
                "owner_user_id": dataset.owner_user_id,
                "owner_username": owner_names.get(dataset_id),
                "visibility": self._normalize_visibility(dataset.visibility),
                "previous_name": previous_name,
            }

    def get_preview(self, dataset_id: str) -> dict[str, Any]:
        with self._metadata_connection() as connection:
            bundle = DatasetRepository(connection).get_dataset_bundle(dataset_id)
            if bundle is None:
                raise ApiError(404, "DATASET_NOT_FOUND", "数据集不存在")
            if bundle.dataset.status != "ready" or not bundle.dataset.internal_table_name:
                raise ApiError(409, "UPLOAD_NOT_READY", "数据集尚未就绪")

            fields = bundle.fields

            with self._analytics_connection() as analytics:
                rows = self._catalog.preview(
                    analytics,
                    bundle.dataset.internal_table_name,
                    limit=self._settings.preview_rows,
                )

            # columns 返回对象数组（符合前端 DatasetPreview 接口）
            columns = [
                {
                    "name": field.source_name,
                    "index": idx,
                    "type": field.effective_type,
                }
                for idx, field in enumerate(fields)
            ]

            output_rows = [
                {
                    field.source_name: row[f"c_{index}"]
                    for index, field in enumerate(fields)
                }
                for row in rows
            ]
            total = int(bundle.dataset.row_count or 0)
            truncated_flag = total > len(output_rows)
            return {
                "dataset_id": dataset_id,
                "columns": columns,
                "rows": output_rows,
                "returned_row_count": len(output_rows),
                # 新字段名（前端 DatasetPreview 接口）
                "total_rows_in_source": total,
                "truncated_to_preview_limit": truncated_flag,
                "preview_limit": self._settings.preview_rows,
                # 向后兼容旧字段名（现有集成测试用）
                "total_row_count": total,
                "truncated": truncated_flag,
            }

    def _upload_view(
        self, upload: UploadSession, source_file: SourceFile
    ) -> dict[str, Any]:
        quality = json.loads(upload.quality_json or "{}")
        preview = json.loads(upload.preview_json or "{}")
        error = None
        if upload.error_code:
            error = {
                "code": upload.error_code,
                "message": upload.error_detail or "上传失败",
            }

        return {
            "upload_id": upload.id,
            "status": upload.status,
            "original_name": source_file.original_name,
            "format": upload.format,
            "sheet_name": upload.sheet_name,
            "size_bytes": source_file.size_bytes,
            "encoding": upload.encoding,
            "row_count": upload.row_count,
            "column_count": upload.column_count,
            "columns": quality.get("columns", []),
            "duplicate_row_count": upload.duplicate_row_count,
            "preview": preview,
            "dataset_id": upload.dataset_id,
            "error": error,
        }

    # ---- DP-030 字段类型手动修正（FR-004） ------------------------------

    def correct_field_type(
        self, dataset_id: str, field_id: str, target_type: str
    ) -> dict[str, Any]:
        """修正字段生效类型：全量校验 → 值规范化 → 物化新数据版本 → 元数据更新。

        BR-021 任一行不可转换则整体拒绝、零改动；BR-022 值规范化；
        BR-023 data_version+1、历史 run 固化旧版本；BR-024 只报告受影响指标，
        不改动指标定义；BR-025 存在进行中 run（含等待澄清）时禁止修正。
        """
        with self._metadata_connection() as connection:
            meta = MetadataRepository(connection)
            dataset = meta.get_dataset(dataset_id)
            if dataset is None:
                raise ApiError(404, "DATASET_NOT_FOUND", "数据集不存在")
            fields = meta.list_dataset_fields(dataset_id)
            metrics = meta.list_metrics_for_dataset(dataset_id, active_only=False)
            active_runs = RunRepository(connection).count_active_runs_for_dataset(
                dataset_id
            )

        field = next((f for f in fields if f.id == field_id), None)
        if field is None:
            raise ApiError(404, "FIELD_NOT_FOUND", "字段不存在")
        if dataset.status != "ready" or not dataset.internal_table_name:
            raise ApiError(
                409, "DATASET_NOT_READY",
                f"数据集当前状态为 {dataset.status}，暂不可修正字段类型",
            )
        if dataset.kind == "dictionary":
            raise ApiError(
                422, "FIELD_NOT_CORRECTABLE",
                "数据字典仅用于说明/预览，不支持修正字段类型",
            )
        if not field.is_queryable:
            raise ApiError(
                422, "FIELD_NOT_CORRECTABLE",
                "该字段不可查询，不支持修正字段类型",
            )
        if active_runs:
            raise ApiError(
                409, "RUN_IN_PROGRESS",
                f"该数据集有 {active_runs} 个进行中的分析（含等待澄清），"
                f"请先完成或结束后再修正字段类型",
                {"active_runs": active_runs},
            )

        # 幂等：目标类型与当前生效类型一致 → 不动数据、不升版本
        if target_type == field.effective_type:
            return {
                "dataset_id": dataset_id,
                "field_id": field_id,
                "source_name": field.source_name,
                "inferred_type": field.inferred_type,
                "effective_type": field.effective_type,
                "type_source": field.type_source,
                "changed": False,
                "data_version": dataset.data_version,
                "previous_data_version": dataset.data_version,
                "converted_rows": 0,
                "total_non_null": 0,
                "affected_metrics": [],
            }

        # 1) 全量校验（BR-021）：任一失败 → 整体拒绝、零改动（EX-021）
        with self._analytics_connection() as connection:
            values = self._catalog.read_column(
                connection, dataset.internal_table_name, field.internal_name
            )
        report = convert_column(values, target_type)
        if not report.ok:
            raise ApiError(
                422,
                "FIELD_TYPE_CONVERSION_FAILED",
                f"字段「{field.source_name}」有 {report.failed_count} 个值"
                f"无法转换为 {target_type}，本次未做任何修改",
                {
                    "failures": [
                        {"row_no": f.row_no, "value": f.value, "reason": f.reason}
                        for f in report.failures
                    ],
                    "failed_count": report.failed_count,
                    "total_non_null": report.non_null_count,
                },
            )

        # 2) 物化新数据版本（BR-022/023）：规范化值写新表，旧表保留（同 replace_dataset 约定）
        new_table = f"ds_{uuid4().hex}"
        self._materialize_converted(
            dataset=dataset,
            field=field,
            values=report.values,
            new_table=new_table,
        )

        # 3) 元数据事务：版本 +1 + 字段生效类型更新（原子；失败回滚并丢新表，EX-023）
        now = utc_now_iso()
        try:
            with self._metadata_connection() as connection:
                with transaction(connection, immediate=True):
                    meta = MetadataRepository(connection)
                    # increment_data_version 返回递增前的旧版本号
                    previous_version = meta.increment_data_version(
                        dataset_id, new_table
                    )
                    meta.update_field_type(
                        field_id,
                        effective_type=target_type,
                        original_inferred_type=field.inferred_type,
                        type_updated_at=now,
                    )
        except Exception:
            self._drop_table_quietly(new_table)
            raise ApiError(500, "INTERNAL_ERROR", "修正未生效，数据未变化")

        # 4) 受影响指标（BR-024）：只报告，不改动指标定义（HI-001 人工介入）
        affected = self._metric_impact(
            dataset_id, fields, field, target_type, metrics
        )

        return {
            "dataset_id": dataset_id,
            "field_id": field_id,
            "source_name": field.source_name,
            "inferred_type": field.inferred_type,
            "effective_type": target_type,
            "type_source": "manual",
            "changed": True,
            "data_version": previous_version + 1,
            "previous_data_version": previous_version,
            "converted_rows": report.converted_count,
            "total_non_null": report.non_null_count,
            "affected_metrics": affected,
        }

    def _materialize_converted(
        self,
        *,
        dataset: Dataset,
        field: DatasetField,
        values: tuple[str | None, ...],
        new_table: str,
    ) -> None:
        """按转换后的值物化新内部表；任一失败即回滚丢弃新表（EX-023 零改动保证）。"""
        col_index = int(field.internal_name.split("_", 1)[1])
        try:
            with self._analytics_connection() as connection:
                connection.execute("BEGIN IMMEDIATE")
                try:
                    self._catalog.create_table(
                        connection, new_table, dataset.column_count
                    )
                    batch: list[list[str | None]] = []
                    converted = iter(values)
                    for row in self._catalog.iter_rows(
                        connection, dataset.internal_table_name
                    ):
                        new_row = list(row)
                        new_row[col_index] = next(converted)
                        batch.append(new_row)
                        if len(batch) >= 1_000:
                            self._catalog.insert_rows(
                                connection, new_table, batch, dataset.column_count
                            )
                            batch.clear()
                    if batch:
                        self._catalog.insert_rows(
                            connection, new_table, batch, dataset.column_count
                        )
                    connection.commit()
                except Exception:
                    connection.rollback()
                    self._drop_table_quietly(new_table)
                    raise
        except ApiError:
            raise
        except Exception as exc:
            raise ApiError(500, "INTERNAL_ERROR", "修正未生效，数据未变化") from exc

    def _drop_table_quietly(self, table_name: str) -> None:
        """尽力清理失败物化残留的新表；清理失败不影响主错误返回。"""
        try:
            with self._analytics_connection() as connection:
                self._catalog.drop_table(connection, table_name)
        except Exception:
            pass

    def _metric_impact(
        self,
        dataset_id: str,
        fields: list[DatasetField],
        changed_field: DatasetField,
        target_type: str,
        metrics: list,
    ) -> list[dict[str, Any]]:
        """BR-024：用既有指标校验规则评估修正后引用该字段的指标是否仍合法。"""
        new_fields = [
            {
                "id": f.id,
                "source_name": f.source_name,
                "effective_type": target_type
                if f.id == changed_field.id
                else f.effective_type,
            }
            for f in fields
        ]
        impacts: list[dict[str, Any]] = []
        for metric in metrics:
            # 引用字段：v1 = field_id；v2 比值 = 分子+分母（DP-034）；另加 time_field_id
            try:
                definition = parse_definition(metric.definition_json)
            except MetricValidationError:
                continue  # 存量坏定义不阻塞修正流程（影响清单按不可用口径由人工处理）
            if isinstance(definition, MetricDefinitionV2):
                referenced = {
                    definition.numerator.field_id,
                    definition.denominator.field_id,
                }
            else:
                referenced = {definition.field_id}
            if (
                changed_field.id not in referenced
                and metric.time_field_id != changed_field.id
            ):
                continue
            other_names = {m.name for m in metrics if m.metric_id != metric.metric_id}
            try:
                validate_for_save(
                    dataset_id=dataset_id,
                    name=metric.name,
                    definition=definition,
                    time_field_id=metric.time_field_id,
                    existing_fields=new_fields,
                    existing_names=other_names,
                )
                valid, reason = True, None
            except (MetricValidationError, ValueError) as exc:
                valid, reason = False, str(exc)
            impacts.append(
                {
                    "metric_id": metric.metric_id,
                    "name": metric.name,
                    "valid": valid,
                    "reason": reason,
                }
            )
        return impacts

    def _dataset_view(
        self, bundle: DatasetBundle, owner_username: str | None = None
    ) -> dict[str, Any]:
        quality = json.loads(
            (bundle.upload_session.quality_json if bundle.upload_session else None)
            or "{}"
        )
        return {
            "dataset_id": bundle.dataset.id,
            "name": bundle.dataset.name,
            "kind": bundle.dataset.kind,
            "status": bundle.dataset.status,
            "row_count": bundle.dataset.row_count,
            "column_count": bundle.dataset.column_count,
            "data_version": bundle.dataset.data_version,
            "internal_table_name": bundle.dataset.internal_table_name,
            "sheet_name": bundle.dataset.sheet_name,
            "created_at": bundle.dataset.created_at,
            "updated_at": bundle.dataset.updated_at,
            # DP-123：归属与共享（FR-072 / UX P-02 详情标签）
            "owner_user_id": bundle.dataset.owner_user_id,
            "owner_username": owner_username,
            "visibility": self._normalize_visibility(bundle.dataset.visibility),
            "source_file": {
                "original_name": bundle.source_file.original_name,
                "size_bytes": bundle.source_file.size_bytes,
                "sha256": bundle.source_file.sha256,
            },
            # FIX-01：字段清单（前端「字段与质量」页签与 MetricsView 字段下拉都依赖它）
            "fields": [
                {
                    "id": f.id,
                    "ordinal": f.ordinal,
                    "source_name": f.source_name,
                    "internal_name": f.internal_name,
                    "inferred_type": f.inferred_type,
                    "effective_type": f.effective_type,
                    "type_source": f.type_source,
                    "type_updated_at": f.type_updated_at,
                    "missing_count": f.missing_count,
                    "non_null_count": f.non_null_count,
                    "sample_values": json.loads(f.sample_values_json)
                    if f.sample_values_json
                    else [],
                }
                for f in bundle.fields
            ],
            "quality": quality,
        }

    def _csv_api_error(
        self, error: CsvInspectionError, upload_id: str
    ) -> ApiError:
        status_by_code = {
            "UNSUPPORTED_FILE": 400,
            "FILE_TOO_LARGE": 413,
            "FILE_TOO_MANY_ROWS": 422,
            "EMPTY_FILE": 422,
            "INVALID_HEADER": 422,
            "CSV_ENCODING_ERROR": 422,
            "CSV_PARSE_ERROR": 422,
        }
        details = dict(error.details)
        details["upload_id"] = upload_id
        return ApiError(
            status_by_code.get(error.code, 422),
            error.code,
            error.message,
            details,
        )

    def _mark_failed(self, upload_id: str, code: str, detail: str) -> None:
        try:
            with self._metadata_connection() as connection:
                with transaction(connection, immediate=True):
                    DatasetRepository(connection).mark_upload_failed(
                        upload_id, error_code=code, error_detail=detail
                    )
        except Exception:
            pass

    def _drop_table(self, table_name: str) -> None:
        try:
            with self._analytics_connection() as connection:
                with transaction(connection, immediate=False):
                    self._catalog.drop_table(connection, table_name)
        except Exception:
            pass

    def _safe_delete(self, relative_key: str) -> None:
        try:
            self._storage.delete(relative_key)
        except Exception:
            pass

    # ---- DP-047 删除数据集（FR-007） ---------------------------------------

    def delete_dataset(self, dataset_id: str, actor=None) -> dict[str, Any]:
        """删除数据集及全部派生数据，一次性不可恢复（FR-007）。

        BR-037 范围：元数据（数据集/字段/指标）+ 上传文件 + 当前版本分析表 +
        会话/轮次/运行/事件/反馈 + 导出与图表产物文件；
        BR-038 仅**真正在执行**的分析时阻断（EX-036；DEC-20261208-49 收窄：
        PENDING_CLARIFICATION 等待澄清不阻断，随数据集一并删除）；
        BR-039 元数据单事务原子，文件/分析表事务外补偿清理，失败记 warnings
        不回滚（EX-037）；Q2=A 已知限制：replace 遗留旧版本孤儿表不处理。
        """
        with self._metadata_connection() as connection:
            meta = MetadataRepository(connection)
            dataset = meta.get_dataset(dataset_id)
            if dataset is None:
                raise ApiError(404, "DATASET_NOT_FOUND", "数据集不存在")

            active_runs = RunRepository(connection).count_executing_runs_for_dataset(
                dataset_id
            )
            if active_runs:
                raise ApiError(
                    409, "DELETE_BLOCKED",
                    f"该数据集有 {active_runs} 个正在执行的分析，"
                    f"请先完成或重试后再删除",
                    {"active_runs": active_runs},
                )

            repo = DatasetRepository(connection)
            source_file = meta.get_source_file(dataset.source_file_id)
            artifact_paths = repo.list_artifact_paths_for_dataset(dataset_id)
            # FR-068（BR-120）：报告产物随数据集补偿清理
            report_paths = ReportRepository(
                connection
            ).list_artifact_paths_for_dataset(dataset_id)
            internal_table = dataset.internal_table_name

            with transaction(connection):
                deleted = repo.delete_dataset_cascade(
                    dataset_id=dataset_id,
                    source_file_id=dataset.source_file_id,
                )
                # DP-117：敏感档审计（fail-closed，同事务原子提交）；
                # 审计写失败即整体回滚，删除不生效（AR-T22 无副作用残留）
                if actor is not None:
                    from datapilot.services.audit_service import (
                        ACTION_DATASET_DELETE,
                        AuditService,
                    )

                    AuditService.record_in_transaction(
                        connection,
                        actor,
                        action=ACTION_DATASET_DELETE,
                        target_type="dataset",
                        target_id=dataset_id,
                        detail={"name": dataset.name},
                    )

        # ---- BR-039 补偿清理（事务外，失败记 warnings，不回滚）-------------
        warnings: list[str] = []

        if internal_table:
            try:
                with self._analytics_connection() as connection:
                    self._catalog.drop_table(connection, internal_table)
            except Exception:
                logger.warning("删除数据集 %s 时分析表清理失败", dataset_id, exc_info=True)
                warnings.append(f"分析表 {internal_table} 未清理，请运行维护清理")

        file_paths: list[str] = []
        if source_file is not None:
            file_paths.append(source_file.stored_relative_path)
        # 协议产物（如 table://result）不对应文件，跳过
        file_paths.extend(p for p in artifact_paths if "://" not in p)
        # FR-068（BR-120）：报告三件套文件一并清理
        file_paths.extend(report_paths)
        for relative_key in file_paths:
            try:
                self._storage.delete(relative_key)
            except Exception:
                logger.warning(
                    "删除数据集 %s 时文件清理失败: %s", dataset_id, relative_key,
                    exc_info=True,
                )
                warnings.append(f"文件 {relative_key} 未清理")

        return {
            "dataset_id": dataset_id,
            "deleted": deleted,
            "warnings": warnings,
        }

    # ---- DP-011 替换数据 --------------------------------------------------

    def replace_dataset(
        self, dataset_id: str, file_name: str, stream: BinaryIO
    ) -> dict[str, Any]:
        """替换数据集底层数据，data_version +1。

        隔离保证：新 internal_table_name 立即生效，旧表不被 run 引用。
        旧 internal_table_name 暂保留（MVP 不做清理，占空间但安全）。
        """
        import uuid

        suffix = Path(Path(file_name or "replace.csv").name).suffix.lower()
        if suffix not in CSV_EXTENSIONS | EXCEL_EXTENSIONS:
            raise ApiError(
                400,
                "UNSUPPORTED_FILE",
                "只支持 CSV 和 Excel 文件替换",
            )

        # 1. 校验目标数据集存在且 ready
        with self._metadata_connection() as conn_check:
            ds = MetadataRepository(conn_check).get_dataset(dataset_id)
            if ds is None:
                raise ApiError(404, "DATASET_NOT_FOUND", "数据集不存在")
            if ds.status != "ready":
                raise ApiError(409, "DATASET_NOT_READY", "数据集尚未就绪")

        # 2. 存新文件 + 解析（复用 create_upload 的双路径）
        safe_name = Path(file_name or "replace.csv").name
        upload_id = uuid4().hex
        internal_key = f"source{suffix}"
        relative_key = f"data/uploads/{upload_id}/{internal_key}"
        limited = LimitedReader(stream, self._settings.max_upload_bytes)

        try:
            stored = self._storage.save_stream(relative_key, limited)
        except UploadLimitExceeded:
            raise ApiError(
                413, "FILE_TOO_LARGE",
                f"文件超过大小限制（{self._settings.max_upload_bytes} 字节）",
                {"limit_bytes": self._settings.max_upload_bytes},
            )
        except StorageError as exc:
            raise ApiError(400, "UNSUPPORTED_FILE", str(exc)) from exc

        stored_path = self._storage.resolve(stored.relative_path)

        # 3. 解析（根据扩展名选路径）
        if suffix in CSV_EXTENSIONS:
            format_hint = FORMAT_CSV
            try:
                inspection = inspect_csv(
                    stored_path,
                    max_bytes=self._settings.max_upload_bytes,
                    max_rows=self._settings.max_rows,
                )
            except CsvInspectionError as exc:
                self._safe_delete(relative_key)
                raise ApiError(422, exc.code, exc.message, exc.details) from exc
        else:
            format_hint = FORMAT_EXCEL
            try:
                sheets = list_worksheets(stored_path)
                if len(sheets) > 1:
                    self._safe_delete(relative_key)
                    raise ApiError(
                        422,
                        "EXCEL_MULTI_SHEET",
                        "替换时只支持单工作表 Excel，多工作表请先选 sheet",
                    )
                inspection = inspect_excel(
                    stored_path, sheets[0].name,
                    max_bytes=self._settings.max_upload_bytes,
                    max_rows=self._settings.max_rows,
                )
            except ExcelInspectionError as exc:
                self._safe_delete(relative_key)
                raise ApiError(422, exc.code, exc.message, exc.details) from exc

        # 4. analytics 层：新建表 + 导入 + 校验行数
        new_internal_table = f"ds_{uuid.uuid4().hex}"
        headers = inspection.headers
        row_count = inspection.row_count
        column_count = inspection.column_count

        try:
            with self._analytics_connection() as connection:
                connection.execute("BEGIN IMMEDIATE")
                try:
                    self._catalog.create_table(
                        connection, new_internal_table, column_count
                    )
                    imported = 0
                    if format_hint == FORMAT_EXCEL:
                        assert hasattr(inspection, "worksheet_name")
                        row_iter = iter_excel_rows(
                            stored_path,
                            sheet_name=inspection.worksheet_name,  # type: ignore[union-attr]
                            headers=headers,
                        )
                    else:
                        row_iter = iter_csv_rows(
                            stored_path,
                            encoding=inspection.encoding if format_hint == FORMAT_CSV else "utf-8",  # type: ignore[union-attr]
                            delimiter=inspection.delimiter if format_hint == FORMAT_CSV else ",",  # type: ignore[union-attr]
                            headers=headers,
                        )
                    for rows in row_iter:
                        self._catalog.insert_rows(
                            connection, new_internal_table, rows, column_count
                        )
                        imported += len(rows)
                    if imported != row_count:
                        raise ValueError("替换导入行数与校验行数不一致")
                    connection.commit()
                except Exception:
                    connection.rollback()
                    raise
        except Exception as exc:
            self._safe_delete(relative_key)
            raise ApiError(500, "INTERNAL_ERROR", "替换数据导入失败") from exc

        # 5. metadata 层：更新 internal_table_name + data_version+1 + 字段清单 + 质量统计
        try:
            with self._metadata_connection() as connection:
                with transaction(connection, immediate=True):
                    meta = MetadataRepository(connection)
                    meta.mark_dataset_loading(dataset_id)
                    prev_version = meta.increment_data_version(
                        dataset_id, new_internal_table
                    )

                    # 重建 fields
                    meta.clear_dataset_fields(dataset_id)
                    meta.update_dataset_counts(
                        dataset_id,
                        row_count=row_count,
                        column_count=column_count,
                        sheet_name=inspection.worksheet_name if format_hint == FORMAT_EXCEL else None,  # type: ignore[union-attr]
                    )
                    quality = {
                        "columns": [
                            {
                                "name": c.name,
                                "inferred_type": c.inferred_type,
                                "non_null_count": c.non_null_count,
                                "missing_count": c.missing_count,
                                "missing_rate": c.missing_rate,
                                "sample_values": c.sample_values,
                                "unique_count": 0,
                            }
                            for c in inspection.columns
                        ],
                        "duplicate_row_count": inspection.duplicate_row_count,
                        "total_row_count": row_count,
                        "overall_missing_rate": round(
                            sum(c.missing_rate for c in inspection.columns)
                            / max(len(inspection.columns), 1), 6
                        ),
                    }
                    for idx, col in enumerate(inspection.columns):
                        meta.add_dataset_field(
                            dataset_id,
                            ordinal=idx,
                            source_name=col.name,
                            internal_name=f"c_{idx}",
                            inferred_type=col.inferred_type,
                            missing_count=col.missing_count,
                            non_null_count=col.non_null_count,
                        )
                    meta.mark_dataset_ready(dataset_id)
        except Exception as exc:
            self._safe_delete(relative_key)
            raise ApiError(500, "INTERNAL_ERROR", "替换数据登记失败") from exc

        # 6. catalog 层补 unique_count（SELECT COUNT(DISTINCT c_x)）
        self._fill_unique_counts(dataset_id, column_count, quality)

        # 7. 返回最新状态（开新 connection 避免已关闭）
        with self._metadata_connection() as conn_ret:
            ds = MetadataRepository(conn_ret).get_dataset(dataset_id)
            if ds:
                return {
                    "dataset_id": ds.id,
                    "status": ds.status,
                    "data_version": ds.data_version,
                    "row_count": ds.row_count,
                    "column_count": ds.column_count,
                    "internal_table_name": ds.internal_table_name,
                    "updated_at": ds.updated_at,
                }
        return {
            "dataset_id": dataset_id,
            "data_version": prev_version + 1,
            "row_count": row_count,
            "column_count": column_count,
        }

    # ---- 质量统计补齐 ----------------------------------------------------

    def _fill_unique_counts(
        self, dataset_id: str, column_count: int, quality: dict[str, Any]
    ) -> None:
        """在 catalog 层 SELECT COUNT(DISTINCT c_x) 补 unique_count。

        在 confirm_upload / replace_dataset 都调用，catalog 已建好表后执行。
        修改 quality 字典的 columns[i].unique_count + 持久化到 metadata。
        """
        import sqlite3 as _sqlite3

        try:
            with self._metadata_connection() as mconn:
                ds = MetadataRepository(mconn).get_dataset(dataset_id)
                if ds is None or ds.internal_table_name is None:
                    return

            with self._analytics_connection() as conn:
                updated = False
                for i in range(column_count):
                    try:
                        row = conn.execute(
                            f"SELECT COUNT(DISTINCT c_{i}) AS c"
                            f" FROM {ds.internal_table_name}"
                            f" WHERE c_{i} IS NOT NULL"
                        ).fetchone()
                        unique_count = int(row["c"]) if row else 0
                        if i < len(quality.get("columns", [])):
                            quality["columns"][i]["unique_count"] = unique_count
                            updated = True
                    except _sqlite3.Error:
                        continue
                if updated:
                    with self._metadata_connection() as mconn2:
                        MetadataRepository(mconn2).update_quality_json(
                            dataset_id, json.dumps(quality, ensure_ascii=False)
                        )
        except Exception:
            pass  # unique_count 补齐失败不阻塞主流程

    # ---- FR-067 MySQL 本地数据源（DP-100/101，DEC-20261210-80/81） --------

    MYSQL_ERROR_STATUS = {
        "MYSQL_NOT_CONFIGURED": 400,
        "MYSQL_CONNECT_FAILED": 502,
        "MYSQL_INVALID_IDENTIFIER": 400,
        "MYSQL_NON_SELECT_REJECTED": 400,
        "MYSQL_QUERY_FAILED": 502,
        "MYSQL_ROW_LIMIT": 422,
    }

    def _mysql_source(self) -> MysqlSource:
        settings = self._settings
        config = MysqlConnectionConfig(
            host=settings.mysql_host,
            port=settings.mysql_port,
            user=settings.mysql_user,
            password=settings.mysql_password.get_secret_value(),
            database=settings.mysql_database,
        )
        return MysqlSource(config)

    @classmethod
    def _mysql_api_error(cls, exc: MysqlSourceError) -> ApiError:
        status = cls.MYSQL_ERROR_STATUS.get(exc.code, 500)
        details = dict(exc.details)
        return ApiError(status, exc.code, exc.message, details)

    def mysql_test_connection(self) -> dict[str, Any]:
        try:
            self._mysql_source().test_connection()
        except MysqlSourceError as exc:
            raise self._mysql_api_error(exc) from exc
        return {
            "ok": True,
            "configured": True,
            "database": self._settings.mysql_database,
        }

    def mysql_list_tables(self, database: str = "") -> dict[str, Any]:
        target = database or self._settings.mysql_database
        try:
            tables = self._mysql_source().list_tables(target)
        except MysqlSourceError as exc:
            raise self._mysql_api_error(exc) from exc
        return {"database": target, "tables": tables}

    def mysql_preview(
        self, database: str, table: str, limit: int = 20
    ) -> dict[str, Any]:
        target_db = database or self._settings.mysql_database
        capped = max(1, min(int(limit), self._settings.preview_rows))
        try:
            columns, rows = self._mysql_source().preview_rows(
                target_db, table, limit=capped
            )
        except MysqlSourceError as exc:
            raise self._mysql_api_error(exc) from exc
        return {
            "database": target_db,
            "table": table,
            "columns": columns,
            "rows": rows,
            "row_count": len(rows),
        }

    def create_upload_from_mysql(
        self, database: str, table: str, name: str = "", *, owner_user_id: str
    ) -> dict[str, Any]:
        """MySQL 表 → CSV 快照 → 复用 create_upload/confirm_upload 链路（BR-109）。"""
        target_db = database or self._settings.mysql_database
        source = self._mysql_source()
        spool = tempfile.SpooledTemporaryFile(max_size=1024 * 1024)
        try:
            try:
                with source.read_table(
                    target_db, table, max_rows=self._settings.max_rows
                ) as reader:
                    columns = reader.columns
                    text = io.TextIOWrapper(spool, encoding="utf-8", newline="")
                    try:
                        written = write_snapshot_csv(
                            text, columns, reader.batches()
                        )
                        text.flush()
                    finally:
                        text.detach()
            except MysqlSourceError as exc:
                raise self._mysql_api_error(exc) from exc
            if written == 0:
                raise ApiError(422, "MYSQL_EMPTY_TABLE", "表无数据行，无法导入")
            spool.seek(0)
            upload = self.create_upload(
                f"mysql:{target_db}.{table}.csv", "text/csv", spool
            )
        finally:
            spool.close()
        if upload.get("status") != "ready":
            raise ApiError(
                422,
                "MYSQL_IMPORT_FAILED",
                "MySQL 数据解析失败，未创建数据集",
                {"upload_id": upload.get("upload_id", "")},
            )
        return self.confirm_upload(
            upload["upload_id"], name or table, owner_user_id=owner_user_id
        )

    def refresh_dataset_from_mysql(
        self, dataset_id: str, database: str, table: str
    ) -> dict[str, Any]:
        """从 MySQL 刷新已有数据集（BR-107）：结构一致才接受，data_version +1。

        字段定义（含手动类型修正与指标引用的 field_id）保持不变；
        旧 internal_table_name 保留供历史 run 固化（replace_dataset 同约定）。
        """
        target_db = database or self._settings.mysql_database

        # 1. 数据集校验（复用 replace_dataset 口径）
        with self._metadata_connection() as conn_check:
            repo = MetadataRepository(conn_check)
            ds = repo.get_dataset(dataset_id)
            if ds is None:
                raise ApiError(404, "DATASET_NOT_FOUND", "数据集不存在")
            if ds.status != "ready":
                raise ApiError(409, "DATASET_NOT_READY", "数据集尚未就绪")
            fields = repo.list_dataset_fields(dataset_id)
        expected_columns = [f.source_name for f in fields]

        # 2. MySQL → CSV 快照（流式，行数上限 BR-102）
        source = self._mysql_source()
        spool = tempfile.SpooledTemporaryFile(max_size=1024 * 1024)
        try:
            try:
                with source.read_table(
                    target_db, table, max_rows=self._settings.max_rows
                ) as reader:
                    text = io.TextIOWrapper(spool, encoding="utf-8", newline="")
                    try:
                        written = write_snapshot_csv(
                            text, reader.columns, reader.batches()
                        )
                        text.flush()
                    finally:
                        text.detach()
            except MysqlSourceError as exc:
                raise self._mysql_api_error(exc) from exc
            if written == 0:
                raise ApiError(422, "MYSQL_EMPTY_TABLE", "表无数据行，无法刷新")
            spool.seek(0)
            upload_id = uuid4().hex
            relative_key = f"data/uploads/{upload_id}/{UPLOAD_INTERNAL_KEY_CSV}"
            limited = LimitedReader(spool, self._settings.max_upload_bytes)
            try:
                stored = self._storage.save_stream(relative_key, limited)
            except UploadLimitExceeded:
                raise ApiError(
                    413,
                    "FILE_TOO_LARGE",
                    "快照超过大小限制",
                    {"limit_bytes": self._settings.max_upload_bytes},
                )
            except StorageError as exc:
                raise ApiError(500, "INTERNAL_ERROR", "快照保存失败") from exc
        finally:
            spool.close()

        stored_path = self._storage.resolve(stored.relative_path)

        # 3. 解析快照（与文件导入同口径）
        try:
            inspection = inspect_csv(
                stored_path,
                max_bytes=self._settings.max_upload_bytes,
                max_rows=self._settings.max_rows,
            )
        except CsvInspectionError as exc:
            self._safe_delete(relative_key)
            raise ApiError(422, exc.code, exc.message, exc.details) from exc
        except Exception as exc:
            self._safe_delete(relative_key)
            raise ApiError(500, "INTERNAL_ERROR", "快照解析失败") from exc

        # 4. BR-107 结构一致性：列名（顺序）与现有字段清单必须一致
        actual_columns = list(inspection.headers)
        if actual_columns != expected_columns:
            self._safe_delete(relative_key)
            raise ApiError(
                422,
                "MYSQL_SCHEMA_MISMATCH",
                "表结构与现有数据集字段不一致，已拒绝刷新",
                {
                    "expected_columns": expected_columns,
                    "actual_columns": actual_columns,
                },
            )

        headers = inspection.headers
        row_count = inspection.row_count
        column_count = inspection.column_count

        # 5. 物化新内部表（失败回滚删表，EX-023 模式）
        new_internal_table = f"ds_{uuid4().hex}"
        try:
            with self._analytics_connection() as connection:
                connection.execute("BEGIN IMMEDIATE")
                try:
                    self._catalog.create_table(
                        connection, new_internal_table, column_count
                    )
                    imported = 0
                    for rows in iter_csv_rows(
                        stored_path,
                        encoding=inspection.encoding,
                        delimiter=inspection.delimiter,
                        headers=headers,
                    ):
                        self._catalog.insert_rows(
                            connection, new_internal_table, rows, column_count
                        )
                        imported += len(rows)
                    if imported != row_count:
                        raise ValueError("刷新导入行数与校验行数不一致")
                    connection.commit()
                except Exception:
                    connection.rollback()
                    raise
        except Exception as exc:
            self._safe_delete(relative_key)
            raise ApiError(500, "INTERNAL_ERROR", "刷新数据导入失败") from exc

        # 6. 元数据：data_version +1 + 计数更新（字段定义保持不变；
        #    质量概览暂沿用 replace_dataset 口径不随刷新改写，见 27 号规格已知限制）
        quality = {
            "columns": [
                {
                    "name": c.name,
                    "inferred_type": c.inferred_type,
                    "non_null_count": c.non_null_count,
                    "missing_count": c.missing_count,
                    "missing_rate": c.missing_rate,
                    "sample_values": c.sample_values,
                    "unique_count": 0,
                }
                for c in inspection.columns
            ],
            "duplicate_row_count": inspection.duplicate_row_count,
            "total_row_count": row_count,
            "overall_missing_rate": round(
                sum(c.missing_rate for c in inspection.columns)
                / max(len(inspection.columns), 1),
                6,
            ),
        }
        try:
            with self._metadata_connection() as connection:
                with transaction(connection, immediate=True):
                    meta = MetadataRepository(connection)
                    meta.mark_dataset_loading(dataset_id)
                    prev_version = meta.increment_data_version(
                        dataset_id, new_internal_table
                    )
                    meta.update_dataset_counts(
                        dataset_id,
                        row_count=row_count,
                        column_count=column_count,
                        sheet_name=None,
                    )
                    meta.mark_dataset_ready(dataset_id)
        except Exception as exc:
            self._safe_delete(relative_key)
            raise ApiError(500, "INTERNAL_ERROR", "刷新数据登记失败") from exc

        # 7. unique_count 补齐 + 返回最新状态
        self._fill_unique_counts(dataset_id, column_count, quality)
        with self._metadata_connection() as conn_ret:
            ds_latest = MetadataRepository(conn_ret).get_dataset(dataset_id)
            if ds_latest:
                return {
                    "dataset_id": ds_latest.id,
                    "status": ds_latest.status,
                    "data_version": ds_latest.data_version,
                    "row_count": ds_latest.row_count,
                    "column_count": ds_latest.column_count,
                    "internal_table_name": ds_latest.internal_table_name,
                    "updated_at": ds_latest.updated_at,
                }
        return {
            "dataset_id": dataset_id,
            "data_version": prev_version + 1,
            "row_count": row_count,
            "column_count": column_count,
        }
