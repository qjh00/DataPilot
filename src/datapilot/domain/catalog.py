"""模型可见的数据集目录快照：只包含字段和指标的最小必要信息。"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class CatalogField:
    field_id: str
    name: str
    effective_type: str  # 当前生效类型（未手动修正时 = 推断类型）
    date_min: str | None = None
    date_max: str | None = None


@dataclass(frozen=True, slots=True)
class CatalogMetric:
    metric_id: str
    name: str
    revision: int | None = None  # DP-073：当前版本号（无版本记录时 None）


@dataclass(frozen=True, slots=True)
class DatasetCatalog:
    dataset_id: str
    fields: tuple[CatalogField, ...]
    metrics: tuple[CatalogMetric, ...]

    def field_ids(self) -> frozenset[str]:
        return frozenset(f.field_id for f in self.fields)

    def metric_ids(self) -> frozenset[str]:
        return frozenset(m.metric_id for m in self.metrics)


@dataclass(frozen=True, slots=True)
class RelationScope:
    """一条已声明关联的服务端视图（V1.2 / Q13=A 模型只能点名 id）。"""

    id: str
    left_dataset_id: str
    right_dataset_id: str
    left_field_id: str
    right_field_id: str
    join_type: str  # LEFT / INNER

    def endpoints(self) -> frozenset[str]:
        return frozenset({self.left_dataset_id, self.right_dataset_id})


@dataclass(frozen=True, slots=True)
class QueryScope:
    """会话数据集范围快照（BR-044）：1 主 + ≤2 关联。"""

    primary_dataset_id: str
    dataset_ids: frozenset[str]
    relations: tuple[RelationScope, ...] = ()
