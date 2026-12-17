"""DP-012 指标管理 API：list / create / get / update / delete。

- 所有请求体先过 Pydantic 严格校验，再走 MetricValidationService。
- 命名重复、字段不存在、聚合类型不匹配 → 422。
- dataset_id / metric_id 不存在 → 404。
"""

from __future__ import annotations

import json
import uuid
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field, model_validator

from ..domain.metrics.metric_definition import (
    MetricDefinitionV1,
    MetricDefinitionV2,
    MetricValidationError,
    RatioPart,
    parse_definition,
)
from ..domain.metrics.metric_templates import TemplateMappingError, public_templates
from ..infrastructure.db.connection import connect_metadata, transaction
from ..repositories.metadata_repository import MetadataRepository
from ..services.audit_service import (
    ACTION_METRIC_CREATE,
    ACTION_METRIC_CREATE_FROM_TEMPLATE,
    ACTION_METRIC_DELETE,
    ACTION_METRIC_UPDATE,
    AuditService,
)
from ..services.metric_template_service import apply_template
from ..services.metric_validation_service import validate_for_save
from ..services.rbac_guard import OperationCategory
from ..services.semantic_service import load_metrics_for_dataset
from .deps import require_access, require_role

router = APIRouter()


# ---------------------------------------------------------------------------
# Pydantic 请求/响应模型（严格模式）
# ---------------------------------------------------------------------------

_STRICT = dict(extra="forbid", str_strip_whitespace=True)


class MetricDefinitionPayload(BaseModel):
    model_config = _STRICT

    version: Literal["v1"] = "v1"
    field_id: str = Field(min_length=1, max_length=64)
    aggregation: str


class RatioPartPayload(BaseModel):
    model_config = _STRICT

    field_id: str = Field(min_length=1, max_length=64)
    aggregation: str


class MetricDefinitionV2Payload(BaseModel):
    """v2 比值定义（DP-035）：只增不改，v1 契约保持原样。"""

    model_config = _STRICT

    version: Literal["v2"] = "v2"
    kind: Literal["ratio"] = "ratio"
    scale: Literal[1, 100] = 1
    numerator: RatioPartPayload
    denominator: RatioPartPayload


class MetricCreateRequest(BaseModel):
    model_config = _STRICT

    name: str = Field(min_length=1, max_length=64)
    description: str | None = None
    definition: MetricDefinitionPayload | MetricDefinitionV2Payload
    time_field_id: str | None = None


class MetricUpdateRequest(BaseModel):
    model_config = _STRICT

    name: str | None = Field(default=None, min_length=1, max_length=64)
    description: str | None = None
    definition: MetricDefinitionPayload | MetricDefinitionV2Payload | None = None
    time_field_id: str | None = None


class MetricResponse(BaseModel):
    metric_id: str
    dataset_id: str
    name: str
    description: str | None
    definition: MetricDefinitionPayload | MetricDefinitionV2Payload
    time_field_id: str | None
    status: str
    created_at: str
    updated_at: str
    description_warning: str | None = None

    model_config = _STRICT


DESCRIPTION_REVIEW_WARNING = "指标定义已变化，请核对说明"


class TemplateApplyRequest(BaseModel):
    """POST .../metrics/from-template 请求体（EX-028：未知顶层键拒绝）。"""

    model_config = _STRICT

    template_id: str = Field(min_length=1, max_length=64)
    field_mapping: dict[str, str]
    time_field_id: str | None = None
    name: str | None = None


class TemplateApplyResponse(BaseModel):
    template_id: str
    formula_text: str
    metric: MetricResponse

    model_config = _STRICT


