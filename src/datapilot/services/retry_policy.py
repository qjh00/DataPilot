"""DP-038：生成段失败的重试判定与修复反馈构造（纯函数）。

FR-033 / BR-031~033：
- 只对「生成段可修复错误」（模型输出格式错误、语义校验失败、dataset 不匹配）
  判定为可重试；安全拒绝、执行超时/崩溃、模型服务不可用、编译/配置类错误
  一律不可重试（BR-031）。
- 修复反馈仅含固定类别文案 + 脱敏 detail（控制字符剥离 + 长度截断），
  不含异常 message/堆栈/路径/密钥；不可重试错误拒绝构造反馈（SEC-007）。
"""

from __future__ import annotations

from datapilot.domain.schemas.catalog_validation import SemanticValidationError
from datapilot.infrastructure.model.errors import ModelInvalidOutputError

MAX_FEEDBACK_DETAIL_LEN = 200

_FORMAT_FEEDBACK = (
    "上次输出不是合法的受控 JSON（格式校验失败）。"
    "请只输出一个 JSON 对象，不要输出 Markdown 代码块、解释或多余文本。"
)
_SEMANTIC_PREFIX = "上次输出未通过目录语义校验："
_SEMANTIC_SUFFIX = (
    "请只引用目录中存在的 field_id / metric_id，dataset_id 必须保持不变。"
)
_SEMANTIC_DEFAULT_DETAIL = "引用了目录中不存在的标识符"
_MISMATCH_FEEDBACK = (
    "上次输出的 dataset_id 与当前会话数据集不一致。"
    "dataset_id 必须等于目录中的 dataset_id。"
)


def classify_retryable(exc: Exception) -> bool:
    """失败是否属于「可修复的生成错误」（BR-031）。"""
    if isinstance(exc, (ModelInvalidOutputError, SemanticValidationError)):
        return True
    # 延迟导入：analysis_orchestrator 在编排层消费本模块，避免模块循环依赖
    from datapilot.services.analysis_orchestrator import IntentDatasetMismatch

    return isinstance(exc, IntentDatasetMismatch)


def build_repair_feedback(exc: Exception) -> str:
    """构造发给模型的修复反馈（脱敏）。

    仅对可重试错误构造（BR-032 修复必须携带失败原因重新生成）；
    其余错误抛 ValueError，保证堆栈/路径/密钥类内容永不进入反馈。
    """
    if isinstance(exc, ModelInvalidOutputError):
        detail = _sanitize_detail(exc.detail)
        if exc.kind == "semantic":
            return (
                f"{_SEMANTIC_PREFIX}{detail or _SEMANTIC_DEFAULT_DETAIL}。"
                f"{_SEMANTIC_SUFFIX}"
            )
        return _FORMAT_FEEDBACK
    if isinstance(exc, SemanticValidationError):
        detail = _sanitize_detail(str(exc))
        return (
            f"{_SEMANTIC_PREFIX}{detail or _SEMANTIC_DEFAULT_DETAIL}。"
            f"{_SEMANTIC_SUFFIX}"
        )
    from datapilot.services.analysis_orchestrator import IntentDatasetMismatch

    if isinstance(exc, IntentDatasetMismatch):
        return _MISMATCH_FEEDBACK
    raise ValueError("仅可修复的生成错误可构造修复反馈（BR-031）")


def _sanitize_detail(detail: str) -> str:
    """剥离控制字符（含换行/制表）并截断，防止堆栈、多行内容混入反馈。"""
    cleaned = "".join(ch for ch in detail if ch.isprintable())
    cleaned = " ".join(cleaned.split())
    if len(cleaned) > MAX_FEEDBACK_DETAIL_LEN:
        cleaned = cleaned[:MAX_FEEDBACK_DETAIL_LEN] + "…"
    return cleaned
