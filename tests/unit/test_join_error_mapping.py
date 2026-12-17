"""DP-057 单元测试：错误码映射 + builder 归一化（TC-057-09/10）。

TDD 先红后绿，零 API。
"""
from __future__ import annotations

import pytest

from datapilot.domain.query.query_plan import (
    JOIN_NOT_DECLARED,
    JOIN_NOT_SUPPORTED,
    ExecutionCatalog,
    ExecutionField,
    ExecutionJoin,
    QueryBuildError,
    QueryPolicyViolation,
)
from datapilot.domain.schemas import AnalysisIntent, FieldMeasure
from datapilot.domain.schemas.common import SCHEMA_VERSION

T_ORDERS = "ds_" + "a" * 32
T_ITEMS = "ds_" + "b" * 32

CAT_ORDERS = ExecutionCatalog(
    dataset_id="orders",
    internal_table_name=T_ORDERS,
    fields=(
        ExecutionField("order_id", "c_0", "text", 0),
        ExecutionField("amount", "c_1", "real", 1),
    ),
)
CAT_ITEMS = ExecutionCatalog(
    dataset_id="items",
    internal_table_name=T_ITEMS,
    fields=(
        ExecutionField("item_id", "c_0", "text", 0),
        ExecutionField("price", "c_1", "real", 1),
    ),
)
JOIN = ExecutionJoin("rel-1", T_ORDERS, "c_0", T_ITEMS, "c_0", "LEFT")


# ---------- TC-057-09：_classify_failure 按 QueryPolicyViolation.code 分流 ----------


def test_classify_failure_join_codes():
    from datapilot.services.analysis_orchestrator import _classify_failure

    code, _ = _classify_failure(
        QueryPolicyViolation("缺关联", code=JOIN_NOT_DECLARED)
    )
    assert code == "JOIN_NOT_DECLARED"
    code2, _ = _classify_failure(
        QueryPolicyViolation("超能力", code=JOIN_NOT_SUPPORTED)
    )
    assert code2 == "JOIN_NOT_SUPPORTED"
    code3, _ = _classify_failure(QueryPolicyViolation("越权"))
    assert code3 == "READ_ONLY_VIOLATION"  # 默认码不变


# ---------- TC-057-10：builder 归一化（dataset_refs 含主数据集）----------


def _intent(dataset_refs):
    return AnalysisIntent(
        schema_version=SCHEMA_VERSION,
        dataset_id="orders",
        measure=FieldMeasure(kind="field", field_id="price", aggregation="sum"),
        dimensions=[],
        filters=[],
        order_by=[],
        comparison=None,
        dataset_refs=dataset_refs,
        relation_refs=["rel-1"],
    )


def test_dataset_refs_with_primary_normalizes():
    from datapilot.services.query_builder import build_query

    plan = build_query(
        _intent(["orders", "items"]),
        CAT_ORDERS,
        catalogs=[CAT_ORDERS, CAT_ITEMS],
        declared_joins=(JOIN,),
    )
    assert plan.joins == (JOIN,)


def test_dataset_refs_foreign_dataset_rejected():
    from datapilot.services.query_builder import build_query

    with pytest.raises(QueryBuildError):
        build_query(
            _intent(["orders", "nope"]),
            CAT_ORDERS,
            catalogs=[CAT_ORDERS, CAT_ITEMS],
            declared_joins=(JOIN,),
        )