def _to_response(m, *, description_warning: str | None = None) -> MetricResponse:
    """MetricDefinition → MetricResponse。兼容 dict 和 MetricDefinition dataclass。

    definition 按 definition_json 判别：v1 → MetricDefinitionPayload（契约不变），
    v2 → MetricDefinitionV2Payload（只增不改，DP-035）。
    """
    if isinstance(m, dict):
        mid = m["metric_id"]
        did = m["dataset_id"]
        name = m["name"]
        desc = m.get("description")
        def_json = m["definition_json"]
        tfid = m.get("time_field_id")
        status = m["status"]
        created = m["created_at"]
        updated = m["updated_at"]
    else:
        mid = m.metric_id
        did = m.dataset_id
        name = m.name
        desc = m.description
        def_json = m.definition_json
        tfid = m.time_field_id
        status = m.status
        created = m.created_at
        updated = m.updated_at
    definition = parse_definition(def_json)
    if isinstance(definition, MetricDefinitionV2):
        payload: MetricDefinitionPayload | MetricDefinitionV2Payload = (
            MetricDefinitionV2Payload(
                version="v2",
                kind="ratio",
                scale=definition.scale,
                numerator=RatioPartPayload(
                    field_id=definition.numerator.field_id,
                    aggregation=definition.numerator.aggregation,
                ),
                denominator=RatioPartPayload(
                    field_id=definition.denominator.field_id,
                    aggregation=definition.denominator.aggregation,
                ),
            )
        )
    else:
        payload = MetricDefinitionPayload(
            version=definition.version,
            field_id=definition.field_id,
            aggregation=definition.aggregation,
        )
    return MetricResponse(
        metric_id=mid,
        dataset_id=did,
        name=name,
        description=desc,
        definition=payload,
        time_field_id=tfid,
        status=status,
        created_at=created,
        updated_at=updated,
        description_warning=description_warning,
    )


# ---------------------------------------------------------------------------
# Helper：把 MetadataRepository + MetricValidationService 组合成 API 层
# ---------------------------------------------------------------------------

def _load_fields(conn, dataset_id: str) -> list[dict]:
    """返回 [{"id": ..., "effective_type": ..., "source_name": ...}, ...]"""
    from ..repositories.metadata_repository import MetadataRepository
    repo = MetadataRepository(conn)
    fields = repo.list_dataset_fields(dataset_id)
    return [
        {
            "id": f.id,
            "source_name": f.source_name,
            "effective_type": f.effective_type,
            "internal_name": f.internal_name,
        }
        for f in fields
    ]


def _get_dataset_or_404(conn, dataset_id: str):
    repo = MetadataRepository(conn)
    ds = repo.get_dataset(dataset_id)
    if ds is None:
        raise HTTPException(status_code=404, detail=f"数据集 {dataset_id} 不存在")
    return ds


def _get_metric_or_404(conn, metric_id: str):
    repo = MetadataRepository(conn)
    m = repo.get_metric(metric_id)
    if m is None:
        raise HTTPException(status_code=404, detail=f"指标 {metric_id} 不存在")
    return m


def _parse_definition_payload(
    payload: MetricDefinitionPayload | MetricDefinitionV2Payload,
) -> MetricDefinitionV1 | MetricDefinitionV2:
    if isinstance(payload, MetricDefinitionV2Payload):
        return MetricDefinitionV2(
            version=payload.version,
            kind=payload.kind,
            scale=payload.scale,
            numerator=RatioPart(
                field_id=payload.numerator.field_id,
                aggregation=payload.numerator.aggregation,
            ),
            denominator=RatioPart(
                field_id=payload.denominator.field_id,
                aggregation=payload.denominator.aggregation,
            ),
        )
    return MetricDefinitionV1(
        version=payload.version,
        field_id=payload.field_id,
        aggregation=payload.aggregation,
    )


def _v1_formula_text(name: str, field_name: str, aggregation: str) -> str:
    return f"{name.strip()}：{aggregation.upper()}({field_name})"


def _field_display_name(fields: list[dict], field_id: str) -> str:
    return next((f["source_name"] for f in fields if f["id"] == field_id), field_id)


def _reconcile_v1_description(
    *,
    old_name: str,
    old_definition: MetricDefinitionV1,
    new_name: str,
    new_definition: MetricDefinitionV1,
    old_description: str | None,
    requested_description: str | None,
    description_provided: bool,
    fields: list[dict],
) -> tuple[str | None, str | None]:
    """同步系统生成的 v1 说明；自定义文本只保留并提示核对。"""
    old_formula = _v1_formula_text(
        old_name,
        _field_display_name(fields, old_definition.field_id),
        old_definition.aggregation,
    )
    new_formula = _v1_formula_text(
        new_name,
        _field_display_name(fields, new_definition.field_id),
        new_definition.aggregation,
    )
    old_desc = old_description.strip() if old_description is not None else ""
    # 仓储层以 None 表示“不更新”；显式 null 清空在 API 边界归一为空字符串。
    requested = (requested_description or "").strip()
    system_generated = not old_desc or old_desc == old_formula
    explicitly_edited = (
        description_provided
        and (requested or "") != old_desc
        and not (system_generated and (requested or "") in {old_formula, new_formula})
    )
    changed = (
        old_name.strip() != new_name.strip()
        or old_definition.field_id != new_definition.field_id
        or old_definition.aggregation != new_definition.aggregation
    )

    if system_generated and not explicitly_edited:
        return new_formula, None
    if not description_provided:
        warning = (
            DESCRIPTION_REVIEW_WARNING
            if changed and old_desc
            else None
        )
        return old_description, warning
    warning = DESCRIPTION_REVIEW_WARNING if changed and requested else None
    return requested or "", warning


