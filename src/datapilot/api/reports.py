"""FR-068：周报/月报 API（DP-110）。

- POST /api/v1/reports                             → 同步生成报告（三件套落盘）
- GET  /api/v1/reports/slots?dataset_id=           → 槽位预检（匹配状态实时标注）
- GET  /api/v1/reports?dataset_id=                 → 历史列表（脱敏：不含执行 SQL）
- GET  /api/v1/reports/{report_id}                 → 详情（含口径与执行 SQL）
- GET  /api/v1/reports/{report_id}/artifacts/{artifact_id}/download → 三件套下载

确定性程序负责校验/查询/组装；模型只做受限解读（无 key 自动降级模板文本）。
错误口径：404 REPORT_NOT_FOUND / DATASET_NOT_FOUND；409 DATASET_NOT_READY；
422 PERIOD_INVALID / NO_DATE_FIELD / DATE_FIELD_NOT_FOUND / MULTIPLE_DATE_FIELDS /
SLOT_UNKNOWN / SLOT_NOT_MATCHED；全部脱敏（无堆栈/无绝对路径/无密钥）。
"""

from __future__ import annotations

import json
import time
import uuid
from datetime import date, datetime, timezone
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from datapilot.api.errors import ApiError
from datapilot.domain.query.query_plan import ExecutionCatalog, ExecutionField
from datapilot.domain.reports.period import (
    PeriodError,
    previous_period,
    validate_period,
)
from datapilot.domain.reports.slot_matching import (
    date_field_candidates,
    match_slots,
)
from datapilot.infrastructure.db.connection import connect_metadata
from datapilot.repositories.metadata_repository import MetadataRepository
from datapilot.services.audit_service import (
    ACTION_REPORT_GENERATE,
    AuditService,
)
from datapilot.repositories.report_repository import ReportRepository
from datapilot.security.paths import PathSecurityError, resolve_workspace_path
from datapilot.services.report_assembler import write_report_files
from datapilot.services.report_service import (
    ReportQueryError,
    generate_report_document,
)
from datapilot.services.report_summary_service import ReportSummaryService

from ..services.rbac_guard import OperationCategory
from .deps import ensure_dataset_access, require_access, require_role

router = APIRouter(prefix="/reports", tags=["reports"])

_ERROR_DETAIL_MAX = 200
_LIST_LIMIT_MAX = 100


class ReportCreateRequest(BaseModel):
    model_config = dict(extra="forbid", str_strip_whitespace=True)

    dataset_id: str = Field(min_length=1, max_length=64)
    period_type: Literal["week", "month"]
    period_start: str | None = Field(default=None, min_length=1, max_length=32)
    period_end: str | None = Field(default=None, min_length=1, max_length=32)
    time_field_id: str | None = Field(default=None, min_length=1, max_length=64)
    slot_ids: list[str] | None = None


