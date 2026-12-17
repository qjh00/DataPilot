"""数据集接口。"""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, File, Request, UploadFile
from pydantic import BaseModel, ConfigDict

from ..services.audit_service import (
    ACTION_DATASET_NAME_UPDATE,
    ACTION_DATASET_REPLACE,
    ACTION_DATASET_SHARE_UPDATE,
    ACTION_FIELD_TYPE_UPDATE,
    AuditService,
)
from ..services.dataset_service import DatasetService
from ..services.rbac_guard import OperationCategory
from ..services.relation_service import RelationService
from ..services.suggestion_service import SuggestionService
from .deps import require_access, require_role

router = APIRouter()


class FieldTypeCorrectionBody(BaseModel):
    """DP-030 字段类型修正请求体：目标类型只接受白名单枚举（防注入）。"""

    model_config = ConfigDict(extra="forbid")

    target_type: Literal["number", "date", "text"]


class VisibilityUpdateBody(BaseModel):
    """DP-123 共享设置切换请求体：仅允许 private/team 两态，拒绝额外字段。"""

    model_config = ConfigDict(extra="forbid")

    visibility: Literal["private", "team"]


class DatasetNameUpdateBody(BaseModel):
    """UI10 FR-9 重命名请求体：仅允许 name，长度与控制字符由服务统一校验。"""

    model_config = ConfigDict(extra="forbid")

    name: str


class RelationCreateBody(BaseModel):
    """DP-053 关联声明请求体（FR-062）：字段白名单 + 未知字段拒绝。"""

    model_config = ConfigDict(extra="forbid")

    left_field_id: str
    right_dataset_id: str
    right_field_id: str
    join_type: Literal["LEFT", "INNER"] = "LEFT"


class RelationUpdateBody(BaseModel):
    """DP-053 关联更新请求体：仅允许改连接类型。"""

    model_config = ConfigDict(extra="forbid")

    join_type: Literal["LEFT", "INNER"]


def _service(request: Request) -> DatasetService:
    return DatasetService(
        request.app.state.settings,
        request.app.state.workspace_paths,
        request.app.state.file_storage,
    )


def _relation_service(request: Request) -> RelationService:
    return RelationService(request.app.state.metadata_db_path)


def _suggestion_service(request: Request) -> SuggestionService:
    return SuggestionService(request.app.state.metadata_db_path)


@router.get("/datasets")
def list_datasets(
    request: Request,
    actor=Depends(require_role(OperationCategory.READ)),
) -> dict[str, object]:
    return {"datasets": _service(request).list_datasets(actor)}


@router.delete("/datasets/{dataset_id}")
def delete_dataset(
    dataset_id: str,
    request: Request,
    actor=Depends(require_role(OperationCategory.DATASET_MANAGE)),
    guard_actor=Depends(require_access(write=True)),
) -> dict[str, Any]:
    """删除数据集及全部派生数据（FR-007，一次性不可恢复）。

    404 DATASET_NOT_FOUND；409 DELETE_BLOCKED（进行中分析，含等待澄清）。
    """
    # DP-117：敏感档审计由 delete_dataset 在元数据事务内同事务写入（fail-closed）
    return _service(request).delete_dataset(dataset_id, actor=actor)


@router.get("/datasets/{dataset_id}")
def get_dataset(
    request: Request, dataset_id: str,
    actor=Depends(require_role(OperationCategory.READ)),
    guard_actor=Depends(require_access(write=False)),
) -> dict[str, object]:
    return _service(request).get_dataset(dataset_id)


@router.get("/datasets/{dataset_id}/suggested-questions")
def get_suggested_questions(
    request: Request, dataset_id: str,
    actor=Depends(require_role(OperationCategory.READ)),
    guard_actor=Depends(require_access(write=False)),
) -> dict[str, object]:
    """FR-025 推荐问题（DP-060）：确定性派生，空素材返回空列表（EX-045）。"""
    return _suggestion_service(request).get_suggestions(dataset_id)


@router.get("/datasets/{dataset_id}/preview")
def get_dataset_preview(
    request: Request, dataset_id: str,
    actor=Depends(require_role(OperationCategory.READ)),
    guard_actor=Depends(require_access(write=False)),
) -> dict[str, object]:
    return _service(request).get_preview(dataset_id)


@router.patch("/datasets/{dataset_id}/fields/{field_id}/type")
def correct_field_type(
    request: Request,
    dataset_id: str,
    field_id: str,
    body: FieldTypeCorrectionBody,
    actor=Depends(require_role(OperationCategory.DATASET_MANAGE)),
    guard_actor=Depends(require_access(write=True)),
) -> dict[str, object]:
    """修正字段生效类型（FR-004）：全量校验通过才生效，任一失败零改动。"""
    result = _service(request).correct_field_type(
        dataset_id, field_id, body.target_type
    )
    # DP-117：普通档审计（先执行 → 后写，写失败放行记错，EX-051）
    AuditService(request.app.state.metadata_db_path).record(
        actor,
        action=ACTION_FIELD_TYPE_UPDATE,
        result="success",
        target_type="dataset",
        target_id=dataset_id,
        detail={"field_id": field_id, "target_type": body.target_type},
    )
    return result


