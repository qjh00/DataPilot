"""evaluate_model 评估工具债测试：current_date 注入、指定提示词版本、独立输出名。

用假客户端（fake client，不打真实模型）与假 Settings（配置对象）隔离，
只验证参数管线与输出路径，不消耗 API 额度。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "evals" / "runners"))

import evaluate_model as em  # noqa: E402


class _FakeUsage:
    prompt_tokens = 1
    completion_tokens = 1
    total_tokens = 2


class _FakeMsg:
    content = json.dumps(
        {
            "schema_version": "1.0",
            "outcome": "refusal",
            "analysis": None,
            "clarification": None,
            "refusal": {
                "schema_version": "1.0",
                "reason_code": "NEED_MORE_INFO",
                "message": "x",
            },
        }
    )


class _FakeChoice:
    message = _FakeMsg()


class _FakeResp:
    choices = [_FakeChoice()]
    usage = _FakeUsage()


class _FakeCompletions:
    def __init__(self, captured: list) -> None:
        self._captured = captured

    def create(self, **kwargs):
        self._captured.append(kwargs)
        return _FakeResp()


class _FakeChat:
    def __init__(self, captured: list) -> None:
        self.completions = _FakeCompletions(captured)


class _FakeClient:
    def __init__(self, captured: list) -> None:
        self.chat = _FakeChat(captured)


class _FakeSettings:
    model_provider = "dashscope"
    model_id = "fake-model"
    model_timeout_seconds = 5
    model_max_output_tokens = 16


def _one_case(tmp_path: Path) -> Path:
    cases = {
        "cases": [
            {
                "case_id": "T-001",
                "category": "明确查询",
                "question": "销售额多少",
                "catalog": {
                    "dataset_id": "ds_x",
                    "fields": [{"field_id": "f1", "name": "a", "type": "number"}],
                    "metrics": [],
                },
                "expected": {"outcome": "refusal"},
            }
        ]
    }
    g = tmp_path / "golden"
    g.mkdir()
    (g / "model_cases.json").write_text(json.dumps(cases), encoding="utf-8")
    return g


@pytest.fixture()
def fake_env(tmp_path, monkeypatch):
    captured: list = []
    monkeypatch.setattr(em, "_build_client", lambda s, batch=False: _FakeClient(captured))
    monkeypatch.setattr(em, "Settings", lambda: _FakeSettings())
    monkeypatch.setattr(em, "GOLDEN_DIR", _one_case(tmp_path))
    monkeypatch.setattr(em, "PROMPTS_DIR", ROOT / "prompts")
    return captured


def test_run_injects_current_date_and_custom_output(fake_env, tmp_path):
    captured = fake_env
    out_dir = tmp_path / "out"
    today = "2026-12-07"

    em.run(current_date=today, output_dir=out_dir, output_name="my_run.json")

    # current_date（当前日期）注入到渲染后的用户提示词
    user_text = captured[0]["messages"][1]["content"]
    assert today in user_text
    # 独立输出名，不覆盖默认基线
    assert (out_dir / "my_run.json").is_file()


def test_run_selects_specific_prompt_version(fake_env, tmp_path):
    captured = fake_env
    out_dir = tmp_path / "out"

    summary = em.run(
        prompt_version="v2",
        current_date="2026-12-07",
        output_dir=out_dir,
        output_name="r.json",
    )

    assert summary["prompt"]["version"] == "v2"
    # v2 无 current_date 占位符，但注入变量不得报错且渲染成功
    assert captured[0]["messages"][1]["content"]
    assert (out_dir / "r.json").is_file()


def test_run_defaults_to_active_version_and_writes_default_name(fake_env, tmp_path):
    captured = fake_env
    out_dir = tmp_path / "out"

    summary = em.run(current_date="2026-12-07", output_dir=out_dir)

    # 默认用 active 版（动态断言，不绑定具体版本号——切指针后仍验证同一行为）
    active = em.PromptRegistry(em.PROMPTS_DIR).get_active("intent.parse_intent")
    assert summary["prompt"]["version"] == active.version
    assert (out_dir / "intent_eval_run.json").is_file()


class _FakeRespWithAnalysis:
    """返回 analysis 结果体的假响应，供 time_range 评分测试用。"""

    def __init__(self, analysis_json: str) -> None:
        self.choices = [type("C", (), {"message": type("M", (), {"content": analysis_json})()})()]
        self.usage = _FakeUsage()


def _analysis_output_json(time_range: dict | None) -> str:
    return json.dumps(
        {
            "schema_version": "1.0",
            "outcome": "analysis",
            "analysis": {
                "schema_version": "1.0",
                "dataset_id": "ds_x",
                "measure": {"kind": "field", "field_id": "f1", "aggregation": "sum"},
                "dimensions": [],
                "time_range": time_range,
                "filters": [],
                "order_by": [],
                "comparison": None,
            },
            "clarification": None,
            "refusal": None,
        }
    )


class _FakeCompletionsFixed:
    def __init__(self, captured: list, content: str) -> None:
        self._captured = captured
        self._resp = _FakeRespWithAnalysis(content)

    def create(self, **kwargs):
        self._captured.append(kwargs)
        return self._resp


class _FakeClientFixed:
    def __init__(self, captured: list, content: str) -> None:
        self.chat = type(
            "Chat", (), {"completions": _FakeCompletionsFixed(captured, content)}
        )()


def _date_case(tmp_path: Path) -> Path:
    cases = {
        "cases": [
            {
                "case_id": "T-002",
                "category": "明确查询",
                "question": "2026年8月的销售额",
                "catalog": {
                    "dataset_id": "ds_x",
                    "fields": [
                        {
                            "field_id": "f1",
                            "name": "a",
                            "type": "number",
                        },
                        {
                            "field_id": "f2",
                            "name": "d",
                            "type": "date",
                            "date_min": "2026-01-01",
                            "date_max": "2026-10-31",
                        },
                    ],
                    "metrics": [],
                },
                "expected": {"outcome": "analysis"},
            }
        ]
    }
    g = tmp_path / "golden_date"
    g.mkdir()
    (g / "model_cases.json").write_text(json.dumps(cases), encoding="utf-8")
    return g


def test_catalog_json_carries_date_min_max(fake_env, tmp_path, monkeypatch):
    """W4：目录 JSON 必须透传 date_min/date_max（对齐生产 gateway 行为）。"""
    captured: list = []
    monkeypatch.setattr(
        em,
        "_build_client",
        lambda s, batch=False: _FakeClientFixed(captured, _analysis_output_json(None)),
    )
    monkeypatch.setattr(em, "GOLDEN_DIR", _date_case(tmp_path))

    em.run(current_date="2026-12-08", output_dir=tmp_path / "out")

    user_text = captured[0]["messages"][1]["content"]
    assert '"date_min": "2026-01-01"' in user_text
    assert '"date_max": "2026-10-31"' in user_text
    # date_min/date_max 只出现在带元数据的日期字段上（全提示词仅一处）
    assert user_text.count('"date_min"') == 1


def test_catalog_json_omits_date_keys_without_metadata(fake_env, tmp_path, monkeypatch):
    captured: list = []
    monkeypatch.setattr(
        em,
        "_build_client",
        lambda s, batch=False: _FakeClientFixed(captured, _analysis_output_json(None)),
    )
    # fake_env 已把 GOLDEN_DIR 指向不含日期元数据的 _one_case 用例集

    em.run(current_date="2026-12-08", output_dir=tmp_path / "out")

    user_text = captured[0]["messages"][1]["content"]
    # 模板正文会提到 date_min 字样，故断言 JSON 键形式（带引号）
    assert '"date_min"' not in user_text
    assert '"date_max"' not in user_text


class TestTimeRangeScoring:
    """W4：time_range 期望做可选细粒度断言（给了才查，缺 key 不查）。"""

    def _actual(self, time_range: dict | None):
        from datapilot.domain.schemas import ModelOutput

        return ModelOutput.model_validate_json(_analysis_output_json(time_range))

    def _expected(self, time_range=...) -> dict:
        exp = {
            "outcome": "analysis",
            "reason_code": None,
            "measure_kind": None,
            "field_id": None,
            "aggregation": None,
            "dimensions": None,
            "has_filters": None,
        }
        if time_range is not ...:
            exp["time_range"] = time_range
        return exp

    def test_matching_absolute_time_range_passes(self):
        tr = {
            "kind": "absolute",
            "field_id": "f2",
            "start": "2026-08-01",
            "end": "2026-08-31",
        }
        result = em._eval(self._actual(tr), self._expected(tr))
        assert result["field_checks"]["time_range"] is True
        assert result["overall_match"] is True

    def test_wrong_start_fails(self):
        actual = self._actual(
            {
                "kind": "absolute",
                "field_id": "f2",
                "start": "2026-07-01",
                "end": "2026-08-31",
            }
        )
        result = em._eval(
            actual,
            self._expected(
                {
                    "kind": "absolute",
                    "field_id": "f2",
                    "start": "2026-08-01",
                    "end": "2026-08-31",
                }
            ),
        )
        assert result["field_checks"]["time_range"] is False
        assert result["overall_match"] is False

    def test_partial_expectation_checks_only_provided_keys(self):
        actual = self._actual(
            {
                "kind": "absolute",
                "field_id": "f2",
                "start": "2026-01-01",
                "end": "2026-12-31",
            }
        )
        result = em._eval(
            actual,
            self._expected(
                {"kind": "absolute", "field_id": "f2", "start": "2026-01-01"}
            ),
        )
        assert result["field_checks"]["time_range"] is True

    def test_missing_actual_time_range_fails(self):
        result = em._eval(
            self._actual(None),
            self._expected(
                {
                    "kind": "absolute",
                    "field_id": "f2",
                    "start": "2026-08-01",
                    "end": "2026-08-31",
                }
            ),
        )
        assert result["field_checks"]["time_range"] is False

    def test_no_expectation_skips_check(self):
        result = em._eval(self._actual(None), self._expected())
        assert "time_range" not in result["field_checks"]
        assert result["overall_match"] is True


class TestDimensionsScoring:
    """W5：dimensions 比对必须兼容字符串列表与对象列表两种期望格式（消除假阴性）。"""

    def _actual(self, dims: list[dict]):
        from datapilot.domain.schemas import ModelOutput

        return ModelOutput.model_validate_json(
            json.dumps(
                {
                    "schema_version": "1.0",
                    "outcome": "analysis",
                    "analysis": {
                        "schema_version": "1.0",
                        "dataset_id": "ds_x",
                        "measure": {
                            "kind": "field",
                            "field_id": "f1",
                            "aggregation": "sum",
                        },
                        "dimensions": dims,
                        "time_range": None,
                        "filters": [],
                        "order_by": [],
                        "comparison": None,
                    },
                    "clarification": None,
                    "refusal": None,
                }
            )
        )

    def _expected(self, dims) -> dict:
        return {
            "outcome": "analysis",
            "reason_code": None,
            "measure_kind": None,
            "field_id": None,
            "aggregation": None,
            "dimensions": dims,
            "has_filters": None,
        }

    def test_string_list_expectation_matches_object_actual(self):
        # S-002/S-005 形态：期望 ["field_channel"]，实际 [{"field_id": "field_channel"}]
        result = em._eval(
            self._actual([{"field_id": "field_channel"}]),
            self._expected(["field_channel"]),
        )
        assert result["field_checks"]["dimensions"] is True
        assert result["overall_match"] is True

    def test_object_list_expectation_still_matches(self):
        result = em._eval(
            self._actual([{"field_id": "field_channel"}]),
            self._expected([{"field_id": "field_channel"}]),
        )
        assert result["field_checks"]["dimensions"] is True

    def test_wrong_dimension_field_fails(self):
        result = em._eval(
            self._actual([{"field_id": "field_channel"}]),
            self._expected(["field_bcat"]),
        )
        assert result["field_checks"]["dimensions"] is False

    def test_multiple_dimensions_order_sensitive(self):
        result = em._eval(
            self._actual([{"field_id": "a"}, {"field_id": "b"}]),
            self._expected(["a", "b"]),
        )
        assert result["field_checks"]["dimensions"] is True
        result2 = em._eval(
            self._actual([{"field_id": "a"}, {"field_id": "b"}]),
            self._expected(["b", "a"]),
        )
        assert result2["field_checks"]["dimensions"] is False


class TestBudgetLedger:
    """REM-EVAL-BUDGET：所有真实请求计数，usage 缺失也保守预占。"""

    def test_reserve_and_settle_uses_actual_usage(self, tmp_path):
        ledger = em.BudgetLedger(tmp_path / "budget.json", max_calls=2, max_tokens=100)

        assert ledger.can_call()
        ledger.reserve("M-001")
        ledger.settle(total_tokens=30, known_usage=True)
        assert ledger.used_calls == 1
        assert ledger.used_tokens == 30
        assert ledger.unknown_usage_calls == 0

        ledger.reserve("M-002")
        ledger.settle(total_tokens=None, known_usage=False)
        assert ledger.used_calls == 2
        assert ledger.used_tokens == 30 + em.UNKNOWN_USAGE_RESERVE_TOKENS
        assert ledger.unknown_usage_calls == 1
        assert not ledger.can_call()

        reloaded = em.BudgetLedger(tmp_path / "budget.json", max_calls=2, max_tokens=100)
        assert reloaded.used_calls == 2
        assert reloaded.used_tokens == 30 + em.UNKNOWN_USAGE_RESERVE_TOKENS

    def test_token_cap_blocks_before_next_call(self, tmp_path):
        ledger = em.BudgetLedger(tmp_path / "budget.json", max_calls=10, max_tokens=100)
        ledger.reserve("M-001")
        ledger.settle(total_tokens=101, known_usage=True)
        assert not ledger.can_call()
        assert ledger.stop_reason == "token_cap"

    def test_invalid_limits_fail_closed(self, tmp_path):
        with pytest.raises(ValueError):
            em.BudgetLedger(tmp_path / "b.json", max_calls=0, max_tokens=100)
        with pytest.raises(ValueError):
            em.BudgetLedger(tmp_path / "b.json", max_calls=1, max_tokens=0)


class TestIncrementalCheckpoint:
    def test_completed_case_is_flushed_before_next(self, tmp_path):
        path = tmp_path / "cases.jsonl"
        writer = em.CaseCheckpoint(path)
        writer.append({"case_id": "M-001", "status": "ok"})
        lines = path.read_text(encoding="utf-8").splitlines()
        assert json.loads(lines[0])["case_id"] == "M-001"
        assert writer.completed_case_ids() == {"M-001"}

    def test_checkpoint_rejects_duplicate_case_in_same_phase(self, tmp_path):
        writer = em.CaseCheckpoint(tmp_path / "cases.jsonl")
        writer.append({"case_id": "M-001", "phase": "initial"})
        with pytest.raises(ValueError, match="duplicate"):
            writer.append({"case_id": "M-001", "phase": "initial"})
        writer.append({"case_id": "M-001", "phase": "recheck"})
        assert len(writer.records) == 2


class TestBudgetedRunLoop:
    def test_call_cap_stops_before_extra_request_and_marks_partial(
        self, fake_env, tmp_path
    ):
        # 同一用例复制成 3 个不同 ID；假客户端不访问网络。
        source = json.loads((em.GOLDEN_DIR / "model_cases.json").read_text(encoding="utf-8"))
        source["cases"] = [
            {**source["cases"][0], "case_id": f"B-{i}"} for i in range(3)
        ]
        em.GOLDEN_DIR = tmp_path / "golden_budget"
        em.GOLDEN_DIR.mkdir()
        (em.GOLDEN_DIR / "model_cases.json").write_text(
            json.dumps(source), encoding="utf-8"
        )
        out_dir = tmp_path / "out"

        summary = em.run(
            prompt_version="v18",
            current_date="2026-12-10",
            output_dir=out_dir,
            max_calls=1,
            max_tokens=600_000,
        )

        assert len(fake_env) == 1
        assert len(summary["per_case"]) == 1
        assert summary["metrics"]["overall_match_rate"] is None
        assert summary["execution"]["complete_selected_cases"] is False
        assert summary["execution"]["stopped_reason"] == "call_cap"
        records = [
            json.loads(line)
            for line in (out_dir / "cases.jsonl").read_text(encoding="utf-8").splitlines()
        ]
        assert len(records) == 1
        assert records[0]["case_id"] == "B-0"
        ledger = json.loads((out_dir / "budget-ledger.json").read_text(encoding="utf-8"))
        assert ledger["used_calls"] == 1


class _AuthError(Exception):
    status_code = 401


class TestUnbudgetedExceptionCompatibility:
    def test_auth_error_does_not_require_budget_and_marks_incomplete(
        self, tmp_path, monkeypatch
    ):
        class _UnauthorizedCompletions:
            def create(self, **kwargs):
                raise _AuthError("secret response body must not be persisted")

        class _Client:
            chat = type("Chat", (), {})()

        _Client.chat.completions = _UnauthorizedCompletions()
        monkeypatch.setattr(em, "_build_client", lambda s, batch=False: _Client())
        monkeypatch.setattr(em, "Settings", lambda: _FakeSettings())
        monkeypatch.setattr(em, "GOLDEN_DIR", _one_case(tmp_path))

        summary = em.run(
            prompt_version="v18",
            current_date="2026-12-10",
            output_dir=tmp_path / "out",
        )

        assert len(summary["per_case"]) == 1
        assert summary["per_case"][0]["status"].startswith("exception:")
        assert summary["metrics"]["overall_match_rate"] == 0
        assert summary["execution"]["complete_selected_cases"] is True
        assert summary["execution"]["stopped_reason"] is None


class TestClarificationQuestionsAnswerable:
    """方案 A（DEC-20261209-72）：澄清问题必须可结构化应答。

    每个问题必须 kind=single_choice 且 option_ids 非空——否则前端无法点选
    应答（UI 缺口：text 型问题提交按钮置灰），计入综合匹配失败。
    """

    @staticmethod
    def _clar_output(questions: list[dict]):
        from datapilot.domain.schemas.model_output import ModelOutput

        return ModelOutput.model_validate(
            {
                "schema_version": "1.0",
                "outcome": "clarification",
                "analysis": None,
                "refusal": None,
                "clarification": {
                    "schema_version": "1.0",
                    "missing": ["metric"],
                    "questions": questions,
                },
            }
        )

    @staticmethod
    def _expected():
        return {
            "outcome": "clarification",
            "reason_code": None,
            "measure_kind": None,
            "field_id": None,
            "aggregation": None,
            "metric_id": None,
            "dimensions": None,
            "has_filters": None,
            "time_range": None,
            "outcome_any": None,
            "dataset_refs_min": None,
            "relation_refs": None,
        }

    def test_all_single_choice_with_options_match(self):
        result = em._eval(
            self._clar_output(
                [
                    {"question_id": "q1", "text": "选指标", "kind": "single_choice",
                     "option_ids": ["f_amount"]},
                    {"question_id": "q2", "text": "选时间", "kind": "single_choice",
                     "option_ids": ["全部数据", "最近7天"]},
                ]
            ),
            self._expected(),
        )
        assert result["field_checks"]["clar_questions_answerable"] is True
        assert result["overall_match"] is True

    def test_text_kind_question_fails(self):
        result = em._eval(
            self._clar_output(
                [{"question_id": "q1", "text": "自由输入", "kind": "text", "option_ids": []}]
            ),
            self._expected(),
        )
        assert result["field_checks"]["clar_questions_answerable"] is False
        assert result["overall_match"] is False

    def test_empty_option_ids_fails(self):
        result = em._eval(
            self._clar_output(
                [{"question_id": "q1", "text": "选指标", "kind": "single_choice", "option_ids": []}]
            ),
            self._expected(),
        )
        assert result["field_checks"]["clar_questions_answerable"] is False
        assert result["overall_match"] is False

    def test_mixed_one_bad_question_fails(self):
        result = em._eval(
            self._clar_output(
                [
                    {"question_id": "q1", "text": "选指标", "kind": "single_choice",
                     "option_ids": ["f_amount"]},
                    {"question_id": "q2", "text": "自由输入", "kind": "text", "option_ids": []},
                ]
            ),
            self._expected(),
        )
        assert result["overall_match"] is False
