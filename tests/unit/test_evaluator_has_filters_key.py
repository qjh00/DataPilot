"""DP-092：评分器 has_filters 口径修复测试（T-004 假阴性根因）。

缺陷：_expected_from_case 只按 filters 列表推导 has_filters，忽略黄金用例
显式书写的 has_filters 键（T 系列 8 题全用该键）→ T-004 期望被反向推导成
"不该有过滤条件"，模型正确生成过滤条件反而被判不匹配（假阴性）。
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "evals" / "runners"))

import evaluate_model as em  # noqa: E402
from datapilot.domain.schemas import ModelOutput  # noqa: E402


def _analysis_output(filters: list[dict]) -> ModelOutput:
    return ModelOutput.model_validate(
        {
            "schema_version": "1.0",
            "outcome": "analysis",
            "analysis": {
                "schema_version": "1.0",
                "dataset_id": "ds_orders",
                "measure": {"kind": "field", "field_id": "field_amount", "aggregation": "sum"},
                "dimensions": [{"field_id": "field_channel"}],
                "filters": filters,
                "order_by": [],
            },
        }
    )


def _case(expected: dict) -> dict:
    return {"case_id": "T-x", "outcome": "analysis", "expected": {"outcome": "analysis", **expected}}


def test_explicit_has_filters_true_is_honored():
    exp = em._expected_from_case(_case({"has_filters": True}))
    assert exp["has_filters"] is True


def test_explicit_has_filters_false_is_honored():
    exp = em._expected_from_case(_case({"has_filters": False}))
    assert exp["has_filters"] is False


def test_filters_list_derivation_fallback_unchanged():
    exp = em._expected_from_case(_case({"filters": [{"field_id": "f", "op": "eq"}]}))
    assert exp["has_filters"] is True
    exp2 = em._expected_from_case(_case({"filters": []}))
    assert exp2["has_filters"] is False


def test_t004_shape_model_with_filter_matches():
    """T-004 形态：期望 has_filters=true，模型生成过滤条件 → 必须判匹配。"""
    exp = em._expected_from_case(
        _case(
            {
                "measure_kind": "field",
                "field_id": "field_amount",
                "aggregation": "sum",
                "dimensions": [{"field_id": "field_channel"}],
                "has_filters": True,
            }
        )
    )
    actual = _analysis_output(
        [{"field_id": "field_channel", "op": "eq", "value": "天猫"}]
    )
    result = em._eval(actual, exp)
    assert result["field_checks"]["has_filters"] is True
    assert result["overall_match"] is True


def test_t004_shape_model_missing_filter_fails():
    exp = em._expected_from_case(
        _case({"dimensions": [{"field_id": "field_channel"}], "has_filters": True})
    )
    actual = _analysis_output([])
    result = em._eval(actual, exp)
    assert result["field_checks"]["has_filters"] is False
    assert result["overall_match"] is False


def test_eval_resolves_field_name_refs():
    """DP-092：模型输出字段名（方案 A），评分器解析成 ID 后比对期望。"""
    case = {
        "case_id": "N-001",
        "expected": {
            "outcome": "analysis",
            "measure_kind": "field",
            "field_id": "f-uuid-4",
            "aggregation": "sum",
            "dimensions": ["f-uuid-2"],
        },
        "catalog": {
            "dataset_id": "ds_orders",
            "fields": [
                {"field_id": "f-uuid-2", "name": "channel_code", "type": "category"},
                {"field_id": "f-uuid-4", "name": "amount", "type": "number"},
            ],
            "metrics": [],
        },
    }
    catalog = em._catalog_from_case(case)
    expected = em._expected_from_case(case)
    actual = ModelOutput.model_validate(
        {
            "schema_version": "1.0",
            "outcome": "analysis",
            "analysis": {
                "schema_version": "1.0",
                "dataset_id": "ds_orders",
                "measure": {"kind": "field", "field_id": "amount", "aggregation": "sum"},
                "dimensions": [{"field_id": "channel_code"}],
                "filters": [],
                "order_by": [],
            },
        }
    )
    resolved = __import__(
        "datapilot.domain.schemas.field_reference", fromlist=["resolve_output_refs"]
    ).resolve_output_refs(actual, catalog)
    result = em._eval(resolved, expected)
    assert result["overall_match"] is True
