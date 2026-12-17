"""DP-016：导出 API。

POST /api/v1/runs/{run_id}/exports → 触发导出，返回三个 artifact IDs。
下载复用 GET /api/v1/artifacts/{artifact_id}（已由 DP-015 提供）。

DP-075（FR-054）审计导出：
POST /api/v1/audit-exports → 按时间范围导出审计双文件；
GET /api/v1/audit-exports/{filename} → 下载（EX-057 路径逃逸拒绝）。
"""

from __future__ import annotations

import re
from typing import Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field

from datapilot.api.errors import ApiError
from datapilot.security.paths import PathSecurityError, resolve_workspace_path
from datapilot.services.audit_service import ACTION_EXPORT_CREATE, AuditService
from datapilot.services.audit_export_service import (
    AuditEmptyRangeError,
    AuditExportService,
    AuditRangeError,
)
from datapilot.services.export_service import ExportNotAvailableError, ExportService
from datapilot.services.ownership_guard import OwnershipGuard

from ..services.rbac_guard import OperationCategory
from .deps import require_access, require_role

router = APIRouter()


@router.post("/runs/{run_id}/exports")
def trigger_export(
    run_id: str, request: Request,
    actor=Depends(require_role(OperationCategory.READ)),
    guard_actor=Depends(require_access(write=False)),
) -> dict[str, Any]:
    app = request.app
    service = ExportService(
        metadata_db_path=app.state.metadata_db_path,
        workspace_root=app.state.settings.workspace_root,
    )
    service.set_user_question_visible(
        OwnershipGuard(app.state.metadata_db_path).check_run_question_access(
            actor, run_id
        )
    )
    try:
        result = service.trigger_export(run_id)
    except ExportNotAvailableError as exc:
        msg = str(exc)
        if "不存在" in msg:
            raise ApiError(404, "RUN_NOT_FOUND", msg)
        raise ApiError(409, "EXPORT_NOT_AVAILABLE", msg)
    # DP-117：普通档审计（导出留痕，05 §20.5；写失败放行记错 EX-051）
    AuditService(app.state.metadata_db_path).record(
        actor,
        action=ACTION_EXPORT_CREATE,
        result="success",
        target_type="run",
        target_id=run_id,
    )
    return result


# ---------------------------------------------------------------------------
# DP-075 审计导出（FR-054）
# ---------------------------------------------------------------------------

# 审计文件名白名单：audit_YYYYmmdd_HHMMSS[_序号].json/.csv（BR-065）
_AUDIT_FILENAME_RE = re.compile(
    r"^audit_\d{8}_\d{6}(?:_\d+)?\.(?:json|csv)$"
)


class AuditExportRequest(BaseModel):
    model_config = dict(extra="forbid", str_strip_whitespace=True)

    start: str = Field(min_length=1, max_length=64)
    end: str = Field(min_length=1, max_length=64)


@router.post("/audit-exports")
def create_audit_export(
    body: AuditExportRequest, request: Request,
    actor=Depends(require_role(OperationCategory.ADMIN)),
) -> dict[str, Any]:
    app = request.app
    service = AuditExportService(
        metadata_db_path=app.state.metadata_db_path,
        workspace_root=app.state.settings.workspace_root,
    )
    try:
        return service.export(start=body.start, end=body.end)
    except AuditRangeError as exc:
        raise ApiError(400, "AUDIT_RANGE_INVALID", str(exc))
    except AuditEmptyRangeError as exc:
        raise ApiError(404, "AUDIT_EMPTY_RANGE", str(exc))
    except OSError:
        # EX-056：写入失败不留残留文件（原子写入），提示重试
        raise ApiError(500, "AUDIT_WRITE_FAILED", "审计文件写入失败，请重试")


@router.get("/audit-exports/{filename}")
def download_audit_export(
    filename: str, request: Request,
    actor=Depends(require_role(OperationCategory.ADMIN)),
) -> Response:
    # EX-057 / BR-065：文件名白名单 + 受控路径解析，拒绝任何逃逸
    if not _AUDIT_FILENAME_RE.match(filename):
        raise ApiError(400, "INVALID_PATH", "无效路径")
    root = request.app.state.settings.workspace_root
    try:
        path = resolve_workspace_path(root, f"exports/audit/{filename}")
    except PathSecurityError:
        raise ApiError(400, "INVALID_PATH", "无效路径")
    if not path.exists():
        raise ApiError(404, "AUDIT_FILE_NOT_FOUND", "审计文件不存在")
    media_type = (
        "application/json; charset=utf-8"
        if filename.endswith(".json")
        else "text/csv; charset=utf-8"
    )
    return FileResponse(path, media_type=media_type, filename=filename)
