"""DP-130 / AC32-201~207：行数、截断原因与历史降级契约。"""
from __future__ import annotations

import copy

import pytest

from datapilot.domain.results.row_count_contract import (
    ROW_COUNT_SEMANTICS_VERSION,
    legacy_row_count_fields,
    build_row_count_contract,
)


def _contract(**overrides):
    params = {
        "measure_kind": "field",
        "has_joins": False,
        "raw_total": 60_000,
        "row_count": 6,
        "truncated": False,
        "user_limit": None,
    }
    params.update(overrides)
    return build_row_count_contract(**params)


def test_empty_result_has_known_zero_and_no_truncation() -> None:
    value = _contract(raw_total=0, row_count=0, truncated=False).to_dict()
    assert value == {
        "row_count_semantics_version": 1,
        "matched_row_count": 0,
        "answer_total_row_count": 0,
        "answer_total_known": True,
        "truncation_reason": None,
    }


def test_grouping_below_limit_uses_group_count_not_input_rows() -> None:
    value = _contract(row_count=6).to_dict()
    assert value["matched_row_count"] == 60_000
    assert value["answer_total_row_count"] == 6
    assert value["answer_total_known"] is True
    assert value["truncation_reason"] is None


def test_grouping_over_500_keeps_total_unknown() -> None:
    value = _contract(row_count=500, truncated=True).to_dict()
    assert value["answer_total_row_count"] is None
    assert value["answer_total_known"] is False
    assert value["truncation_reason"] == "SYSTEM_LIMIT"


def test_top3_with_fourth_row_is_user_limit() -> None:
    value = _contract(
        row_count=3, truncated=True, user_limit=3, raw_total=60_000
    ).to_dict()
    assert value["answer_total_row_count"] == 3
    assert value["answer_total_known"] is True
    assert value["truncation_reason"] == "USER_LIMIT"


def test_top3_without_fourth_row_is_complete() -> None:
    value = _contract(row_count=3, truncated=False, user_limit=3).to_dict()
    assert value["answer_total_row_count"] == 3
    assert value["truncation_reason"] is None


def test_top500_uses_user_limit_reason() -> None:
    value = _contract(row_count=500, truncated=True, user_limit=500).to_dict()
    assert value["answer_total_row_count"] == 500
    assert value["truncation_reason"] == "USER_LIMIT"


def test_single_table_detail_system_truncation_can_use_matched_count() -> None:
    value = _contract(
        measure_kind="rows", row_count=500, truncated=True, raw_total=600
    ).to_dict()
    assert value["answer_total_row_count"] == 600
    assert value["answer_total_known"] is True
    assert value["truncation_reason"] == "SYSTEM_LIMIT"


def test_join_detail_system_truncation_does_not_equate_main_table_count() -> None:
    value = _contract(
        measure_kind="rows", has_joins=True, row_count=500,
        truncated=True, raw_total=600,
    ).to_dict()
    assert value["matched_row_count"] == 600
    assert value["answer_total_row_count"] is None
    assert value["truncation_reason"] == "SYSTEM_LIMIT"


def test_metric_measure_is_aggregate_like_field() -> None:
    value = _contract(
        measure_kind="metric", row_count=500, truncated=True, raw_total=60_000
    ).to_dict()
    assert value["answer_total_row_count"] is None
    assert value["truncation_reason"] == "SYSTEM_LIMIT"


def test_scalar_aggregate_is_one_answer_row() -> None:
    value = _contract(measure_kind="metric", row_count=1, raw_total=60_000).to_dict()
    assert value["answer_total_row_count"] == 1
    assert value["matched_row_count"] == 60_000


def test_legacy_projection_does_not_invent_new_semantics() -> None:
    old = {
        "row_count": 500,
        "total_row_count": 60_000,
        "truncated": True,
        "result_hash": "a" * 64,
    }
    projected = legacy_row_count_fields(old)
    assert projected["row_count_semantics_version"] is None
    assert projected["matched_row_count"] is None
    assert projected["answer_total_row_count"] is None
    assert projected["answer_total_known"] is False
    assert projected["truncation_reason"] is None
    assert projected["user_limit"] is None
    # 旧字段和旧哈希必须原样保留。
    assert old["total_row_count"] == 60_000
    assert old["truncated"] is True
    assert old["result_hash"] == "a" * 64


def test_new_result_projection_returns_same_values() -> None:
    metadata = _contract(row_count=6).to_dict()
    result = {"row_count": 6, **metadata}
    assert legacy_row_count_fields(result) == metadata | {
        "user_limit": None,
        "hash_version": None,
    }


def _normalized(**overrides):
    from types import SimpleNamespace

    from datapilot.domain.results.result_view import ColumnMeta, ResultView
    from datapilot.services.analysis_orchestrator import AnalysisOrchestrator

    params = {
        "measure_kind": "field",
        "raw_total": 60_000,
        "row_count": 6,
        "truncated": False,
        "user_limit": None,
        "has_joins": False,
    }
    params.update(overrides)
    rows = tuple((f"v{i}",) for i in range(params["row_count"]))
    result = ResultView(
        columns=(ColumnMeta(name="dim", data_type="text"),),
        rows=rows,
        row_count=len(rows),
        total_row_count=params["raw_total"],
        truncated=params["truncated"],
        empty=not rows,
        result_hash="1" * 64,
        elapsed_ms=7,
    )
    intent = SimpleNamespace(
        measure=SimpleNamespace(kind=params["measure_kind"]),
        limit=params["user_limit"],
    )
    plan = SimpleNamespace(joins=("relation-1",) if params["has_joins"] else ())
    orchestrator = object.__new__(AnalysisOrchestrator)
    return orchestrator._normalize_result(intent, result, plan=plan)