# ---------------------------------------------------------------------------
# 端点
# ---------------------------------------------------------------------------

@router.get("/datasets/{dataset_id}/metrics")
def list_metrics(
    dataset_id: str, request: Request,
    actor=Depends(require_role(OperationCategory.READ)),
    guard_actor=Depends(require_access(write=False)),
) -> list[MetricResponse]:
    with connect_metadata(request.app.state.metadata_db_path) as conn:
        _get_dataset_or_404(conn, dataset_id)
        repo = MetadataRepository(conn)
        metrics = repo.list_metrics_for_dataset(dataset_id, active_only=False)
    return [_to_response(m) for m in metrics]


@router.post("/datasets/{dataset_id}/metrics", status_code=201)
def create_metric(
    dataset_id: str, body: MetricCreateRequest, request: Request,
    actor=Depends(require_role(OperationCategory.METRIC_WRITE)),
    guard_actor=Depends(require_access(write=True)),
) -> MetricResponse:
    with connect_metadata(request.app.state.metadata_db_path) as conn:
        ds = _get_dataset_or_404(conn, dataset_id)

        # 1. 检查 dataset ready
        if ds.status != "ready":
            raise HTTPException(
                status_code=400, detail=f"数据集状态是 {ds.status!r}，指标只能对 ready 数据集创建"
            )

        # 2. 构造 v1/v2 领域定义（Pydantic 已完成严格请求校验）
        try:
            definition = _parse_definition_payload(body.definition)
        except Exception as exc:
            raise HTTPException(status_code=422, detail=str(exc))

        # 3. 加载现有字段
        fields = _load_fields(conn, dataset_id)
        repo = MetadataRepository(conn)
        existing_names = {m.name for m in repo.list_metrics_for_dataset(dataset_id)}

        # 4. 调用 MetricValidationService
        try:
            validate_for_save(
                dataset_id=dataset_id,
                name=body.name,
                definition=definition,
                time_field_id=body.time_field_id,
                existing_fields=fields,
                existing_names=existing_names,
            )
        except MetricValidationError as exc:
            raise HTTPException(status_code=422, detail=str(exc))

        description = body.description
        if isinstance(definition, MetricDefinitionV1) and not (description or "").strip():
            description = _v1_formula_text(
                body.name,
                _field_display_name(fields, definition.field_id),
                definition.aggregation,
            )

        # 5. 创建
        import json as _json
        definition_json = _json.dumps(
            definition.model_dump(), separators=(",", ":"), ensure_ascii=False
        )
        if isinstance(definition, MetricDefinitionV2):
            metric_field_id = definition.numerator.field_id
            metric_aggregation = definition.numerator.aggregation
        else:
            metric_field_id = definition.field_id
            metric_aggregation = definition.aggregation
        with transaction(conn):
            metric = repo.create_metric(
                dataset_id=dataset_id,
                name=body.name,
                description=description,
                definition_json=definition_json,
                field_id=metric_field_id,
                aggregation=metric_aggregation,
                time_field_id=body.time_field_id,
                operator=request.app.state.settings.operator,
            )
            # DP-117：敏感档审计（fail-closed，同事务原子提交）
            AuditService.record_in_transaction(
                conn,
                actor,
                action=ACTION_METRIC_CREATE,
                target_type="metric",
                target_id=metric.metric_id,
                detail={"dataset_id": dataset_id, "name": body.name},
            )
    return _to_response(metric)


@router.get("/metrics/{metric_id}")
def get_metric(
    metric_id: str, request: Request,
    actor=Depends(require_role(OperationCategory.READ)),
    guard_actor=Depends(require_access(write=False)),
) -> MetricResponse:
    with connect_metadata(request.app.state.metadata_db_path) as conn:
        m = _get_metric_or_404(conn, metric_id)
    return _to_response(m)


