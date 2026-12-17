"""DP-052 集成测试：迁移 0008 与删除级联（TC-052-01、14、16）。

SpecDD 规格：specs/18-v1.2-specdd.md DP-052 节。
"""

from __future__ import annotations

import sqlite3

from datapilot.config import Settings
from datapilot.infrastructure.db.connection import connect_metadata, transaction
from datapilot.infrastructure.db.migrations import apply_migrations
from datapilot.infrastructure.storage.file_storage import FileStorage
from datapilot.security.paths import ensure_workspace_dirs
from datapilot.services.dataset_service import DatasetService
from datapilot.services.relation_service import RelationService

NOW = "2026-12-08T12:00:00+00:00"
RELATION_TABLES = ("dataset_relations", "session_dataset_scope", "run_dataset_scope")


def _seed(conn) -> None:
    rows = [
        ("ds-a", "src-a", "销售", "business", "ds_x30a"),
        ("ds-b", "src-b", "商品", "business", "ds_x30b"),
    ]
    for ds_id, src, name, kind, internal in rows:
        conn.execute(
            "INSERT INTO source_files (id, original_name, stored_relative_path,"
            " size_bytes, mime_type, sha256, created_at)"
            " VALUES (?, ?, ?, 8, 'text/csv', ?, ?)",
            (src, f"{name}.csv", f"data/uploads/{src}/{name}.csv", "c" * 64, NOW),
        )
        conn.execute(
            "INSERT INTO datasets (id, source_file_id, name, kind, status,"
            " internal_table_name, created_at, updated_at)"
            " VALUES (?, ?, ?, ?, 'ready', ?, ?, ?)",
            (ds_id, src, name, kind, internal, NOW, NOW),
        )
    fields = [
        ("f-a-text", "ds-a", 0, "text"), ("f-b-text", "ds-b", 0, "text"),
    ]
    for field_id, ds_id, ordinal, ftype in fields:
        conn.execute(
            "INSERT INTO dataset_fields (id, dataset_id, ordinal, source_name,"
            " internal_name, inferred_type, effective_type)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (field_id, ds_id, ordinal, "商品ID", f"c_{ordinal}", ftype, ftype),
        )
    conn.execute(
        "INSERT INTO analysis_sessions (id, dataset_id, status, created_at, updated_at)"
        " VALUES ('sess-1', 'ds-a', 'ACTIVE', ?, ?)", (NOW, NOW),
    )
    conn.execute(
        "INSERT INTO conversation_turns (id, session_id, sequence, user_question,"
        " created_at) VALUES ('turn-1', 'sess-1', 1, '销售额多少', ?)",
        (NOW,),
    )
    conn.execute(
        "INSERT INTO runs (id, turn_id, dataset_id, data_version, state, client_turn_id)"
        " VALUES ('run-1', 'turn-1', 'ds-a', 1, 'SUCCEEDED', 'client-1')",
    )


def _service(tmp_path):
    root = tmp_path / "ws"
    paths = ensure_workspace_dirs(root)
    storage = FileStorage(root)
    service = DatasetService(Settings(workspace_root=root), paths, storage)
    return service, paths


def _count(db_path, table: str) -> int:
    with connect_metadata(db_path) as conn:
        row = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()
        return int(row[0])


# TC-052-01 迁移：三表创建


def test_migration_0008_creates_relation_tables(tmp_path):
    db = tmp_path / "metadata.db"
    with connect_metadata(db) as conn:
        apply_migrations(conn)
        names = {
            row[0] for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
    assert set(RELATION_TABLES) <= names


# TC-052-14 删除数据集级联清理三表


def test_delete_dataset_cascades_relation_tables(tmp_path):
    service, paths = _service(tmp_path)
    db = paths.data / "metadata.db"

    with connect_metadata(db) as conn:
        apply_migrations(conn)
        with transaction(conn):
            _seed(conn)

    relations = RelationService(db)
    rel = relations.create_relation(
        left_dataset_id="ds-a", left_field_id="f-a-text",
        right_dataset_id="ds-b", right_field_id="f-b-text",
    )
    relations.register_session_scope("sess-1", "ds-a", [("ds-b", rel["id"])])
    relations.snapshot_run_scope("run-1", "sess-1")

    for table in RELATION_TABLES:
        assert _count(db, table) >= 1, f"{table} 应有种子行"

    summary = service.delete_dataset("ds-a")

    assert summary["deleted"]["datasets"] == 1
    for table in RELATION_TABLES:
        assert _count(db, table) == 0, f"{table} 级联后应为零残留"


# TC-052-16 历史 run 无 scope 行：读取不报错（零迁移承诺）


def test_legacy_run_without_scope_readable(tmp_path):
    service, paths = _service(tmp_path)
    db = paths.data / "metadata.db"

    with connect_metadata(db) as conn:
        apply_migrations(conn)
        with transaction(conn):
            _seed(conn)

    relations = RelationService(db)
    assert relations.list_run_scope("run-1") == []

    # 删除链路对无 scope 的数据集同样成立
    summary = service.delete_dataset("ds-b")
    assert summary["deleted"]["datasets"] == 1
    for table in RELATION_TABLES:
        assert _count(db, table) == 0
