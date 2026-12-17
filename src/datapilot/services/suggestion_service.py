"""FR-025 推荐问题生成（DP-059）：目录快照 → 示例问题文案，纯确定性。

SpecDD 规格：specs/19-increment-prd-fr025-suggested-questions.md §3.1/§3.2
（BR-047 确定性模板、BR-050 禁内部标识符、EX-045 空素材返回空列表）。
不调用大模型、不查询真实数据值、不拼 SQL。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from datapilot.api.errors import ApiError
from datapilot.domain.catalog import (
    CatalogField,
    CatalogMetric,
    DatasetCatalog,
)
from datapilot.infrastructure.db.connection import connect_metadata
from datapilot.repositories.metadata_repository import MetadataRepository

_MAX_SUGGESTIONS = 4


@dataclass(frozen=True, slots=True)
class Suggestion:
    id: str
    text: str


# (文案模板, 是否需要日期字段, 是否需要文本维度字段)
_TEMPLATES: tuple[tuple[str, bool, bool], ...] = (
    ("按月查看{metric}的变化趋势", True, False),
    ("各{dim}的{metric}合计", False, True),
    ("{metric}最高的5个{dim}", False, True),
    ("{metric}合计是多少", False, False),
)


def build_suggestions(catalog: DatasetCatalog) -> list[Suggestion]:
    """按固定模板拼装推荐问题（§3.1），同输入输出完全一致。

    指标名优先；无指标时以数值字段名替换 {指标}（Q3=A 降级）；
    无任何可用素材返回空列表（EX-045）。输出上限 4 条、按文本去重。
    """
    metric_names = [m.name for m in catalog.metrics if m.name]
    if not metric_names:
        metric_names = [
            f.name
            for f in catalog.fields
            if f.effective_type == "number" and f.name
        ]
    if not metric_names:
        return []

    dim_names = [
        f.name for f in catalog.fields if f.effective_type == "text" and f.name
    ]
    has_date = any(f.effective_type == "date" for f in catalog.fields)

    texts: list[str] = []
    dim_used = 0
    for slot, (template, needs_date, needs_dim) in enumerate(_TEMPLATES):
        if needs_date and not has_date:
            continue
        if needs_dim and not dim_names:
            continue
        metric = metric_names[slot % len(metric_names)]
        if needs_dim:
            dim = dim_names[dim_used % len(dim_names)]
            dim_used += 1
        else:
            dim = ""
        text = template.format(metric=metric, dim=dim)
        if text not in texts:
            texts.append(text)
        if len(texts) >= _MAX_SUGGESTIONS:
            break

    return [
        Suggestion(id=f"sug-{i + 1}", text=text)
        for i, text in enumerate(texts[:_MAX_SUGGESTIONS])
    ]


class SuggestionService:
    """FR-025 推荐问题查询（DP-060）：只读元数据派生，不接触数据行、不拼 SQL。"""

    def __init__(self, metadata_db_path: str) -> None:
        self._metadata_db = metadata_db_path

    def get_suggestions(self, dataset_id: str) -> dict[str, Any]:
        with connect_metadata(self._metadata_db) as conn:
            meta = MetadataRepository(conn)
            dataset = meta.get_dataset(dataset_id)
            if dataset is None:
                raise ApiError(404, "DATASET_NOT_FOUND", "数据集不存在")
            fields = meta.list_dataset_fields(dataset_id)
            metrics_list = meta.list_metrics_for_dataset(
                dataset_id, active_only=True
            )
        if dataset.status != "ready":
            # EX-047：目录未就绪返回空列表，不阻塞页面
            return {"dataset_id": dataset_id, "items": []}
        catalog = DatasetCatalog(
            dataset_id=dataset.id,
            fields=tuple(
                CatalogField(f.id, f.source_name, f.effective_type)
                for f in fields
            ),
            metrics=tuple(
                CatalogMetric(m.metric_id, m.name) for m in metrics_list
            ),
        )
        return {
            "dataset_id": dataset_id,
            "items": [
                {"id": s.id, "text": s.text}
                for s in build_suggestions(catalog)
            ],
        }
