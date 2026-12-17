"""DP-013：程序侧多轮上下文合并服务。

纯确定性程序，不调模型。输入 prev_intent + clarification + answers + 两个 catalog →
输出合并后的 AnalysisIntent 或 None（合并失败，不上抛）。

设计思想：
- 合并规则全部硬编码，按 ClarificationRequest.missing 列表逐项处理
- 每种 MissingItem 类型有对应的 option_id → 真实 field_id / metric_id 映射规则
- 合并后的 intent 必须再跑 catalog_validation 才能进入 QueryBuilder
- kind="text" 的澄清问题 MVP 不处理（返回 None）——自由文本合并不确定性太大
"""

from __future__ import annotations

from datapilot.domain.query.query_plan import ExecutionCatalog
from datapilot.domain.schemas import (
    AnalysisIntent,
    ClarificationRequest,
    FieldMeasure,
    FieldRef,
    Filter,
    MetricMeasure,
)
from datapilot.domain.catalog import DatasetCatalog

_NUMERIC_TYPES = frozenset({"number", "integer", "real", "numeric", "float"})
_TEXT_TYPES = frozenset({"text", "string", "enum"})
_DATE_TYPES = frozenset({"date", "datetime"})


def merge_context(
    prev_intent: AnalysisIntent,
    clarification: ClarificationRequest,
    answers: dict[str, str],
    dataset_catalog: DatasetCatalog,
    exec_catalog: ExecutionCatalog,
) -> AnalysisIntent | None:
    """合并上一轮意图 + 用户对本轮澄清的回答。

    返回 None 表示合并无效（合并后 intent 仍缺要素 / catalog 校验不通过），
    由调用方决定下一步（继续 clarification？放弃？）。
    """
    merged = prev_intent.model_copy(deep=True)

    # 按位置对应遍历 questions 和 missing（orchestrator 生成 clarification 时已严格对齐）
    for idx, q in enumerate(clarification.questions):
        if idx >= len(clarification.missing):
            return None  # 问题多过 missing → 格式错误
        missing_item = clarification.missing[idx]

        ans = answers.get(q.question_id)
        if ans is None:
            return None  # 用户没有回答这个问题
        if q.kind == "text":
            return None  # MVP 不处理自由文本回答（合并不确定性太大）
        if ans not in q.option_ids:
            return None  # 用户瞎填了 option_id

        result = _apply_missing_item(merged, missing_item, ans, dataset_catalog)
        if not result:
            return None

    # 3. catalog_validation（合并后 intent 必须能通过 catalog 校验才能进 QueryBuilder）
    from datapilot.domain.schemas.catalog_validation import validate_intent
    try:
        validate_intent(merged, dataset_catalog)
    except Exception:
        return None

    return merged


# ---------------------------------------------------------------------------
# 每种 MissingItem 的映射规则
# ---------------------------------------------------------------------------