@pytest.mark.parametrize(
    ("case", "overrides", "expected_total", "expected_answer", "expected_reason"),
    [
        ("group-6", {}, 6, 6, None),
        (
            "group-exact-500-not-truncated",
            {"row_count": 500, "truncated": False},
            500,
            500,
            None,
        ),
        (
            "group-501-candidate-system-limit",
            {"row_count": 500, "truncated": True, "raw_total": 501},
            500,
            None,
            "SYSTEM_LIMIT",
        ),
        (
            "group-600-candidate-system-limit",
            {"row_count": 500, "truncated": True, "raw_total": 600},
            500,
            None,
            "SYSTEM_LIMIT",
        ),
        (
            "group-over-500",
            {"row_count": 500, "truncated": True},
            500,
            None,
            "SYSTEM_LIMIT",
        ),
        (
            "metric-over-500",
            {"measure_kind": "metric", "row_count": 500, "truncated": True},
            500,
            None,
            "SYSTEM_LIMIT",
        ),
        (
            "single-detail-501-answer-501",
            {
                "measure_kind": "rows", "raw_total": 501,
                "row_count": 500, "truncated": True,
            },
            501,
            501,
            "SYSTEM_LIMIT",
        ),
        (
            "single-detail-600-answer-600",
            {
                "measure_kind": "rows", "raw_total": 600,
                "row_count": 500, "truncated": True,
            },
            600,
            600,
            "SYSTEM_LIMIT",
        ),
        (
            "join-detail-600-unknown-answer",
            {
                "measure_kind": "rows", "raw_total": 600,
                "row_count": 500, "truncated": True, "has_joins": True,
            },
            600,
            None,
            "SYSTEM_LIMIT",
        ),
        (
            "join-detail-over-500",
            {
                "measure_kind": "rows", "raw_total": 600,
                "row_count": 500, "truncated": True, "has_joins": True,
            },
            600,
            None,
            "SYSTEM_LIMIT",
        ),
        (
            "top3-with-fourth",
            {"row_count": 3, "truncated": True, "user_limit": 3},
            3,
            3,
            "USER_LIMIT",
        ),
        (
            "top3-exact",
            {"row_count": 3, "truncated": False, "user_limit": 3},
            3,
            3,
            None,
        ),
        (
            "top500-with-extra",
            {"row_count": 500, "truncated": True, "user_limit": 500},
            500,
            500,
            "USER_LIMIT",
        ),
    ],
)
def test_orchestrator_normalization_keeps_legacy_fields_and_new_contract(
    case, overrides, expected_total, expected_answer, expected_reason
):
    state, row_count, total, truncated, data = _normalized(**overrides)
    assert state.value == "SUCCEEDED", case
    assert row_count == data["row_count"]
    assert total == expected_total, case
    assert data["total_row_count"] == expected_total
    assert data["answer_total_row_count"] == expected_answer, case
    assert data["answer_total_known"] is (expected_answer is not None)
    assert data["truncation_reason"] == expected_reason
    assert data["row_count_semantics_version"] == 1
    assert data["hash_version"] == 2
    assert len(data["result_hash"]) == 64


def test_orchestrator_empty_aggregate_hides_null_row_and_sets_zero_answer():
    state, row_count, total, truncated, data = _normalized(
        raw_total=0, row_count=1, measure_kind="metric"
    )
    assert state.value == "EMPTY"
    assert row_count == 0 and total == 0 and truncated is False
    assert data["rows"] == []
    assert data["answer_total_row_count"] == 0
    assert data["answer_total_known"] is True
    assert data["matched_row_count"] == 0
    assert data["result_hash"]


def test_v2_hash_stable_and_sensitive_to_new_metadata() -> None:
    from datapilot.domain.results.result_view import compute_result_hash_v2

    columns = [{"name": "channel", "data_type": "text"}]
    rows = [["天猫"]]
    base = {
        "row_count_semantics_version": ROW_COUNT_SEMANTICS_VERSION,
        "matched_row_count": 10,
        "answer_total_row_count": 1,
        "truncation_reason": None,
        "user_limit": None,
        "hash_version": 2,
    }
    h1 = compute_result_hash_v2(columns, rows, 1, False, base)
    h2 = compute_result_hash_v2(columns, copy.deepcopy(rows), 1, False, base)
    changed = copy.deepcopy(base)
    changed["answer_total_row_count"] = 2
    h3 = compute_result_hash_v2(columns, rows, 1, False, changed)
    assert h1 == h2
    assert h3 != h1
    assert len(h1) == 64


def test_legacy_projection_keeps_user_limit_and_null_for_old_result() -> None:
    """QA-04：state/evidence/export 与 result 使用同一 Top N 元数据。"""
    from datapilot.domain.results.row_count_contract import (
        legacy_row_count_fields,
    )

    projected = legacy_row_count_fields(
        {
            "row_count_semantics_version": 1,
            "matched_row_count": 1000,
            "answer_total_row_count": 3,
            "answer_total_known": True,
            "truncation_reason": "USER_LIMIT",
            "user_limit": 3,
            "hash_version": 2,
        }
    )
    assert projected["user_limit"] == 3

    old_projected = legacy_row_count_fields(
        {"total_row_count": 30, "truncated": True}
    )
    assert old_projected["user_limit"] is None

    old_payload_with_saved_limit = legacy_row_count_fields(
        {
            "total_row_count": 30,
            "truncated": True,
            "user_limit": 2,
        }
    )
    assert old_payload_with_saved_limit["user_limit"] == 2
