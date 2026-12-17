"""DP-113 backfill_legacy_ownership 幂等例程单元测试。

口径：仅回填"两列都未标记"（owner_user_id IS NULL 且 visibility IS NULL）
的存量行；重复调用结果不变；无管理员时不归 owner。
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from datapilot.infrastructure.db.connection import connect_metadata
from datapilot.infrastructure.db.migrations import (
    apply_migrations,
    backfill_legacy_ownership,
)

T = "2026-12-01T00:00:00+00:00"


def _seed(conn: sqlite3.Connection) -> None:
    conn.execute(
        "INSERT INTO source_files (id, original_name, stored_relative_path, size_bytes,"
        " mime_type, sha256, created_at) VALUES ('sf1','o.csv','data/o.csv',1,"
        "'text/csv',?,?)",
        ("a" * 64, T),
    )
    for did in ("d1", "d2"):
        conn.execute(
            "INSERT INTO datasets (id, source_file_id, name, kind, status,"
            " created_at, updated_at) VALUES (?, 'sf1', ?, 'business', 'ready', ?, ?)",
            (did, f"数据{did}", T, T),
        )


def _open(tmp_path: Path) -> sqlite3.Connection:
    conn = connect_metadata(tmp_path / "data" / "metadata.db")
    apply_migrations(conn)
    return conn


def test_backfill_marks_team_and_assigns_first_admin(tmp_path: Path) -> None:
    conn = _open(tmp_path)
    try:
        _seed(conn)
        conn.execute(
            "INSERT INTO users (id, username, password_hash, salt, role, created_at,"
            " updated_at) VALUES ('u1','a','h','s','admin',?,?)",
            (T, T),
        )
        result = backfill_legacy_ownership(conn)
        assert result == {"visibility_marked": 2, "owner_assigned": 2}
        assert {
            row["owner_user_id"] for row in conn.execute("SELECT owner_user_id FROM datasets")
        } == {"u1"}
    finally:
        conn.close()


def test_backfill_is_idempotent_across_repeats(tmp_path: Path) -> None:
    conn = _open(tmp_path)
    try:
        _seed(conn)
        conn.execute(
            "INSERT INTO users (id, username, password_hash, salt, role, created_at,"
            " updated_at) VALUES ('u1','a','h','s','admin',?,?)",
            (T, T),
        )
        backfill_legacy_ownership(conn)
        for _ in range(3):
            assert backfill_legacy_ownership(conn) == {
                "visibility_marked": 0,
                "owner_assigned": 0,
            }
    finally:
        conn.close()


def test_backfill_without_admin_only_marks_team(tmp_path: Path) -> None:
    conn = _open(tmp_path)
    try:
        _seed(conn)
        result = backfill_legacy_ownership(conn)
        assert result == {"visibility_marked": 2, "owner_assigned": 0}
        assert {
            row["owner_user_id"] for row in conn.execute("SELECT owner_user_id FROM datasets")
        } == {None}
    finally:
        conn.close()
