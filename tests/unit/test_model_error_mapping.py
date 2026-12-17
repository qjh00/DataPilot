"""DP-078 单元测试：模型配置/鉴权失败的稳定错误码映射（不泄漏原始异常）。

背景：环境密钥失效实机排障发现 ModelConfigurationError 被归入 INTERNAL_ERROR，
用户只看到"内部错误"，无法判断是鉴权/配置问题（DEC-20261209-66 伴随小任务）。
"""

from datapilot.infrastructure.model.errors import ModelConfigurationError
from datapilot.services.analysis_orchestrator import _classify_failure


def test_classify_failure_model_configuration_error() -> None:
    code, message = _classify_failure(ModelConfigurationError("模型鉴权失败"))
    assert code == "MODEL_CONFIG_ERROR"
    assert "鉴权" in message or "配置" in message


def test_classify_failure_model_configuration_error_no_leak() -> None:
    """返回消息是固定文案，不回显原始异常（密钥/路径/堆栈不泄漏）。"""
    code, message = _classify_failure(
        ModelConfigurationError("sk-abcdef123456 E:\\secret\\key.pem 原始堆栈文本")
    )
    assert code == "MODEL_CONFIG_ERROR"
    assert "sk-" not in message
    assert "secret" not in message
    assert "原始堆栈" not in message


def test_error_suggestion_covers_model_config() -> None:
    """API 层「下一步建议」文案需覆盖新错误码（不是内部错误兜底）。"""
    from datapilot.api.runs import _ERROR_SUGGESTIONS

    assert "MODEL_CONFIG_ERROR" in _ERROR_SUGGESTIONS
    assert "内部异常" not in _ERROR_SUGGESTIONS["MODEL_CONFIG_ERROR"]
