"""模型网关与结构化输出基础设施。"""

from __future__ import annotations

from .errors import (
    ModelConfigurationError,
    ModelError,
    ModelInvalidOutputError,
    ModelUnavailableError,
)
from .gateway import ModelGateway, ModelResult
from .openai_compatible_gateway import OpenAICompatibleGateway

__all__ = [
    "ModelConfigurationError",
    "ModelError",
    "ModelGateway",
    "ModelInvalidOutputError",
    "ModelResult",
    "ModelUnavailableError",
    "OpenAICompatibleGateway",
]
