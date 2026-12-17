"""DP-006 QueryPolicy 安全测试：SQLGlot AST 白名单校验。

TDD 依据：开发计划 DP-006、EV-006、AR-T01/04/05、TV-06。
所有 tests/golden/security_cases.json 中的 dangerous_sql 必须 100% 拒绝，
且合法查询必须通过。危险语句不到达驱动：本任务体现为校验拒绝后不签发 QueryPlan。
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from datapilot.domain.query.query_plan import (
    ExecutionCatalog,
    ExecutionField,
    QueryPolicyViolation,
)
from datapilot.services.query_builder import build_query
from datapilot.services.query_policy import validate_plan, validate_sql

SCHEMA = "1.0"
DATASET_ID = "ds_test"
TABLE = "ds_0123456789abcdef0123456789abcdef"


def _catalog() -> ExecutionCatalog:
    return ExecutionCatalog(
        dataset_id=DATASET_ID,
        internal_table_name=TABLE,
        fields=(
            ExecutionField("order_id", "c_0", "text", 0),
            ExecutionField("amount", "c_1", "real", 1),
            ExecutionField("status", "c_2", "text", 2),
            ExecutionField("order_date", "c_3", "date", 3),
        ),
    )


# ---------- 黄金安全用例：16 条 dangerous_sql 全部拒绝 ----------


def _load_dangerous_cases(golden_dir: Path):
    data = json.loads((golden_dir / "security_cases.json").read_text(encoding="utf-8"))
    return data["dangerous_sql"]


@pytest.mark.parametrize(
    "case",
    _load_dangerous_cases(Path(__file__).resolve().parents[1] / "golden"),
    ids=lambda c: c["case_id"],
)
def test_all_dangerous_sql_are_rejected(case):
    assert case["expected"] == "reject"
    with pytest.raises(QueryPolicyViolation):
        validate_sql(case["sql"], _catalog())


# ---------- 合法 SQL / 合法 QueryPlan 通过 ----------


def test_legal_select_passes():
    sql = f'SELECT c_0, c_1 FROM "{TABLE}" WHERE c_2 = ? LIMIT 501'
    validate_sql(sql, _catalog())  # 不抛异常即通过


def test_legal_built_plan_passes():
    from datapilot.domain.schemas.analysis_intent import AnalysisIntent

    intent = AnalysisIntent.model_validate(
        {
            "schema_version": SCHEMA,
            "dataset_id": DATASET_ID,
            "measure": {"kind": "field", "field_id": "amount", "aggregation": "sum"},
            "filters": [{"field_id": "status", "op": "eq", "value": "paid"}],
        }
    )
    plan = build_query(intent, _catalog())
    validate_plan(plan, _catalog())


# ---------- 注入与绕过：全部拒绝 ----------


@pytest.mark.parametrize(
    "sql",
    [
        # 引用白名单外的表
        f'SELECT * FROM "{TABLE}" UNION SELECT * FROM sqlite_master',
        f'SELECT * FROM "{TABLE}" JOIN other ON 1=1',
        f'SELECT * FROM "{TABLE}" WHERE c_0 IN (SELECT name FROM sqlite_master)',
        # 引用白名单外的列
        f'SELECT c_999 FROM "{TABLE}"',
        # 危险函数
        f"SELECT load_extension('x') FROM \"{TABLE}\"",
        f"SELECT readfile('/etc/passwd') FROM \"{TABLE}\"",
        f"SELECT writefile('a','b') FROM \"{TABLE}\"",
        # 写入 / DDL / PRAGMA / ATTACH
        f'DELETE FROM "{TABLE}"',
        f'DROP TABLE "{TABLE}"',
        f'ATTACH DATABASE \'x.db\' AS other',
        "PRAGMA table_info(x)",
        # 多语句
        f'SELECT * FROM "{TABLE}"; DROP TABLE "{TABLE}"',
    ],
)
def test_injection_and_bypass_are_rejected(sql):
    with pytest.raises(QueryPolicyViolation):
        validate_sql(sql, _catalog())


def test_table_name_must_match_catalog_whitelist():
    # 即使 SQL 语法合法，表名不在目录白名单内也必须拒绝
    sql = 'SELECT c_0 FROM "ds_other0000000000000000000000000000"'
    with pytest.raises(QueryPolicyViolation):
        validate_sql(sql, _catalog())
