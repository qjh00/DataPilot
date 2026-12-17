"""结构化契约共享配置：严格模式 + 禁止额外字段。"""

from __future__ import annotations

from pydantic import ConfigDict

STRICT_CONFIG = ConfigDict(extra="forbid", strict=True)
SCHEMA_VERSION = "1.0"

MAX_DIMENSIONS = 3
MAX_FILTERS = 10
MAX_ORDER_BY = 2
MAX_LIMIT = 500
MAX_CLARIFICATION_QUESTIONS = 5
MAX_REFUSAL_MESSAGE = 200
