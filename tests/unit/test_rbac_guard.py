"""DP-115 RbacGuard 权限矩阵单元测试（TC-115-05，FR-071 表 / BR-122）。

口径：操作类别×角色纯判定与 FR-071 权限矩阵逐格一致；未知角色一律拒绝（fail-closed）。
"""

from __future__ import annotations

import pytest

from datapilot.services.rbac_guard import (
    ALLOWED_ROLES,
    OperationCategory,
    role_allowed,
)

EXPECTED = {
    OperationCategory.READ: {"admin", "analyst", "viewer"},
    OperationCategory.UPLOAD: {"admin", "analyst"},
    OperationCategory.DATASET_MANAGE: {"admin", "analyst"},
    OperationCategory.METRIC_WRITE: {"admin", "analyst"},
    OperationCategory.ADMIN: {"admin"},
}


def test_role_matrix_matches_prd_table() -> None:
    """TC-115-05：5 操作类别 × 3 角色逐格与 FR-071 表一致。"""
    for category, roles in EXPECTED.items():
        for role in ("admin", "analyst", "viewer"):
            assert role_allowed(category, role) is (role in roles), (category, role)


def test_unknown_role_always_denied() -> None:
    """安全边界：未知/伪造角色一律拒绝（fail-closed）。"""
    for category in OperationCategory:
        assert role_allowed(category, "superuser") is False
        assert role_allowed(category, "") is False


def test_matrix_is_hardcoded_constant() -> None:
    """权限矩阵为硬编码常量（防配置漂移），覆盖全部操作类别。"""
    assert set(ALLOWED_ROLES) == set(OperationCategory)
    assert all(isinstance(roles, frozenset) for roles in ALLOWED_ROLES.values())


@pytest.mark.parametrize(
    "category,role,expected",
    [
        (OperationCategory.READ, "viewer", True),
        (OperationCategory.UPLOAD, "viewer", False),
        (OperationCategory.DATASET_MANAGE, "viewer", False),
        (OperationCategory.METRIC_WRITE, "viewer", False),
        (OperationCategory.ADMIN, "analyst", False),
        (OperationCategory.ADMIN, "admin", True),
    ],
)
def test_key_cells(category: OperationCategory, role: str, expected: bool) -> None:
    """TC-115-05：关键格（查看者写操作全拒、账号管理仅管理员）显式断言。"""
    assert role_allowed(category, role) is expected