def _parse_iso(value: str, *, field: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise ApiError(422, "PERIOD_INVALID", f"{field} 不是合法日期（YYYY-MM-DD）")


def _resolve_period(body: ReportCreateRequest) -> tuple[date, date]:
    if body.period_start and body.period_end:
        start = _parse_iso(body.period_start, field="period_start")
        end = _parse_iso(body.period_end, field="period_end")
        try:
            validate_period(start, end)
        except PeriodError as exc:
            raise ApiError(422, "PERIOD_INVALID", str(exc))
        return start, end
    if body.period_start or body.period_end:
        raise ApiError(422, "PERIOD_INVALID", "period_start 与 period_end 需同时提供")
    return previous_period(body.period_type, date.today())


def _artifact_list(row: dict[str, Any]) -> list[dict[str, Any]]:
    raw = row.get("artifacts_json")
    if not raw:
        return []
    try:
        artifacts = json.loads(raw)
    except ValueError:
        return []
    return artifacts if isinstance(artifacts, list) else []


def _slots_payload(row: dict[str, Any]) -> dict[str, Any]:
    raw = row.get("slots_json")
    if not raw:
        return {"slots": [], "sections": [], "warnings": []}
    try:
        payload = json.loads(raw)
    except ValueError:
        return {"slots": [], "sections": [], "warnings": []}
    return payload if isinstance(payload, dict) else {"slots": [], "sections": [], "warnings": []}


def _report_detail(row: dict[str, Any]) -> dict[str, Any]:
    payload = _slots_payload(row)
    return {
        "report_id": row["id"],
        "dataset_id": row["dataset_id"],
        "data_version": row["data_version"],
        "period_type": row["period_type"],
        "period_start": row["period_start"],
        "period_end": row["period_end"],
        "time_field_id": row["time_field_id"],
        "status": row["status"],
        "slots": payload.get("slots", []),
        "sections": payload.get("sections", []),
        "warnings": payload.get("warnings", []),
        "artifacts": _artifact_list(row),
        "report_hash": row["report_hash"],
        "prompt_id": row["prompt_id"],
        "prompt_version": row["prompt_version"],
        "prompt_hash": row["prompt_hash"],
        "created_at": row["created_at"],
        "completed_at": row["completed_at"],
        "duration_ms": row["duration_ms"],
        "error_code": row["error_code"],
        "error_detail": row["error_detail"],
    }


def _report_list_item(row: dict[str, Any]) -> dict[str, Any]:
    """列表脱敏（BR 口径）：不含 slots_json/executed_sql，error_detail 截断 200。"""
    detail = row.get("error_detail") or ""
    return {
        "report_id": row["id"],
        "dataset_id": row["dataset_id"],
        "period_type": row["period_type"],
        "period_start": row["period_start"],
        "period_end": row["period_end"],
        "status": row["status"],
        "report_hash": row["report_hash"],
        "created_at": row["created_at"],
        "completed_at": row["completed_at"],
        "error_code": row["error_code"],
        "error_detail": detail[:_ERROR_DETAIL_MAX] or None,
    }


@router.post("")
def create_report(
    body: ReportCreateRequest, request: Request,
    actor=Depends(require_role(OperationCategory.READ)),
) -> dict[str, Any]:
    app = request.app
    settings = app.state.settings
    started = time.perf_counter()
    now = datetime.now(timezone.utc).isoformat()

    # DP-116：body.dataset_id 按可见性口径判定（可见即可生成报告）
    ensure_dataset_access(request, actor, body.dataset_id)
    with connect_metadata(app.state.metadata_db_path) as connection:
        meta = MetadataRepository(connection)
        dataset = meta.get_dataset(body.dataset_id)
        if dataset is None:
            raise ApiError(404, "DATASET_NOT_FOUND", "数据集不存在")
        if dataset.status != "ready" or not dataset.internal_table_name:
            raise ApiError(409, "DATASET_NOT_READY", "数据集未就绪")

        fields = meta.list_dataset_fields(body.dataset_id)
        field_dicts = [
            {"id": f.id, "source_name": f.source_name, "effective_type": f.effective_type}
            for f in fields
        ]

        # 日期字段（BR-112）：0 个拒绝、1 个自动、多候选交前端选择
        candidates = date_field_candidates(field_dicts)
        if not candidates:
            raise ApiError(422, "NO_DATE_FIELD", "该数据集无日期字段，无法按周期生成报告")
        if body.time_field_id:
            if not any(c["id"] == body.time_field_id for c in candidates):
                raise ApiError(422, "DATE_FIELD_NOT_FOUND", "指定的日期字段不存在")
            time_field_id = body.time_field_id
        elif len(candidates) == 1:
            time_field_id = candidates[0]["id"]
        else:
            raise ApiError(
                422,
                "MULTIPLE_DATE_FIELDS",
                "该数据集有多个日期字段，请指定 time_field_id",
                {"candidates": [{"id": c["id"], "name": c["source_name"]} for c in candidates]},
            )

        # 槽位（BR-110）：确定性匹配；未匹配槽位不可纳入
        slots = match_slots(field_dicts)
        by_id = {s.slot_id: s for s in slots}
        requested = body.slot_ids or [s.slot_id for s in slots if s.matched]
        if not requested:
            raise ApiError(422, "SLOT_NOT_MATCHED", "该数据集无可识别的指标槽位")
        for sid in requested:
            slot = by_id.get(sid)
            if slot is None:
                raise ApiError(422, "SLOT_UNKNOWN", f"未知指标槽位: {sid}")
            if not slot.matched:
                raise ApiError(422, "SLOT_NOT_MATCHED", f"槽位「{slot.name}」无对应字段")

        period_start, period_end = _resolve_period(body)

        exec_catalog = ExecutionCatalog(
            dataset_id=dataset.id,
            internal_table_name=dataset.internal_table_name,
            fields=tuple(
                ExecutionField(f.id, f.internal_name, f.effective_type, f.ordinal)
                for f in fields
            ),
        )

        report_id = uuid.uuid4().hex
        repo = ReportRepository(connection)
        repo.create_report(
            report_id=report_id,
            dataset_id=dataset.id,
            data_version=dataset.data_version,
            period_type=body.period_type,
            period_start=period_start.isoformat(),
            period_end=period_end.isoformat(),
            time_field_id=time_field_id,
            status="GENERATING",
            created_at=now,
        )

    # 生成（同步；模型受限解读失败自动降级，不影响报告状态）
    summary_service = ReportSummaryService(
        gateway=app.state.model_gateway,
        timeout_seconds=settings.report_summary_timeout_seconds,
    )
    try:
        doc = generate_report_document(
            dataset_id=dataset.id,
            data_version=dataset.data_version,
            period_type=body.period_type,
            period_start=period_start,
            period_end=period_end,
            time_field_id=time_field_id,
            slot_ids=requested,
            fields=field_dicts,
            exec_catalog=exec_catalog,
            db_path=app.state.analytics_db_path,
            summary_service=summary_service,
            timeout_seconds=settings.query_timeout_seconds,
            max_result_rows=settings.max_result_rows,
            current_date=date.today().isoformat(),
            generated_at=now,
            dataset_name=dataset.name,
            report_id=report_id,
        )
        artifacts = write_report_files(settings.workspace_root, report_id, doc)
        completed_at = datetime.now(timezone.utc).isoformat()
        duration_ms = int((time.perf_counter() - started) * 1000)
        with connect_metadata(app.state.metadata_db_path) as connection:
            repo = ReportRepository(connection)
            repo.finalize_report(
                report_id,
                status=doc.status,
                slots_json=json.dumps(
                    {
                        "slots": doc.slots,
                        "sections": doc.sections,
                        "warnings": doc.warnings,
                    },
                    ensure_ascii=False,
                ),
                artifacts_json=json.dumps(artifacts, ensure_ascii=False),
                prompt_id=doc.prompt_id,
                prompt_version=doc.prompt_version,
                prompt_hash=doc.prompt_hash,
                report_hash=doc.report_hash,
                completed_at=completed_at,
                duration_ms=duration_ms,
                error_code=doc.error_code,
                error_detail=(doc.error_detail or "")[:_ERROR_DETAIL_MAX] or None,
            )
            row = repo.get_report(report_id)
        # DP-117：普通档审计（报告生成留痕，FR-073；写失败放行记错 EX-051）
        AuditService(app.state.metadata_db_path).record(
            actor,
            action=ACTION_REPORT_GENERATE,
            result="success",
            target_type="report",
            target_id=report_id,
        )
        return _report_detail(row)
    except ReportQueryError as exc:
        with connect_metadata(app.state.metadata_db_path) as connection:
            ReportRepository(connection).finalize_report(
                report_id,
                status="FAILED",
                slots_json=None,
                artifacts_json=None,
                prompt_id=None,
                prompt_version=None,
                prompt_hash=None,
                report_hash=None,
                completed_at=datetime.now(timezone.utc).isoformat(),
                duration_ms=int((time.perf_counter() - started) * 1000),
                error_code=exc.code,
                error_detail=str(exc)[:_ERROR_DETAIL_MAX],
            )
        raise ApiError(422, exc.code, str(exc))
    except ApiError:
        raise
    except Exception as exc:  # noqa: BLE001 - 500 脱敏
        with connect_metadata(app.state.metadata_db_path) as connection:
            ReportRepository(connection).finalize_report(
                report_id,
                status="FAILED",
                slots_json=None,
                artifacts_json=None,
                prompt_id=None,
                prompt_version=None,
                prompt_hash=None,
                report_hash=None,
                completed_at=datetime.now(timezone.utc).isoformat(),
                duration_ms=int((time.perf_counter() - started) * 1000),
                error_code="REPORT_GENERATION_FAILED",
                error_detail=f"{type(exc).__name__}",
            )
        raise ApiError(500, "REPORT_GENERATION_FAILED", "报告生成失败，请稍后重试")


@router.get("")
def list_reports(
    request: Request,
    dataset_id: str | None = Query(default=None, max_length=64),
    limit: int = Query(default=20, ge=1, le=_LIST_LIMIT_MAX),
    offset: int = Query(default=0, ge=0),
    actor=Depends(require_role(OperationCategory.READ)),
) -> dict[str, Any]:
    with connect_metadata(request.app.state.metadata_db_path) as connection:
        total, rows = ReportRepository(connection).list_reports(
            actor, dataset_id=dataset_id, limit=limit, offset=offset
        )
    return {
        "total": total,
        "limit": limit,
        "offset": offset,
        "items": [_report_list_item(r) for r in rows],
    }


@router.get("/slots")
def precheck_slots(
    request: Request,
    dataset_id: str = Query(min_length=1, max_length=64),
    actor=Depends(require_role(OperationCategory.READ)),
    guard_actor=Depends(require_access(write=False)),
) -> dict[str, Any]:
    """槽位预检（规格 §3.1 匹配状态实时标注）：纯域函数确定性匹配，零查询零模型。

    必须声明在 /{report_id} 之前，否则 "slots" 会被当作 report_id 捕获。
    """
    with connect_metadata(request.app.state.metadata_db_path) as connection:
        meta = MetadataRepository(connection)
        dataset = meta.get_dataset(dataset_id)
        if dataset is None:
            raise ApiError(404, "DATASET_NOT_FOUND", "数据集不存在")
        if dataset.status != "ready" or not dataset.internal_table_name:
            raise ApiError(409, "DATASET_NOT_READY", "数据集未就绪")
        fields = meta.list_dataset_fields(dataset_id)

    field_dicts = [
        {"id": f.id, "source_name": f.source_name, "effective_type": f.effective_type}
        for f in fields
    ]
    name_of = {f["id"]: f["source_name"] for f in field_dicts}
    return {
        "dataset_id": dataset_id,
        "date_fields": [
            {"id": c["id"], "name": c["source_name"]}
            for c in date_field_candidates(field_dicts)
        ],
        "slots": [
            {
                "slot_id": s.slot_id,
                "name": s.name,
                "kind": s.kind,
                "matched": s.matched,
                "missing_roles": list(s.missing_roles),
                "field_mapping": [
                    {"role_id": role_id, "field_id": fid, "field_name": name_of.get(fid, "")}
                    for role_id, fid in s.field_mapping.items()
                ],
            }
            for s in match_slots(field_dicts)
        ],
    }


@router.get("/{report_id}")
def get_report(
    report_id: str, request: Request,
    actor=Depends(require_role(OperationCategory.READ)),
    guard_actor=Depends(require_access(write=False)),
) -> dict[str, Any]:
    with connect_metadata(request.app.state.metadata_db_path) as connection:
        row = ReportRepository(connection).get_report(report_id)
    if row is None:
        raise ApiError(404, "REPORT_NOT_FOUND", "报告不存在")
    return _report_detail(row)


@router.get("/{report_id}/artifacts/{artifact_id}/download")
def download_report_artifact(
    report_id: str, artifact_id: str, request: Request,
    actor=Depends(require_role(OperationCategory.READ)),
    guard_actor=Depends(require_access(write=False)),
) -> FileResponse:
    app = request.app
    with connect_metadata(app.state.metadata_db_path) as connection:
        row = ReportRepository(connection).get_report(report_id)
    if row is None:
        raise ApiError(404, "REPORT_NOT_FOUND", "报告不存在")

    artifact = next(
        (a for a in _artifact_list(row) if a.get("id") == artifact_id), None
    )
    if artifact is None:
        raise ApiError(404, "ARTIFACT_NOT_FOUND", "产物不存在")

    try:
        file_path = resolve_workspace_path(
            app.state.settings.workspace_root, artifact["relative_path"]
        )
    except PathSecurityError:
        raise ApiError(400, "ARTIFACT_PATH_INVALID", "产物路径越界")
    if not file_path.exists():
        raise ApiError(404, "ARTIFACT_FILE_MISSING", "产物文件不存在")

    content_types = {
        "markdown": "text/markdown; charset=utf-8",
        "csv": "text/csv; charset=utf-8",
        "chart_png": "image/png",
    }
    return FileResponse(
        file_path,
        media_type=content_types.get(artifact["kind"], "application/octet-stream"),
        filename=file_path.name,
    )
