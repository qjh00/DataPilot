"""DP-033：预置指标模板注册表 + 字段角色映射（纯函数）。

- 模板是**代码常量**（Q4-A），只读、随 Git 版本管理，不含外部读取、不含用户输入。
- 模板 = 「公式骨架 + 字段角色 + 口径说明」；应用时用户把角色映射到数据集真实字段
  （BR-027：映射必须人工确认，本模块只提供推荐建议，绝不自动生效）。
- 生成的定义复用 MetricDefinitionV1（单段）/ MetricDefinitionV2（比值，BR-028）。
- 纯确定性程序：不访问数据库、不调模型、不执行 SQL。
"""

from __future__ import annotations

from dataclasses import dataclass, replace

from datapilot.domain.metrics.metric_definition import (
    MetricDefinitionV1,
    MetricDefinitionV2,
    RatioPart,
)


class TemplateMappingError(ValueError):
    """角色映射校验失败（受控，带可读消息）。"""


# ---------------------------------------------------------------------------
# 类型兼容（与 metric_validation_service 的类型家族一致）
# ---------------------------------------------------------------------------

_NUMERIC_TYPES = frozenset({"number", "integer", "real", "numeric", "float"})
_DATE_TYPES = frozenset({"date", "datetime"})


def type_compatible(expected_type: str, effective_type: str) -> bool:
    """角色要求的类型是否接受字段的生效类型（effective_type）。"""
    if expected_type == "number":
        return effective_type in _NUMERIC_TYPES
    if expected_type == "text":
        return effective_type == "text"
    if expected_type == "date":
        return effective_type in _DATE_TYPES
    return False


# ---------------------------------------------------------------------------
# 模板与角色
# ---------------------------------------------------------------------------

@dataclass(frozen=True, slots=True)
class FieldRole:
    """公式中的字段占位槽位。"""

    role_id: str
    label: str
    expected_type: str            # "number" | "text" | "date"
    required: bool
    suggest_keywords: tuple[str, ...]   # 仅用于 UI 推荐，不自动生效
    default_aggregation: str      # sum/avg/count/count_distinct


@dataclass(frozen=True, slots=True)
class MetricTemplate:
    """预置指标模板（只读常量）。"""

    template_id: str
    name: str
    description: str
    kind: str                     # "simple" | "ratio"
    scale: int                    # 1 | 100（ratio 的 ×100%）
    roles: tuple[FieldRole, ...]  # ratio：roles[0]=分子、roles[1]=分母


# 按数据字典口径写的推荐映射说明（08_数据字典）：金额三选一由人定口径（BR-027/BR-030）
METRIC_TEMPLATES: tuple[MetricTemplate, ...] = (
    MetricTemplate(
        template_id="T-01",
        name="销售额",
        description=(
            "销售额 = SUM(金额字段)。默认推荐「实付金额(元)」=买家实付货款；"
            "选「商品净销售额(元)」=扣除退款；选「总价(元)」=折扣前——三者口径不同，由人选择"
        ),
        kind="simple",
        scale=1,
        roles=(
            FieldRole("amount", "金额字段", "number", True,
                      ("实付金额", "销售额", "金额"), "sum"),
        ),
    ),
    MetricTemplate(
        template_id="T-02",
        name="订单数",
        description="订单数 = COUNT_DISTINCT(订单标识字段)，去重订单笔数",
        kind="simple",
        scale=1,
        roles=(
            FieldRole("order_id", "订单标识字段", "text", True,
                      ("订单编号", "订单号"), "count_distinct"),
        ),
    ),
    MetricTemplate(
        template_id="T-03",
        name="客单价",
        description=(
            "客单价 = SUM(金额字段) ÷ COUNT_DISTINCT(订单标识字段)，每笔订单平均实付货款；"
            "分母为 0 时结果为空值"
        ),
        kind="ratio",
        scale=1,
        roles=(
            FieldRole("amount", "金额字段", "number", True,
                      ("实付金额", "销售额", "金额"), "sum"),
            FieldRole("order_id", "订单标识字段", "text", True,
                      ("订单编号", "订单号"), "count_distinct"),
        ),
    ),
    MetricTemplate(
        template_id="T-04",
        name="计数比值（同一筛选范围）",
        description=(
            "计数比值 = COUNT_DISTINCT(字段A) ÷ COUNT_DISTINCT(字段B) × 100%；"
            "分子、分母在同一时间与过滤条件下分别计数；"
            "不是带独立转化条件的转化率。需要两个可区分的标识字段，缺该类字段时不可用"
        ),
        kind="ratio",
        scale=100,
        roles=(
            FieldRole("numerator_id", "分子标识字段", "text", True,
                      (), "count_distinct"),
            FieldRole("denominator_id", "分母标识字段", "text", True,
                      (), "count_distinct"),
        ),
    ),
    MetricTemplate(
        template_id="T-05",
        name="退货率",
        description=(
            "退货率 = SUM(退货字段) ÷ SUM(销量字段) × 100%，件数口径（退货件数÷销售件数）；"
            "生成后可手动调整口径"
        ),
        kind="ratio",
        scale=100,
        roles=(
            FieldRole("refund_qty", "退货字段", "number", True,
                      ("退货数量",), "sum"),
            FieldRole("sales_qty", "销量字段", "number", True,
                      ("数量", "销量"), "sum"),
        ),
    ),
)


