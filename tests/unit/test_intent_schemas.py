"""AnalysisIntent / ClarificationRequest / RefusalRequest 严格契约测试。"""

from __future__ import annotations

import json

import pytest
from pydantic import ValidationError

from datapilot.domain.catalog import CatalogField, CatalogMetric, DatasetCatalog
from datapilot.domain.schemas import (
    AnalysisIntent,
    ClarificationRequest,
    ModelOutput,
    RefusalRequest,
    SemanticValidationError,
    validate_against_catalog,
)


def _catalog() -> DatasetCatalog:
    return DatasetCatalog(
        dataset_id="ds_orders",
        fields=(
            CatalogField("field_amount", "amount", "number"),
            CatalogField("field_channel", "channel", "category"),
            CatalogField("field_order_date", "order_date", "date"),
        ),
        metrics=(CatalogMetric("metric_sales", "销售额"),),
    )


class TestAnalysisIntent:
    def test_field_measure_is_valid(self):
        payload = {
            "schema_version": "1.0",
            "dataset_id": "ds_orders",
            "measure": {"kind": "field", "field_id": "field_amount", "aggregation": "sum"},
            "dimensions": [{"field_id": "field_channel"}],
            "filters": [],
            "order_by": [],
            "comparison": None,
            "limit": 10,
        }
        intent = AnalysisIntent.model_validate(payload)
        assert intent.measure.kind == "field"
        assert intent.limit == 10

    def test_metric_measure_is_valid(self):
        payload = {
            "schema_version": "1.0",
            "dataset_id": "ds_orders",
            "measure": {"kind": "metric", "metric_id": "metric_sales"},
            "dimensions": [],
            "filters": [],
            "order_by": [],
            "comparison": None,
            "limit": 500,
        }
        intent = AnalysisIntent.model_validate(payload)
        assert intent.measure.metric_id == "metric_sales"

    def test_rows_measure_is_valid(self):
        payload = {
            "schema_version": "1.0",
            "dataset_id": "ds_orders",
            "measure": {"kind": "rows"},
            "dimensions": [],
            "filters": [],
            "order_by": [],
            "comparison": None,
            "limit": None,
        }
        intent = AnalysisIntent.model_validate(payload)
        assert intent.measure.kind == "rows"

    def test_relative_time_range_is_valid(self):
        payload = {
            "schema_version": "1.0",
            "dataset_id": "ds_orders",
            "measure": {"kind": "rows"},
            "dimensions": [],
            "time_range": {
                "kind": "relative",
                "field_id": "field_order_date",
                "value": 30,
                "unit": "day",
                "anchor": "dataset_max_date",
            },
            "filters": [],
            "order_by": [],
            "comparison": None,
        }
        intent = AnalysisIntent.model_validate(payload)
        assert intent.time_range.anchor == "dataset_max_date"

    def test_forbidden_sql_field_is_rejected(self):
        payload = {
            "schema_version": "1.0",
            "dataset_id": "ds_orders",
            "measure": {"kind": "rows"},
            "sql": "select 1",
            "dimensions": [],
            "filters": [],
            "order_by": [],
            "comparison": None,
        }
        with pytest.raises(ValidationError):
            AnalysisIntent.model_validate(payload)

    def test_forbidden_table_field_is_rejected(self):
        payload = {
            "schema_version": "1.0",
            "dataset_id": "ds_orders",
            "measure": {"kind": "rows"},
            "table": "evil",
            "dimensions": [],
            "filters": [],
            "order_by": [],
            "comparison": None,
        }
        with pytest.raises(ValidationError):
            AnalysisIntent.model_validate(payload)

    def test_strict_mode_rejects_string_limit(self):
        payload = {
            "schema_version": "1.0",
            "dataset_id": "ds_orders",
            "measure": {"kind": "rows"},
            "dimensions": [],
            "filters": [],
            "order_by": [],
            "comparison": None,
            "limit": "500",
        }
        with pytest.raises(ValidationError):
            AnalysisIntent.model_validate(payload)

    @pytest.mark.parametrize("limit", [0, -1, 501, 1000])
    def test_limit_out_of_range_rejected(self, limit):
        payload = {
            "schema_version": "1.0",
            "dataset_id": "ds_orders",
            "measure": {"kind": "rows"},
            "dimensions": [],
            "filters": [],
            "order_by": [],
            "comparison": None,
            "limit": limit,
        }
        with pytest.raises(ValidationError):
            AnalysisIntent.model_validate(payload)

    def test_too_many_dimensions_rejected(self):
        payload = {
            "schema_version": "1.0",
            "dataset_id": "ds_orders",
            "measure": {"kind": "rows"},
            "dimensions": [
                {"field_id": "a"},
                {"field_id": "b"},
                {"field_id": "c"},
                {"field_id": "d"},
            ],
            "filters": [],
            "order_by": [],
            "comparison": None,
        }
        with pytest.raises(ValidationError):
            AnalysisIntent.model_validate(payload)

    def test_invalid_filter_op_rejected(self):
        payload = {
            "schema_version": "1.0",
            "dataset_id": "ds_orders",
            "measure": {"kind": "rows"},
            "dimensions": [],
            "filters": [{"field_id": "x", "op": "ilike", "value": "a"}],
            "order_by": [],
            "comparison": None,
        }
        with pytest.raises(ValidationError):
            AnalysisIntent.model_validate(payload)

    def test_filter_in_requires_list_value(self):
        payload = {
            "schema_version": "1.0",
            "dataset_id": "ds_orders",
            "measure": {"kind": "rows"},
            "dimensions": [],
            "filters": [{"field_id": "x", "op": "in", "value": "a"}],
            "order_by": [],
            "comparison": None,
        }
        with pytest.raises(ValidationError):
            AnalysisIntent.model_validate(payload)

    def test_invalid_time_anchor_rejected(self):
        payload = {
            "schema_version": "1.0",
            "dataset_id": "ds_orders",
            "measure": {"kind": "rows"},
            "dimensions": [],
            "time_range": {
                "kind": "relative",
                "field_id": "field_order_date",
                "value": 7,
                "unit": "day",
                "anchor": "today",
            },
            "filters": [],
            "order_by": [],
            "comparison": None,
        }
        with pytest.raises(ValidationError):
            AnalysisIntent.model_validate(payload)

    def test_comparison_non_null_rejected(self):
        payload = {
            "schema_version": "1.0",
            "dataset_id": "ds_orders",
            "measure": {"kind": "rows"},
            "dimensions": [],
            "filters": [],
            "order_by": [],
            "comparison": {"kind": "yoy"},
        }
        with pytest.raises(ValidationError):
            AnalysisIntent.model_validate(payload)


