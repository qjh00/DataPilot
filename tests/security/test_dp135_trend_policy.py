"""DP-135：自然周期 SQL 的独立 AST 安全负例。"""

from __future__ import annotations

import pytest

from datapilot.domain.query.query_plan import (
    ExecutionCatalog,
    ExecutionField,
    QueryPolicyViolation,
)
from datapilot.domain.schemas.analysis_intent import AnalysisIntent
from datapilot.services.query_builder import build_query
from datapilot.services.query_policy import validate_sql

TABLE = "ds_0123456789abcdef0123456789abcdef"


def _catalog() -> ExecutionCatalog:
    return ExecutionCatalog(
        dataset_id="ds_test",
        internal_table_name=TABLE,
        fields=(
            ExecutionField("order_date", "c_1", "date", 1),
            ExecutionField("amount", "c_4", "real", 4),
        ),
    )


def _select(expression: str) -> str:
    return f'SELECT {expression} AS "period", count(*) FROM "{TABLE}" GROUP BY "period"'


@pytest.mark.parametrize(
    "expression",
    [
        "substr(date(c_1), 1, 7)",
        "substr(date(c_1), 1, 4) || '-Q' || cast(substr(date(c_1), 6, 2) AS INTEGER)",
        "date(date(c_1), 'weekday 0', '-6 days')",
    ],
)
def test_fixed_trend_expressions_pass(expression):
    validate_sql(_select(expression), _catalog())


@pytest.mark.parametrize(
    "expression",
    [
        "substr(date(c_1), 1, 8)",
        "substr(date(c_1), 0, 7)",
        "substr(date(c_1), 6, 3)",
        "substr(date(c_9), 1, 7)",
        "substr(date(c_4), 1, 7)",
        "date(date(c_4), 'weekday 0', '-6 days')",
        "substr(c_1, 1, 7)",
        "strftime('%Y', date(c_1))",
        "date(date(c_1), 'weekday 0', '-6 days', 'extra')",
        "date(date(c_1), 'weekday 1', '-6 days')",
        "date(date(c_1), 'weekday 0', '+6 days')",
        "date(c_1, 'now')",
        "load_extension('evil')",
        "(SELECT c_1 FROM other_table)",
        "case when 1 = 1 then load_extension('evil') else c_4 end",
    ],
)
def test_modified_or_arbitrary_expressions_rejected(expression):
    with pytest.raises(QueryPolicyViolation):
        validate_sql(_select(expression), _catalog())


@pytest.mark.parametrize(
    "suffix",
    [
        "; DROP TABLE ds_0123456789abcdef0123456789abcdef",
        " UNION SELECT c_1, c_4 FROM ds_0123456789abcdef0123456789abcdef",
    ],
)
def test_multiple_statements_and_union_rejected(suffix):
    sql = _select("substr(date(c_1), 1, 7)") + suffix
    with pytest.raises(QueryPolicyViolation):
        validate_sql(sql, _catalog())


def _strict_guard_sql() -> str:
    catalog = _catalog()
    intent = AnalysisIntent.model_validate({
        "dataset_id": "ds_test",
        "measure": {"kind": "field", "field_id": "amount", "aggregation": "sum"},
        "dimensions": [{"field_id": "order_date", "grain": "month"}],
    })
    return build_query(intent, catalog).data_sql


def test_generated_strict_calendar_guard_passes():
    validate_sql(_strict_guard_sql(), _catalog())


@pytest.mark.parametrize(
    "mutate",
    [
        lambda sql: sql.replace(
            "date(ds_0123456789abcdef0123456789abcdef.c_1) = substr"
            "(ds_0123456789abcdef0123456789abcdef.c_1, 1, 10)",
            "substr(ds_0123456789abcdef0123456789abcdef.c_1, 1, 10) = "
            "substr(ds_0123456789abcdef0123456789abcdef.c_1, 1, 10)",
        ),
        lambda sql: sql.replace(
            "date(ds_0123456789abcdef0123456789abcdef.c_1) = substr"
            "(ds_0123456789abcdef0123456789abcdef.c_1, 1, 10)",
            "date(ds_0123456789abcdef0123456789abcdef.c_1) = substr"
            "(ds_0123456789abcdef0123456789abcdef.c_1, 1, 9)",
        ),
    ],
)
def test_strict_date_guard_cannot_be_relaxed_or_shortened(mutate):
    sql = mutate(_strict_guard_sql())
    assert sql != _strict_guard_sql()
    with pytest.raises(QueryPolicyViolation):
        validate_sql(sql, _catalog())


@pytest.mark.parametrize(
    "mutate",
    [
        lambda sql: sql.replace(
            "substr(ds_0123456789abcdef0123456789abcdef.c_1, 1, 10)",
            "substr(ds_0123456789abcdef0123456789abcdef.c_1, 1, 10, 'x')",
        ),
        lambda sql: sql.replace(
            "date(ds_0123456789abcdef0123456789abcdef.c_1) IS NOT NULL",
            "date(ds_0123456789abcdef0123456789abcdef.c_1) IS NULL",
        ),
    ],
)
def test_strict_date_guard_rejects_extra_argument_and_plain_is_null(mutate):
    original = _strict_guard_sql()
    sql = mutate(original)
    assert sql != original
    with pytest.raises(QueryPolicyViolation):
        validate_sql(sql, _catalog())
