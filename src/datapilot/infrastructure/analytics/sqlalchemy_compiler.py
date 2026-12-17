"""DP-006 基础设施：SQLAlchemy → SQLite 方言编译适配。

职责（确定性程序，不接模型/用户输入）：
1. 把 SQLAlchemy 语句编译为 SQLite 方言 SQL 字符串，并把命名绑定参数
   转换为与 `?` 占位符一一对应的位置元组。
2. 提供数值聚合的「数值守卫」表达式片段：排除 'N/A' 等非数值文本，
   避免 SQLite CAST('N/A' AS REAL) → 0.0 污染聚合结果。

标识符（表名、列名）只来自 ExecutionCatalog（程序生成、格式已校验），
因此可安全嵌入 SQL 片段；过滤值一律走绑定参数。
"""
from __future__ import annotations

from typing import Any

from sqlalchemy.dialects import sqlite


def compile_statement(stmt: Any) -> tuple[str, tuple]:
    """编译 SQLAlchemy 语句为 (SQL 字符串, 位置参数元组)。

    参数顺序与 SQL 中 `?` 出现顺序一致（Python dict 保序）。
    严禁 literal_binds，确保值不会被渲染进 SQL 字符串。
    """
    compiled = stmt.compile(
        dialect=sqlite.dialect(),
        compile_kwargs={"literal_binds": False},
    )
    sql = str(compiled)
    params = tuple(compiled.params.values())
    return sql, params


def _numeric_cast_expr(col_quoted: str) -> str:
    """数值守卫 + CAST：只对「长得像数字」的值转 REAL，否则返回 NULL（聚合忽略）。

    复刻独立计算器 tests/oracle/independent_calculator.py 的数值判断：
    只含数字 / 小数点 / 正负号，且至少一个数字，且至多一个小数点。
    SQLite GLOB 是大小写敏感的通配匹配，`*` 匹配任意序列。
    """
    trimmed = f"trim({col_quoted})"
    return (
        f"CASE WHEN {trimmed} NOT GLOB '*[^0-9.+-]*' "
        f"AND {trimmed} GLOB '*[0-9]*' "
        f"AND {trimmed} NOT GLOB '*.*.*' "
        f"THEN CAST({col_quoted} AS REAL) END"
    )


def aggregate_expression(aggregation: str, col_name: str, is_numeric: bool) -> str:
    """返回聚合 SQL 片段（不含别名）。

    aggregation: sum / avg / count / count_distinct / min / max
    """
    col_quoted = f'"{col_name}"'
    if aggregation == "count":
        return f"COUNT({col_quoted})"
    if aggregation == "count_distinct":
        return f"COUNT(DISTINCT {col_quoted})"
    inner = _numeric_cast_expr(col_name) if is_numeric else col_quoted
    if aggregation in ("sum", "avg", "min", "max"):
        return f"{aggregation.upper()}({inner})"
    raise ValueError(f"不支持的聚合: {aggregation!r}")


def aggregate_expression_qualified(
    aggregation: str, table_name: str, col_name: str, is_numeric: bool
) -> str:
    """DP-055 联合查询：带表限定的聚合表达式（防跨表列歧义）。

    count 的主表去重口径由 QueryBuilder 特殊编译（COUNT DISTINCT rowid），
    此处的 count 仅作为未走去重路径时的兜底。
    """
    col_quoted = f'"{table_name}"."{col_name}"'
    if aggregation == "count":
        return f"COUNT({col_quoted})"
    if aggregation == "count_distinct":
        return f"COUNT(DISTINCT {col_quoted})"
    inner = _numeric_cast_expr(col_quoted) if is_numeric else col_quoted
    if aggregation in ("sum", "avg", "min", "max"):
        return f"{aggregation.upper()}({inner})"
    raise ValueError(f"不支持的聚合: {aggregation!r}")


def detail_columns_expression(internal_names: list[str]) -> str:
    """明细查询（rows measure）的列选择片段：全部内部列。"""
    return ", ".join(f'"{name}"' for name in internal_names)