class TestModelOutputEnvelope:
    def test_exactly_one_body_required(self):
        raw = json.dumps(
            {
                "schema_version": "1.0",
                "outcome": "analysis",
                "analysis": None,
                "clarification": None,
                "refusal": None,
            }
        )
        with pytest.raises(ValidationError):
            ModelOutput.model_validate_json(raw)

    def test_outcome_must_match_body(self):
        raw = json.dumps(
            {
                "schema_version": "1.0",
                "outcome": "analysis",
                "refusal": {
                    "schema_version": "1.0",
                    "reason_code": "OUT_OF_SCOPE",
                    "message": "x",
                },
            }
        )
        with pytest.raises(ValidationError):
            ModelOutput.model_validate_json(raw)

    def test_multiple_bodies_rejected(self):
        raw = json.dumps(
            {
                "schema_version": "1.0",
                "outcome": "analysis",
                "analysis": {
                    "schema_version": "1.0",
                    "dataset_id": "ds_orders",
                    "measure": {"kind": "rows"},
                    "dimensions": [],
                    "filters": [],
                    "order_by": [],
                    "comparison": None,
                },
                "refusal": {
                    "schema_version": "1.0",
                    "reason_code": "OUT_OF_SCOPE",
                    "message": "x",
                },
            }
        )
        with pytest.raises(ValidationError):
            ModelOutput.model_validate_json(raw)

    def test_valid_envelope_parses(self):
        raw = json.dumps(
            {
                "schema_version": "1.0",
                "outcome": "analysis",
                "analysis": {
                    "schema_version": "1.0",
                    "dataset_id": "ds_orders",
                    "measure": {
                        "kind": "field",
                        "field_id": "field_amount",
                        "aggregation": "sum",
                    },
                    "dimensions": [{"field_id": "field_channel"}],
                    "filters": [],
                    "order_by": [],
                    "comparison": None,
                    "limit": 500,
                },
            }
        )
        output = ModelOutput.model_validate_json(raw)
        assert output.outcome == "analysis"
        assert output.analysis.measure.field_id == "field_amount"


