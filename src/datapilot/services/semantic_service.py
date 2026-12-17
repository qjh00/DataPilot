"""DP-012：语义服务——加载/展开指标定义。

把 metrics 表的结构化定义转成 QueryBuilder 可消费的字典映射。
纯确定性程序，只读元数据库。
"""

from __future__ import annotations

from pathlib import Path
from sqlite3 import Connection

from datapilot.domain.metrics.metric_definition import MetricDefinition
from datapilot.repositories.metadata_repository import MetadataRepository


def load_metrics_for_dataset(
    connection_or_path: Connection | Path | str,
    dataset_id: str,
    *,
    active_only: bool = True,
) -> dict[str, MetricDefinition]:
    """加载指定数据集的指标到内存 dict，key=metric_id。

    参数可以是 sqlite3.Connection（调用方控制事务）或路径（本函数自己开短连接）。
    """
    from datapilot.infrastructure.db.connection import connect_metadata

    if isinstance(connection_or_path, (Path, str)):
        ctx = connect_metadata(Path(connection_or_path))
        with ctx as conn:
            return _load(conn, dataset_id, active_only)
    else:
        return _load(connection_or_path, dataset_id, active_only)


def _load(conn: Connection, dataset_id: str, active_only: bool) -> dict[str, MetricDefinition]:
    repo = MetadataRepository(conn)
    metrics_list = repo.list_metrics_for_dataset(dataset_id, active_only=active_only)
    return {m.metric_id: m for m in metrics_list}
