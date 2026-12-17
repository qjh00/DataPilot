"""模型结构化输出契约：严格校验，非法输出不得进入查询构建。"""

from __future__ import annotations

from .analysis_intent import (
    AbsoluteTimeRange,
    AnalysisIntent,
    FieldMeasure,
    FieldRef,
    Filter,
    MetricMeasure,
    OrderBy,
    RelativeTimeRange,
    RowsMeasure,
)
from .catalog_validation import SemanticValidationError, validate_against_catalog
from .field_reference import resolve_intent_refs, resolve_output_refs
from .clarification import ClarificationQuestion, ClarificationRequest
from .model_output import ModelOutput, Outcome
from .refusal import RefusalRequest

__all__ = [
    "AbsoluteTimeRange",
    "AnalysisIntent",
    "ClarificationQuestion",
    "ClarificationRequest",
    "FieldMeasure",
    "FieldRef",
    "Filter",
    "MetricMeasure",
    "ModelOutput",
    "OrderBy",
    "Outcome",
    "RefusalRequest",
    "RelativeTimeRange",
    "RowsMeasure",
    "SemanticValidationError",
    "resolve_intent_refs",
    "resolve_output_refs",
    "validate_against_catalog",
]
