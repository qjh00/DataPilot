"""DP-117（TC-117-06/09/11/12）：审计仓储与脱敏器单测。

只增不删不改（AR-T23）与脱敏（BR-126：禁口令/密钥/令牌/数据行/绝对路径）
的组件级验证；不依赖 API 层。
"""

from __future__ import annotations

import re
import sqlite3
from pathlib import Path

import pytest

from datapilot.infrastructure.db.connection import connect_metadata
from datapilot.infrastructure.db.migrations import apply_migrations
from datapilot.repositories.audit_repository import AuditRepository
from datapilot.services.audit_service import sanitize_detail


def _db(tmp_path: Path) -> Path:
    db_path = tmp_path / "data" / "metadata.db"
    conn = connect_metadata(db_path)
    try:
        apply_migrations(conn)
    finally:
        conn.close()
    return db_path


def _insert(conn: sqlite3.Connection, **overrides) -> str:
    conn.execute(
        "INSERT OR IGNORE INTO users (id, username, password_hash, salt, role,"
        " created_at, updated_at)"
        " VALUES ('u1', 'u1', 'h', 's', 'admin', ?, ?)",
        ("2026-12-10T00:00:00+00:00", "2026-12-10T00:00:00+00:00"),
    )
    params = {
        "actor_user_id": "u1",
        "action": "dataset.delete",
        "target_type": "dataset",
        "target_id": "d1",
        "result": "success",
        "detail_json": None,
    }
    params.update(overrides)
    return AuditRepository(conn).insert(**params)


# --------------------------------------------------------------------------
# TC-117-06：脱敏（BR-126）
# --------------------------------------------------------------------------


def test_tc117_06_sanitize_drops_sensitive_keys() -> None:
    cleaned = sanitize_detail(
        {
            "password": "p@ss",
            "token": "tok-123",
            "api_key": "sk-abc",
            "authorization": "Bearer x",
            "name": "ok",
        }
    )
    assert cleaned == {"name": "ok"}


def test_tc117_06_sanitize_redacts_absolute_paths() -> None:
    cleaned = sanitize_detail(
        {
            "path": "E:\\AI\\DataPilot\\backup\\pre_migration\\metadata.db",
            "note": "失败文件 /home/user/data/input.csv 被拒绝",
        }
    )
    assert cleaned["path"] == "metadata.db"
    assert "input.csv" in cleaned["note"]
    assert "/home/user/data" not in cleaned["note"]
    assert "E:\\AI" not in str(cleaned)


def test_tc117_06_sanitize_truncates_data_rows_and_long_values() -> None:
    long_text = "行数据;" * 200  # 疑似完整数据行的长值
    long_rows = [f"r{i}" for i in range(100)]
    cleaned = sanitize_detail({"note": long_text, "rows": long_rows})
    assert len(cleaned["note"]) <= 240
    assert len(cleaned["rows"]) <= 20
    assert "..." in cleaned["note"]


# --------------------------------------------------------------------------
# TC-117-11/12：actor 可空、时间口径、无 updated_at
# --------------------------------------------------------------------------


def test_tc117_11_insert_with_null_actor(tmp_path: Path) -> None:
    conn = connect_metadata(_db(tmp_path))
    try:
        row_id = _insert(
            conn,
            actor_user_id=None,
            action="auth.login_failed",
            target_type=None,
            target_id=None,
            result="fail",
        )
        row = conn.execute(
            "SELECT * FROM audit_logs WHERE id = ?", (row_id,)
        ).fetchone()
        assert row is not None
        assert row["actor_user_id"] is None
        assert row["result"] == "fail"
    finally:
        conn.close()


def test_tc117_12_created_at_utc_and_no_updated_at(tmp_path: Path) -> None:
    conn = connect_metadata(_db(tmp_path))
    try:
        row_id = _insert(conn)
        row = conn.execute(
            "SELECT created_at FROM audit_logs WHERE id = ?", (row_id,)
        ).fetchone()
        created_at = row["created_at"]
        assert "T" in created_at  # ISO 8601（utc_now_iso 口径）
        assert re.match(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}", created_at)
        columns = {
            r["name"]
            for r in conn.execute("PRAGMA table_info(audit_logs)")
        }
        assert "updated_at" not in columns  # 审计只增（05 §20.5）
    finally:
        conn.close()


# --------------------------------------------------------------------------
# TC-117-09：审计只增（AR-T23 接口 + 数据库双向）
# --------------------------------------------------------------------------


def test_tc117_09_db_trigger_rejects_update_delete(tmp_path: Path) -> None:
    conn = connect_metadata(_db(tmp_path))
    try:
        row_id = _insert(conn)
        with pytest.raises(sqlite3.DatabaseError):
            conn.execute(
                "UPDATE audit_logs SET result = 'fail' WHERE id = ?", (row_id,)
            )
        with pytest.raises(sqlite3.DatabaseError):
            conn.execute("DELETE FROM audit_logs WHERE id = ?", (row_id,))
        row = conn.execute(
            "SELECT result FROM audit_logs WHERE id = ?", (row_id,)
        ).fetchone()
        assert row is not None and row["result"] == "success"  # 行未被改动
    finally:
        conn.close()


def test_tc117_09_code_level_no_audit_mutators() -> None:
    import datapilot

    root = Path(datapilot.__file__).parent
    pattern = re.compile(
        r"UPDATE\s+audit_logs|DELETE\s+FROM\s+audit_logs", re.IGNORECASE
    )
    offenders = [
        str(py)
        for py in root.rglob("*.py")
        if pattern.search(py.read_text(encoding="utf-8"))
    ]
    assert offenders == []  # 源码零改删语句
    assert not hasattr(AuditRepository, "update")
    assert not hasattr(AuditRepository, "delete")
    assert not hasattr(AuditRepository, "update_audit")
    assert not hasattr(AuditRepository, "delete_audit")
