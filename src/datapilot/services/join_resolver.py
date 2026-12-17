"""DP-055 关联解析：QueryScope 声明 → ExecutionJoin 内部标识符三元组。

确定性纯函数（零模型参与）。输入是服务端登记的关联声明（RelationScope）与
执行目录（ExecutionCatalog），输出供 QueryBuilder 编译 JOIN、QueryPolicy
做 AST 等价校验共用。规则：
- 字段必须真实属于声明端点数据集的执行目录（防跨数据集错挂）；
- 关联必须构成从主数据集出发的连通树（每条恰好引入一个新数据集），
  断裂/悬空 → JOIN_NOT_DECLARED，成环/重复引入 → JOIN_NOT_SUPPORTED。
"""
from __future__ import annotations

from collections.abc import Sequence

from datapilot.domain.catalog import QueryScope
from datapilot.domain.query.query_plan import (
    JOIN_NOT_DECLARED,
    JOIN_NOT_SUPPORTED,
    ExecutionCatalog,
    ExecutionJoin,
    QueryBuildError,
    QueryPolicyViolation,
)


def _to_execution_join(
    rel, catalogs_by_table: dict[str, ExecutionCatalog]
) -> ExecutionJoin:
    """声明 → 内部标识符三元组；字段/数据集不匹配执行目录即拒绝。"""
    by_dataset: dict[str, ExecutionCatalog] = {
        c.dataset_id: c for c in catalogs_by_table.values()
    }
    left_cat = by_dataset.get(rel.left_dataset_id)
    right_cat = by_dataset.get(rel.right_dataset_id)
    if left_cat is None or right_cat is None:
        raise QueryBuildError(
            f"关联 {rel.id!r} 的端点数据集缺少执行目录"
        )
    left_field = left_cat.field(rel.left_field_id)  # 未知 → QueryBuildError
    right_field = right_cat.field(rel.right_field_id)
    return ExecutionJoin(
        relation_id=rel.id,
        left_table=left_cat.internal_table_name,
        left_column=left_field.internal_name,
        right_table=right_cat.internal_table_name,
        right_column=right_field.internal_name,
        join_type=rel.join_type,
    )


def resolve_execution_joins(
    scope: QueryScope,
    catalogs: Sequence[ExecutionCatalog],
    relation_ids: Sequence[str],
) -> tuple[ExecutionJoin, ...]:
    """把 intent 引用的关联解析为 BFS（广度优先：从主表逐层补列）顺序的三元组。"""
    catalogs_by_table = {c.internal_table_name: c for c in catalogs}
    rels_by_id = {r.id: r for r in scope.relations}

    chosen = []
    for rid in relation_ids:
        rel = rels_by_id.get(rid)
        if rel is None:
            raise QueryBuildError(f"未知 relation_id: {rid!r}")
        chosen.append(rel)

    tree: set[str] = {scope.primary_dataset_id}
    out: list[ExecutionJoin] = []
    remaining = list(chosen)
    while remaining:
        progressed = False
        for rel in list(remaining):
            ends = rel.endpoints()
            if not (ends & tree):
                continue  # 还没接到主表链，等下一轮
            if ends <= tree:
                raise QueryPolicyViolation(
                    f"关联 {rel.id!r} 不引入新数据集（成环/重复）",
                    code=JOIN_NOT_SUPPORTED,
                )
            out.append(_to_execution_join(rel, catalogs_by_table))
            tree |= ends
            remaining.remove(rel)
            progressed = True
        if not progressed:
            raise QueryPolicyViolation(
                "关联链断裂：存在未连接主数据集的关联",
                code=JOIN_NOT_DECLARED,
            )
    return tuple(out)
