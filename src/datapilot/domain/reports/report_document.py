"""FR-068 报告文档模型（生成中间产物，供组装与持久化）。

ReportDocument 由 generate_report_document 产出：
- slots/sections/queries 是确定性查询与受限解读结果（落 reports.slots_json）
- markdown/csv_text/pngs 是三件套内容（写 exports/reports/{id}/）
- report_hash 只覆盖确定性查询产物（BR-114 同源校验，不含模型文本与生成时间）
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class ReportDocument:
    status: str                      # SUCCEEDED / EMPTY / FAILED
    period_type: str
    period_start: str
    period_end: str
    slots: list[dict]
    sections: list[dict]
    charts: list[dict] = field(default_factory=list)
    markdown: str = ""
    csv_text: str = ""
    pngs: dict[str, bytes] = field(default_factory=dict)
    report_hash: str = ""
    prompt_id: str | None = None
    prompt_version: str | None = None
    prompt_hash: str | None = None
    warnings: list[str] = field(default_factory=list)
    error_code: str | None = None
    error_detail: str | None = None
