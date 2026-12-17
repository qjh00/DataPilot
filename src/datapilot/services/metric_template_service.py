"""DP-035：指标模板应用服务（FR-013）。

编排：映射校验（resolve_mapping）→ 生成定义（build_definition）→
指标校验（validate_for_save，复用既有规则）→ 事务创建（create_metric）。
确定性程序：不调模型、不拼 SQL、不读用户文件；任何校验失败零创建。
"""

from __future__ import annotations

import json
from sqlite3 import Connection

from datapilot.domain.metrics.metric_definition import (
    MetricDefinition,
    MetricDefinitionV2,
)
from datapilot.domain.metrics.metric_templates import (
    TemplateMappingError,
    build_definition,
    build_formula_text,
    get_template,
    resolve_mapping,
)
from datapilot.infrastructure.db.connection import transaction
from datapilot.repositories.metadata_repository import MetadataRepository
from datapilot.services.metric_validation_service import validate_for_save


def apply_template(
    *,
    conn: Connection,
    dataset_id: str,
    template_id: str,
    field_mapping: dict[str, str],
    fields: list[dict],
    existing_names: set[str],
    time_field_id: str | None = None,
    name: str | None = None,
    operator: str = "本地用户",
    audit_actor=None,
) -> tuple[MetricDefinition, str]:
    """应用模板创建指标。返回 (指标, formula_text)。

    参数
    ----
    fields: list[dict] —— 数据集字段（id/source_name/effective_type 契约）
    existing_names: set[str] —— 现有指标名称（重名校验，EX-025）
    name: str | None —— 指标名，缺省用模板名
    """
    template = get_template(template_id)
    if template is None:
        raise TemplateMappingError(f"未知模板 {template_id!r}（EX-028）")

    resolved = resolve_mapping(template, field_mapping, fields)  # EX-024/EX-028
    definition = build_definition(template, resolved)
    formula_text = build_formula_text(template, resolved)

    metric_name = name if name is not None else template.name
    description = f"{template.description}\n口径：{formula_text}（来自模板 {template_id}）"

    # 复用既有指标校验（名称唯一/字段存在/聚合-类型匹配/时间字段，BR-029）
    validate_for_save(
        dataset_id=dataset_id,
        name=metric_name,
        definition=definition,
        time_field_id=time_field_id,
        existing_fields=fields,
        existing_names=existing_names,
    )

    # 冗余列 field_id/aggregation：v1 存字段/聚合；v2 存分子段（13 号规格 §4.2）
    if isinstance(definition, MetricDefinitionV2):
        def_field_id = definition.numerator.field_id
        def_aggregation = definition.numerator.aggregation
    else:
        def_field_id = definition.field_id
        def_aggregation = definition.aggregation

    definition_json = json.dumps(
        definition.model_dump(), separators=(",", ":"), ensure_ascii=False
    )
    repo = MetadataRepository(conn)
    with transaction(conn):
        metric = repo.create_metric(
            dataset_id=dataset_id,
            name=metric_name,
            description=description,
            definition_json=definition_json,
            field_id=def_field_id,
            aggregation=def_aggregation,
            time_field_id=time_field_id,
            operator=operator,
        )
        # DP-117：敏感档审计（fail-closed，同事务原子提交）
        if audit_actor is not None:
            from datapilot.services.audit_service import (
                ACTION_METRIC_CREATE_FROM_TEMPLATE,
                AuditService,
            )

            AuditService.record_in_transaction(
                conn,
                audit_actor,
                action=ACTION_METRIC_CREATE_FROM_TEMPLATE,
                target_type="metric",
                target_id=metric.metric_id,
                detail={"dataset_id": dataset_id, "template_id": template_id},
            )
    return metric, formula_text
