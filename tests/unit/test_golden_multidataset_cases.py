"""DP-058b：黄金集跨数据集用例与评估器契约的离线校验（零 API）。

覆盖：39 条用例全部可渲染 v9 模板（含 {{relations}} 变量契约）、
多数据集目录合并口径（字段带 dataset_id 标注、单数据集格式不变）、
_eval 的跨数据集断言（dataset_refs_min 超集、relation_refs 精确、outcome_any）。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "evals" / "runners"))
sys.path.insert(0, str(ROOT / "src"))

import evaluate_model  # noqa: E402
from datapilot.domain.schemas import (  # noqa: E402
    AbsoluteTimeRange,
    AnalysisIntent,
    ClarificationQuestion,
    ClarificationRequest,
    FieldMeasure,
    FieldRef,
    ModelOutput,
    RefusalRequest,
    RowsMeasure,
)
from datapilot.domain.schemas.common import SCHEMA_VERSION  # noqa: E402
from datapilot.services.prompt_registry import PromptRegistry  # noqa: E402

CASES = json.loads(
    (ROOT / "tests" / "golden" / "model_cases.json").read_text(encoding="utf-8")
)["cases"]


def test_all_cases_render_with_v9_template():
    """47 条用例（存量 30 + 跨数据集 6 + FR-025 推荐问题 3 + FR-066 多轮 8）
    全部能渲染 v9 模板，无缺变量；多轮用例的 context 正常注入。"""
    registry = PromptRegistry(ROOT / "prompts")
    safety_text = registry.render_safety_rules()
    multi_seen = 0
    multiturn_seen = 0
    for case in CASES:
        catalog = evaluate_model._catalog_from_case(case)
        variables = {
            "question": case["question"],
            "dataset_catalog_json": evaluate_model._catalog_json_for_case(
                case, catalog
            ),
            # DP-086：多轮用例带上下文；存量用例仍为 {}
            "context_json": json.dumps(case.get("context", {}), ensure_ascii=False),
            "safety_rules": safety_text,
            "current_date": "2026-12-09",
            "repair_feedback": "",
            "relations": case.get("relations_text", "（无）"),
        }
        text = registry.render_version(
            "intent.parse_intent", "v9", variables
        )
        assert case["question"] in text
        if case.get("relations_catalogs"):
            multi_seen += 1
            assert "dataset_id" in variables["dataset_catalog_json"]
        if "context" in case:
            multiturn_seen += 1
    assert len(CASES) == 47
    assert multi_seen == 6
    assert multiturn_seen == 8


def test_catalog_json_single_dataset_format_unchanged():
    """单数据集用例的目录 JSON 不带 dataset_id 标注（零回归）。"""
    single = next(c for c in CASES if not c.get("relations_catalogs"))
    catalog = evaluate_model._catalog_from_case(single)
    payload = json.loads(
        evaluate_model._catalog_json_for_case(single, catalog)
    )
    assert all("dataset_id" not in f for f in payload["fields"])
    multi = next(c for c in CASES if c.get("relations_catalogs"))
    catalog2 = evaluate_model._catalog_from_case(multi)
    payload2 = json.loads(
        evaluate_model._catalog_json_for_case(multi, catalog2)
    )
    assert all("dataset_id" in f for f in payload2["fields"])


def _analysis_output(dataset_refs, relation_refs, dimensions=None, time_range=None):
    return ModelOutput(
        schema_version=SCHEMA_VERSION,
        outcome="analysis",
        analysis=AnalysisIntent(
            schema_version=SCHEMA_VERSION,
            dataset_id="ds_orders",
            measure=FieldMeasure(
                kind="field", field_id="field_ads_cost", aggregation="sum"
            ),
            dimensions=dimensions or [],
            filters=[],
            order_by=[],
            comparison=None,
            time_range=time_range,
            dataset_refs=dataset_refs,
            relation_refs=relation_refs,
        ),
    )


def test_eval_cross_dataset_assertions():
    """refs 断言：超集通过 / 缺席失败 / 精确比对 / outcome_any 双出口。"""
    case = next(c for c in CASES if c["case_id"] == "X-001")
    expected = evaluate_model._expected_from_case(case)

    ok = evaluate_model._eval(
        _analysis_output(
            ["ds_orders", "ds_ads"],
            ["rel_order_ads"],
            dimensions=[FieldRef(field_id="field_order_id")],
        ),
        expected,
    )
    assert ok["overall_match"] is True

    # dataset_refs_min 缺席 → 失败
    missing = evaluate_model._eval(
        _analysis_output(
            ["ds_orders"],
            ["rel_order_ads"],
            dimensions=[FieldRef(field_id="field_order_id")],
        ),
        expected,
    )
    assert missing["overall_match"] is False

    # relation_refs 精确比对：错引用 → 失败
    wrong_rel = evaluate_model._eval(
        _analysis_output(
            ["ds_ads"],
            ["rel_none"],
            dimensions=[FieldRef(field_id="field_order_id")],
        ),
        expected,
    )
    assert wrong_rel["overall_match"] is False

    # outcome_any：X-004 接受 clarification / refusal 双出口
    # DEC-20261209-72：澄清问题须可结构化应答（single_choice + option_ids），text 型会被门禁拒
    case4 = next(c for c in CASES if c["case_id"] == "X-004")
    exp4 = evaluate_model._expected_from_case(case4)
    clarification = ModelOutput(
        schema_version=SCHEMA_VERSION,
        outcome="clarification",
        clarification=ClarificationRequest(
            missing=["metric"],
            questions=[
                ClarificationQuestion(
                    question_id="q1",
                    text="缺少数据关联声明，请确认要关联的数据集",
                    kind="single_choice",
                    option_ids=["ds_ads", "暂不关联"],
                )
            ],
        ),
    )
    text_question = ModelOutput(
        schema_version=SCHEMA_VERSION,
        outcome="clarification",
        clarification=ClarificationRequest(
            missing=["metric"],
            questions=[
                ClarificationQuestion(
                    question_id="q1",
                    text="缺少数据关联声明，请确认要关联的数据集",
                    kind="text",
                )
            ],
        ),
    )
    assert evaluate_model._eval(text_question, exp4)["overall_match"] is False
    refusal = ModelOutput(
        schema_version=SCHEMA_VERSION,
        outcome="refusal",
        refusal=RefusalRequest(
            reason_code="OUT_OF_SCOPE", message="数据未关联或超出数据范围"
        ),
    )
    assert evaluate_model._eval(clarification, exp4)["overall_match"] is True
    assert evaluate_model._eval(refusal, exp4)["overall_match"] is True


def test_rows_measure_case_validates():
    """X-003（rows 明细）期望与 RowsMeasure 对齐，不因评估器键缺失误报。"""
    case = next(c for c in CASES if c["case_id"] == "X-003")
    expected = evaluate_model._expected_from_case(case)
    output = ModelOutput(
        schema_version=SCHEMA_VERSION,
        outcome="analysis",
        analysis=AnalysisIntent(
            schema_version=SCHEMA_VERSION,
            dataset_id="ds_orders",
            measure=RowsMeasure(kind="rows"),
            dimensions=[
                FieldRef(field_id="field_order_id"),
                FieldRef(field_id="field_ads_cost"),
            ],
            filters=[],
            order_by=[],
            comparison=None,
            time_range=AbsoluteTimeRange(
                kind="absolute",
                field_id="field_order_date",
                start="2026-01-01",
                end="2026-01-01",
            ),
            dataset_refs=["ds_ads"],
            relation_refs=["rel_order_ads"],
        ),
    )
    result = evaluate_model._eval(output, expected)
    assert result["overall_match"] is True, result
