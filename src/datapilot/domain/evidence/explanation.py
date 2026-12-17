"""DP-014：解释结果 schema（程序内部用，不对外暴露）。

模型输出必须符合 ExplanationResult，程序侧会做二次校验：
- 文本里的数字必须能追溯到 numeric_values（ExplanationValidator）
- 校验失败 → 丢弃 → 降级模板
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class NumericCitation(BaseModel):
    """被引用的数字及其来源标注。"""

    value: float | int
    source: str  # 描述性来源，如 "总销售额列、第2行"、"total_row_count"


class ExplanationResult(BaseModel):
    """模型生成的解释（必须受限）。"""

    schema_version: Literal["1.0"] = "1.0"
    summary: str = Field(..., description="一句话概述，≤ 50 字")
    observations: list[str] = Field(
        default_factory=list, description="2-4 条具体观察，每条 ≤ 80 字"
    )
    # MVP 可选：如果模型不返回 citations，程序会从 summary+observations 正则提取数字再校验
    numeric_citations: list[NumericCitation] = Field(default_factory=list)


class DegradedExplanation(BaseModel):
    """程序侧降级模板（无模型参与）。"""

    schema_version: Literal["1.0"] = "1.0"
    degraded: bool = True
    summary: str
    reason: str  # "model_timeout" | "validation_failed" | "model_error" | "no_model"
