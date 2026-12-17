"""FR-068 报告解读结果 schema（程序内部用，BR-115/116）。

模型输出必须符合 ReportSummary，程序侧二次校验：
- 文本里的数字必须能追溯到数值集合（explanation_validator，±0.01 容差）
- sections 必须恰好覆盖请求的 slot_id，不得创造新指标
- 结构错误整体丢弃；单槽数字溯源失败只降级该槽，其他合法段落保留
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class ReportSection(BaseModel):
    """单个指标槽位的受限解读。"""

    slot_id: str = Field(min_length=1, max_length=64)
    text: str = Field(min_length=1, max_length=200)


class ReportSummary(BaseModel):
    """报告受限解读（必须受限）。"""

    schema_version: Literal["1.0"] = "1.0"
    sections: list[ReportSection] = Field(min_length=1, max_length=10)