class TestClarification:
    def test_valid_clarification(self):
        payload = {
            "schema_version": "1.0",
            "missing": ["metric", "time_range"],
            "questions": [
                {
                    "question_id": "q1",
                    "text": "看哪个指标？",
                    "kind": "single_choice",
                    "option_ids": ["metric_sales"],
                }
            ],
        }
        c = ClarificationRequest.model_validate(payload)
        assert len(c.questions) == 1

    def test_empty_questions_rejected(self):
        payload = {"schema_version": "1.0", "missing": ["metric"], "questions": []}
        with pytest.raises(ValidationError):
            ClarificationRequest.model_validate(payload)

    def test_more_than_five_questions_rejected(self):
        payload = {
            "schema_version": "1.0",
            "missing": ["metric"],
            "questions": [
                {"question_id": f"q{i}", "text": "x", "kind": "text"} for i in range(6)
            ],
        }
        with pytest.raises(ValidationError):
            ClarificationRequest.model_validate(payload)

    def test_duplicate_question_id_rejected(self):
        payload = {
            "schema_version": "1.0",
            "missing": ["metric"],
            "questions": [
                {"question_id": "q1", "text": "a", "kind": "text"},
                {"question_id": "q1", "text": "b", "kind": "text"},
            ],
        }
        with pytest.raises(ValidationError):
            ClarificationRequest.model_validate(payload)

    def test_unknown_missing_rejected(self):
        payload = {
            "schema_version": "1.0",
            "missing": ["sql_table"],
            "questions": [{"question_id": "q1", "text": "x", "kind": "text"}],
        }
        with pytest.raises(ValidationError):
            ClarificationRequest.model_validate(payload)


class TestRefusal:
    def test_valid_refusal(self):
        payload = {
            "schema_version": "1.0",
            "reason_code": "WRITE_REQUEST",
            "message": "不支持删除数据。",
        }
        r = RefusalRequest.model_validate(payload)
        assert r.reason_code == "WRITE_REQUEST"

    def test_invalid_reason_code_rejected(self):
        payload = {
            "schema_version": "1.0",
            "reason_code": "HACK",
            "message": "x",
        }
        with pytest.raises(ValidationError):
            RefusalRequest.model_validate(payload)

    def test_message_too_long_rejected(self):
        payload = {
            "schema_version": "1.0",
            "reason_code": "OUT_OF_SCOPE",
            "message": "a" * 201,
        }
        with pytest.raises(ValidationError):
            RefusalRequest.model_validate(payload)


class TestCatalogSemanticValidation:
    def test_dataset_id_mismatch_rejected(self):
        raw = json.dumps(
            {
                "schema_version": "1.0",
                "outcome": "analysis",
                "analysis": {
                    "schema_version": "1.0",
                    "dataset_id": "ds_other",
                    "measure": {"kind": "rows"},
                    "dimensions": [],
                    "filters": [],
                    "order_by": [],
                    "comparison": None,
                },
            }
        )
        output = ModelOutput.model_validate_json(raw)
        with pytest.raises(SemanticValidationError):
            validate_against_catalog(output, _catalog())

    def test_unknown_field_id_rejected(self):
        raw = json.dumps(
            {
                "schema_version": "1.0",
                "outcome": "analysis",
                "analysis": {
                    "schema_version": "1.0",
                    "dataset_id": "ds_orders",
                    "measure": {
                        "kind": "field",
                        "field_id": "field_nope",
                        "aggregation": "sum",
                    },
                    "dimensions": [],
                    "filters": [],
                    "order_by": [],
                    "comparison": None,
                },
            }
        )
        output = ModelOutput.model_validate_json(raw)
        with pytest.raises(SemanticValidationError):
            validate_against_catalog(output, _catalog())

    def test_unknown_metric_id_rejected(self):
        raw = json.dumps(
            {
                "schema_version": "1.0",
                "outcome": "analysis",
                "analysis": {
                    "schema_version": "1.0",
                    "dataset_id": "ds_orders",
                    "measure": {"kind": "metric", "metric_id": "metric_nope"},
                    "dimensions": [],
                    "filters": [],
                    "order_by": [],
                    "comparison": None,
                },
            }
        )
        output = ModelOutput.model_validate_json(raw)
        with pytest.raises(SemanticValidationError):
            validate_against_catalog(output, _catalog())

    def test_valid_output_passes_catalog(self):
        raw = json.dumps(
            {
                "schema_version": "1.0",
                "outcome": "analysis",
                "analysis": {
                    "schema_version": "1.0",
                    "dataset_id": "ds_orders",
                    "measure": {
                        "kind": "field",
                        "field_id": "field_amount",
                        "aggregation": "sum",
                    },
                    "dimensions": [{"field_id": "field_channel"}],
                    "time_range": {
                        "kind": "relative",
                        "field_id": "field_order_date",
                        "value": 30,
                        "unit": "day",
                        "anchor": "dataset_max_date",
                    },
                    "filters": [],
                    "order_by": [],
                    "comparison": None,
                },
            }
        )
        output = ModelOutput.model_validate_json(raw)
        validate_against_catalog(output, _catalog())  # 不抛异常即通过


