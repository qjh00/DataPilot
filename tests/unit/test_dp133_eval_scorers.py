"""DP-133 offline scorer regressions: no model calls or runtime services."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "evals" / "runners"))

import dp133_deepening as dp  # noqa: E402


def _multiturn_inputs(history_ids: list[str], executed_ids: list[str]):
    case = {"turns": [{"question": "q1"}, {"question": "q2"}], "assertions": {}}
    target = {"run": {"state": "SUCCEEDED"}, "evidence": {"intent": {}, "context": {"session": "s"}}}
    history = {
        "total": len(history_ids),
        "items": [{"run": {"run_id": run_id}} for run_id in history_ids],
    }
    turns = [{"run_id": run_id} for run_id in executed_ids]
    return case, target, history, turns


def test_multiturn_history_is_compared_in_chronological_order():
    # API history is newest-first; execution order is oldest-first.
    case, target, history, turns = _multiturn_inputs(["run-2", "run-1"], ["run-1", "run-2"])
    verdict = dp.evaluate_multiturn_assertions(case, target, history, executed_turns=turns)
    assert verdict["checks"]["history_run_ids"] is True
    assert verdict["actual"]["history_run_ids"] == ["run-1", "run-2"]
    assert verdict["actual"]["expected_run_ids"] == ["run-1", "run-2"]


def test_multiturn_history_rejects_wrong_order_and_missing_ids():
    case, target, history, turns = _multiturn_inputs(["run-1", "run-2"], ["run-1", "run-2"])
    wrong_order = dp.evaluate_multiturn_assertions(case, target, history, executed_turns=turns)
    assert wrong_order["checks"]["history_run_ids"] is False

    history["items"][1]["run"]["run_id"] = None
    missing = dp.evaluate_multiturn_assertions(case, target, history, executed_turns=turns)
    assert missing["checks"]["history_run_ids"] is False


def test_multiturn_rescore_failure_does_not_reuse_stale_verdict():
    stale = {"passed": True, "checks": {"history_run_ids": True}}
    row = {
        "case_id": "missing-case", "repetition": 1,
        "turns": [{"run_id": "r1"}, {"run_id": "r2"}],
        "history": {"total": 2, "items": []},
        "verdict": stale,
    }
    with pytest.raises(RuntimeError, match="refusing to reuse stale verdict"):
        dp.rescore_multiturn_rows([row], {})
    assert row["verdict"] is stale


def test_trend_wrong_relative_value_fails_even_when_query_succeeds():
    case = {
        "measure_source": "商品净销售额", "grain": "month",
        "relative_range": {"value": 30, "unit": "day"},
        "expected_basic": {"outcome": "analysis", "aggregation": "sum", "has_filters": False},
    }
    intent = {
        "measure": {"source_name": "商品净销售额", "aggregation": "sum"},
        "dimensions": [], "filters": [],
        "time_range": {"source_name": "交易日期", "kind": "relative", "value": 7, "unit": "day"},
    }
    verdict = dp.evaluate_trend_result(case, intent, None, [], {"state": "SUCCEEDED"})
    assert verdict["outcome_pass"] is True
    assert verdict["time_range_shape_pass"] is False
    assert verdict["basic_intent_pass"] is False


def _explanation_executed():
    return {
        "run": {"state": "SUCCEEDED", "row_count": 1, "total_row_count": 1, "truncated": False},
        "result": {
            "columns": [
                {"name": "商品净销售额", "data_type": "real"},
                {"name": "订单数量", "data_type": "integer"},
            ],
            "rows": [[100.0, 7]],
        },
        "evidence": {"intent": {"measure": {"source_name": "商品净销售额"}, "filters": [], "dimensions": []}},
    }


def test_explanation_citation_cannot_borrow_value_from_another_numeric_column():
    payload = {
        "status": "ready",
        "explanation": {
            "summary": "商品净销售额为100。", "observations": [],
            "numeric_citations": [{"source": "订单数量", "value": 100}],
        },
    }
    verdict = dp.evaluate_explanation_facts(_explanation_executed(), payload, 200)
    assert verdict["numeric_citation_binding_pass"] is False
    assert verdict["rule_violations"]["invalid_numeric_citations"]
    assert verdict["fully_supported_auto"] is False


def test_explanation_unsupported_channel_blocks_full_support():
    payload = {
        "status": "ready",
        "explanation": {
            "summary": "天猫商品净销售额为100。", "observations": [],
            "numeric_citations": [{"source": "商品净销售额", "value": 100}],
        },
    }
    verdict = dp.evaluate_explanation_facts(_explanation_executed(), payload, 200)
    assert any(c["token"] == "天猫" for c in verdict["filter_claims"])
    assert verdict["unresolved_claim_count"] >= 1
    assert verdict["fully_supported_auto"] is False


def test_explanation_negated_no_truncation_is_not_a_false_positive():
    executed = _explanation_executed()
    payload = {
        "status": "ready",
        "explanation": {
            "summary": "商品净销售额为100，结果未截断。", "observations": [],
            "numeric_citations": [{"source": "商品净销售额", "value": 100}],
        },
    }
    verdict = dp.evaluate_explanation_facts(executed, payload, 200)
    assert verdict["truncation_claims"] == []
    assert verdict["fully_supported_auto"] is True


def test_unknown_usage_fails_budget_closed(tmp_path, monkeypatch):
    monkeypatch.setattr(dp, "OUT_DIR", tmp_path)
    (tmp_path / "trend_raw.jsonl").write_text(
        json.dumps({"usage": {"calls": [{"stage": "intent", "total_tokens": None}]}}) + "\n",
        encoding="utf-8",
    )
    ledger = dp.token_ledger()
    assert ledger["unknown_usage_call_count"] == 1
    assert ledger["hard_limit_certified"] is False
    with pytest.raises(RuntimeError, match="budget stop"):
        dp.ensure_budget_for_new_call()


def test_usage_from_none_is_unknown_not_zero():
    class Response:
        usage = None

    usage = dp.usage_from_response(Response())
    assert usage["total_tokens"] is None
    assert usage["usage_unknown"] is True


def test_explicit_null_aggregate_without_call_count_is_unknown(tmp_path, monkeypatch):
    monkeypatch.setattr(dp, "OUT_DIR", tmp_path)
    (tmp_path / "full47_raw.jsonl").write_text(
        json.dumps({"usage": {"total_tokens": None}}) + "\n", encoding="utf-8"
    )
    ledger = dp.token_ledger()
    assert ledger["unknown_usage_call_count"] == 1
    assert ledger["hard_limit_certified"] is False
    with pytest.raises(RuntimeError, match="budget stop"):
        dp.ensure_budget_for_new_call()


def test_multiturn_nested_null_is_unknown_but_top_level_is_not_double_counted(tmp_path, monkeypatch):
    monkeypatch.setattr(dp, "OUT_DIR", tmp_path)
    record = {
        "usage": {"total_tokens": 100, "model_call_count": 1},
        "turns": [{"run": {"usage": {"calls": [{"total_tokens": None}]}}}],
    }
    (tmp_path / "multiturn_raw.jsonl").write_text(json.dumps(record) + "\n", encoding="utf-8")
    ledger = dp.token_ledger()
    assert ledger["known_total_tokens"] == 100
    assert ledger["unknown_usage_call_count"] == 1


def test_missing_history_with_stale_verdict_fails_closed():
    row = {
        "case_id": "HTTP-T001", "repetition": 1,
        "turns": [{"run_id": "r1"}, {"run_id": "r2"}],
        "verdict": {"passed": True},
    }
    with pytest.raises(RuntimeError, match="missing turns/history"):
        dp.rescore_multiturn_rows([row], {})


def test_missing_history_without_verdict_remains_an_evaluator_incident():
    row = {"case_id": "HTTP-T001", "repetition": 1, "status": "execution_error"}
    assert dp.rescore_multiturn_rows([row], {}) == [row]
    assert "verdict" not in row


@pytest.mark.parametrize("usage", [{}, None, {"total_tokens": None, "calls": []}])
def test_empty_or_null_usage_shapes_fail_budget_closed(tmp_path, monkeypatch, usage):
    monkeypatch.setattr(dp, "OUT_DIR", tmp_path)
    record = {"status": "exception:APITimeoutError", "usage": usage}
    (tmp_path / "full47_raw.jsonl").write_text(json.dumps(record) + "\n", encoding="utf-8")
    ledger = dp.token_ledger()
    assert ledger["unknown_usage_call_count"] == 1
    assert ledger["hard_limit_certified"] is False
    with pytest.raises(RuntimeError, match="budget stop"):
        dp.ensure_budget_for_new_call()


def test_top_level_total_and_call_details_are_not_added_twice(tmp_path, monkeypatch):
    monkeypatch.setattr(dp, "OUT_DIR", tmp_path)
    usage = {
        "total_tokens": 100,
        "model_call_count": 2,
        "calls": [{"total_tokens": 60}, {"total_tokens": 40}],
    }
    (tmp_path / "trend_raw.jsonl").write_text(json.dumps({"usage": usage}) + "\n", encoding="utf-8")
    ledger = dp.token_ledger()
    assert ledger["known_total_tokens"] == 100
    assert ledger["unknown_usage_call_count"] == 0
    assert ledger["hard_limit_certified"] is True


def test_empty_call_list_with_known_aggregate_uses_aggregate(tmp_path, monkeypatch):
    monkeypatch.setattr(dp, "OUT_DIR", tmp_path)
    record = {"usage": {"total_tokens": 120, "calls": []}}
    (tmp_path / "multiturn_raw.jsonl").write_text(json.dumps(record) + "\n", encoding="utf-8")
    ledger = dp.token_ledger()
    assert ledger["known_total_tokens"] == 120
    assert ledger["unknown_usage_call_count"] == 0


def test_nested_null_usage_is_unknown_even_when_top_level_has_total(tmp_path, monkeypatch):
    monkeypatch.setattr(dp, "OUT_DIR", tmp_path)
    record = {"usage": {"total_tokens": 100}, "run": {"usage": None}}
    (tmp_path / "trend_raw.jsonl").write_text(json.dumps(record) + "\n", encoding="utf-8")
    ledger = dp.token_ledger()
    assert ledger["known_total_tokens"] == 100
    assert ledger["unknown_usage_call_count"] == 1


def test_partial_prompt_completion_without_total_is_unknown(tmp_path, monkeypatch):
    monkeypatch.setattr(dp, "OUT_DIR", tmp_path)
    usage = {"prompt_tokens": 60, "completion_tokens": 40}
    (tmp_path / "full47_raw.jsonl").write_text(json.dumps({"usage": usage}) + "\n", encoding="utf-8")
    ledger = dp.token_ledger()
    assert ledger["known_total_tokens"] == 0
    assert ledger["unknown_usage_call_count"] == 1


def test_recovered_incident_null_tokens_with_calls_is_unknown(tmp_path, monkeypatch):
    monkeypatch.setattr(dp, "OUT_DIR", tmp_path)
    incident = {"recovered_model_calls": 6, "recovered_total_tokens": None}
    (tmp_path / "evaluator_incidents.jsonl").write_text(json.dumps(incident) + "\n", encoding="utf-8")
    ledger = dp.token_ledger()
    assert ledger["unknown_usage_call_count"] == 1
    assert ledger["hard_limit_certified"] is False


def test_empty_primary_and_duplicate_run_containers_are_counted_once(tmp_path, monkeypatch):
    monkeypatch.setattr(dp, "OUT_DIR", tmp_path)
    run_usage = {"total_tokens": 100}
    record = {
        "usage": {},
        "run": {"usage": run_usage},
        "executed": {"run": {"usage": run_usage}},
    }
    (tmp_path / "trend_raw.jsonl").write_text(json.dumps(record) + "\n", encoding="utf-8")
    ledger = dp.token_ledger()
    assert ledger["known_total_tokens"] == 100
    assert ledger["unknown_usage_call_count"] == 0


def test_gateway_none_usage_zero_reaches_ledger_as_unknown(tmp_path, monkeypatch):
    from datapilot.infrastructure.model.openai_compatible_gateway import OpenAICompatibleGateway

    monkeypatch.setattr(dp, "OUT_DIR", tmp_path)

    class Response:
        usage = None

    extracted = OpenAICompatibleGateway._extract_usage(Response())
    assert extracted["total_tokens"] == 0  # historical production behavior
    run = {"events": [{"event_type": "model.call", "payload": {**extracted, "error_code": None}}]}
    compact_usage = dp.usage_from_run(run)
    (tmp_path / "trend_raw.jsonl").write_text(
        json.dumps({"usage": compact_usage}) + "\n", encoding="utf-8"
    )
    ledger = dp.token_ledger()
    assert ledger["unknown_usage_call_count"] == 1
    assert ledger["hard_limit_certified"] is False


def test_unrecovered_zero_usage_exception_without_run_is_unknown(tmp_path, monkeypatch):
    monkeypatch.setattr(dp, "OUT_DIR", tmp_path)
    record = {
        "status": "execution_error:OperationalError", "case_id": "HTTP-T999",
        "repetition": 1, "turns": [], "usage": {"total_tokens": 0},
    }
    (tmp_path / "multiturn_raw.jsonl").write_text(json.dumps(record) + "\n", encoding="utf-8")
    ledger = dp.token_ledger()
    assert ledger["unknown_usage_call_count"] == 1


def test_recovered_zero_usage_exception_is_not_counted_twice_or_unknown(tmp_path, monkeypatch):
    monkeypatch.setattr(dp, "OUT_DIR", tmp_path)
    record = {
        "status": "execution_error:OperationalError", "case_id": "HTTP-T001",
        "repetition": 1, "turns": [], "usage": {"total_tokens": 0},
    }
    incident = {
        "affected_records": ["HTTP-T001"], "recovered_model_calls": 1,
        "recovered_total_tokens": 123,
    }
    (tmp_path / "multiturn_raw.jsonl").write_text(json.dumps(record) + "\n", encoding="utf-8")
    (tmp_path / "evaluator_incidents.jsonl").write_text(json.dumps(incident) + "\n", encoding="utf-8")
    (tmp_path / "recovered_exception_identities.json").write_text(json.dumps({
        "items": [{"case_id": "HTTP-T001", "record_sha256": dp.record_identity(record)}]
    }), encoding="utf-8")
    ledger = dp.token_ledger()
    assert ledger["known_total_tokens"] == 123
    assert ledger["unknown_usage_call_count"] == 0


def test_aggregate_usage_keeps_unknown_total_null():
    aggregate = dp.aggregate_usage([
        {"total_tokens": 10, "model_call_count": 1, "calls": [{"total_tokens": 10}]},
        {"total_tokens": None, "model_call_count": 1, "calls": [{"total_tokens": None}]},
    ])
    assert aggregate["total_tokens"] is None
    assert len(aggregate["calls"]) == 2


def test_later_turn_wait_exception_is_unknown_even_with_prior_turn(tmp_path, monkeypatch):
    monkeypatch.setattr(dp, "OUT_DIR", tmp_path)
    record = {
        "status": "execution_error:TimeoutError", "case_id": "HTTP-T001", "repetition": 1,
        "turns": [{"run": {"usage": {"total_tokens": 8000, "calls": [{"total_tokens": 8000}]}}}],
        "usage": {"total_tokens": 8000, "calls": [{"total_tokens": 8000}]},
    }
    (tmp_path / "multiturn_raw.jsonl").write_text(json.dumps(record) + "\n", encoding="utf-8")
    ledger = dp.token_ledger()
    assert ledger["known_total_tokens"] == 8000
    assert any("unrecovered execution exception" in u["reason"] for u in ledger["unknown_usage_calls"])


def test_recovery_hash_does_not_cover_same_case_new_exception(tmp_path, monkeypatch):
    monkeypatch.setattr(dp, "OUT_DIR", tmp_path)
    original = {
        "status": "execution_error:OperationalError", "case_id": "HTTP-T001",
        "repetition": 1, "turns": [], "usage": {"total_tokens": 0},
    }
    different = {**original, "error": "later unrelated exception"}
    (tmp_path / "multiturn_raw.jsonl").write_text(
        json.dumps(original) + "\n" + json.dumps(different) + "\n", encoding="utf-8"
    )
    (tmp_path / "recovered_exception_identities.json").write_text(json.dumps({
        "items": [{"case_id": "HTTP-T001", "record_sha256": dp.record_identity(original)}]
    }), encoding="utf-8")
    (tmp_path / "evaluator_incidents.jsonl").write_text(json.dumps({
        "affected_records": ["HTTP-T001"], "recovered_model_calls": 1, "recovered_total_tokens": 123
    }) + "\n", encoding="utf-8")
    ledger = dp.token_ledger()
    assert ledger["known_total_tokens"] == 123
    assert ledger["unknown_usage_call_count"] == 1


def test_successful_zero_without_call_detail_is_unknown(tmp_path, monkeypatch):
    monkeypatch.setattr(dp, "OUT_DIR", tmp_path)
    record = {"status": "ok", "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}}
    (tmp_path / "full47_raw.jsonl").write_text(json.dumps(record) + "\n", encoding="utf-8")
    ledger = dp.token_ledger()
    assert ledger["known_total_tokens"] == 0
    assert ledger["unknown_usage_call_count"] == 1


def test_recovered_original_six_hashes_match_real_records():
    path = dp.OUT_DIR / "recovered_exception_identities.json"
    items = json.loads(path.read_text(encoding="utf-8"))["items"]
    rows = dp.read_jsonl(dp.OUT_DIR / "multiturn_raw.jsonl")
    assert len(items) == 6
    for item in items:
        record = rows[item["line"] - 1]
        assert dp.record_identity(record) == item["record_sha256"]
        assert record["case_id"] == item["case_id"]


def test_successful_nested_run_with_dropped_model_events_is_unknown(tmp_path, monkeypatch):
    monkeypatch.setattr(dp, "OUT_DIR", tmp_path)
    record = {
        "usage": {"total_tokens": 0, "model_call_count": 0, "calls": []},
        "turns": [{"run": {"state": "SUCCEEDED", "usage": {"total_tokens": 0, "calls": []}}}],
        "verdict": {"passed": True},
    }
    (tmp_path / "multiturn_raw.jsonl").write_text(json.dumps(record) + "\n", encoding="utf-8")
    ledger = dp.token_ledger()
    assert ledger["unknown_usage_call_count"] >= 1
    assert ledger["hard_limit_certified"] is False


def test_explanation_http_200_without_explanation_event_is_unknown(tmp_path, monkeypatch):
    monkeypatch.setattr(dp, "OUT_DIR", tmp_path)
    record = {
        "scenario_id": "EX-X",
        "verdict": {"http_status": 200, "ready": True},
        "usage": {"total_tokens": 100, "calls": [{"stage": "intent", "total_tokens": 100}]},
    }
    (tmp_path / "explanation_raw.jsonl").write_text(json.dumps(record) + "\n", encoding="utf-8")
    ledger = dp.token_ledger()
    assert any("explanation HTTP 200" in u["reason"] for u in ledger["unknown_usage_calls"])
    assert ledger["known_total_tokens"] == 100


def test_option_mapping_exception_with_zero_usage_is_not_pre_submit_exempt(tmp_path, monkeypatch):
    monkeypatch.setattr(dp, "OUT_DIR", tmp_path)
    record = {
        "status": "execution_error:RuntimeError",
        "error": "no defensible clarification option match for question q3",
        "turns": [{"run": {"state": "PENDING_CLARIFICATION"}}],
        "usage": {"total_tokens": 0, "calls": []},
    }
    (tmp_path / "multiturn_raw.jsonl").write_text(json.dumps(record) + "\n", encoding="utf-8")
    ledger = dp.token_ledger()
    assert any("unrecovered execution exception" in u["reason"] for u in ledger["unknown_usage_calls"])


def test_option_mapping_exception_with_positive_usage_keeps_completed_turn(tmp_path, monkeypatch):
    monkeypatch.setattr(dp, "OUT_DIR", tmp_path)
    record = {
        "status": "execution_error:RuntimeError",
        "error": "no defensible clarification option match for question q3",
        "turns": [{"run": {"state": "PENDING_CLARIFICATION"}}],
        "usage": {"total_tokens": 9501, "calls": [{"stage": "intent", "total_tokens": 9501}]},
    }
    (tmp_path / "multiturn_raw.jsonl").write_text(json.dumps(record) + "\n", encoding="utf-8")
    ledger = dp.token_ledger()
    assert ledger["known_total_tokens"] == 9501
    assert ledger["unknown_usage_call_count"] == 0


def test_repeat_merge_keeps_raw_failures_and_reports_missing_repetition(tmp_path, monkeypatch):
    original = tmp_path / "evals" / "reports" / "dp133_eval_deepening_20261213"
    repeat = tmp_path / "repeat"
    original.mkdir(parents=True)
    repeat.mkdir()
    monkeypatch.setattr(dp, "ROOT", tmp_path)
    monkeypatch.setattr(dp, "OUT_DIR", repeat)
    monkeypatch.setattr(dp, "EXPLANATION_SCENARIOS", [{"id": "EX-T", "category": "test"}])

    def row(repetition, state="EMPTY", **extra):
        return {
            "record_type": "explanation_run", "scenario_id": "EX-T", "repetition": repetition,
            "run_id": f"run-{repetition}-{state}", "usage": {"total_tokens": 100, "calls": [{"stage": "intent", "total_tokens": 100}]},
            "executed": {"run": {"state": state, "events": []}, "timing": {}},
            "verdict": {"control_only": True, "ready": False, "http_status": 409},
            **extra,
        }

    (original / "explanation_raw.jsonl").write_text(json.dumps(row(1)) + "\n", encoding="utf-8")
    (repeat / "explanation_raw.jsonl").write_text(
        json.dumps(row(2, "FAILED")) + "\n"
        + json.dumps({"record_type": "explanation_run", "scenario_id": "EX-T", "repetition": 2, "status": "execution_error:TimeoutError", "usage": {}}) + "\n",  # noqa: E501
        encoding="utf-8",
    )
    summary = dp.finalize_explanation_repeat()
    scenario = summary["scenarios"][0]
    assert summary["raw_attempt_records"] == 3
    assert summary["selected_execution_records"] == 2
    assert scenario["valid_execution_repetitions"] == 2
    assert scenario["missing_repetitions"] == [3]
    assert scenario["runs"][1]["state"] == "FAILED"
    combined = [json.loads(line) for line in (repeat / "explanation_repeat_combined.jsonl").read_text(encoding="utf-8").splitlines()]
    assert len(combined) == 2 and combined[0]["source_batch"] == "r1_original"


def test_repeat_summary_includes_recovered_call_and_manual_filter_status(tmp_path, monkeypatch):
    original = tmp_path / "evals" / "reports" / "dp133_eval_deepening_20261213"
    repeat = tmp_path / "repeat"
    original.mkdir(parents=True)
    repeat.mkdir()
    monkeypatch.setattr(dp, "ROOT", tmp_path)
    monkeypatch.setattr(dp, "OUT_DIR", repeat)
    monkeypatch.setattr(dp, "EXPLANATION_SCENARIOS", [{"id": "EX-EMPTY", "category": "control"}])
    row = {
        "record_type": "explanation_run", "scenario_id": "EX-EMPTY", "repetition": 1,
        "run_id": "recovered-run", "usage": {"total_tokens": 100, "calls": [{"stage": "intent", "total_tokens": 100}]},
        "executed": {"run": {"state": "SUCCEEDED", "events": []}, "timing": {}},
        "verdict": {"control_only": True, "ready": False, "http_status": 409},
    }
    (original / "explanation_raw.jsonl").write_text(json.dumps(row) + "\n", encoding="utf-8")
    (original / "recovered_explanation_evidence.json").write_text(json.dumps({
        "scenario_id": "EX-EMPTY", "run_id": "recovered-run",
        "events": [{"stage": "explanation", "error_code": "MODEL_UNAVAILABLE"}],
    }), encoding="utf-8")
    (repeat / "explanation_manual_review.json").write_text(json.dumps({"items": [{
        "scenario_id": "EX-EMPTY", "repetition": 1, "manual_verdict": "incomplete_not_false",
        "numbers_supported": True, "time_claims_supported": True,
        "filters_supported": "incomplete_not_false", "dimensions_supported": True,
        "truncation_supported": True, "note": "missing disclosure is not a false claim",
    }]}), encoding="utf-8")
    summary = dp.finalize_explanation_repeat()
    assert summary["recovered_explanation_model_calls"] == 1
    assert summary["all_evidence_explanation_model_calls"] == 1
    check = summary["scenarios"][0]["claim_checks"][0]
    assert check["manual_claim_check"]["filters_supported"] == "incomplete_not_false"
    assert check["claim_check"]["filters"] == "not_checkable"  # automatic value retained separately
