"""模型调用的稳定错误类型：错误码对外可见，原始响应与密钥不外泄。"""

from __future__ import annotations


class ModelError(Exception):
    code = "MODEL_ERROR"


class ModelUnavailableError(ModelError):
    code = "MODEL_UNAVAILABLE"

    def __init__(self, message: str, *, kind: str = "provider") -> None:
        super().__init__(message)
        self.kind = kind


class ModelInvalidOutputError(ModelError):
    """模型输出无法解析/校验失败。

    kind: "format"（输出格式/Schema 校验失败）或 "semantic"（目录语义校验失败）；
    detail: 脱敏的可定位信息（如「未知 field_id: 'f_9'」），供修复反馈构造（DP-038）。
    兼容旧调用：不传 kind/detail 时默认 kind="format"、detail=""。
    """

    code = "MODEL_INVALID_OUTPUT"

    def __init__(
        self, message: str, *, kind: str = "format", detail: str = ""
    ) -> None:
        super().__init__(message)
        self.kind = kind
        self.detail = detail


class ModelConfigurationError(ModelError):
    code = "MODEL_CONFIGURATION"