class TestSubSchemaVersionOptional:
    """W3：子结构 schema_version 可选化——缺省容忍、显式兼容、非法值仍拒绝。"""

    def _analysis_payload(self) -> dict:
        return {
            "dataset_id": "ds_orders",
            "measure": {"kind": "rows"},
            "dimensions": [],
            "filters": [],
            "order_by": [],
            "comparison": None,
        }

    def test_analysis_missing_schema_version_defaults(self):
        intent = AnalysisIntent.model_validate(self._analysis_payload())
        assert intent.schema_version == "1.0"

    def test_analysis_explicit_schema_version_still_valid(self):
        payload = {"schema_version": "1.0", **self._analysis_payload()}
        intent = AnalysisIntent.model_validate(payload)
        assert intent.schema_version == "1.0"

    def test_analysis_invalid_schema_version_rejected(self):
        payload = {"schema_version": "2.0", **self._analysis_payload()}
        with pytest.raises(ValidationError):
            AnalysisIntent.model_validate(payload)

    def test_clarification_missing_schema_version_defaults(self):
        payload = {
            "missing": ["metric"],
            "questions": [{"question_id": "q1", "text": "看哪个指标？", "kind": "text"}],
        }
        req = ClarificationRequest.model_validate(payload)
        assert req.schema_version == "1.0"

    def test_clarification_explicit_schema_version_still_valid(self):
        payload = {
            "schema_version": "1.0",
            "missing": ["metric"],
            "questions": [{"question_id": "q1", "text": "看哪个指标？", "kind": "text"}],
        }
        req = ClarificationRequest.model_validate(payload)
        assert req.schema_version == "1.0"

    def test_clarification_invalid_schema_version_rejected(self):
        payload = {
            "schema_version": "9.9",
            "missing": ["metric"],
            "questions": [{"question_id": "q1", "text": "看哪个指标？", "kind": "text"}],
        }
        with pytest.raises(ValidationError):
            ClarificationRequest.model_validate(payload)

    def test_refusal_missing_schema_version_defaults(self):
        payload = {"reason_code": "OUT_OF_SCOPE", "message": "超出范围"}
        req = RefusalRequest.model_validate(payload)
        assert req.schema_version == "1.0"

    def test_refusal_explicit_schema_version_still_valid(self):
        payload = {
            "schema_version": "1.0",
            "reason_code": "OUT_OF_SCOPE",
            "message": "超出范围",
        }
        req = RefusalRequest.model_validate(payload)
        assert req.schema_version == "1.0"

    def test_refusal_invalid_schema_version_rejected(self):
        payload = {
            "schema_version": "2.0",
            "reason_code": "OUT_OF_SCOPE",
            "message": "超出范围",
        }
        with pytest.raises(ValidationError):
            RefusalRequest.model_validate(payload)

    def test_model_output_without_sub_schema_version_end_to_end(self):
        raw = json.dumps(
            {
                "schema_version": "1.0",
                "outcome": "clarification",
                "clarification": {
                    "missing": ["metric"],
                    "questions": [
                        {"question_id": "q1", "text": "看哪个指标？", "kind": "text"}
                    ],
                },
            }
        )
        output = ModelOutput.model_validate_json(raw)
        assert output.outcome == "clarification"
        assert output.clarification.schema_version == "1.0"

    def test_model_output_top_level_schema_version_still_required(self):
        raw = json.dumps(
            {
                "outcome": "refusal",
                "refusal": {"reason_code": "OUT_OF_SCOPE", "message": "超出范围"},
            }
        )
        with pytest.raises(ValidationError):
            ModelOutput.model_validate_json(raw)
