"""DP-115：RBAC（Role-Based Access Control，基于角色的访问控制）判定（FR-071/BR-122）。

操作类别 × 角色纯判定，矩阵硬编码防配置漂移；未知角色一律拒绝（fail-closed）。
只做角色粗粒度判定，资源归属细粒度归 OwnershipGuard。
"""

from __future__ import annotations

from enum import StrEnum


class OperationCategory(StrEnum):
    READ = "read"  # 查看/提问/生成报告/导出（FR-071 表第 1 行）
    UPLOAD = "upload"  # 上传数据集
    DATASET_MANAGE = "dataset_manage"  # 删除/替换/修改字段类型/共享设置
    METRIC_WRITE = "metric_write"  # 指标配置/修改
    ADMIN = "admin"  # 账号管理、审计查看


# FR-071 权限矩阵（硬编码）：操作类别 → 允许角色。
# "仅自己 owner 的"细粒度格由 OwnershipGuard 二次判定，此处不放行 viewer。
ALLOWED_ROLES: dict[OperationCategory, frozenset[str]] = {
    OperationCategory.READ: frozenset({"admin", "analyst", "viewer"}),
    OperationCategory.UPLOAD: frozenset({"admin", "analyst"}),
    OperationCategory.DATASET_MANAGE: frozenset({"admin", "analyst"}),
    OperationCategory.METRIC_WRITE: frozenset({"admin", "analyst"}),
    OperationCategory.ADMIN: frozenset({"admin"}),
}


def role_allowed(category: OperationCategory, role: str) -> bool:
    """角色是否允许该操作类别；未知角色一律 False。"""
    return role in ALLOWED_ROLES[category]