@router.put("/metrics/{metric_id}")
def update_metric(
    metric_id: str, body: MetricUpdateRequest, request: Request,
    actor=Depends(require_role(OperationCategory.METRIC_WRITE)),
    guard_actor=Depends(require_access(write=True)),
) -> MetricResponse:
    with connect_metadata(request.app.state.metadata_db_path) as conn:
        existing = _get_metric_or_404(conn, metric_id)
        repo = MetadataRepository(conn)

        # 1. 解析新值
        old_definition = parse_definition(existing.definition_json)
        new_name = body.name if body.name is not None else existing.name
        description_provided = "description" in body.model_fields_set
        new_definition: MetricDefinitionV1 | MetricDefinitionV2 | None = None
        if body.definition is not None:
            try:
                new_definition = _parse_definition_payload(body.definition)
            except Exception as exc:
                raise HTTPException(status_code=422, detail=str(exc))
        new_time_field_id = body.time_field_id  # None = 允许清空

        # 2. 校验（构造一个"看起来像新建"的场景）
        fields = _load_fields(conn, existing.dataset_id)
        # 检查重名：排除自己
        all_names = {
            m.name
            for m in repo.list_metrics_for_dataset(existing.dataset_id)
            if m.metric_id != metric_id
        }
        validate_against_def = new_definition if new_definition is not None else old_definition
        try:
            validate_for_save(
                dataset_id=existing.dataset_id,
                name=new_name,
                definition=validate_against_def,
                time_field_id=new_time_field_id,
                existing_fields=fields,
                existing_names=all_names,
                # 历史同字段指标允许改名/改说明；一旦提交 definition 就按新定义拒绝。
                allow_unchanged_legacy_ratio=(
                    new_definition is None and isinstance(old_definition, MetricDefinitionV2)
                ),
            )
        except MetricValidationError as exc:
            raise HTTPException(status_code=422, detail=str(exc))

        description_warning: str | None = None
        if isinstance(old_definition, MetricDefinitionV1) and isinstance(validate_against_def, MetricDefinitionV1):
            new_desc, description_warning = _reconcile_v1_description(
                old_name=existing.name,
                old_definition=old_definition,
                new_name=new_name,
                new_definition=validate_against_def,
                old_description=existing.description,
                requested_description=body.description,
                description_provided=description_provided,
                fields=fields,
            )
        elif not description_provided:
            # 保持既有 v2 说明；省略字段不应被误当作显式清空。
            new_desc = existing.description
        else:
            new_desc = (body.description or "").strip() if description_provided else existing.description

        # 3. 更新（冗余列：v2 存分子段，与 metric_template_service 同口径）
        import json as _json
        if new_definition is not None:
            new_def_json = _json.dumps(
                new_definition.model_dump(), separators=(",", ":"), ensure_ascii=False
            )
            if isinstance(new_definition, MetricDefinitionV2):
                new_field_id = new_definition.numerator.field_id
                new_aggregation = new_definition.numerator.aggregation
            else:
                new_field_id = new_definition.field_id
                new_aggregation = new_definition.aggregation
        else:
            new_def_json = None
            new_field_id = None
            new_aggregation = None
        with transaction(conn):
            updated = repo.update_metric(
                metric_id,
                name=new_name,
                description=new_desc,
                definition_json=new_def_json,
                field_id=new_field_id,
                aggregation=new_aggregation,
                time_field_id=new_time_field_id,
                operator=request.app.state.settings.operator,
            )
            if updated is not None:
                # DP-117：敏感档审计（fail-closed，同事务原子提交）
                AuditService.record_in_transaction(
                    conn,
                    actor,
                    action=ACTION_METRIC_UPDATE,
                    target_type="metric",
                    target_id=metric_id,
                    detail={"name": new_name},
                )
        if updated is None:
            raise HTTPException(status_code=404, detail=f"指标 {metric_id} 不存在")
    return _to_response(updated, description_warning=description_warning)


@router.delete("/metrics/{metric_id}", status_code=204)
def delete_metric(
    metric_id: str, request: Request,
    actor=Depends(require_role(OperationCategory.METRIC_WRITE)),
    guard_actor=Depends(require_access(write=True)),
) -> Response:
    with connect_metadata(request.app.state.metadata_db_path) as conn:
        _get_metric_or_404(conn, metric_id)
        repo = MetadataRepository(conn)
        with transaction(conn):
            repo.delete_metric(
                metric_id, operator=request.app.state.settings.operator
            )
            # DP-117：敏感档审计（fail-closed，同事务原子提交）
            AuditService.record_in_transaction(
                conn,
                actor,
                action=ACTION_METRIC_DELETE,
                target_type="metric",
                target_id=metric_id,
            )
    return Response(status_code=204)


# ---------------------------------------------------------------------------
# DP-071（FR-014）：指标变更历史查询（只读）
# ---------------------------------------------------------------------------


