"""DP-123 仓储层归属/共享字段单测（TC-123-01 / TC-123-02）。

- TC-123-01：`_row_to_dataset` 映射 owner_user_id / visibility；`Dataset` 模型带默认值，
  旧构造点（不传这两字段）不破坏。
- TC-123-02：`list_owner_usernames` LEFT JOIN users 正确返回用户名；owner 缺失→None；
  `update_visibility` 落库并更新 updated_at。
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from datapilot.domain.models import Dataset
from datapilot.infrastructure.db.migrations import apply_migrations
from datapilot.repositories.metadata_repository import MetadataRepository

TS = "2026-12-11T10:00:00+00:00"


def _make_conn(tmp_path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(tmp_path / "metadata.db"))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = OFF")
    apply_migrations(conn)
    return conn


def _seed_user(conn: sqlite3.Connection, user_id: str, username: str) -> None:
    conn.execute(
        "INSERT OR IGNORE INTO users (id, username, password_hash, salt, role, status,"
        " must_change_password, failed_login_count, locked_until, created_at, updated_at)"
        " VALUES (?, ?, 'h', 's', 'analyst', 'active', 0, 0, NULL, ?, ?)",
        (user_id, username, TS, TS),
    )


def _seed_dataset(
    conn: sqlite3.Connection,
    dataset_id: str,
    owner: str | None,
    visibility: str | None,
) -> None:
    conn.execute(
        "INSERT OR IGNORE INTO source_files (id, original_name, stored_relative_path,"
        " size_bytes, mime_type, sha256, created_at)"
        " VALUES ('sf1','o.csv','data/o.csv',1,'text/csv',?,?)",
        ("a" * 64, TS),
    )
    conn.execute(
        "INSERT INTO datasets (id, source_file_id, name, kind, status,"
        " created_at, updated_at, owner_user_id, visibility)"
        " VALUES (?, 'sf1', ?, 'business', 'ready', ?, ?, ?, ?)",
        (dataset_id, dataset_id, TS, TS, owner, visibility),
    )


# --------------------------------------------------------------------------
# TC-123-01：_row_to_dataset 映射 owner_user_id / visibility + 模型默认值兼容
# --------------------------------------------------------------------------


def test_row_to_dataset_maps_owner_and_visibility(tmp_path: Path) -> None:
    conn = _make_conn(tmp_path)
    _seed_dataset(conn, "ds1", "ua", "team")
    _seed_dataset(conn, "ds2", None, None)  # 存量未标记
    conn.commit()

    repo = MetadataRepository(conn)
    d1 = repo.get_dataset("ds1")
    assert d1 is not None
    assert d1.owner_user_id == "ua"
    assert d1.visibility == "team"

    d2 = repo.get_dataset("ds2")
    assert d2 is not None
    assert d2.owner_user_id is None
    assert d2.visibility is None


def test_dataset_model_defaults_keep_legacy_construction() -> None:
    """旧构造点不传 owner_user_id/visibility 仍可构造（带默认值，不破坏）。"""
    d = Dataset(
        id="x",
        source_file_id="sf",
        name="n",
        kind="business",
        sheet_name=None,
        status="ready",
        row_count=1,
        column_count=1,
        internal_table_name=None,
        data_version=1,
        created_at=TS,
        updated_at=TS,
    )
    assert d.owner_user_id is None
    assert d.visibility is None


# --------------------------------------------------------------------------
# TC-123-02：list_owner_usernames LEFT JOIN + update_visibility
# --------------------------------------------------------------------------


def test_list_owner_usernames_left_join(tmp_path: Path) -> None:
    conn = _make_conn(tmp_path)
    _seed_user(conn, "ua", "alice")
    _seed_user(conn, "ub", "bob")
    _seed_dataset(conn, "ds-a", "ua", "private")
    _seed_dataset(conn, "ds-b", "ub", "team")
    _seed_dataset(conn, "ds-orphan", None, None)  # owner 缺失
    conn.commit()

    repo = MetadataRepository(conn)
    names = repo.list_owner_usernames(["ds-a", "ds-b", "ds-orphan", "no-such"])
    assert names == {
        "ds-a": "alice",
        "ds-b": "bob",
        "ds-orphan": None,
        # no-such 不在结果中（IN 过滤）
    }
    assert "no-such" not in names


def test_list_owner_usernames_empty_input(tmp_path: Path) -> None:
    conn = _make_conn(tmp_path)
    repo = MetadataRepository(conn)
    assert repo.list_owner_usernames([]) == {}


def test_update_visibility_persists(tmp_path: Path) -> None:
    conn = _make_conn(tmp_path)
    _seed_user(conn, "ua", "alice")
    _seed_dataset(conn, "ds1", "ua", "private")
    conn.commit()

    before = conn.execute(
        "SELECT updated_at FROM datasets WHERE id = 'ds1'"
    ).fetchone()["updated_at"]

    MetadataRepository(conn).update_visibility("ds1", "team")
    conn.commit()

    row = conn.execute(
        "SELECT visibility, updated_at FROM datasets WHERE id = 'ds1'"
    ).fetchone()
    assert row["visibility"] == "team"
    assert row["updated_at"] != before  # updated_at 被刷新


def test_update_visibility_no_such_row_is_noop(tmp_path: Path) -> None:
    conn = _make_conn(tmp_path)
    # 不存在的数据集：不抛错（调用方靠鉴权 404 兜底；仓储只负责写）
    MetadataRepository(conn).update_visibility("no-such", "team")
    conn.commit()
    assert (
        conn.execute("SELECT COUNT(*) AS c FROM datasets WHERE id = 'no-such'").fetchone()["c"]
        == 0
    )
