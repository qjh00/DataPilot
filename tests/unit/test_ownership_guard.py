"""DP-115 OwnershipGuard 归属/共享判定单元测试（TC-115-01～04，BR-124/125）。

口径：可见 = owner 或 admin 或 visibility='team'；可写 = owner 或 admin（可见 ≠ 可改）；
visibility NULL 视同 private（DEC-20261210-100 失败安全：漏写只会更封闭）；
dataset 不存在按不可见处理（Q-D115-A 404 口径）。
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from datapilot.infrastructure.db.connection import connect_metadata
from datapilot.infrastructure.db.migrations import apply_migrations
from datapilot.services.ownership_guard import OwnershipGuard
from datapilot.services.session_service import SessionContext

T = "2026-12-01T00:00:00+00:00"


def _actor(user_id: str, role: str) -> SessionContext:
    return SessionContext(
        session_id="s1", user_id=user_id, role=role, status="active",
        must_change_password=False,
    )


def _open(tmp_path: Path) -> sqlite3.Connection:
    conn = connect_metadata(tmp_path / "data" / "metadata.db")
    apply_migrations(conn)
    for uid, role in (("u-owner", "analyst"), ("u-admin", "admin"), ("u-other", "analyst")):
        conn.execute(
            "INSERT INTO users (id, username, password_hash, salt, role, created_at,"
            " updated_at) VALUES (?, ?, 'h', 's', ?, ?, ?)",
            (uid, uid, role, T, T),
        )
    conn.execute(
        "INSERT INTO source_files (id, original_name, stored_relative_path,"
        " size_bytes, mime_type, sha256, created_at)"
        " VALUES ('sf1','o.csv','data/o.csv',1,'text/csv',?,?)",
        ("a" * 64, T),
    )
    for did, owner, visibility in (
        ("d-private", "u-owner", "private"),
        ("d-team", "u-owner", "team"),
        ("d-null", "u-owner", None),
    ):
        conn.execute(
            "INSERT INTO datasets (id, source_file_id, name, kind, status,"
            " created_at, updated_at, owner_user_id, visibility)"
            " VALUES (?, 'sf1', ?, 'business', 'ready', ?, ?, ?, ?)",
            (did, f"数据{did}", T, T, owner, visibility),
        )
    conn.commit()
    return conn


def test_check_visible_matrix(tmp_path: Path) -> None:
    """TC-115-01：owner（private 可见）/admin（全可见）/他者（private 不可见、team 可见）。"""
    conn = _open(tmp_path)
    try:
        guard = OwnershipGuard(tmp_path / "data" / "metadata.db")
        owner = _actor("u-owner", "analyst")
        admin = _actor("u-admin", "admin")
        other = _actor("u-other", "analyst")

        assert guard.check_visible(owner, "d-private") is True
        assert guard.check_visible(admin, "d-private") is True
        assert guard.check_visible(other, "d-private") is False
        assert guard.check_visible(other, "d-team") is True
    finally:
        conn.close()


def test_check_writable_visible_but_not_writable(tmp_path: Path) -> None:
    """TC-115-02：他者 team 可见但不可写（可见 ≠ 可改）；owner/admin 可写。"""
    conn = _open(tmp_path)
    try:
        guard = OwnershipGuard(tmp_path / "data" / "metadata.db")
        owner = _actor("u-owner", "analyst")
        admin = _actor("u-admin", "admin")
        other = _actor("u-other", "analyst")

        assert guard.check_writable(owner, "d-team") is True
        assert guard.check_writable(admin, "d-team") is True
        assert guard.check_writable(other, "d-team") is False
        assert guard.check_writable(other, "d-private") is False
    finally:
        conn.close()


def test_missing_dataset_treated_as_invisible(tmp_path: Path) -> None:
    """TC-115-03：dataset 不存在按不可见处理（404 口径），不泄露内部状态。"""
    conn = _open(tmp_path)
    try:
        guard = OwnershipGuard(tmp_path / "data" / "metadata.db")
        admin = _actor("u-admin", "admin")

        assert guard.check_visible(admin, "d-404") is False
        assert guard.check_writable(admin, "d-404") is False
    finally:
        conn.close()


def test_null_visibility_equals_private(tmp_path: Path) -> None:
    """TC-115-04：visibility NULL（存量/漏写）视同 private，失败安全方向。"""
    conn = _open(tmp_path)
    try:
        guard = OwnershipGuard(tmp_path / "data" / "metadata.db")
        owner = _actor("u-owner", "analyst")
        other = _actor("u-other", "analyst")

        assert guard.check_visible(owner, "d-null") is True
        assert guard.check_visible(other, "d-null") is False  # 不会更开放
        assert guard.check_writable(other, "d-null") is False
    finally:
        conn.close()
