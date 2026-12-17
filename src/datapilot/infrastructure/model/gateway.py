"""模型网关抽象：只暴露结构化结果与可审计元数据。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol

from datapilot.domain.catalog import DatasetCatalog
from datapilot.domain.schemas import ModelOutput


@dataclass(frozen=True, slots=True)
class ModelResult:
    # output 仅 analyze 链路使用；explain/报告解读走 raw_text（output=None）
    output: ModelOutput | None
    model_id: str
    prompt_id: str
    prompt_version: str
    prompt_sha256: str
    duration_ms: int
    usage: dict[str, int | None]
    raw_text: str


class ModelGateway(Protocol):
    def analyze(
        self,
        question: str,
        catalog: DatasetCatalog,
        context: str = "",
        repair_feedback: str = "",
        relations: str = "",
        extra_catalogs: tuple[DatasetCatalog, ...] = (),
        disable_thinking: bool = False,
    ) -> ModelResult: ...

    def explain(
        self,
        user_question: str,
        result_summary: dict[str, Any],
        *,
        timeout_seconds: int = 90,
    ) -> ModelResult: ...
