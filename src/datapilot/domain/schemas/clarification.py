"""ClarificationRequest：信息不足时模型只能返回受控澄清问题。"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, model_validator

from .common import MAX_CLARIFICATION_QUESTIONS, SCHEMA_VERSION, STRICT_CONFIG

MissingItem = Literal[
    "dataset_id",
    "measure",
    "metric",
    "field",
    "aggregation",
    "dimensions",
    "time_range",
    "filter_value",
]
QuestionKind = Literal["single_choice", "text"]


class ClarificationQuestion(BaseModel):
    model_config = STRICT_CONFIG

    question_id: str = Field(min_length=1, max_length=32)
    text: str = Field(min_length=1, max_length=200)
    kind: QuestionKind
    option_ids: list[str] = Field(default_factory=list, max_length=10)


class ClarificationRequest(BaseModel):
    model_config = STRICT_CONFIG

    schema_version: Literal[SCHEMA_VERSION] = SCHEMA_VERSION
    missing: list[MissingItem] = Field(min_length=1, max_length=MAX_CLARIFICATION_QUESTIONS)
    questions: list[ClarificationQuestion] = Field(
        min_length=1, max_length=MAX_CLARIFICATION_QUESTIONS
    )

    @model_validator(mode="after")
    def _unique_question_ids(self) -> "ClarificationRequest":
        ids = [q.question_id for q in self.questions]
        if len(ids) != len(set(ids)):
            raise ValueError("澄清问题 question_id 必须唯一")
        return self
