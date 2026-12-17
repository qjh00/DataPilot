"""REM-05：会话创建人迁移、列表与所有权判定。"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from datapilot.infrastructure.db.connection import connect_metadata
from datapilot.infrastructure.db.migrations import (
    apply_migrations,
    rollback_migration,
)
from datapilot.repositories.run_repository import RunRepository
from datapilot.services.ownership_guard import OwnershipGuard
from datapilot.services.session_service import SessionContext

T = "2026-12-15T00:00:00+00:00"


def _actor(uid: str, role: str = "analyst") -> SessionContext:
    return SessionContext(
        session_id="auth-" + uid, user_id=uid, role=role, status="active",
        must_change_password=False,
    )


def _seed(conn: sqlite3.Connection, *, with_users: bool = True) -> None:
    if with_users:
        for uid, role in (("u-a", "analyst"), ("u-b", "analyst"), ("u-admin", "admin")):
            conn.execute(
                "INSERT OR IGNORE INTO users"
                " (id, username, password_hash, salt, role, created_at, updated_at)"
                " VALUES (?, ?, 'h', 's', ?, ?, ?)",
                (uid, uid, role, T, T),
            )
    conn.execute(
        "INSERT INTO source_files (id, original_name, stored_relative_path, size_bytes,"
        " mime_type, sha256, created_at) VALUES ('sf','o.csv','o.csv',1,'text/csv',?,?)",
        ("a" * 64, T),
    )
    conn.execute(
        "INSERT INTO datasets (id, source_file_id, name, kind, status, created_at,"
        " updated_at, owner_user_id, visibility) VALUES ('d-team','sf','共享','business',"
        " 'ready', ?, ?, 'u-a', 'team')",
        (T, T),
    )
    for sid, owner in (("ses-a", "u-a"), ("ses-b", "u-b"), ("ses-legacy", None)):
        conn.execute(
            "INSERT INTO analysis_sessions (id, dataset_id, status, created_at, updated_at,"
            " created_by) VALUES (?, 'd-team', 'ACTIVE', ?, ?, ?)",
            (sid, T, T, owner),
        )
        conn.execute(
            "INSERT INTO conversation_turns (id, session_id, sequence, user_question, created_at)"
            " VALUES (?, ?, 1, ?, ?)",
            ("turn-" + sid, sid, "我的问题 " + sid, T),
        )
    conn.commit()


def test_migration_adds_created_by_and_preserves_legacy_null(tmp_path: Path) -> None:
    conn = connect_metadata(tmp_path / "data" / "metadata.db")
    try:
        applied = apply_migrations(conn)
        assert "0015" in applied
        columns = {r["name"] for r in conn.execute("PRAGMA table_info(analysis_sessions)")}
        assert "created_by" in columns
        _seed(conn)
        row = conn.execute(
            "SELECT created_by FROM analysis_sessions WHERE id='ses-legacy'"
        ).fetchone()
        assert row["created_by"] is None
        assert apply_migrations(conn) == []
    finally:
        conn.close()


def test_session_owner_matrix_and_dataset_visibility(tmp_path: Path) -> None:
    conn = connect_metadata(tmp_path / "data" / "metadata.db")
    try:
        apply_migrations(conn)
        _seed(conn)
        guard = OwnershipGuard(tmp_path / "data" / "metadata.db")
        assert guard.check_session_access(_actor("u-a"), "ses-a") is True
        assert guard.check_session_access(_actor("u-b"), "ses-a") is False
        assert guard.check_session_access(_actor("u-b"), "ses-b") is True
        assert guard.check_session_access(_actor("u-a"), "ses-legacy") is False
        assert guard.check_session_access(_actor("u-admin", "admin"), "ses-legacy") is True
        assert guard.check_session_access(_actor("u-admin", "admin"), "ses-a") is True
    finally:
        conn.close()


def test_repository_list_only_returns_owned_visible_sessions(tmp_path: Path) -> None:
    conn = connect_metadata(tmp_path / "data" / "metadata.db")
    try:
        apply_migrations(conn)
        _seed(conn)
        repo = RunRepository(conn)
        rows, total = repo.list_sessions_for_user(user_id="u-a", limit=20, offset=0)
        assert total == 1
        assert [r["id"] for r in rows] == ["ses-a"]
        assert rows[0]["first_question"] == "我的问题 ses-a"
        assert rows[0]["turn_count"] == 1
    finally:
        conn.close()


def test_http_create_list_and_cross_account_access(tmp_path: Path) -> None:
    from datapilot.config import Settings
    from tests.conftest import make_test_client

    settings = Settings(workspace_root=tmp_path, _env_file=None)
    with (
        make_test_client(settings, role="analyst", user_id="u-a") as ca,
        make_test_client(settings, role="analyst", user_id="u-b") as cb,
        make_test_client(settings, role="admin", user_id="u-admin") as admin,
    ):
        conn = connect_metadata(tmp_path / "data" / "metadata.db")
        try:
            _seed(conn)
            conn.execute("UPDATE datasets SET status='ready', kind='business' WHERE id='d-team'")
            conn.commit()
        finally:
            conn.close()

        created = ca.post("/api/v1/sessions", json={"dataset_id": "d-team"})
        assert created.status_code == 201, created.text
        sid = created.json()["session_id"]
        listed = ca.get("/api/v1/sessions?dataset_id=d-team")
        assert listed.status_code == 200
        assert listed.json()["total"] == 2  # 种子 ses-a + 本次新建会话
        assert any(item["session_id"] == sid for item in listed.json()["items"])

        assert cb.get("/api/v1/sessions").json()["total"] == 1  # ses-b
        for method, path, body in (
            ("GET", f"/api/v1/sessions/{sid}", None),
            ("GET", f"/api/v1/sessions/{sid}/turns", None),
            ("POST", f"/api/v1/sessions/{sid}/turns",
             {"question": "越权", "client_turn_id": "rem05-b"}),
            ("POST", f"/api/v1/sessions/{sid}/turns",
             {"question": "越权重置", "client_turn_id": "rem05-b-reset",
              "reset_context": True}),
            ("POST", f"/api/v1/sessions/{sid}/switch", {"dataset_id": "d-team"}),
            ("GET", f"/api/v1/sessions/{sid}/scope", None),
            ("PUT", f"/api/v1/sessions/{sid}/scope",
             {"primary_dataset_id": "d-team", "joined": []}),
        ):
            response = cb.request(method, "/api/v1" + path, json=body)
            assert response.status_code == 404, (method, path, response.text)

        assert admin.get(f"/api/v1/sessions/{sid}").status_code == 200
        assert admin.get("/api/v1/sessions/ses-legacy").status_code == 200
        assert admin.get("/api/v1/sessions").json()["total"] == 0


def test_down_migration_preserves_sessions_and_turns(tmp_path: Path) -> None:
    conn = connect_metadata(tmp_path / "data" / "metadata.db")
    try:
        apply_migrations(conn)
        _seed(conn)
        assert rollback_migration(conn, version="0015") == "0015"
        columns = {r["name"] for r in conn.execute("PRAGMA table_info(analysis_sessions)")}
        assert "created_by" not in columns
        assert conn.execute("SELECT COUNT(*) FROM analysis_sessions").fetchone()[0] == 3
        assert conn.execute("SELECT COUNT(*) FROM conversation_turns").fetchone()[0] == 3
    finally:
        conn.close()
