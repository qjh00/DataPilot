"""DP-116 仓储层归属过滤单测（TC-116-01 仓储面 / TC-116-11 归属写入 / TC-116-12 必传 actor）。

口径（Q-D116-A 选 A，DEC-20261210-106）：
- 面向用户的列表查询 actor 必传，漏传 = TypeError（fail-closed，无"无过滤全量"读路径）；
- 可见 = admin 或 owner 或 visibility='team'；NULL 视同 private（DEC-20261210-100）；
- 系统内部查询（list_runs_for_audit 等）不带 actor、行为不变。
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from datapilot.infrastructure.db.migrations import apply_migrations
from datapilot.repositories.dataset_repository import DatasetRepository
from datapilot.repositories.metadata_repository import MetadataRepository
from datapilot.repositories.report_repository import ReportRepository
from datapilot.repositories.run_repository import RunRepository
from datapilot.services.ownership_guard import OwnershipGuard
from datapilot.services.session_service import SessionContext

TS = "2026-12-10T10:00:00+00:00"


def _actor(user_id: str, role: str = "analyst") -> SessionContext:
    return SessionContext(
        session_id=f"ses-{user_id}",
        user_id=user_id,
        role=role,
        status="active",
        must_change_password=False,
    )


def _make_conn(tmp_path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(tmp_path / "metadata.db"))
    conn.row_factory = sqlite3.Row
    # 与 test_run_repository_list 惯例一致：仓储单测关闭外键，聚焦过滤语义
    conn.execute("PRAGMA foreign_keys = OFF")
    apply_migrations(conn)
    return conn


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


def _seed_run(conn: sqlite3.Connection, run_id: str, dataset_id: str) -> None:
    conn.execute(
        "INSERT INTO analysis_sessions (id, dataset_id, status, created_at, updated_at)"
        " VALUES (?, ?, 'ACTIVE', ?, ?)",
        (f"session-{run_id}", dataset_id, TS, TS),
    )
    conn.execute(
        "INSERT INTO conversation_turns (id, session_id, sequence, user_question, created_at)"
        " VALUES (?, ?, 1, '问题', ?)",
        (f"turn-{run_id}", f"session-{run_id}", TS),
    )
    conn.execute(
        "INSERT INTO runs (id, turn_id, dataset_id, data_version, state,"
        " prompt_id, prompt_version, prompt_hash, client_turn_id, started_at)"
        " VALUES (?, ?, ?, 1, 'SUCCEEDED', 'p', 'v1', ?, ?, ?)",
        (run_id, f"turn-{run_id}", dataset_id, "a" * 64, f"client-{run_id}", TS),
    )


def _seed_report(conn: sqlite3.Connection, report_id: str, dataset_id: str) -> None:
    conn.execute(
        "INSERT INTO reports (id, dataset_id, data_version, period_type,"
        " period_start, period_end, status, created_at)"
        " VALUES (?, ?, 1, 'week', '2026-12-01', '2026-12-07', 'SUCCEEDED', ?)",
        (report_id, dataset_id, TS),
    )


def _seed_metric(conn: sqlite3.Connection, metric_id: str, dataset_id: str) -> None:
    conn.execute(
        "INSERT INTO metrics (id, dataset_id, name, definition_json, aggregation,"
        " status, created_at, updated_at)"
        " VALUES (?, ?, ?, '{}', 'sum', 'active', ?, ?)",
        (metric_id, dataset_id, f"m-{metric_id}", TS, TS),
    )


def _seed_artifact(conn: sqlite3.Connection, artifact_id: str, run_id: str) -> None:
    conn.execute(
        "INSERT INTO result_artifacts (id, run_id, kind, relative_path, created_at)"
        " VALUES (?, ?, 'table', ?, ?)",
        (artifact_id, run_id, f"table://{artifact_id}", TS),
    )


# --------------------------------------------------------------------------
# TC-116-01（仓储面）：列表过滤矩阵，NULL 视同 private
# --------------------------------------------------------------------------


def test_list_datasets_filters_by_actor(tmp_path: Path) -> None:
    conn = _make_conn(tmp_path)
    _seed_dataset(conn, "ds-priv", "ua", "private")
    _seed_dataset(conn, "ds-team", "ua", "team")
    _seed_dataset(conn, "ds-null", "ua", None)
    conn.commit()

    repo = MetadataRepository(conn)
    assert {d.id for d in repo.list_datasets(_actor("ua"))} == {
        "ds-priv",
        "ds-team",
        "ds-null",
    }
    # 他者只见 team；NULL 视同 private 不可见（防泄露方向）
    assert [d.id for d in repo.list_datasets(_actor("ub"))] == ["ds-team"]
    assert {d.id for d in repo.list_datasets(_actor("uadm", "admin"))} == {
        "ds-priv",
        "ds-team",
        "ds-null",
    }
    assert [d.id for d in repo.list_datasets(_actor("uv", "viewer"))] == ["ds-team"]


def test_list_ready_datasets_filters_by_actor(tmp_path: Path) -> None:
    conn = _make_conn(tmp_path)
    _seed_dataset(conn, "ds-priv", "ua", "private")
    _seed_dataset(conn, "ds-team", "ua", "team")
    conn.commit()

    repo = DatasetRepository(conn)
    assert [d.id for d in repo.list_ready_datasets(_actor("ub"))] == ["ds-team"]
    assert len(repo.list_ready_datasets(_actor("ua"))) == 2


# --------------------------------------------------------------------------
# TC-116-10（仓储面）：run / report 列表穿透
# --------------------------------------------------------------------------


def test_list_runs_and_count_runs_filter_by_actor(tmp_path: Path) -> None:
    conn = _make_conn(tmp_path)
    _seed_dataset(conn, "ds-priv", "ua", "private")
    _seed_dataset(conn, "ds-team", "ua", "team")
    _seed_run(conn, "run-priv", "ds-priv")
    _seed_run(conn, "run-team", "ds-team")
    conn.commit()

    repo = RunRepository(conn)
    assert {r["run_id"] for r in repo.list_runs(_actor("ua"))} == {
        "run-priv",
        "run-team",
    }
    assert [r["run_id"] for r in repo.list_runs(_actor("ub"))] == ["run-team"]
    assert repo.count_runs(_actor("ua")) == 2
    assert repo.count_runs(_actor("ub")) == 1


def test_list_reports_filter_by_actor(tmp_path: Path) -> None:
    conn = _make_conn(tmp_path)
    _seed_dataset(conn, "ds-priv", "ua", "private")
    _seed_dataset(conn, "ds-team", "ua", "team")
    _seed_report(conn, "rep-priv", "ds-priv")
    _seed_report(conn, "rep-team", "ds-team")
    conn.commit()

    repo = ReportRepository(conn)
    total_a, rows_a = repo.list_reports(_actor("ua"))
    assert total_a == 2
    assert {r["id"] for r in rows_a} == {"rep-priv", "rep-team"}
    total_b, rows_b = repo.list_reports(_actor("ub"))
    assert total_b == 1
    assert [r["id"] for r in rows_b] == ["rep-team"]


# --------------------------------------------------------------------------
# TC-116-11（仓储面）：新建数据集默认归属（owner=创建者、visibility='private'）
# --------------------------------------------------------------------------


def test_create_dataset_persists_owner_and_default_private(tmp_path: Path) -> None:
    conn = _make_conn(tmp_path)
    conn.execute(
        "INSERT OR IGNORE INTO source_files (id, original_name, stored_relative_path,"
        " size_bytes, mime_type, sha256, created_at)"
        " VALUES ('sf1','o.csv','data/o.csv',1,'text/csv',?,?)",
        ("a" * 64, TS),
    )
    conn.commit()

    repo = MetadataRepository(conn)
    dataset = repo.create_dataset(
        source_file_id="sf1",
        name="新数据集",
        kind="business",
        status="ready",
        owner_user_id="ua",
        visibility="private",
    )
    row = conn.execute(
        "SELECT owner_user_id, visibility FROM datasets WHERE id = ?", (dataset.id,)
    ).fetchone()
    assert row["owner_user_id"] == "ua"
    assert row["visibility"] == "private"
    # 创建者可见、他者不可见（NULL 兜底路径之外的显式私有路径）
    assert [d.id for d in repo.list_datasets(_actor("ub"))] == []


# --------------------------------------------------------------------------
# TC-116-12：actor 必传（Q-D116-A 选 A）+ 系统查询不受过滤
# --------------------------------------------------------------------------


def test_user_facing_list_methods_require_actor(tmp_path: Path) -> None:
    conn = _make_conn(tmp_path)
    with pytest.raises(TypeError):
        MetadataRepository(conn).list_datasets()
    with pytest.raises(TypeError):
        DatasetRepository(conn).list_ready_datasets()
    with pytest.raises(TypeError):
        RunRepository(conn).list_runs()
    with pytest.raises(TypeError):
        RunRepository(conn).count_runs()
    with pytest.raises(TypeError):
        ReportRepository(conn).list_reports()


def test_system_queries_unfiltered_and_actorless(tmp_path: Path) -> None:
    conn = _make_conn(tmp_path)
    _seed_dataset(conn, "ds-priv", "ua", "private")
    _seed_run(conn, "run-priv", "ds-priv")
    conn.commit()
    # 系统内部口径：不带 actor、不做过滤（审计导出需要全量）
    rows = RunRepository(conn).list_runs_for_audit(
        start="2000-01-01T00:00:00+00:00", end="2100-01-01T00:00:00+00:00"
    )
    assert [r["run_id"] for r in rows] == ["run-priv"]


# --------------------------------------------------------------------------
# TC-116-06（单测面）：OwnershipGuard.resolve_target_dataset 目标→dataset 归属解析
# --------------------------------------------------------------------------


def test_resolve_target_dataset_mapping(tmp_path: Path) -> None:
    db_path = tmp_path / "metadata.db"
    conn = _make_conn(tmp_path)
    _seed_dataset(conn, "ds-priv", "ua", "private")
    _seed_run(conn, "run-priv", "ds-priv")
    _seed_report(conn, "rep-priv", "ds-priv")
    _seed_metric(conn, "met-priv", "ds-priv")
    _seed_artifact(conn, "art-priv", "run-priv")  # 二跳：artifact → run → dataset
    conn.commit()
    conn.close()

    guard = OwnershipGuard(db_path)
    assert guard.resolve_target_dataset("run", "run-priv") == "ds-priv"
    assert guard.resolve_target_dataset("report", "rep-priv") == "ds-priv"
    assert guard.resolve_target_dataset("metric", "met-priv") == "ds-priv"
    assert guard.resolve_target_dataset("artifact", "art-priv") == "ds-priv"
    assert guard.resolve_target_dataset("session", "session-run-priv") == "ds-priv"
    # 不存在 / 孤儿行 → None（调用方映射 404，防存在性探测）
    assert guard.resolve_target_dataset("run", "no-such") is None
    assert guard.resolve_target_dataset("artifact", "no-such") is None


def test_resolve_metric_falls_back_to_revision_history(tmp_path: Path) -> None:
    """指标硬删后变更历史仍可查（BR-060）：归属解析回退 metric_revisions.dataset_id。"""
    db_path = tmp_path / "metadata.db"
    conn = _make_conn(tmp_path)
    _seed_dataset(conn, "ds-priv", "ua", "private")
    _seed_metric(conn, "met-priv", "ds-priv")
    conn.execute(
        "INSERT INTO metric_revisions (id, metric_id, dataset_id, revision,"
        " change_type, snapshot_json, operator, effective_at, created_at)"
        " VALUES ('rev-1', 'met-priv', 'ds-priv', 1, 'deleted', '{}', 'u-test',"
        " ?, ?)",
        (TS, TS),
    )
    conn.execute("DELETE FROM metrics WHERE id = 'met-priv'")
    conn.commit()
    conn.close()

    guard = OwnershipGuard(db_path)
    assert guard.resolve_target_dataset("metric", "met-priv") == "ds-priv"
