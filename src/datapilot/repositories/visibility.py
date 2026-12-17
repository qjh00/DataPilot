"""DP-116：仓储层可见性过滤统一口径（05 §20.4，DEC-20261210-106）。

可见 = owner_user_id = actor 或 visibility = 'team' 或 actor 是 admin；
visibility 为 NULL 视同 private（DEC-20261210-100 失败安全：漏写只会更封闭）。
条件全部参数化，不拼接用户输入；SQL 片段与 OwnershipGuard 判定同口径（测试互证）。
"""

from __future__ import annotations

from datapilot.services.session_service import SessionContext


def visibility_condition(
    actor: SessionContext, *, dataset_alias: str = "d"
) -> tuple[str, list]:
    """返回（参数化 SQL 片段, 绑定参数）：注入列表查询的 WHERE/JOIN 条件。"""
    return (
        f"({dataset_alias}.owner_user_id = ?"
        f" OR {dataset_alias}.visibility = 'team'"
        f" OR ? = 'admin')",
        [actor.user_id, actor.role],
    )
