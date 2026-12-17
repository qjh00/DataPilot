"""DP-006 领域模型：执行目录与查询计划。

ExecutionCatalog 是服务端内部使用的「执行目录」，区别于给模型看的最小目录
（datapilot.domain.catalog.DatasetCatalog）。它把 field_id 映射到分析库的
内部表名、内部列名和推断类型，供 QueryBuilder 编译 SQL、QueryPolicy 做白名单。

所有内部标识符（internal_table_name / internal_name）由程序生成，本模块只消费
并校验格式，不接受模型或用户输入。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

# 内部表名与列名的格式约束，与 infrastructure/analytics/sqlite_catalog 一致
_INTERNAL_TABLE_RE = re.compile(r"^ds_[0-9a-f]{32}$")
_INTERNAL_COLUMN_RE = re.compile(r"^c_\d+$")

# QueryBuilder 视为数值、需要 CAST + 数值守卫的推断类型集合
NUMERIC_TYPES = frozenset({"number", "integer", "real", "numeric", "float"})


class QueryBuildError(ValueError):
    """意图合法但无法编译为查询（如引用未知字段、metric 未展开）。"""


# DP-055：JOIN 相关错误码（与前端动作对齐：NOT_SUPPORTED=边界拒答、NOT_DECLARED=引导声明）
JOIN_NOT_DECLARED = "JOIN_NOT_DECLARED"
JOIN_NOT_SUPPORTED = "JOIN_NOT_SUPPORTED"


class QueryPolicyViolation(ValueError):
    """最终 SQL 未通过 AST 白名单安全校验。"""

    def __init__(self, reason: str, code: str = "POLICY_VIOLATION") -> None:
        super().__init__(reason)
        self.code = code


@dataclass(frozen=True, slots=True)
class ExecutionJoin:
    """一条已声明关联的执行层视图（内部标识符三元组，DP-055）。

    left/right 保持声明方向（决定 ON 字段配对与展示）；编译放置方向由
    QueryBuilder 按"主表链补列"决定。pair_key 无向归一化，方向交换等价。
    """

    relation_id: str
    left_table: str
    left_column: str
    right_table: str
    right_column: str
    join_type: str  # LEFT / INNER（与声明一致）

    def pair_key(self) -> frozenset[tuple[str, str]]:
        return frozenset({
            (self.left_table.lower(), self.left_column.lower()),
            (self.right_table.lower(), self.right_column.lower()),
        })


@dataclass(frozen=True, slots=True)
class ExecutionField:
    field_id: str
    internal_name: str  # c_<n>
    effective_type: str  # number / boolean / date / text（当前生效类型）
    ordinal: int

    @property
    def is_numeric(self) -> bool:
        return self.effective_type in NUMERIC_TYPES


@dataclass(frozen=True, slots=True)
class ExecutionCatalog:
    dataset_id: str
    internal_table_name: str
    fields: tuple[ExecutionField, ...]
    metrics: dict[str, object] = field(default_factory=dict)  # DP-012：metric_id → MetricDefinition

    def __post_init__(self) -> None:
        if not _INTERNAL_TABLE_RE.fullmatch(self.internal_table_name):
            raise QueryBuildError(
                f"非法内部表名: {self.internal_table_name!r}"
            )
        seen: set[str] = set()
        for f in self.fields:
            if not _INTERNAL_COLUMN_RE.fullmatch(f.internal_name):
                raise QueryBuildError(
                    f"非法内部列名: {f.internal_name!r}"
                )
            if f.field_id in seen:
                raise QueryBuildError(f"重复 field_id: {f.field_id!r}")
            seen.add(f.field_id)

    def field(self, field_id: str) -> ExecutionField:
        for f in self.fields:
            if f.field_id == field_id:
                return f
        raise QueryBuildError(f"未知 field_id: {field_id!r}")

    def field_ids(self) -> frozenset[str]:
        return frozenset(f.field_id for f in self.fields)

    def internal_names(self) -> frozenset[str]:
        return frozenset(f.internal_name for f in self.fields)


@dataclass(frozen=True, slots=True)
class OutputColumn:
    name: str  # 结果列别名，如 sum_amount
    source_field_id: str | None
    aggregation: str | None
    data_type: str  # real / integer / text
    semantic: str | None = None  # DP-135：time_period 等受控结果语义
    time_grain: str | None = None  # week / month / quarter


@dataclass(frozen=True, slots=True)
class QueryPlan:
    dataset_id: str
    internal_table_name: str
    data_sql: str
    data_params: tuple
    count_sql: str
    count_params: tuple
    output_columns: tuple[OutputColumn, ...]
    probe_limit: int = 501
    max_rows: int = 500
    joins: tuple[ExecutionJoin, ...] = ()  # DP-055：本次查询使用的声明关联（证据/反译用）
    join_tables: tuple[str, ...] = ()  # DP-057：参与 JOIN 的关联表内部名（授权器白名单用）
