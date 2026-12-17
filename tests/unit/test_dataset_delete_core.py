"""DP-047 单元测试：DatasetService.delete_dataset 内核（FR-007 删除已上传数据）。

覆盖：级联完整性（元数据/分析表/文件/产物）、进行中 run 阻断（EX-036）、
404 语义（EX-035）、补偿 warnings（EX-037）、协议产物跳过、删除后可重新导入。
不通过 app，直接构造 DatasetService + 完整外键链种子数据。
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from datapilot.api.errors import ApiError
from datapilot.config import Settings
from datapilot.infrastructure.analytics.sqlite_catalog import AnalyticsCatalog
from datapilot.infrastructure.db.connection import connect_metadata, transaction
from datapilot.infrastructure.db.migrations import apply_migrations
from datapilot.infrastructure.storage.file_storage import FileStorage
from datapilot.security.paths import ensure_workspace_dirs
from datapilot.services.dataset_service import DatasetService

NOW = "2026-12-08T10:00:00+00:00"
TABLE = "ds_" + "a" * 32  # 合法内部表名（INTERNAL_TABLE_PATTERN）
UPLOAD_KEY = "data/uploads/up-del-1/orders.csv"
EXPORT_KEY = "exports/run-del-1/chart.png"


def _make_service(tmp_path: Path) -> DatasetService:
    root = tmp_path / "ws"
    paths = ensure_workspace_dirs(root)
    storage = FileStorage(root)
    service = DatasetService(Settings(workspace_root=root), paths, storage)

    # 预置真实文件：上传文件 + 导出产物文件
    storage.save_bytes(UPLOAD_KEY, b"a,b\n1,2\n")
    storage.save_bytes(EXPORT_KEY, b"png")

    # 预置真实分析表
    catalog = AnalyticsCatalog(paths.data / "analytics.db")
    with catalog.connect() as conn:
        catalog.create_table(conn, TABLE, 2)
        catalog.insert_rows(conn, TABLE, [("1", "2")], 2)

    # 预置元数据全链（含字段/指标/事件/反馈/产物）
    with connect_metadata(paths.data / "metadata.db") as conn:
        apply_migrations(conn)
        with transaction(conn):
            conn.execute(
                "INSERT INTO source_files (id, original_name, stored_relative_path,"
                " size_bytes, mime_type, sha256, created_at)"
                " VALUES ('src-1', 'orders.csv', ?, 8, 'text/csv', ?, ?)",
                (UPLOAD_KEY, "c" * 64, NOW),
            )
            conn.execute(
                "INSERT INTO datasets (id, source_file_id, name, kind, status,"
                " internal_table_name, created_at, updated_at)"
                " VALUES ('ds-1', 'src-1', '订单数据', 'business', 'ready', ?, ?, ?)",
                (TABLE, NOW, NOW),
            )
            conn.execute(
                "INSERT INTO dataset_fields (id, dataset_id, ordinal, source_name,"
                " internal_name, inferred_type)"
                " VALUES ('f-1', 'ds-1', 0, '金额', 'c_0', 'number')"
            )
            conn.execute(
                "INSERT INTO metrics (id, dataset_id, name, definition_json,"
                " aggregation, status, created_at, updated_at)"
                " VALUES ('m-1', 'ds-1', '销售额', '{}', 'sum', 'active', ?, ?)",
                (NOW, NOW),
            )
            conn.execute(
                "INSERT INTO analysis_sessions (id, dataset_id, status, created_at, updated_at)"
                " VALUES ('sess-1', 'ds-1', 'ACTIVE', ?, ?)",
                (NOW, NOW),
            )
            conn.execute(
                "INSERT INTO conversation_turns (id, session_id, sequence, user_question, created_at)"
                " VALUES ('turn-1', 'sess-1', 1, '销售额多少', ?)",
                (NOW,),
            )
            conn.execute(
                "INSERT INTO runs (id, turn_id, dataset_id, data_version, state, client_turn_id)"
                " VALUES ('run-del-1', 'turn-1', 'ds-1', 1, 'SUCCEEDED', 'client-1')"
            )
            conn.execute(
                "INSERT INTO run_events (id, run_id, sequence, event_type, created_at)"
                " VALUES ('ev-1', 'run-del-1', 1, 'run.created', ?)",
                (NOW,),
            )
            conn.execute(
                "INSERT INTO feedback (id, run_id, rating, reason, created_at, updated_at)"
                " VALUES ('fb-1', 'run-del-1', 'useful', NULL, ?, ?)",
                (NOW, NOW),
            )
            conn.execute(
                "INSERT INTO result_artifacts (id, run_id, kind, relative_path, created_at)"
                " VALUES ('ar-1', 'run-del-1', 'chart_png', ?, ?)",
                (EXPORT_KEY, NOW),
            )
            conn.execute(
                "INSERT INTO result_artifacts (id, run_id, kind, relative_path, created_at)"
                " VALUES ('ar-2', 'run-del-1', 'table', 'table://result', ?)",
                (NOW,),
            )
    return service


def _table_counts(root: Path) -> dict[str, int]:
    counts: dict[str, int] = {}
    with connect_metadata(root / "data" / "metadata.db") as conn:
        for table in (
            "source_files", "datasets", "dataset_fields", "metrics",
            "analysis_sessions", "conversation_turns", "runs",
            "run_events", "feedback", "result_artifacts", "upload_sessions",
        ):
            counts[table] = conn.execute(
                f"SELECT COUNT(*) AS c FROM {table}"
            ).fetchone()["c"]
    return counts


# --------------------------------------------------------------------------
# 1. 正常：级联完整性（元数据/分析表/文件全部清掉）
# --------------------------------------------------------------------------


def test_delete_dataset_removes_metadata_analytics_and_files(tmp_path: Path):
    service = _make_service(tmp_path)
    root = tmp_path / "ws"

    result = service.delete_dataset("ds-1")

    assert result["dataset_id"] == "ds-1"
    assert result["warnings"] == []

    counts = _table_counts(root)
    for table, count in counts.items():
        assert count == 0, f"{table} 应清零，实际 {count}"

    catalog = AnalyticsCatalog(root / "data" / "analytics.db")
    with catalog.connect() as conn:
        assert not catalog.table_exists(conn, TABLE)

    storage = FileStorage(root)
    assert not storage.exists(UPLOAD_KEY)
    assert not storage.exists(EXPORT_KEY)


# --------------------------------------------------------------------------
# 2. 边界：协议产物（table://result）跳过不删文件，但记录被清
# --------------------------------------------------------------------------


def test_delete_dataset_skips_protocol_artifacts(tmp_path: Path):
    service = _make_service(tmp_path)

    # 不应尝试把 table://result 当文件删除而报错
    result = service.delete_dataset("ds-1")

    assert result["warnings"] == []
    counts = _table_counts(tmp_path / "ws")
    assert counts["result_artifacts"] == 0


# --------------------------------------------------------------------------
# 3. 异常：真正在执行的分析阻断，零改动（EX-036）
# --------------------------------------------------------------------------


@pytest.mark.parametrize("state", ["CREATED", "EXECUTING", "VERIFYING"])
def test_delete_dataset_blocked_by_in_progress_run(tmp_path: Path, state: str):
    service = _make_service(tmp_path)
    root = tmp_path / "ws"
    with connect_metadata(root / "data" / "metadata.db") as conn:
        with transaction(conn):
            conn.execute("UPDATE runs SET state = ? WHERE id = 'run-del-1'", (state,))

    with pytest.raises(ApiError) as exc:
        service.delete_dataset("ds-1")

    assert exc.value.status_code == 409
    assert exc.value.code == "DELETE_BLOCKED"
    assert "正在执行" in exc.value.message

    # 零改动：数据集与文件都还在
    counts = _table_counts(root)
    assert counts["datasets"] == 1
    assert counts["runs"] == 1
    assert FileStorage(root).exists(UPLOAD_KEY)


def test_delete_dataset_allows_pending_clarification_runs(tmp_path: Path):
    """DEC-20261208-49：等待澄清不阻断删除（不占用执行资源，随数据集一并删除）。"""
    service = _make_service(tmp_path)
    root = tmp_path / "ws"
    with connect_metadata(root / "data" / "metadata.db") as conn:
        with transaction(conn):
            conn.execute(
                "UPDATE runs SET state = 'PENDING_CLARIFICATION' WHERE id = 'run-del-1'"
            )

    result = service.delete_dataset("ds-1")

    assert result["warnings"] == []
    counts = _table_counts(root)
    assert counts["datasets"] == 0
    assert counts["runs"] == 0, "等待澄清的 run 应随数据集级联删除"


# --------------------------------------------------------------------------
# 4. 异常：删除不存在的数据集 → 404（EX-035）
# --------------------------------------------------------------------------


def test_delete_missing_dataset_raises_404(tmp_path: Path):
    service = _make_service(tmp_path)

    with pytest.raises(ApiError) as exc:
        service.delete_dataset("no-such-dataset")

    assert exc.value.status_code == 404
    assert exc.value.code == "DATASET_NOT_FOUND"


# --------------------------------------------------------------------------
# 5. 补偿：文件清理失败 → 删除仍成功 + warnings（EX-037）
# --------------------------------------------------------------------------


def test_delete_compensation_warns_on_file_failure(tmp_path: Path, monkeypatch):
    service = _make_service(tmp_path)
    root = tmp_path / "ws"

    def _boom(self, relative_key: str) -> bool:
        raise OSError("磁盘故障")

    monkeypatch.setattr(FileStorage, "delete", _boom)

    result = service.delete_dataset("ds-1")

    assert result["warnings"], "文件清理失败应返回 warnings"
    counts = _table_counts(root)
    assert counts["datasets"] == 0, "元数据删除不受文件清理失败影响"


# --------------------------------------------------------------------------
# 6. 边界：删除后重新导入同一路径不被 UNIQUE 残留阻塞
# --------------------------------------------------------------------------


def test_delete_then_reinsert_same_source_path_succeeds(tmp_path: Path):
    service = _make_service(tmp_path)
    root = tmp_path / "ws"

    service.delete_dataset("ds-1")

    with connect_metadata(root / "data" / "metadata.db") as conn:
        with transaction(conn):
            conn.execute(
                "INSERT INTO source_files (id, original_name, stored_relative_path,"
                " size_bytes, mime_type, sha256, created_at)"
                " VALUES ('src-2', 'orders.csv', ?, 8, 'text/csv', ?, ?)",
                (UPLOAD_KEY, "d" * 64, NOW),
            )
            conn.execute(
                "INSERT INTO datasets (id, source_file_id, name, kind, status,"
                " internal_table_name, created_at, updated_at)"
                " VALUES ('ds-2', 'src-2', '订单数据', 'business', 'ready', ?, ?, ?)",
                ("ds_" + "b" * 32, NOW, NOW),
            )
        count = conn.execute("SELECT COUNT(*) AS c FROM datasets").fetchone()["c"]
    assert count == 1
