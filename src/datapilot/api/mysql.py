"""FR-067 MySQL 本地数据源 API（测试连接/库表/预览/导入/刷新）。

安全边界（BR-103）：任何响应不包含密码或连接串；请求体未知字段拒绝。
"""

from __future__ import annotations

from fastapi import APIRouter, Body, Depends, Query, Request
from pydantic import BaseModel, ConfigDict

from ..services.audit_service import ACTION_DATASET_CREATE, ACTION_DATASET_REPLACE, AuditService
from ..services.dataset_service import DatasetService
from ..services.rbac_guard import OperationCategory
from .deps import require_access, require_role

router = APIRouter()


def _service(request: Request) -> DatasetService:
    return DatasetService(
        request.app.state.settings,
        request.app.state.workspace_paths,
        request.app.state.file_storage,
    )


class MysqlImportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    database: str = ""
    table: str
    name: str = ""


class MysqlRefreshRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    database: str = ""
    table: str


@router.post("/mysql/test-connection")
def test_connection(
    request: Request,
    actor=Depends(require_role(OperationCategory.UPLOAD)),
) -> dict[str, object]:
    return _service(request).mysql_test_connection()


@router.get("/mysql/tables")
def list_tables(
    request: Request, database: str = Query(default=""),
    actor=Depends(require_role(OperationCategory.UPLOAD)),
) -> dict[str, object]:
    return _service(request).mysql_list_tables(database)


@router.get("/mysql/preview")
def preview_table(
    request: Request,
    database: str = Query(default=""),
    table: str = Query(...),
    limit: int = Query(default=20, ge=1, le=100),
    actor=Depends(require_role(OperationCategory.UPLOAD)),
) -> dict[str, object]:
    return _service(request).mysql_preview(database, table, limit)


@router.post("/mysql/import", status_code=201)
def import_table(
    request: Request, payload: MysqlImportRequest = Body(...),
    actor=Depends(require_role(OperationCategory.UPLOAD)),
) -> dict[str, object]:
    result = _service(request).create_upload_from_mysql(
        payload.database,
        payload.table,
        payload.name,
        owner_user_id=actor.user_id,
    )
    # DP-117：普通档审计（数据集上传留痕，FR-073）
    AuditService(request.app.state.metadata_db_path).record(
        actor,
        action=ACTION_DATASET_CREATE,
        result="success",
        target_type="dataset",
        target_id=result.get("dataset_id"),
        detail={"name": payload.name, "source": "mysql"},
    )
    return result


@router.post("/datasets/{dataset_id}/mysql-refresh", status_code=200)
def refresh_from_mysql(
    request: Request,
    dataset_id: str,
    payload: MysqlRefreshRequest = Body(...),
    actor=Depends(require_role(OperationCategory.DATASET_MANAGE)),
    guard_actor=Depends(require_access(write=True)),
) -> dict[str, object]:
    result = _service(request).refresh_dataset_from_mysql(
        dataset_id, payload.database, payload.table
    )
    # DP-117：普通档审计（数据集替换留痕，FR-073）
    AuditService(request.app.state.metadata_db_path).record(
        actor,
        action=ACTION_DATASET_REPLACE,
        result="success",
        target_type="dataset",
        target_id=dataset_id,
        detail={"source": "mysql-refresh"},
    )
    return result
