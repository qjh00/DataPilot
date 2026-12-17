"""DP-135：自然时间趋势意图契约与语义边界。"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from datapilot.domain.catalog import CatalogField, DatasetCatalog
from datapilot.domain.schemas.analysis_intent import AnalysisIntent
from datapilot.domain.schemas.catalog_validation import (
    SemanticValidationError,
    validate_intent,
)


def _catalog() -> DatasetCatalog:
    return DatasetCatalog(
        dataset_id="ds_orders",
        fields=(
            CatalogField("f_amount", "amount", "number"),
            CatalogField("f_channel", "channel", "category"),
            CatalogField("f_date", "order_date", "date"),
        ),
        metrics=(),
    )


def _intent(**overrides) -> AnalysisIntent:
    payload = {
        "dataset_id": "ds_orders",
        "measure": {"kind": "field", "field_id": "f_amount", "aggregation": "sum"},
        "dimensions": [{"field_id": "f_date", "grain": "month"}],
    }
    payload.update(overrides)
    return AnalysisIntent.model_validate(payload)


@pytest.mark.parametrize("grain", ["week", "month", "quarter"])
def test_accepts_natural_date_grains(grain):
    intent = _intent(dimensions=[{"field_id": "f_date", "grain": grain}])
    validate_intent(intent, _catalog())
    assert intent.dimensions[0].grain == grain


def test_legacy_dimension_without_grain_remains_valid():
    intent = _intent(dimensions=[{"field_id": "f_channel"}], limit=10)
    validate_intent(intent, _catalog())
    assert intent.dimensions[0].grain is None
    assert "grain" not in intent.dimensions[0].model_dump(exclude_none=True)


def test_invalid_grain_enum_rejected_by_schema():
    with pytest.raises(ValidationError):
        _intent(dimensions=[{"field_id": "f_date", "grain": "year"}])


@pytest.mark.parametrize(
    "dimensions",
    [
        [{"field_id": "f_amount", "grain": "month"}],
        [{"field_id": "f_date", "grain": "month"}, {"field_id": "f_channel"}],
        [
            {"field_id": "f_date", "grain": "month"},
            {"field_id": "f_date", "grain": "week"},
        ],
    ],
)
def test_invalid_grain_dimension_combinations_rejected(dimensions):
    intent = _intent(dimensions=dimensions)
    with pytest.raises(SemanticValidationError):
        validate_intent(intent, _catalog())


def test_rows_measure_with_grain_rejected():
    intent = _intent(measure={"kind": "rows"})
    with pytest.raises(SemanticValidationError):
        validate_intent(intent, _catalog())


@pytest.mark.parametrize(
    "overrides",
    [
        {"order_by": [{"target": "measure", "direction": "desc"}]},
        {
            "order_by": [
                {"target": "dimension", "field_id": "f_date", "direction": "asc"}
            ]
        },
        {"limit": 12},
    ],
)
def test_trend_order_and_limit_rejected(overrides):
    intent = _intent(**overrides)
    with pytest.raises(SemanticValidationError, match="趋势"):
        validate_intent(intent, _catalog())


def test_legacy_order_by_and_limit_still_allowed():
    intent = _intent(
        dimensions=[{"field_id": "f_channel"}],
        order_by=[{"target": "measure", "direction": "desc"}],
        limit=5,
    )
    validate_intent(intent, _catalog())


def test_trend_comparison_is_rejected_not_silently_ignored():
    with pytest.raises(ValidationError):
        _intent(comparison={"kind": "yoy"})


def test_time_range_and_grain_may_use_same_date_field():
    intent = _intent(
        time_range={
            "kind": "relative",
            "field_id": "f_date",
            "value": 30,
            "unit": "day",
            "anchor": "dataset_max_date",
        }
    )
    validate_intent(intent, _catalog())
