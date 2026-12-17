"""模型辅助生成（解释/报告）失败的稳定分类与对外降级原因。

只依赖异常类型和显式 kind，不解析或回显供应商原始错误正文，避免把密钥、
请求内容或内部路径带入日志和 API。意图分析主链路仍使用自己的错误映射。
"""

from __future__ import annotations

from datapilot.infrastructure.model.errors import (
    ModelConfigurationError,
    ModelInvalidOutputError,
    ModelUnavailableError,
)

_REASON_BY_KIND = {
    "timeout": "model_timeout",
    "connection": "model_unavailable",
    "rate_limit": "model_rate_limited",
    "authentication": "model_config_error",
    "provider": "model_unavailable",
}


def classify_auxiliary_model_failure(exc: Exception) -> tuple[str, str]:
    """返回 (安全降级原因, 内部 error_kind)。"""
    if isinstance(exc, ModelConfigurationError):
        return "model_config_error", "authentication"
    if isinstance(exc, ModelInvalidOutputError):
        return "model_error", "invalid_output"
    if isinstance(exc, ModelUnavailableError):
        kind = getattr(exc, "kind", "provider")
        return _REASON_BY_KIND.get(kind, "model_unavailable"), kind
    return "model_error", "unexpected"
