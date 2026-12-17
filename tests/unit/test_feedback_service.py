"""DP-043 仓储层测试：feedback 表 upsert / get / 列表联查。

不通过 app，直接连 metadata.db 构造场景（沿用 test_run_repository_list 模式，
但走完整迁移链 + 外键开启，保证 feedback 的 FK/UNIQUE/CHECK 约束真实生效）。
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from datapilot.infrastructure.db.connection import connect_metadata, transaction
from datapilot.infrastructure.db.migrations import apply_migrations
from datapilot.repositories.run_repository import RunRepository
from datapilot.services.session_service import SessionContext

NOW = "2026-12-08T10:00:00+00:00"

# DP-116：list_runs/count_runs actor 必传（Q-D116-A 选 A）；admin 通见，断言口径不变
ACTOR = SessionContext(
    session_id="ses-test",
    user_id="u-test",
    role="admin",
    status="active",
    must_change_password=False,
)


def _make_repo(tmp_path: Path) -> tuple[RunRepository, sqlite3.Connection]:
    conn = connect_metadata(tmp_path / "data" / "metadata.db")
    apply_migrations(conn)
    return RunRepository(conn), conn


def _seed_run(
    conn: sqlite3.Connection,
    *,
    run_id: str = "run-1",
    turn_id: str = "turn-1",
    dataset_id: str = "ds-1",
    state: str = "SUCCEEDED",
) -> None:
    """补齐 source_files → datasets → sessions → turns → runs 外键链。"""
    conn.execute(
        "INSERT OR IGNORE INTO source_files (id, original_name, stored_relative_path,"
        " size_bytes, mime_type, sha256, created_at)"
        " VALUES (?, ?, ?, ?, ?, ?, ?)",
        (f"src-{dataset_id}", "orders.csv", "data/uploads/orders.csv", 10,
         "text/csv", "a" * 64, NOW),
    )
    conn.execute(
        "INSERT OR IGNORE INTO datasets (id, source_file_id, name, kind, status,"
        " created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (dataset_id, f"src-{dataset_id}", "订单数据", "business", "ready", NOW, NOW),
    )
    conn.execute(
        "INSERT INTO analysis_sessions (id, dataset_id, status, created_at, updated_at)"
        " VALUES (?, ?, ?, ?, ?)",
        (f"sess-{run_id}", dataset_id, "ACTIVE", NOW, NOW),
    )
    conn.execute(
        "INSERT INTO conversation_turns (id, session_id, sequence, user_question, created_at)"
        " VALUES (?, ?, ?, ?, ?)",
        (turn_id, f"sess-{run_id}", 1, "近30天销售额", NOW),
    )
    conn.execute(
        "INSERT INTO runs (id, turn_id, dataset_id, data_version, state, client_turn_id)"
        " VALUES (?, ?, ?, ?, ?, ?)",
        (run_id, turn_id, dataset_id, 1, state, f"client-{run_id}"),
    )


# --------------------------------------------------------------------------
# 1. upsert 插入
# --------------------------------------------------------------------------


def test_upsert_feedback_inserts_record(tmp_path: Path):
    repo, conn = _make_repo(tmp_path)
    _seed_run(conn)

    with transaction(conn):
        record = repo.upsert_feedback(
            run_id="run-1", rating="useless", reason="metric_error"
        )

    assert record["run_id"] == "run-1"
    assert record["rating"] == "useless"
    assert record["reason"] == "metric_error"
    assert record["created_at"]
    assert record["updated_at"]

    fetched = repo.get_feedback("run-1")
    assert fetched is not None
    assert fetched["rating"] == "useless"
    assert fetched["reason"] == "metric_error"


# --------------------------------------------------------------------------
# 2. 覆盖式提交：一 run 一条，值覆盖，created_at 保留
# --------------------------------------------------------------------------


def test_upsert_feedback_overwrites_existing(tmp_path: Path):
    repo, conn = _make_repo(tmp_path)
    _seed_run(conn)

    with transaction(conn):
        first = repo.upsert_feedback(run_id="run-1", rating="useless", reason="data_error")
    with transaction(conn):
        second = repo.upsert_feedback(run_id="run-1", rating="useful", reason=None)

    assert second["rating"] == "useful"
    assert second["reason"] is None
    # 覆盖式：created_at 保留首次提交时间，updated_at 刷新
    assert second["created_at"] == first["created_at"]

    rows = conn.execute("SELECT COUNT(*) AS c FROM feedback").fetchall()
    assert rows[0]["c"] == 1


# --------------------------------------------------------------------------
# 3. 「有用」reason 为 NULL；「无用未分类」枚举合法
# --------------------------------------------------------------------------


def test_upsert_feedback_useful_stores_null_reason(tmp_path: Path):
    repo, conn = _make_repo(tmp_path)
    _seed_run(conn)

    with transaction(conn):
        record = repo.upsert_feedback(run_id="run-1", rating="useful", reason=None)

    assert record["rating"] == "useful"
    assert record["reason"] is None


def test_upsert_feedback_accepts_unclassified_reason(tmp_path: Path):
    repo, conn = _make_repo(tmp_path)
    _seed_run(conn)

    with transaction(conn):
        record = repo.upsert_feedback(
            run_id="run-1", rating="useless", reason="unclassified"
        )

    assert record["reason"] == "unclassified"


# --------------------------------------------------------------------------
# 4. get_feedback 不存在返回 None
# --------------------------------------------------------------------------


def test_get_feedback_returns_none_when_absent(tmp_path: Path):
    repo, conn = _make_repo(tmp_path)
    _seed_run(conn)

    assert repo.get_feedback("run-1") is None
    assert repo.get_feedback("missing-run") is None


# --------------------------------------------------------------------------
# 5. list_runs 联查反馈字段（有反馈 / 无反馈）
# --------------------------------------------------------------------------


def test_list_runs_includes_feedback_fields(tmp_path: Path):
    repo, conn = _make_repo(tmp_path)
    _seed_run(conn, run_id="run-1", turn_id="turn-1")
    _seed_run(conn, run_id="run-2", turn_id="turn-2")

    with transaction(conn):
        repo.upsert_feedback(run_id="run-1", rating="useless", reason="irrelevant")

    items = {i["run_id"]: i for i in repo.list_runs(ACTOR)}
    assert items["run-1"]["feedback_rating"] == "useless"
    assert items["run-1"]["feedback_reason"] == "irrelevant"
    # 未反馈的 run 两字段为 None，不缺键（契约只增不改）
    assert items["run-2"]["feedback_rating"] is None
    assert items["run-2"]["feedback_reason"] is None


# --------------------------------------------------------------------------
# 6. 安全/边界：DB 层约束兜底（CHECK / UNIQUE / FK）
# --------------------------------------------------------------------------


def test_feedback_rating_check_constraint_rejects_invalid(tmp_path: Path):
    repo, conn = _make_repo(tmp_path)
    _seed_run(conn)

    with pytest.raises(sqlite3.IntegrityError):
        with transaction(conn):
            conn.execute(
                "INSERT INTO feedback (id, run_id, rating, reason, created_at, updated_at)"
                " VALUES ('f1', 'run-1', 'not-a-rating', NULL, ?, ?)",
                (NOW, NOW),
            )


def test_feedback_reason_check_constraint_rejects_invalid(tmp_path: Path):
    repo, conn = _make_repo(tmp_path)
    _seed_run(conn)

    with pytest.raises(sqlite3.IntegrityError):
        with transaction(conn):
            conn.execute(
                "INSERT INTO feedback (id, run_id, rating, reason, created_at, updated_at)"
                " VALUES ('f2', 'run-1', 'useless', 'not-a-reason', ?, ?)",
                (NOW, NOW),
            )


def test_feedback_run_id_unique_constraint(tmp_path: Path):
    repo, conn = _make_repo(tmp_path)
    _seed_run(conn)

    with pytest.raises(sqlite3.IntegrityError):
        with transaction(conn):
            conn.execute(
                "INSERT INTO feedback (id, run_id, rating, reason, created_at, updated_at)"
                " VALUES ('f3', 'run-1', 'useful', NULL, ?, ?)",
                (NOW, NOW),
            )
            conn.execute(
                "INSERT INTO feedback (id, run_id, rating, reason, created_at, updated_at)"
                " VALUES ('f4', 'run-1', 'useless', 'other', ?, ?)",
                (NOW, NOW),
            )


def test_feedback_run_foreign_key_enforced(tmp_path: Path):
    repo, conn = _make_repo(tmp_path)

    with pytest.raises(sqlite3.IntegrityError):
        with transaction(conn):
            conn.execute(
                "INSERT INTO feedback (id, run_id, rating, reason, created_at, updated_at)"
                " VALUES ('f5', 'missing-run', 'useful', NULL, ?, ?)",
                (NOW, NOW),
            )
