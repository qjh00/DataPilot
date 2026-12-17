"""DP-106：FR-068 报告指标槽位匹配（纯函数，BR-110/112）。

- 槽位 = 5 个预置电商指标模板（FR-013 METRIC_TEMPLATES），零模型参与
- 角色→字段匹配沿用 metric_templates 的关键词打分（精确 2 分、包含 1 分、
  最高分、同分取字段顺序靠前者）
- 实施期守卫（DEC-20261210-86）：同一槽位内不同角色不得映射到同一字段，
  防止"退货率 = SUM(退货数量)÷SUM(退货数量)"这类退化口径误导用户
- 日期字段候选（BR-112）：date/datetime 类型；0 个由服务层拒绝、
  1 个自动选定、多候选返回清单交前端选择（程序不猜）
"""

from __future__ import annotations

from dataclasses import dataclass

from datapilot.domain.metrics.metric_templates import (
    FieldRole,
    METRIC_TEMPLATES,
    type_compatible,
)

_DATE_TYPES = frozenset({"date", "datetime"})


@dataclass(frozen=True, slots=True)
class ReportSlot:
    """报告指标槽位的匹配结果。"""

    slot_id: str                      # 模板 ID（T-01 ~ T-05）
    name: str                         # 指标名（销售额/订单数/…）
    kind: str                         # "simple" | "ratio"
    matched: bool
    field_mapping: dict[str, str]     # role_id → field_id（未匹配为空）
    missing_roles: tuple[str, ...]    # 未匹配的角色标签（matched=True 时为空）


def _suggest_excluding(
    role: FieldRole,
    fields: list[dict],
    used_ids: set[str],
) -> str | None:
    """关键词打分选字段（同 metric_templates.suggest_field_id），但排除已占用字段。"""
    if not role.suggest_keywords:
        return None
    best_id: str | None = None
    best_score = 0
    for f in fields:
        if f["id"] in used_ids:
            continue
        if not type_compatible(role.expected_type, f["effective_type"]):
            continue
        name = f["source_name"]
        score = 0
        for kw in role.suggest_keywords:
            if name == kw:
                score = max(score, 2)
            elif kw in name:
                score = max(score, 1)
        if score > best_score:
            best_score = score
            best_id = f["id"]
    return best_id


def match_slots(fields: list[dict]) -> list[ReportSlot]:
    """对全部预置模板做确定性字段匹配，返回槽位清单（按模板顺序）。

    fields 元素需含 id / source_name / effective_type（与 metric_templates 契约一致）。
    """
    slots: list[ReportSlot] = []
    for template in METRIC_TEMPLATES:
        mapping: dict[str, str] = {}
        missing: list[str] = []
        used: set[str] = set()
        for role in template.roles:
            field_id = _suggest_excluding(role, fields, used)
            if field_id is None:
                missing.append(role.label)
            else:
                mapping[role.role_id] = field_id
                used.add(field_id)
        slots.append(
            ReportSlot(
                slot_id=template.template_id,
                name=template.name,
                kind=template.kind,
                matched=not missing,
                field_mapping=mapping,
                missing_roles=tuple(missing),
            )
        )
    return slots


def date_field_candidates(fields: list[dict]) -> list[dict]:
    """返回 date/datetime 类型字段（保持输入顺序），供日期字段选定。"""
    return [f for f in fields if f.get("effective_type") in _DATE_TYPES]
