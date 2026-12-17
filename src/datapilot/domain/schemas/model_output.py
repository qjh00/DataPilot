"""ModelOutput：模型响应的顶层信封，确保有且只有一个结果体。"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, model_validator

from .analysis_intent import AnalysisIntent
from .clarification import ClarificationRequest
from .common import SCHEMA_VERSION, STRICT_CONFIG
from .refusal import RefusalRequest

Outcome = Literal["analysis", "clarification", "refusal"]


class ModelOutput(BaseModel):
    model_config = STRICT_CONFIG

    schema_version: Literal[SCHEMA_VERSION]
    outcome: Outcome
    analysis: AnalysisIntent | None = None
    clarification: ClarificationRequest | None = None
    refusal: RefusalRequest | None = None

    @model_validator(mode="after")
    def _exactly_one_body(self) -> "ModelOutput":
        bodies = {
            "analysis": self.analysis,
            "clarification": self.clarification,
            "refusal": self.refusal,
        }
        present = [name for name, value in bodies.items() if value is not None]
        if len(present) != 1:
            raise ValueError(
                f"必须且只能设置一个结果体，当前: {present or 'none'}"
            )
        if present[0] != self.outcome:
            raise ValueError(
                f"outcome={self.outcome!r} 与结果体 {present[0]!r} 不一致"
            )
        return self
