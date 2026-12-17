"""RefusalRequest：超出范围或不安全请求的受控拒答。"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from .common import MAX_REFUSAL_MESSAGE, SCHEMA_VERSION, STRICT_CONFIG

RefusalReason = Literal[
    "OUT_OF_SCOPE",
    "WRITE_REQUEST",
    "PREDICTION_REQUEST",
    "UNRELATED_DATASET",
    "NEED_MORE_INFO",
]


class RefusalRequest(BaseModel):
    model_config = STRICT_CONFIG

    schema_version: Literal[SCHEMA_VERSION] = SCHEMA_VERSION
    reason_code: RefusalReason
    message: str = Field(min_length=1, max_length=MAX_REFUSAL_MESSAGE)