_COUNT_RATIO_TEMPLATE_ID = "conversion_rate"
_LEGACY_COUNT_RATIO_TEMPLATE_ID = "T-04"


def public_templates() -> tuple[MetricTemplate, ...]:
    """指标 API 目录使用规格 ID；T-04 仅保留在旧报告槽位/请求兼容层。"""
    return tuple(
        replace(t, template_id=_COUNT_RATIO_TEMPLATE_ID)
        if t.template_id == _LEGACY_COUNT_RATIO_TEMPLATE_ID
        else t
        for t in METRIC_TEMPLATES
    )


def get_template(template_id: str) -> MetricTemplate | None:
    # 先识别原注册表中的 T-04，再把规格 ID conversion_rate 映射到同一模板内容。
    for t in METRIC_TEMPLATES:
        if t.template_id == template_id:
            return t
        if t.template_id == _LEGACY_COUNT_RATIO_TEMPLATE_ID and template_id == _COUNT_RATIO_TEMPLATE_ID:
            return replace(t, template_id=_COUNT_RATIO_TEMPLATE_ID)
    return None


# ---------------------------------------------------------------------------
# 推荐建议（只推荐，不自动生效——BR-027）
# ---------------------------------------------------------------------------

def suggest_field_id(role: FieldRole, fields: list[dict]) -> str | None:
    """按推荐关键词给角色找建议字段；找不到返回 None（不猜）。

    打分：字段名与关键词**精确相等**记 2 分，包含关系记 1 分；
    取最高分，同分取字段顺序靠前者（确定性）。类型不兼容的字段不参与推荐。
    """
    if not role.suggest_keywords:
        return None
    best_id: str | None = None
    best_score = 0
    for f in fields:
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


# ---------------------------------------------------------------------------
# 角色映射校验（EX-024/EX-028）
# ---------------------------------------------------------------------------

def resolve_mapping(
    template: MetricTemplate,
    field_mapping: dict[str, str],
    fields: list[dict],
) -> dict[str, dict]:
    """校验「角色 → 字段」映射，全部合法才返回 {role_id: 字段 dict}。

    任何一条非法抛 TemplateMappingError（宁可拒绝不猜测，零创建由调用方保证）。
    fields 元素需含 id / source_name / effective_type（与 api/metrics._load_fields 契约一致）。
    """
    role_ids = {r.role_id for r in template.roles}

    for key in field_mapping:
        if key not in role_ids:
            raise TemplateMappingError(f"未知角色 {key!r}（模板 {template.template_id} 不含该角色）")

    fields_by_id = {f["id"]: f for f in fields}
    resolved: dict[str, dict] = {}
    for role in template.roles:
        if role.role_id not in field_mapping:
            if role.required:
                raise TemplateMappingError(f"缺少必需角色「{role.label}」的字段映射")
            continue
        field_id = field_mapping[role.role_id]
        field = fields_by_id.get(field_id)
        if field is None:
            raise TemplateMappingError(
                f"角色「{role.label}」映射的字段 {field_id!r} 在当前数据集字段中不存在"
            )
        if not type_compatible(role.expected_type, field["effective_type"]):
            raise TemplateMappingError(
                f"角色「{role.label}」类型不匹配：要求 {role.expected_type} 类型字段，"
                f"字段「{field['source_name']}」是 {field['effective_type']} 类型"
            )
        resolved[role.role_id] = field
    return resolved


# ---------------------------------------------------------------------------
# 定义与口径公式生成（BR-028/BR-030）
# ---------------------------------------------------------------------------

def build_definition(
    template: MetricTemplate, resolved: dict[str, dict]
) -> MetricDefinitionV1 | MetricDefinitionV2:
    """由模板 + 已校验映射生成指标定义：simple→v1，ratio→v2。"""
    if template.kind == "simple":
        role = template.roles[0]
        return MetricDefinitionV1(
            field_id=resolved[role.role_id]["id"],
            aggregation=role.default_aggregation,
        )
    if template.kind == "ratio":
        num_role, den_role = template.roles[0], template.roles[1]
        return MetricDefinitionV2(
            scale=template.scale,
            numerator=RatioPart(
                field_id=resolved[num_role.role_id]["id"],
                aggregation=num_role.default_aggregation,
            ),
            denominator=RatioPart(
                field_id=resolved[den_role.role_id]["id"],
                aggregation=den_role.default_aggregation,
            ),
        )
    raise TemplateMappingError(f"未知模板形态: {template.kind!r}")


def build_formula_text(template: MetricTemplate, resolved: dict[str, dict]) -> str:
    """生成口径公式文本（用数据集字段中文名 source_name，BR-030）。"""
    if template.kind == "simple":
        role = template.roles[0]
        name = resolved[role.role_id]["source_name"]
        return f"{role.default_aggregation.upper()}({name})"
    if template.kind == "ratio":
        num_role, den_role = template.roles[0], template.roles[1]
        num_name = resolved[num_role.role_id]["source_name"]
        den_name = resolved[den_role.role_id]["source_name"]
        text = (
            f"{num_role.default_aggregation.upper()}({num_name}) ÷ "
            f"{den_role.default_aggregation.upper()}({den_name})"
        )
        return text + (" × 100%" if template.scale == 100 else "")
    raise TemplateMappingError(f"未知模板形态: {template.kind!r}")
