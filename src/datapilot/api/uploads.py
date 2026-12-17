from __future__ import annotations

from fastapi import APIRouter, Body, Depends, File, Request, UploadFile
from pydantic import BaseModel

from ..services.audit_service import ACTION_DATASET_CREATE, AuditService
from ..services.dataset_service import DatasetService
from ..services.rbac_guard import OperationCategory
from .deps import require_role

router = APIRouter()


def _service(request: Request) -> DatasetService:
    return DatasetService(
        request.app.state.settings,
        request.app.state.workspace_paths,
        request.app.state.file_storage,
    )


class ConfirmUploadRequest(BaseModel):
    name: str


class SelectSheetRequest(BaseModel):
    sheet_name: str


@router.post("/uploads", status_code=201)
def create_upload(
    request: Request, file: UploadFile = File(...),
    actor=Depends(require_role(OperationCategory.UPLOAD)),
) -> dict[str, object]:
    return _service(request).create_upload(
        file.filename or "",
        file.content_type or "text/csv",
        file.file,
    )


@router.get("/uploads/{upload_id}")
def get_upload(
    request: Request, upload_id: str,
    actor=Depends(require_role(OperationCategory.UPLOAD)),
) -> dict[str, object]:
    return _service(request).get_upload(upload_id)


@router.get("/uploads/{upload_id}/worksheets")
def list_worksheets(
    request: Request, upload_id: str,
    actor=Depends(require_role(OperationCategory.UPLOAD)),
) -> dict[str, object]:
    sheets = _service(request).list_worksheets(upload_id)
    return {"upload_id": upload_id, "worksheets": sheets}


@router.post("/uploads/{upload_id}/select-sheet")
def select_sheet(
    request: Request, upload_id: str, payload: SelectSheetRequest = Body(...),
    actor=Depends(require_role(OperationCategory.UPLOAD)),
) -> dict[str, object]:
    return _service(request).select_sheet(upload_id, payload.sheet_name)


@router.post("/uploads/{upload_id}/confirm", status_code=201)
def confirm_upload(
    request: Request, upload_id: str, payload: ConfirmUploadRequest,
    actor=Depends(require_role(OperationCategory.UPLOAD)),
) -> dict[str, object]:
    result = _service(request).confirm_upload(
        upload_id, payload.name, owner_user_id=actor.user_id
    )
    # DP-117：普通档审计（数据集上传留痕，FR-073）
    AuditService(request.app.state.metadata_db_path).record(
        actor,
        action=ACTION_DATASET_CREATE,
        result="success",
        target_type="dataset",
        target_id=result.get("dataset_id"),
        detail={"name": payload.name, "source": "upload"},
    )
    return result
