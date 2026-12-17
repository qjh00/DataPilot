import shutil
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from datapilot.app import create_app
from datapilot.config import Settings
from datapilot.infrastructure.db.connection import connect_metadata, transaction
from datapilot.infrastructure.db.migrations import (
    DEFAULT_MIGRATIONS_DIR,
    MigrationChecksumError,
    MigrationError,
    apply_migrations,
)
from datapilot.repositories.metadata_repository import MetadataRepository

MVP_TABLES = {
    "source_files",
    "datasets",
    "dataset_fields",
    "metrics",
    "analysis_sessions",
    "conversation_turns",
    "runs",
    "run_events",
    "result_artifacts",
    "upload_sessions",
}


def _connect(tmp_path: Path) -> sqlite3.Connection:
    return connect_metadata(tmp_path / "data" / "metadata.db")


def test_fresh_migration_creates_all_mvp_tables(tmp_path: Path) -> None:
    conn = _connect(tmp_path)
    try:
        applied = apply_migrations(conn)

        assert applied == ["0001", "0002", "0003", "0004", "0005", "0006", "0007", "0008", "0009", "0010", "0011", "0012", "0013", "0014", "0015"]
        tables = {
            row["name"]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
        assert MVP_TABLES <= tables
        assert "metric_revisions" in tables  # DP-070
        assert "eval_summaries" in tables  # DP-081
        assert "reports" in tables  # DP-106（FR-068）
        count = conn.execute(
            "SELECT COUNT(*) AS count FROM schema_migrations"
        ).fetchone()["count"]
        assert count == 15
    finally:
        conn.close()


def test_migrations_are_idempotent(tmp_path: Path) -> None:
    conn = _connect(tmp_path)
    try:
        assert apply_migrations(conn) == ["0001", "0002", "0003", "0004", "0005", "0006", "0007", "0008", "0009", "0010", "0011", "0012", "0013", "0014", "0015"]
        assert apply_migrations(conn) == []

        count = conn.execute(
            "SELECT COUNT(*) AS count FROM schema_migrations"
        ).fetchone()["count"]
        assert count == 15
    finally:
        conn.close()


def test_modified_applied_migration_is_rejected(tmp_path: Path) -> None:
    migrations_dir = tmp_path / "migrations"
    shutil.copytree(DEFAULT_MIGRATIONS_DIR, migrations_dir)

    conn = _connect(tmp_path)
    try:
        apply_migrations(conn, migrations_dir)
        target = migrations_dir / "0001_initial.sql"
        target.write_text(
            target.read_text(encoding="utf-8") + "\n-- tampered\n",
            encoding="utf-8",
        )

        with pytest.raises(MigrationChecksumError):
            apply_migrations(conn, migrations_dir)
    finally:
        conn.close()


def test_failed_migration_rolls_back_all_statements(tmp_path: Path) -> None:
    migrations_dir = tmp_path / "migrations"
    migrations_dir.mkdir()
    (migrations_dir / "0001_bad.sql").write_text(
        "CREATE TABLE should_rollback (id TEXT);\n"
        "CREATE TABLE broken (;\n",
        encoding="utf-8",
    )

    conn = _connect(tmp_path)
    try:
        with pytest.raises(MigrationError):
            apply_migrations(conn, migrations_dir)

        tables = {
            row["name"]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
        assert "should_rollback" not in tables
        count = conn.execute(
            "SELECT COUNT(*) AS count FROM schema_migrations"
        ).fetchone()["count"]
        assert count == 0
    finally:
        conn.close()


def test_foreign_keys_are_enforced(tmp_path: Path) -> None:
    conn = _connect(tmp_path)
    try:
        apply_migrations(conn)

        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                """
                INSERT INTO datasets
                    (id, source_file_id, name, kind, status, created_at, updated_at)
                VALUES
                    ('d1', 'missing-source', 'orders', 'business', 'ready',
                     '2026-12-04T00:00:00+00:00', '2026-12-04T00:00:00+00:00')
                """
            )
    finally:
        conn.close()


def test_repository_transaction_rolls_back(tmp_path: Path) -> None:
    conn = _connect(tmp_path)
    try:
        apply_migrations(conn)
        repository = MetadataRepository(conn)

        with pytest.raises(RuntimeError):
            with transaction(conn):
                repository.create_source_file(
                    original_name="orders.csv",
                    stored_relative_path="data/uploads/orders.csv",
                    size_bytes=10,
                    mime_type="text/csv",
                    sha256="a" * 64,
                )
                raise RuntimeError("simulated failure")

        count = conn.execute(
            "SELECT COUNT(*) AS count FROM source_files"
        ).fetchone()["count"]
        assert count == 0
    finally:
        conn.close()


def test_data_survives_reconnect(tmp_path: Path) -> None:
    conn = _connect(tmp_path)
    apply_migrations(conn)
    repository = MetadataRepository(conn)

    with transaction(conn):
        source = repository.create_source_file(
            original_name="orders.csv",
            stored_relative_path="data/uploads/orders.csv",
            size_bytes=10,
            mime_type="text/csv",
            sha256="b" * 64,
        )
    conn.close()

    reopened = _connect(tmp_path)
    try:
        restored = MetadataRepository(reopened).get_source_file(source.id)
        assert restored == source
    finally:
        reopened.close()


def test_migration_0007_creates_feedback_table(tmp_path: Path) -> None:
    """DP-043：0007 迁移创建 feedback 表（FR-053）。"""
    conn = _connect(tmp_path)
    try:
        apply_migrations(conn)

        columns = {
            row["name"]
            for row in conn.execute("PRAGMA table_info(feedback)")
        }
        assert columns == {"id", "run_id", "rating", "reason", "created_at", "updated_at"}

        # run_id UNIQUE（覆盖式提交的结构保证，Q2=A）
        index_rows = conn.execute("PRAGMA index_list(feedback)").fetchall()
        unique_indexes = [
            row for row in index_rows if row["unique"] == 1 and row["origin"] == "u"
        ]
        assert unique_indexes, "feedback.run_id 必须有 UNIQUE 约束"
    finally:
        conn.close()


def test_app_startup_creates_metadata_database(tmp_path: Path) -> None:
    app = create_app(Settings(workspace_root=tmp_path))

    with TestClient(app) as client:
        assert client.get("/healthz").status_code == 200

    db_path = tmp_path / "data" / "metadata.db"
    assert db_path.is_file()

    conn = connect_metadata(db_path)
    try:
        count = conn.execute(
            "SELECT COUNT(*) AS count FROM schema_migrations"
        ).fetchone()["count"]
        assert count >= 1
    finally:
        conn.close()
