"""DP-014 / UI10-T7：从 ResultView 构造受限结果摘要。

发送给模型的是有明确覆盖边界的"摘要卡"，不是结果原件：

- 始终保留最多前 3 行完整样例；
- <=20 行且唯一确定一个文本维度和一个数值列时，额外提供全部行事实；
- 大结果不计算/不暗示全量合计、最值，也不泄露未提供行的维度标签；
- 只暴露业务列名，不暴露 source_field_id、result_hash、SQL 或内部表名；
- 覆盖元数据和派生事实只进入提示词上下文，不参与 result_hash。
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

from datapilot.domain.results.result_view import ResultView

# 哪些 data_type 算"数值列"
_NUMERIC_TYPES = frozenset({"real", "integer"})
_DIMENSION_TYPES = frozenset({"text", "date"})

# 样例行上限与完整小结果上限
_MAX_SAMPLE_ROWS = 3
_MAX_ALL_ROWS = 20

# 与数字溯源校验一致的浮点容差。
_TOLERANCE = 0.01


@dataclass(frozen=True, slots=True)
class ResultSummary:
    """模型可见的受限结果摘要。"""

    columns: list[str]              # 列名（对外可见名，不是内部 field_id）
    row_count: int
    total_row_count: int
    truncated: bool
    is_empty: bool
    numeric_values: list[float]     # 原始数值 + 程序派生/覆盖数字（去重排序）
    sample_rows: list[dict[str, Any]]  # 最多前 3 行样例
    coverage: dict[str, Any] = field(default_factory=dict)
    primary_dimension: str | None = None
    primary_numeric_column: str | None = None
    dimension_facts: list[dict[str, Any]] = field(default_factory=list)
    key_facts: dict[str, Any] = field(default_factory=dict)
    coverage_notice: str = ""
    mapping_status: str = "legacy"

    def to_prompt_context(self) -> dict[str, Any]:
        """序列化成模型 prompt 里可读的 context。"""
        return {
            "columns": self.columns,
            "row_count": self.row_count,
            "total_row_count": self.total_row_count,
            "truncated": self.truncated,
            "is_empty": self.is_empty,
            "numeric_values": self.numeric_values,
            "sample_rows": self.sample_rows,
            "coverage": self.coverage,
            "primary_dimension": self.primary_dimension,
            "primary_numeric_column": self.primary_numeric_column,
            "dimension_facts": self.dimension_facts,
            "key_facts": self.key_facts,
            "coverage_notice": self.coverage_notice,
            "mapping_status": self.mapping_status,
        }


def _finite_number(raw: Any) -> float | None:
    """把实际数值转为有限 float；NULL、NaN、Inf、非数值文本均返回 None。"""
    if raw is None or isinstance(raw, bool):
        return None
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(value):
        return None
    return value


def _json_safe_cell(raw: Any) -> Any:
    """阻止 NaN/Inf 进入严格 JSON 上下文，其余数据库标量保持原值。"""
    if isinstance(raw, float) and not math.isfinite(raw):
        return None
    return raw


def _dimension_label(raw: Any) -> str | None:
    if raw is None:
        return None
    if isinstance(raw, float) and not math.isfinite(raw):
        return None
    if isinstance(raw, str):
        return raw if raw.strip() else None
    if isinstance(raw, (int, bool)):
        return str(raw)
    return str(raw)


def _same_value(left: float, right: float) -> bool:
    return abs(left - right) < _TOLERANCE


def _unique_extreme(
    values: list[float],
    labels: list[str | None],
    *,
    find_max: bool,
) -> dict[str, Any] | None:
    """仅在最值唯一且对应标签没有重复时生成极值事实。"""
    target = max(values) if find_max else min(values)
    candidate_indices = [
        i for i, value in enumerate(values) if _same_value(value, target)
    ]
    if len(candidate_indices) != 1:
        return None

    index = candidate_indices[0]
    label = labels[index]
    if label is None:
        return None
    if sum(1 for item in labels if item == label) != 1:
        return None
    return {"label": label, "value": values[index]}


def _coverage_notice(
    coverage: dict[str, Any],
    *,
    truncated: bool,
    mapping_status: str,
) -> str:
    mode = coverage["mode"]
    total = coverage["total_rows"]
    provided = coverage["provided_rows"]
    omitted = coverage.get("omitted_rows", 0)

    if total == 0:
        return "覆盖范围：结果为 0 行，未提供维度—数值事实。"
    if mode == "all_rows":
        return (
            f"覆盖范围：本次全部 {total} 行；"
            "已提供全部行的维度—数值对应关系。"
        )
    if omitted > 0:
        return (
            f"覆盖范围：仅依据前 {provided} 行样例，其余行未逐行解读；"
            "未提供行的维度—数值对应关系不可推断，"
            "禁止把未命名数值分配给维度。"
        )
    if truncated:
        return (
            f"覆盖范围：结果已截断，当前仅提供前 {provided} 行样例；"
            "未提供行的维度—数值对应关系不可推断，"
            "禁止把未命名数值分配给维度。"
        )
    if mapping_status == "ambiguous_numeric":
        reason = "主要数值列不能唯一确定"
    elif mapping_status == "ambiguous_dimension":
        reason = "主要文本维度不能唯一确定"
    elif mapping_status == "no_text_dimension":
        reason = "结果没有可唯一识别的文本维度"
    else:
        reason = "未生成可靠的全量维度—数值事实"
    return (
        f"覆盖范围：仅提供前 {provided} 行样例；{reason}。"
        "未提供的维度—数值对应关系不可推断，禁止把未命名数值分配给维度。"
    )


def build_result_summary(result: ResultView) -> ResultSummary:
    """从查询结果构造受限摘要；任何不确定性都退化为前 3 行样例。"""
    cols = result.columns
    col_names = [c.name for c in cols]
    rows = list(result.rows)
    actual_row_count = len(rows)

    numeric_indices = [
        i for i, c in enumerate(cols) if c.data_type in _NUMERIC_TYPES
    ]
    text_indices = [i for i, c in enumerate(cols) if c.data_type == "text"]
    date_indices = [i for i, c in enumerate(cols) if c.data_type == "date"]
    # 按月/季/年汇总后的期间列可能声明为 date；只要它是唯一维度列，
    # 就应与文本维度一样建立一一对应的期间—指标事实。
    dimension_indices = text_indices + date_indices
    unknown_indices = [
        i
        for i, c in enumerate(cols)
        if c.data_type not in _NUMERIC_TYPES | _DIMENSION_TYPES
    ]

    # 提取所有数值列中的有限值（保持“所有数值列值”的既有用途）。
    raw_numeric_values: set[float] = set()
    for row in rows:
        for i in numeric_indices:
            value = _finite_number(row[i])
            if value is not None:
                raw_numeric_values.add(value)

    sample_rows = [
        {
            name: _json_safe_cell(raw)
            for name, raw in zip(col_names, row)
        }
        for row in rows[:_MAX_SAMPLE_ROWS]
    ]

    # 只有恰好一个文本或日期维度、没有其他维度/未知列，且恰好一个数值列时，
    # 才建立可用于数字—维度校验的唯一映射。文本与日期不能同时存在。
    unique_dimension = len(dimension_indices) == 1 and not unknown_indices
    unique_numeric = len(numeric_indices) == 1
    can_map = unique_dimension and unique_numeric

    if unique_dimension:
        primary_dimension: str | None = col_names[dimension_indices[0]]
    else:
        primary_dimension = None
    primary_numeric = col_names[numeric_indices[0]] if unique_numeric else None

    if not dimension_indices and not unknown_indices:
        mapping_status = "no_text_dimension"
    elif not unique_dimension:
        mapping_status = "ambiguous_dimension"
    elif not unique_numeric:
        mapping_status = "ambiguous_numeric"
    else:
        mapping_status = "unique"

    declared_matches = int(result.row_count) == actual_row_count
    total_matches = int(result.total_row_count) == actual_row_count
    small_eligible = (
        not result.truncated
        and not result.empty
        and declared_matches
        and total_matches
        and 1 <= actual_row_count <= _MAX_ALL_ROWS
        and can_map
    )
    mode = "all_rows" if small_eligible else "sample_rows"
    provided_rows = (
        actual_row_count if small_eligible else min(_MAX_SAMPLE_ROWS, actual_row_count)
    )
    omitted_rows = max(0, actual_row_count - provided_rows)
    coverage = {
        "mode": mode,
        "total_rows": actual_row_count,
        "provided_rows": provided_rows,
    }
    if mode == "sample_rows":
        coverage["omitted_rows"] = omitted_rows

    dimension_facts: list[dict[str, Any]] = []
    key_facts: dict[str, Any] = {
        "row_count": actual_row_count,
        "total_row_count": result.total_row_count,
        "sum": None,
        "max": None,
        "min": None,
        "sort_direction": None,
        "scope": "all_rows" if small_eligible else "not_computed_for_full_result",
    }
    derived_values: set[float] = set()

    if actual_row_count > 0:
        # 覆盖/行数是程序事实，允许模型引用；空结果保持既有空数值集合。
        derived_values.add(float(actual_row_count))
        derived_values.add(float(provided_rows))
        if isinstance(result.total_row_count, (int, float)):
            derived_values.add(float(result.total_row_count))
        if mode == "sample_rows":
            derived_values.add(float(omitted_rows))

    if can_map:
        dimension_index = dimension_indices[0]
        numeric_index = numeric_indices[0]
        fact_row_limit = actual_row_count if small_eligible else provided_rows
        for row in rows[:fact_row_limit]:
            dimension_facts.append(
                {
                    "label": _dimension_label(row[dimension_index]),
                    "value": _finite_number(row[numeric_index]),
                }
            )

        if small_eligible:
            labels = [_dimension_label(row[dimension_index]) for row in rows]
            values = [_finite_number(row[numeric_index]) for row in rows]
            if all(value is not None for value in values):
                finite_values = [float(value) for value in values if value is not None]
                total = math.fsum(finite_values)
                key_facts["sum"] = total
                key_facts["max"] = _unique_extreme(
                    finite_values, labels, find_max=True
                )
                key_facts["min"] = _unique_extreme(
                    finite_values, labels, find_max=False
                )
                # ResultView 不含 ORDER BY 元数据，数值单调不等于数据库声明
                # 了排序；FR-37 的“若结果已排序”必须由显式排序证据满足。
                key_facts["sort_direction"] = None
                derived_values.add(total)
                if key_facts["max"] is not None:
                    derived_values.add(float(key_facts["max"]["value"]))
                if key_facts["min"] is not None:
                    derived_values.add(float(key_facts["min"]["value"]))

    coverage_notice = _coverage_notice(
        coverage,
        truncated=bool(result.truncated),
        mapping_status=mapping_status,
    )

    return ResultSummary(
        columns=col_names,
        row_count=result.row_count,
        total_row_count=result.total_row_count,
        truncated=result.truncated,
        is_empty=result.empty,
        numeric_values=sorted(raw_numeric_values | derived_values),
        sample_rows=sample_rows,
        coverage=coverage,
        primary_dimension=primary_dimension,
        primary_numeric_column=primary_numeric,
        dimension_facts=dimension_facts,
        key_facts=key_facts,
        coverage_notice=coverage_notice,
        mapping_status=mapping_status,
    )
