"""DP-007 结果表格产物：截断、0 行状态、同源结果哈希。

把查询工作进程拿到的原始行（data_sql，最多 501 行探测）与精确总数
（count_sql）加工成不可变的 ResultView。
"""
from __future__ import annotations

from collections.abc import Sequence

from datapilot.domain.query.query_plan import OutputColumn
from datapilot.domain.results.result_view import (
    ColumnMeta,
    ResultView,
    compute_result_hash,
)


def build_result_view(
    output_columns: Sequence[OutputColumn],
    rows: Sequence[Sequence],
    total_row_count: int,
    *,
    max_result_rows: int,
    elapsed_ms: int,
    user_limit: int | None = None,
) -> ResultView:
    """加工原始查询结果为 ResultView。

    - ``user_limit``：用户主动指定的返回行数（Top N）。为 None 时用
      ``max_result_rows``（500 行展示上限）。
    - 只保留前 ``effective_max`` 行（探测行不进入 rows 与哈希）；
    - ``truncated``：user_limit 有值时以 ``len(rows) > user_limit`` 为准
      （探测行判定），否则以 ``len(rows) > max_result_rows`` 为准（同样按
      501 探测行判定）。不能用 total_row_count 判定：聚合查询的 count_sql
      数的是「过滤后原始行数」而非结果行数，会导致未截断的聚合结果被误标
      截断（假截断，DEC-20261209-64）；
    - ``result_hash`` 覆盖列元数据 + 保留行 + 总数 + 截断标记。
    """
    effective_max = user_limit if user_limit is not None else max_result_rows
    capped = [list(r) for r in rows][:effective_max]
    if user_limit is not None:
        # 用户指定 limit：探测行（user_limit+1）存在即说明有更多数据
        truncated = len(rows) > user_limit
    else:
        # 系统上限：同样以 501 探测行为准（结果行口径），total 不参与判定
        truncated = len(rows) > max_result_rows
    row_count = len(capped)
    empty = row_count == 0

    columns = tuple(
        ColumnMeta(
            name=col.name,
            data_type=col.data_type,
            semantic=col.semantic,
            time_grain=col.time_grain,
            source_field_id=(
                col.source_field_id if col.semantic == "time_period" else None
            ),
        )
        for col in output_columns
    )
    result_hash = compute_result_hash(columns, capped, total_row_count, truncated)

    return ResultView(
        columns=columns,
        rows=tuple(tuple(r) for r in capped),
        row_count=row_count,
        total_row_count=total_row_count,
        truncated=truncated,
        empty=empty,
        result_hash=result_hash,
        elapsed_ms=elapsed_ms,
    )
