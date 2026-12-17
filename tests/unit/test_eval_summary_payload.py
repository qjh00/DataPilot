"""DP-081 单元测试：评估登记 payload 校验（FR-065 / BR-070 / EX-061）。

TDD 先红后绿：先写「缺 prompt.version → 拒绝并列缺失项」「eval_run_id 幂等合成」等断言。
"""

from __future__ import annotations

import json

import pytest

from datapilot.api.errors import ApiError
from datapilot.api.evaluations import validate_import_payload

_SHA = "60907f6cb1773b05587f8073c85af9d5440e85524c27e9db75c258a79277ad5d"


def _payload() -> dict:
    """接近 evals/baselines/intent/intent_eval_run.json 的合法最小产物。"""
    return {
        "generated_at": "2026-12-08T06:53:53Z",
        "environment": {"model_id": "qwen3.8-flash"},
        "prompt": {
            "prompt_id": "intent.parse_intent",
            "version": "v7",
            "sha256": _SHA,
        },
        "dataset": {
            "test_set": "tests/golden/model_cases.json",
            "total_cases": 25,
        },
        "metrics": {
            "overall_match_rate": 1.0,
            "struct_failure_count": 0,
            "match_count": 25,
            "token_total": 93649,
            "elapsed_total_ms": 172168.4,
        },
        "outcome_breakdown": {
            "analysis": {"total": 10, "match": 10},
            "clarification": {"total": 7, "match": 7},
            "refusal": {"total": 8, "match": 8},
        },
    }


def test_valid_payload_normalized_and_id_synthesized() -> None:
    record = validate_import_payload(_payload())

    # eval_run_id 缺省用 prompt_id@version@generated_at 合成（BR-070）
    assert record["id"] == "intent.parse_intent@v7@2026-12-08T06:53:53+00:00"
    # generated_at 归一化 UTC isoformat(seconds)（字符串比较 = 时间比较）
    assert record["generated_at"] == "2026-12-08T06:53:53+00:00"
    assert record["prompt_id"] == "intent.parse_intent"
    assert record["prompt_version"] == "v7"
    assert record["prompt_hash"] == _SHA
    assert record["model_id"] == "qwen3.8-flash"
    assert record["test_set"] == "tests/golden/model_cases.json"
    assert record["total_cases"] == 25
    assert record["match_count"] == 25
    assert record["struct_failure_count"] == 0
    assert record["overall_match_rate"] == 1.0
    assert record["token_total"] == 93649
    assert record["elapsed_total_ms"] == 172168.4
    breakdown = json.loads(record["outcome_breakdown_json"])
    assert breakdown["refusal"] == {"total": 8, "match": 8}


def test_explicit_eval_run_id_wins() -> None:
    payload = _payload()
    payload["eval_run_id"] = "eval-2026-12-08-001"
    record = validate_import_payload(payload)
    assert record["id"] == "eval-2026-12-08-001"


def test_missing_fields_listed_all_at_once() -> None:
    """EX-061：缺失项一次性列全，不逐个试错。"""
    payload = _payload()
    del payload["prompt"]["version"]
    del payload["dataset"]["test_set"]

    with pytest.raises(ApiError) as exc_info:
        validate_import_payload(payload)
    err = exc_info.value
    assert err.status_code == 400
    assert err.code == "EVAL_IMPORT_INVALID"
    missing = err.details["missing"]
    assert sorted(missing) == ["dataset.test_set", "prompt.version"]
    assert "prompt.version" in err.message


def test_wrong_types_treated_as_invalid() -> None:
    payload = _payload()
    payload["dataset"]["total_cases"] = "25"  # 字符串不是整数
    payload["metrics"]["overall_match_rate"] = "high"  # 不是数值
    del payload["generated_at"]

    with pytest.raises(ApiError) as exc_info:
        validate_import_payload(payload)
    missing = exc_info.value.details["missing"]
    assert sorted(missing) == [
        "dataset.total_cases",
        "generated_at",
        "metrics.overall_match_rate",
    ]


def test_bad_generated_at_rejected() -> None:
    payload = _payload()
    payload["generated_at"] = "not-a-date"
    with pytest.raises(ApiError) as exc_info:
        validate_import_payload(payload)
    assert "generated_at" in exc_info.value.details["missing"]


def test_optional_fields_default_none() -> None:
    payload = _payload()
    del payload["metrics"]["token_total"]
    del payload["metrics"]["elapsed_total_ms"]
    record = validate_import_payload(payload)
    assert record["token_total"] is None
    assert record["elapsed_total_ms"] is None
    assert json.loads(record["outcome_breakdown_json"]) == {
        "analysis": {"total": 10, "match": 10},
        "clarification": {"total": 7, "match": 7},
        "refusal": {"total": 8, "match": 8},
    }