@router.patch("/datasets/{dataset_id}/visibility")
def update_dataset_visibility(
    request: Request,
    dataset_id: str,
    body: VisibilityUpdateBody,
    actor=Depends(require_role(OperationCategory.DATASET_MANAGE)),
    guard_actor=Depends(require_access(write=True)),
) -> dict[str, object]:
    """DP-123 切换数据集共享可见性（FR-072 私有↔团队共享，BR-124 防水平越权）。

    鉴权：DATASET_MANAGE 角色 + require_access(write=True) → 仅 owner 或 admin；
    非 owner 他人 403，不存在/不可见 404（防探测）。切到同值幂等不写审计。
    """
    result = _service(request).set_visibility(dataset_id, body.visibility)
    # 普通档审计（先执行 → 后写，写失败放行记错，EX-051）；幂等 no-op 不记
    if result.get("previous_visibility") != body.visibility:
        AuditService(request.app.state.metadata_db_path).record(
            actor,
            action=ACTION_DATASET_SHARE_UPDATE,
            result="success",
            target_type="dataset",
            target_id=dataset_id,
            detail={
                "from": result.get("previous_visibility"),
                "to": body.visibility,
            },
        )
    return result


@router.patch("/datasets/{dataset_id}/name")
def rename_dataset(
    request: Request,
    dataset_id: str,
    body: DatasetNameUpdateBody,
    actor=Depends(require_role(OperationCategory.DATASET_MANAGE)),
    guard_actor=Depends(require_access(write=True)),
) -> dict[str, object]:
    """UI10 FR-8~10：owner/admin 重命名显示名称，不改变数据版本或内部标识。

    非 owner 但可见 → 403；不存在/不可见 → 404。trim 后同名幂等且不写审计；
    实际变更按普通档记录 dataset.name.update，detail 仅含 from/to 名称。
    """
    result = _service(request).rename_dataset(dataset_id, body.name)
    previous_name = result.get("previous_name")
    if previous_name != result.get("name"):
        AuditService(request.app.state.metadata_db_path).record(
            actor,
            action=ACTION_DATASET_NAME_UPDATE,
            result="success",
            target_type="dataset",
            target_id=dataset_id,
            detail={"from": previous_name, "to": result.get("name")},
        )
    return result


@router.post("/datasets/{dataset_id}/replace")
def replace_dataset(
    request: Request, dataset_id: str, file: UploadFile = File(...),
    actor=Depends(require_role(OperationCategory.DATASET_MANAGE)),
    guard_actor=Depends(require_access(write=True)),
) -> dict[str, object]:
    result = _service(request).replace_dataset(
        dataset_id,
        file.filename or "replace.csv",
        file.file,
    )
    # DP-117：普通档审计（先执行 → 后写，写失败放行记错，EX-051）
    AuditService(request.app.state.metadata_db_path).record(
        actor,
        action=ACTION_DATASET_REPLACE,
        result="success",
        target_type="dataset",
        target_id=dataset_id,
    )
    return result


# ---- DP-053 关联声明（FR-062）------------------------------------------


@router.get("/datasets/{dataset_id}/relations")
def list_relations(
    request: Request, dataset_id: str,
    actor=Depends(require_role(OperationCategory.READ)),
    guard_actor=Depends(require_access(write=False)),
) -> dict[str, object]:
    """数据集关联列表（任一侧命中即返回，UX §15.1）。"""
    return {"relations": _relation_service(request).list_relations(dataset_id)}


@router.post("/datasets/{dataset_id}/relations")
def create_relation(
    request: Request, dataset_id: str, body: RelationCreateBody,
    actor=Depends(require_role(OperationCategory.DATASET_MANAGE)),
    guard_actor=Depends(require_access(write=True)),
) -> dict[str, object]:
    """声明关联（BR-043）：类型兼容/归属/重复/自关联校验，EX-040 矩阵。"""
    return _relation_service(request).create_relation(
        left_dataset_id=dataset_id,
        left_field_id=body.left_field_id,
        right_dataset_id=body.right_dataset_id,
        right_field_id=body.right_field_id,
        join_type=body.join_type,
    )


@router.put("/datasets/{dataset_id}/relations/{relation_id}")
def update_relation(
    request: Request, dataset_id: str, relation_id: str, body: RelationUpdateBody,
    actor=Depends(require_role(OperationCategory.DATASET_MANAGE)),
    guard_actor=Depends(require_access(write=True)),
) -> dict[str, object]:
    return _relation_service(request).update_relation(
        relation_id, join_type=body.join_type, dataset_id=dataset_id
    )


@router.delete("/datasets/{dataset_id}/relations/{relation_id}")
def delete_relation(
    request: Request, dataset_id: str, relation_id: str,
    actor=Depends(require_role(OperationCategory.DATASET_MANAGE)),
    guard_actor=Depends(require_access(write=True)),
) -> dict[str, Any]:
    """删除关联（FR-062）：范围引用置空留痕，不回传内部信息。"""
    return _relation_service(request).delete_relation(relation_id, dataset_id=dataset_id)