def _apply_missing_item(
    merged: AnalysisIntent,
    missing: str,
    answer_option_id: str,
    catalog: DatasetCatalog,
) -> bool:
    """尝试在 merged 上应用一个 missing_item 的用户选择。成功 True / 失败 False。

    prefix 约定（程序侧硬编码，与 orchestrator 生成 clarification 时一致）：
      metric      → opt_m
      field       → opt_f
      dimensions  → opt_d
      filter_value → opt_f （跟 field 共用 f 前缀）
      time_range  → opt_t
    """
    if missing == "metric":
        target_id = _map_metric(answer_option_id, catalog)
        if target_id is None:
            return False
        merged.measure = MetricMeasure(kind="metric", metric_id=target_id)
        return True

    if missing == "field":
        target_id = _map_text_field(answer_option_id, catalog, prefix="f")
        if target_id is None:
            return False
        merged.measure = FieldMeasure(
            kind="field",
            field_id=target_id,
            aggregation=merged.measure.aggregation
            if hasattr(merged.measure, "aggregation")
            else "sum",
        )
        return True

    if missing == "aggregation":
        agg = _map_aggregation(answer_option_id)
        if agg is None:
            return False
        if merged.measure.kind == "field":
            merged.measure = merged.measure.model_copy(update={"aggregation": agg})
        else:
            return False
        return True

    if missing == "dimensions":
        target_id = _map_text_field(answer_option_id, catalog, prefix="d")
        if target_id is None:
            return False
        merged.dimensions = list(merged.dimensions) + [FieldRef(field_id=target_id)]
        return True

    if missing == "time_range":
        target_id = _map_date_field(answer_option_id, catalog)
        if target_id is None:
            return False
        from datapilot.domain.schemas import RelativeTimeRange
        merged.time_range = RelativeTimeRange(
            kind="relative",
            field_id=target_id,
            value=30,
            unit="day",
            anchor="dataset_max_date",
        )
        return True

    if missing == "filter_value":
        # filter_value 场景：option_id 是具体过滤值（如 "opt_jd" / "京东"），
        # 不是字段 index。字段选第一个 text 类型。
        text_fields = [
            f for f in catalog.fields
            if f.effective_type in _TEXT_TYPES and f.effective_type not in _DATE_TYPES
        ]
        if not text_fields:
            return False
        target_id = text_fields[0].field_id
        merged.filters = list(merged.filters) + [
            Filter(field_id=target_id, op="eq", value=answer_option_id)
        ]
        return True

    if missing == "dataset_id":
        return False

    return False


# ---------------------------------------------------------------------------
# option_id → catalog 元素的映射（**确定性规则**）
# ---------------------------------------------------------------------------

def _map_metric(option_id: str, catalog: DatasetCatalog) -> str | None:
    """option_id → metric_id。MVP 规则：option_id 顺序对应 catalog.metrics 顺序。"""
    if not catalog.metrics:
        return None
    # 支持 "opt_m" → 取第一个 metric；"opt_m_n" → 取第 n 个
    idx = _option_index(option_id, "m")
    if idx is None or idx >= len(catalog.metrics):
        return None
    return catalog.metrics[idx].metric_id


def _map_text_field(option_id: str, catalog: DatasetCatalog, *, prefix: str = "f") -> str | None:
    """option_id → text 类型 field_id。prefix 可选 f=field / d=dimensions / j=filter。"""
    text_fields = [
        f for f in catalog.fields
        if f.effective_type in _TEXT_TYPES and f.effective_type not in _DATE_TYPES
    ]
    if not text_fields:
        return None
    idx = _option_index(option_id, prefix)
    if idx is None or idx >= len(text_fields):
        return None
    return text_fields[idx].field_id


def _map_date_field(option_id: str, catalog: DatasetCatalog) -> str | None:
    """option_id → date 类型 field_id。"""
    date_fields = [
        f for f in catalog.fields
        if f.effective_type in _DATE_TYPES
    ]
    if not date_fields:
        return None
    idx = _option_index(option_id, "t")
    if idx is None or idx >= len(date_fields):
        return None
    return date_fields[idx].field_id


def _map_aggregation(option_id: str) -> str | None:
    """option_id → aggregation。支持直接写 "sum" 或前缀形式 "opt_sum"。"""
    agg_set = {"sum", "avg", "count", "count_distinct", "min", "max"}
    raw = option_id.lower()
    if raw in agg_set:
        return raw
    # 去前缀 opt_
    if raw.startswith("opt_") and raw[4:] in agg_set:
        return raw[4:]
    return None


def _option_index(option_id: str, prefix: str) -> int | None:
    """解析 "opt_{prefix}" → 0，"opt_{prefix}_2" → 1 等。"""
    pattern = f"opt_{prefix}"
    if option_id == pattern:
        return 0
    if option_id.startswith(pattern + "_"):
        tail = option_id[len(pattern) + 1:]
        if tail.isdigit():
            return int(tail) - 1  # opt_m_2 → index 1
    return None