@router.get("/metrics/{metric_id}/revisions")
def list_metric_revisions(
    metric_id: str, request: Request,
    actor=Depends(require_role(OperationCategory.READ)),
    guard_actor=Depends(require_access(write=False)),
) -> dict:
    """版本列表：新版本在前，平铺字段（快照走详情接口）。"""
    with connect_metadata(request.app.state.metadata_db_path) as conn:
        repo = MetadataRepository(conn)
        rows = repo.list_metric_revisions(metric_id)
    if not rows:
        # EX-059：无任何历史（不存在或已被清理）→ 404，不返回空列表掩盖问题
        raise HTTPException(
            status_code=404, detail=f"指标 {metric_id} 无变更历史（不存在或已被清理）"
        )
    return {
        "metric_id": metric_id,
        "total": len(rows),
        "items": [
            {
                "revision": row["revision"],
                "change_type": row["change_type"],
                "change_summary": row["change_summary"],
                "operator": row["operator"],
                "effective_at": row["effective_at"],
                "created_at": row["created_at"],
            }
            for row in rows
        ],
    }


@router.get("/metrics/{metric_id}/revisions/{revision}")
def get_metric_revision(
    metric_id: str, revision: int, request: Request,
    actor=Depends(require_role(OperationCategory.READ)),
    guard_actor=Depends(require_access(write=False)),
) -> dict:
    """版本快照详情（BR-059：快照只读）。"""
    with connect_metadata(request.app.state.metadata_db_path) as conn:
        repo = MetadataRepository(conn)
        row = repo.get_metric_revision(metric_id, revision)
    if row is None:
        raise HTTPException(
            status_code=404, detail=f"指标 {metric_id} 的版本 v{revision} 不存在"
        )
    return {
        "metric_id": row["metric_id"],
        "revision": row["revision"],
        "change_type": row["change_type"],
        "change_summary": row["change_summary"],
        "operator": row["operator"],
        "effective_at": row["effective_at"],
        "created_at": row["created_at"],
        "snapshot": json.loads(row["snapshot_json"]),
    }


# ---------------------------------------------------------------------------
# 预置指标模板（FR-013，DP-035）
# ---------------------------------------------------------------------------

@router.get("/metric-templates")
def list_metric_templates(
    actor=Depends(require_role(OperationCategory.READ)),
) -> list[dict]:
    """模板目录（静态常量，只读，Q4-A）。"""
    return [
        {
            "template_id": t.template_id,
            "name": t.name,
            "description": t.description,
            "kind": t.kind,
            "scale": t.scale,
            "roles": [
                {
                    "role_id": r.role_id,
                    "label": r.label,
                    "expected_type": r.expected_type,
                    "required": r.required,
                    "suggest_keywords": list(r.suggest_keywords),
                    "default_aggregation": r.default_aggregation,
                }
                for r in t.roles
            ],
        }
        for t in public_templates()
    ]


@router.post("/datasets/{dataset_id}/metrics/from-template", status_code=201)
def apply_metric_template(
    dataset_id: str, body: TemplateApplyRequest, request: Request,
    actor=Depends(require_role(OperationCategory.METRIC_WRITE)),
    guard_actor=Depends(require_access(write=True)),
) -> TemplateApplyResponse:
    with connect_metadata(request.app.state.metadata_db_path) as conn:
        ds = _get_dataset_or_404(conn, dataset_id)

        # EX-027：数据字典 / 非 ready 拒绝
        if ds.kind == "dictionary":
            raise HTTPException(
                status_code=422,
                detail="数据字典数据集仅用于说明/预览，不支持指标配置",
            )
        if ds.status != "ready":
            raise HTTPException(
                status_code=400,
                detail=f"数据集状态是 {ds.status!r}，指标只能对 ready 数据集创建",
            )

        fields = _load_fields(conn, dataset_id)
        repo = MetadataRepository(conn)
        existing_names = {m.name for m in repo.list_metrics_for_dataset(dataset_id)}

        try:
            metric, formula_text = apply_template(
                conn=conn,
                dataset_id=dataset_id,
                template_id=body.template_id,
                field_mapping=body.field_mapping,
                fields=fields,
                existing_names=existing_names,
                time_field_id=body.time_field_id,
                name=body.name,
                operator=request.app.state.settings.operator,
                audit_actor=actor,
            )
        except (TemplateMappingError, MetricValidationError) as exc:
            raise HTTPException(status_code=422, detail=str(exc))

    return TemplateApplyResponse(
        template_id=body.template_id,
        formula_text=formula_text,
        metric=_to_response(metric),
    )
