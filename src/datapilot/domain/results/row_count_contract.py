"""DP-130：结果行数、答案总数与截断原因的唯一推导规则。

本模块只做确定性计算，不访问数据库，也不接受前端传入的查询形态。
``matched_row_count`` 复用既有 count_sql；答案总数只在能够由当前结果形态
廉价、可靠确定时给出，否则为 None（未知）。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

ROW_COUNT_SEMANTICS_VERSION = 1
TRUNCATION_USER_LIMIT = "USER_LIMIT"
TRUNCATION_SYSTEM_LIMIT = "SYSTEM_LIMIT"

_NEW_FIELDS = (
    "row_count_semantics_version",
    "matched_row_count",
    "answer_total_row_count",
    "answer_total_known",
    "truncation_reason",
)


@dataclass(frozen=True, slots=True)
class RowCountContract:
    matched_row_count: int | None
    answer_total_row_count: int | None
    truncation_reason: str | None

    @property
    def answer_total_known(self) -> bool:
        return self.answer_total_row_count is not None

    def to_dict(self) -> dict[str, Any]:
        return {
            "row_count_semantics_version": ROW_COUNT_SEMANTICS_VERSION,
            "matched_row_count": self.matched_row_count,
            "answer_total_row_count": self.answer_total_row_count,
            "answer_total_known": self.answer_total_known,
            "truncation_reason": self.truncation_reason,
        }


def build_row_count_contract(
    *,
    measure_kind: str | None,
    has_joins: bool,
    raw_total: int | None,
    row_count: int,
    truncated: bool,
    user_limit: int | None,
    max_result_rows: int = 500,
) -> RowCountContract:
    """根据真实 QueryPlan 形态和 Worker 探测结果生成口径。

    - rows 为明细；field/metric 均为聚合。
    - 未截断时，保留行就是完整答案行。
    - 用户 limit 探测到额外行时，答案请求范围就是 N 行。
    - 普通聚合超过系统上限后不执行第二次 GROUP BY COUNT，总数未知。
    - 单表 rows 的 count/data 行基数一致；JOIN rows 不做该假设。
    """
    matched = int(raw_total) if raw_total is not None else None
    is_aggregate = measure_kind in {"field", "metric"}

    if row_count == 0:
        return RowCountContract(matched, 0, None)

    if not truncated:
        return RowCountContract(matched, row_count, None)

    if user_limit is not None:
        return RowCountContract(matched, int(user_limit), TRUNCATION_USER_LIMIT)

    if not is_aggregate and not has_joins:
        # count_sql 与 data_sql 使用同一单表 FROM/WHERE，且 rows 明细无分组。
        return RowCountContract(matched, matched, TRUNCATION_SYSTEM_LIMIT)

    # 聚合分组总数未计算；JOIN 明细的主表去重计数不等于展开后的答案行数。
    return RowCountContract(matched, None, TRUNCATION_SYSTEM_LIMIT)


def empty_legacy_projection() -> dict[str, Any]:
    return {
        "row_count_semantics_version": None,
        "matched_row_count": None,
        "answer_total_row_count": None,
        "answer_total_known": False,
        "truncation_reason": None,
        "user_limit": None,
        "hash_version": None,
    }


def legacy_row_count_fields(
    payload: dict[str, Any] | None,
    *,
    hash_version: int | None = None,
) -> dict[str, Any]:
    """把结果/事件投影为 API 字段；旧记录绝不猜测新总数。"""
    if not payload or payload.get("row_count_semantics_version") != (
        ROW_COUNT_SEMANTICS_VERSION
    ):
        projection = empty_legacy_projection()
        # 混合旧产物可能已经保存 Top N；只补缺失键，不擦除已有值。
        if payload and "user_limit" in payload:
            projection["user_limit"] = payload.get("user_limit")
        return projection
    answer_total = payload.get("answer_total_row_count")
    reason = payload.get("truncation_reason")
    return {
        "row_count_semantics_version": ROW_COUNT_SEMANTICS_VERSION,
        "matched_row_count": payload.get("matched_row_count"),
        "answer_total_row_count": answer_total,
        "answer_total_known": answer_total is not None,
        "truncation_reason": reason,
        "user_limit": payload.get("user_limit"),
        "hash_version": (
            hash_version
            if hash_version is not None
            else payload.get("hash_version")
        ),
    }


def row_count_summary_fields(payload: dict[str, Any] | None) -> dict[str, Any]:
    """供终态事件只保存小元数据，不复制行或列。"""
    if not payload or payload.get("row_count_semantics_version") != (
        ROW_COUNT_SEMANTICS_VERSION
    ):
        return {}
    return {key: payload.get(key) for key in (*_NEW_FIELDS, "user_limit", "hash_version")}
