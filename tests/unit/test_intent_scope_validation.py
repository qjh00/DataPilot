"""DP-054 单元测试：意图范围/引用校验（FR-063 / BR-044、BR-046）。

SpecDD 规格：specs/18-v1.2-specdd.md DP-054 节（TC-054-01～07）。
"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from datapilot.domain.catalog import QueryScope, RelationScope
from datapilot.domain.schemas.analysis_intent import AnalysisIntent
from datapilot.domain.schemas.catalog_validation import (
    SemanticValidationError,
    validate_intent_scope,
)


def _relation(relation_id: str = "rel-1") -> RelationScope:
    return RelationScope(
        id=relation_id,
        left_dataset_id="ds-a",
        right_dataset_id="ds-b",
        left_field_id="f-a-text",
        right_field_id="f-b-text",
        join_type="LEFT",
    )


def _scope(*relations: RelationScope) -> QueryScope:
    return QueryScope(
        primary_dataset_id="ds-a",
        dataset_ids=frozenset({"ds-a", "ds-b"}),
        relations=tuple(relations),
    )


def _intent(**overrides) -> AnalysisIntent:
    data = {
        "dataset_id": "ds-a",
        "measure": {"kind": "rows"},
        "dataset_refs": [],
        "relation_refs": [],
    }
    data.update(overrides)
    return AnalysisIntent(**data)


# TC-054-01 schema 合同


def test_intent_schema_accepts_new_fields():
    intent = _intent(dataset_refs=["ds-a", "ds-b"], relation_refs=["rel-1"])
    assert intent.dataset_refs == ["ds-a", "ds-b"]
    assert intent.relation_refs == ["rel-1"]


def test_intent_schema_new_fields_default_empty():
    intent = AnalysisIntent(dataset_id="ds-a", measure={"kind": "rows"})
    assert intent.dataset_refs == []
    assert intent.relation_refs == []


def test_intent_schema_rejects_oversized_refs():
    with pytest.raises(ValidationError):
        _intent(dataset_refs=["a", "b", "c", "d", "e"])  # >4
    with pytest.raises(ValidationError):
        _intent(relation_refs=["r1", "r2", "r3", "r4"])  # >3


# TC-054-02 单数据集意图零回归


def test_single_dataset_intent_passes():
    validate_intent_scope(_intent(), _scope())


# TC-054-03～07 校验矩阵


def test_dataset_refs_out_of_scope_rejected():
    with pytest.raises(SemanticValidationError):
        validate_intent_scope(
            _intent(dataset_refs=["ds-a", "ds-x"]), _scope()
        )


def test_unknown_relation_ref_rejected():
    with pytest.raises(SemanticValidationError):
        validate_intent_scope(
            _intent(dataset_refs=["ds-a", "ds-b"], relation_refs=["rel-x"]),
            _scope(_relation()),
        )


def test_relation_endpoints_out_of_scope_rejected():
    """关联存在，但其两端超出本次范围 → 拒绝（BR-044 引用校验）。"""
    external = RelationScope(
        id="rel-2",
        left_dataset_id="ds-b",
        right_dataset_id="ds-x",  # 范围外
        left_field_id="f-b-text",
        right_field_id="f-x-text",
        join_type="LEFT",
    )
    with pytest.raises(SemanticValidationError):
        validate_intent_scope(
            _intent(dataset_refs=["ds-a", "ds-b"], relation_refs=["rel-2"]),
            QueryScope(
                primary_dataset_id="ds-a",
                dataset_ids=frozenset({"ds-a", "ds-b"}),
                relations=(external,),
            ),
        )


def test_valid_scope_and_relation_passes():
    validate_intent_scope(
        _intent(dataset_refs=["ds-a", "ds-b"], relation_refs=["rel-1"]),
        _scope(_relation()),
    )


def test_intent_dataset_out_of_scope_rejected():
    with pytest.raises(SemanticValidationError):
        validate_intent_scope(
            _intent(dataset_id="ds-x"), _scope()
        )
