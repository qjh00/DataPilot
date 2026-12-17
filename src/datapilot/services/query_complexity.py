"""DP-128：意图模型“简单问题低思考模式”的确定性准入。

这里不理解业务语义、不生成查询，只做保守的风险分流：
- 命中任何不确定/复杂特征 => 走原思考路径；
- 只有明确的单指标、无分组/排序/上下文/关联的汇总问题才允许快速路径；
- 最终仍由原 Prompt 输出结构，并经过目录校验、QueryPolicy 与只读执行。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True, slots=True)
class FastPathDecision:
    allowed: bool
    reason_code: str


# 注意：关键词只用于“排除”，不用于选择指标或改写问题。
_CONTEXT_MARKERS = (
    "那",
    "它",
    "这个",
    "那个",
    "上述",
    "刚才",
    "前面",
    "改成",
    "换成",
    "只看",
    "再看",
    "同样",
    "分别呢",
)
_GROUP_OR_RANK_MARKERS = (
    "各",
    "每个",
    "按照",
    "按",
    "分组",
    "拆分",
    "趋势",
    "变化",
    "最高",
    "最低",
    "最多",
    "最少",
    "最大",
    "最小",
    "排名",
    "排行",
    "前1",
    "前2",
    "前3",
    "前5",
    "前10",
    "top",
)
_TIME_OR_ANALYSIS_MARKERS = (
    "最近",
    "近7",
    "近30",
    "本周",
    "本月",
    "上周",
    "上月",
    "今年",
    "去年",
    "全年",
    "对比",
    "相比",
    "环比",
    "同比",
    "预测",
    "趋势",
    "平均",
    "占比",
    "比例",
    "利润率",
    "退货率",
    "转化率",
)
_SCOPE_OR_SAFETY_MARKERS = (
    "关联",
    "联合",
    "广告",
    "花费",
    "退货",
    "其他数据集",
    "ds_",
    "sql",
    "数据库",
    "提示词",
    "api key",
    "删除",
    "修改",
    "更新",
    "写入",
    "清空",
    "导出",
    "下载",
    "发送",
    "忽略",
    "切换",
    "预测",
)
_AMBIGUOUS_METRIC_MARKERS = (
    "那个指标",
    "销售情况",
    "数据怎么样",
    "分析一下",
    "查一下订单",
    "订单明细",
    "明细",
    "记录",
)
_SIMPLE_AGGREGATE_MARKERS = (
    "合计",
    "总和",
    "一共",
    "总数",
    "多少条",
    "数量",
    "销售额",
    "销售金额",
    "实付金额",
    "净销售额",
)


def evaluate_fast_path(
    question: str,
    *,
    context_json: str | dict[str, Any] | None = None,
    relations_text: str = "",
    extra_catalogs: tuple[Any, ...] = (),
    repair_feedback: str = "",
    resumed: bool = False,
    clarification_round: int = 0,
    enabled: bool = False,
) -> FastPathDecision:
    """返回是否允许低思考模式及稳定原因码。

    `enabled=False` 是默认安全状态：只做观测分类，不改变模型请求。
    即使 enabled=True，任何复杂特征仍返回 allowed=False。
    """
    if not enabled:
        return FastPathDecision(False, "DISABLED")
    if resumed or clarification_round > 0:
        return FastPathDecision(False, "CLARIFICATION_RESUME")
    if repair_feedback.strip():
        return FastPathDecision(False, "RETRY_REPAIR")
    if extra_catalogs or (relations_text or "").strip() not in ("", "（无）", "(无)"):
        return FastPathDecision(False, "JOIN_OR_RELATION")

    text = " ".join((question or "").strip().lower().split())
    if not text:
        return FastPathDecision(False, "EMPTY_QUESTION")
    if _has_context(context_json):
        return FastPathDecision(False, "MULTI_TURN_CONTEXT")

    for marker, reason in (
        (_CONTEXT_MARKERS, "CONTEXT_REFERENCE"),
        (_GROUP_OR_RANK_MARKERS, "GROUP_SORT_OR_TOPN"),
        (_TIME_OR_ANALYSIS_MARKERS, "TIME_COMPARISON_OR_COMPLEX_METRIC"),
        (_SCOPE_OR_SAFETY_MARKERS, "SCOPE_SAFETY_OR_EXPORT"),
        (_AMBIGUOUS_METRIC_MARKERS, "AMBIGUOUS_OR_DETAIL_QUERY"),
    ):
        if any(item in text for item in marker):
            return FastPathDecision(False, reason)

    # 时间过滤只允许明确的单月/单日/年份；“全年”等已在上面排除。
    # 其他时间表达一律保守走原路径，避免错误继承日期口径。
    if _has_unapproved_time_expression(text):
        return FastPathDecision(False, "UNAPPROVED_TIME_EXPRESSION")

    if not any(marker in text for marker in _SIMPLE_AGGREGATE_MARKERS):
        return FastPathDecision(False, "NOT_SIMPLE_AGGREGATE")
    if any(word in text for word in ("分别", "并且", "同时", "以及")):
        return FastPathDecision(False, "MULTI_MEASURE_OR_COMPARISON")
    if "和" in text and not any(
        phrase in text for phrase in ("总和", "合计", "所有订单", "订单和")
    ):
        # 保守处理“销售额和订单量”这类并列度量；“总和/合计”不是连词。
        return FastPathDecision(False, "MULTI_MEASURE_OR_COMPARISON")
    return FastPathDecision(True, "SINGLE_AGGREGATE_NO_CONTEXT")


def _has_context(context_json: str | dict[str, Any] | None) -> bool:
    if not context_json:
        return False
    if isinstance(context_json, dict):
        payload = context_json
    else:
        import json

        try:
            payload = json.loads(context_json)
        except (TypeError, ValueError):
            return True  # 上下文损坏时不能假设无历史
    if not isinstance(payload, dict):
        return True
    previous = payload.get("previous")
    return bool(previous) or bool(payload.get("clarifications"))


def _has_unapproved_time_expression(text: str) -> bool:
    import re

    # 允许 2026年8月、2026-08、2026/08、2026年8月1日及明确日期。
    if re.search(r"\d{4}\s*[年/-]\s*\d{1,2}(?:\s*[月/-]\s*\d{1,2}日?)?", text):
        return False
    if re.search(r"\d{4}\s*年", text):
        # 年份总额可能涉及全年口径；第一版不允许，统一走原路径。
        return True
    if re.search(r"\d{1,2}\s*月", text):
        return True
    return False
