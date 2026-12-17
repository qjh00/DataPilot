"""DP-017 仓储层测试：list_runs + count_runs。

不通过 app，直接连 metadata.db 构造场景。
"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

import pytest

from datapilot.repositories.run_repository import RunRepository
from datapilot.services.session_service import SessionContext

# DP-116：list_runs/count_runs actor 必传（Q-D116-A 选 A）；admin 通见，断言口径不变
ACTOR = SessionContext(
    session_id="ses-test",
    user_id="u-test",
    role="admin",
    status="active",
    must_change_password=False,
)


def _make_repo(tmp_path: Path) -> tuple[RunRepository, sqlite3.Connection]:
    """创建一个空 metadata.db + 应用完整迁移链 + 返回 repo。

    DP-043 起 list_runs 联查 feedback 表，夹具改为跑完整迁移链
    （原先只手工执行 0001_initial.sql，缺后续版本表）。
    """
    from datapilot.infrastructure.db.migrations import apply_migrations

    db = tmp_path / "metadata.db"
    conn = sqlite3.connect(str(db))
    conn.row_factory = sqlite3.Row
    # 测试里关闭外键（避免 seed datasets/sessions/turns 时需要完整外键链）
    conn.execute("PRAGMA foreign_keys = OFF")

    apply_migrations(conn)

    repo = RunRepository(conn)
    return repo, conn


def _seed_turns_and_runs(
    conn: sqlite3.Connection,
    *,
    session_id: str,
    dataset_id: str,
    turns: list[tuple[str, str]],  # (turn_id, user_question)
) -> None:
    """Seed datasets + analysis_sessions + conversation_turns（DP-116：list_runs
    JOIN datasets 做可见性过滤，铺底需含 datasets 行）。"""
    conn.execute(
        "INSERT OR IGNORE INTO datasets (id, source_file_id, name, kind, status,"
        " created_at, updated_at) VALUES (?, 'sf-1', ?, 'business', 'ready', ?, ?)",
        (dataset_id, dataset_id, "2026-12-05T10:00:00Z", "2026-12-05T10:00:00Z"),
    )
    conn.execute(
        "INSERT INTO analysis_sessions (id, dataset_id, status, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
        (session_id, dataset_id, "ACTIVE", "2026-12-05T10:00:00Z", "2026-12-05T10:00:00Z"),
    )
    for i, (tid, question) in enumerate(turns, start=1):
        conn.execute(
            "INSERT INTO conversation_turns (id, session_id, sequence, user_question, created_at) VALUES (?, ?, ?, ?, ?)",
            (tid, session_id, i, question, "2026-12-05T10:00:00Z"),
        )
    conn.commit()


# 兼容旧调用签名（list_runs 不 JOIN datasets，所以 ds 参数被忽略）
def _seed_dataset_and_turns(conn: sqlite3.Connection, ds: str, turn_ids: list[str]) -> None:
    """旧 helper，自动生成 session_id + 默认 question。list_runs 不查 datasets，ds 会被忽略。"""
    session_id = f"session-{ds}"
    turns = [(tid, f"问题{i}") for i, tid in enumerate(turn_ids, start=1)]
    _seed_turns_and_runs(conn, session_id=session_id, dataset_id=ds, turns=turns)


def _seed_run(
    conn: sqlite3.Connection,
    *,
    run_id: str,
    turn_id: str,
    dataset_id: str,
    state: str,
    started_at: str,
    completed_at: str | None = None,
    duration_ms: int | None = None,
    row_count: int | None = None,
    total_row_count: int | None = None,
    truncated: int = 0,
    error_code: str | None = None,
    error_detail: str | None = None,
    executed_sql: str | None = None,
) -> None:
    conn.execute(
        """
        INSERT INTO runs (
            id, turn_id, dataset_id, data_version, state,
            prompt_id, prompt_version, prompt_hash, executed_sql,
            row_count, total_row_count, truncated,
            started_at, completed_at, duration_ms, error_code, error_detail,
            client_turn_id
        ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        """,
        (
            run_id, turn_id, dataset_id, 1, state,
            "intent.parse_intent", "v1", "a" * 64, executed_sql,
            row_count, total_row_count, truncated,
            started_at, completed_at, duration_ms, error_code, error_detail,
            f"client-{run_id}",
        ),
    )


# --------------------------------------------------------------------------
# 1. list_runs 基础调用：预期 ModuleNotFoundError → 红
# --------------------------------------------------------------------------


def test_list_runs_import_succeeds():
    from datapilot.repositories.run_repository import RunRepository

    assert hasattr(RunRepository, "list_runs")
    assert hasattr(RunRepository, "count_runs")


# --------------------------------------------------------------------------
# 2. 空库返回空列表 + count=0
# --------------------------------------------------------------------------


def test_list_runs_on_empty_database_returns_empty(tmp_path: Path):
    repo, _ = _make_repo(tmp_path)
    assert repo.list_runs(ACTOR,) == []
    assert repo.count_runs(ACTOR,) == 0


# --------------------------------------------------------------------------
# 3. 5 条不同状态 run → 全查到
# --------------------------------------------------------------------------


def test_list_runs_all_states(tmp_path: Path):
    repo, conn = _make_repo(tmp_path)
    ds = "ds-list-1"
    turns = ["t1", "t2", "t3", "t4", "t5"]
    _seed_dataset_and_turns(conn, ds, turns)

    runs = [
        ("r1", "t1", "SUCCEEDED", "2026-12-05T10:05:00Z", "2026-12-05T10:05:01Z", 1000, 5, 5, 0),
        ("r2", "t2", "EMPTY",      "2026-12-05T10:04:00Z", "2026-12-05T10:04:01Z", 1000, 0, 0, 0),
        ("r3", "t3", "REFUSED",    "2026-12-05T10:03:00Z", "2026-12-05T10:03:00Z", 500,  None, None, 0, "OUT_OF_SCOPE", "超出范围"),
        ("r4", "t4", "FAILED",     "2026-12-05T10:02:00Z", "2026-12-05T10:02:00Z", 200,  None, None, 0, "QUERY_ERROR", "SELECT * FROM 很多表 JOIN 导致崩溃，堆栈非常非常非常非常长因为测试要验证截断截断截断截断截断截断截断截断截断"),
        ("r5", "t5", "TIMED_OUT",  "2026-12-05T10:01:00Z", None,                    None, None, None, 0),
    ]
    for r in runs:
        _seed_run(conn,
                  run_id=r[0], turn_id=r[1], dataset_id=ds, state=r[2],
                  started_at=r[3], completed_at=r[4], duration_ms=r[5],
                  row_count=r[6], total_row_count=r[7], truncated=r[8],
                  error_code=r[9] if len(r) > 9 else None,
                  error_detail=r[10] if len(r) > 10 else None,
                  executed_sql=f"SELECT * FROM {ds}" if r[2] == "SUCCEEDED" else None,
                  )

    items = repo.list_runs(ACTOR,)
    assert len(items) == 5
    assert repo.count_runs(ACTOR,) == 5

    # 时间倒序（最新 started_at 在前）
    ids = [i["run_id"] for i in items]
    assert ids == ["r1", "r2", "r3", "r4", "r5"]

    # 每条含 run_id / state / question / duration_ms / row_count / total_row_count / truncated / error_code / error_detail
    first = items[0]
    assert "run_id" in first
    assert "state" in first
    assert "question" in first
    assert "duration_ms" in first
    assert "row_count" in first
    assert "total_row_count" in first
    assert "truncated" in first
    assert "error_code" in first
    assert "error_detail" in first
    assert "started_at" in first
    assert "dataset_id" in first


# --------------------------------------------------------------------------
# 4. 过滤：state
# --------------------------------------------------------------------------


def test_list_runs_filter_by_state(tmp_path: Path):
    repo, conn = _make_repo(tmp_path)
    ds = "ds-state-1"
    _seed_dataset_and_turns(conn, ds, ["t1", "t2", "t3"])
    for rid, state, start in [
        ("r1", "SUCCEEDED", "2026-12-05T10:01:00Z"),
        ("r2", "SUCCEEDED", "2026-12-05T10:02:00Z"),
        ("r3", "FAILED",    "2026-12-05T10:03:00Z"),
    ]:
        _seed_run(conn, run_id=rid, turn_id=f"t{rid[1]}", dataset_id=ds, state=state,
                  started_at=start, completed_at=start, duration_ms=10, row_count=1, total_row_count=1)

    succ = repo.list_runs(ACTOR,state="SUCCEEDED")
    assert len(succ) == 2
    assert repo.count_runs(ACTOR,state="SUCCEEDED") == 2

    fail = repo.list_runs(ACTOR,state="FAILED")
    assert len(fail) == 1
    assert fail[0]["run_id"] == "r3"


# --------------------------------------------------------------------------
# 5. 过滤：dataset_id
# --------------------------------------------------------------------------


def test_list_runs_filter_by_dataset(tmp_path: Path):
    repo, conn = _make_repo(tmp_path)
    ds1, ds2 = "ds-f1", "ds-f2"
    _seed_dataset_and_turns(conn, ds1, ["t1"])
    _seed_dataset_and_turns(conn, ds2, ["t2"])
    _seed_run(conn, run_id="r1", turn_id="t1", dataset_id=ds1, state="SUCCEEDED",
              started_at="2026-12-05T10:00:00Z", completed_at="2026-12-05T10:00:01Z", duration_ms=10, row_count=1, total_row_count=1)
    _seed_run(conn, run_id="r2", turn_id="t2", dataset_id=ds2, state="SUCCEEDED",
              started_at="2026-12-05T10:00:00Z", completed_at="2026-12-05T10:00:01Z", duration_ms=10, row_count=1, total_row_count=1)

    items = repo.list_runs(ACTOR,dataset_id=ds1)
    assert len(items) == 1
    assert items[0]["dataset_id"] == ds1


# --------------------------------------------------------------------------
# 6. 过滤：keyword（模糊匹配 question 或 executed_sql）
# --------------------------------------------------------------------------


def test_list_runs_filter_by_keyword(tmp_path: Path):
    repo, conn = _make_repo(tmp_path)
    ds = "ds-kw-1"
    _seed_dataset_and_turns(conn, ds, ["t1", "t2", "t3"])
    _seed_run(conn, run_id="r1", turn_id="t1", dataset_id=ds, state="SUCCEEDED",
              started_at="2026-12-05T10:00:00Z", completed_at="2026-12-05T10:00:01Z", duration_ms=10, row_count=1, total_row_count=1,
              executed_sql="SELECT SUM(amount) FROM sales")
    _seed_run(conn, run_id="r2", turn_id="t2", dataset_id=ds, state="SUCCEEDED",
              started_at="2026-12-05T10:00:00Z", completed_at="2026-12-05T10:00:01Z", duration_ms=10, row_count=1, total_row_count=1)
    _seed_run(conn, run_id="r3", turn_id="t3", dataset_id=ds, state="FAILED",
              started_at="2026-12-05T10:00:00Z", error_code="QUERY_ERROR", error_detail="nope")

    # keyword 匹配 executed_sql
    items = repo.list_runs(ACTOR,keyword="SUM")
    assert any(i["run_id"] == "r1" for i in items)

    # keyword 匹配 user_question（"问题1" 等）
    items2 = repo.list_runs(ACTOR,keyword="问题1")
    assert len(items2) == 1
    assert items2[0]["run_id"] == "r1"


# --------------------------------------------------------------------------
# 7. 分页
# --------------------------------------------------------------------------


def test_list_runs_pagination(tmp_path: Path):
    repo, conn = _make_repo(tmp_path)
    ds = "ds-pg-1"
    turns = [f"t{i}" for i in range(5)]
    _seed_dataset_and_turns(conn, ds, turns)
    for i, tid in enumerate(turns, start=1):
        _seed_run(conn, run_id=f"r{i}", turn_id=tid, dataset_id=ds, state="SUCCEEDED",
                  started_at=f"2026-12-05T10:0{i}:00Z", completed_at=f"2026-12-05T10:0{i}:01Z",
                  duration_ms=10, row_count=1, total_row_count=1)

    # limit=2 offset=0 → 前 2 条（按 started_at DESC）
    page1 = repo.list_runs(ACTOR,limit=2, offset=0)
    assert len(page1) == 2
    assert [r["run_id"] for r in page1] == ["r5", "r4"]

    # offset=2 → r3, r2
    page2 = repo.list_runs(ACTOR,limit=2, offset=2)
    assert len(page2) == 2
    assert [r["run_id"] for r in page2] == ["r3", "r2"]

    # offset=4 → 只剩 r1
    page3 = repo.list_runs(ACTOR,limit=2, offset=4)
    assert len(page3) == 1
    assert page3[0]["run_id"] == "r1"

    # offset=5 → 空
    assert repo.list_runs(ACTOR,limit=2, offset=5) == []

    # count 不受 limit/offset 影响
    assert repo.count_runs(ACTOR,) == 5


# --------------------------------------------------------------------------
# 8. error_detail 脱敏截断
# --------------------------------------------------------------------------


def test_error_detail_truncated_to_200(tmp_path: Path):
    repo, conn = _make_repo(tmp_path)
    ds = "ds-sens-1"
    _seed_dataset_and_turns(conn, ds, ["t1"])
    long_err = "X" * 500
    _seed_run(conn, run_id="r1", turn_id="t1", dataset_id=ds, state="FAILED",
              started_at="2026-12-05T10:00:00Z", error_code="QUERY_ERROR", error_detail=long_err)

    item = repo.list_runs(ACTOR,)[0]
    detail = item.get("error_detail") or ""
    assert len(detail) <= 200


# --------------------------------------------------------------------------
# 9. 列表不含敏感字段（executed_sql / prompt_hash / intent_json）
# --------------------------------------------------------------------------


def test_list_runs_never_reads_result_artifact_json(tmp_path: Path):
    repo, conn = _make_repo(tmp_path)
    ds = "ds-no-result-json"
    _seed_dataset_and_turns(conn, ds, ["r-json"])
    _seed_run(
        conn, run_id="r-json", turn_id="r-json", dataset_id=ds,
        state="SUCCEEDED", started_at="2026-12-05T10:00:00Z",
        row_count=500, total_row_count=500, truncated=1,
    )
    conn.execute(
        "INSERT INTO result_artifacts "
        "(id, run_id, kind, relative_path, schema_json, result_hash, row_count, "
        "total_row_count, truncated, created_at) "
        "VALUES ('a-json', 'r-json', 'table', 'table.json', ?, ?, 500, 500, 1, ?)",
        ("x" * 100_000, "b" * 64, "2026-12-05T10:00:01Z"),
    )
    conn.commit()

    statements: list[str] = []
    conn.set_trace_callback(statements.append)
    try:
        items = repo.list_runs(ACTOR)
    finally:
        conn.set_trace_callback(None)

    assert len(items) == 1
    list_statements = [sql for sql in statements if "FROM runs r" in sql]
    assert list_statements
    for sql in list_statements:
        assert "result_artifacts" not in sql
        assert "schema_json" not in sql
        assert "run_events" not in sql


def test_list_runs_does_not_expose_sensitive_fields(tmp_path: Path):
    repo, conn = _make_repo(tmp_path)
    ds = "ds-safe-1"
    _seed_dataset_and_turns(conn, ds, ["t1"])
    _seed_run(conn, run_id="r1", turn_id="t1", dataset_id=ds, state="SUCCEEDED",
              started_at="2026-12-05T10:00:00Z", completed_at="2026-12-05T10:00:01Z",
              duration_ms=10, row_count=1, total_row_count=1,
              executed_sql="SELECT * FROM " + ds)

    item = repo.list_runs(ACTOR,)[0]
    keys = set(item.keys())
    # 列表不应包含这些字段
    for forbidden in ("executed_sql", "intent_json", "semantic_snapshot_json", "prompt_hash",
                      "clarification_json", "explanation_json"):
        assert forbidden not in keys, f"列表不应该暴露 {forbidden}"


# --------------------------------------------------------------------------
# 10. limit 边界：0 → 0 条；>200 → 截断到 200
# --------------------------------------------------------------------------


def test_list_runs_limit_boundaries(tmp_path: Path):
    repo, conn = _make_repo(tmp_path)
    ds = "ds-lim-1"
    _seed_dataset_and_turns(conn, ds, ["t1", "t2", "t3"])
    for i in range(1, 4):
        _seed_run(conn, run_id=f"r{i}", turn_id=f"t{i}", dataset_id=ds, state="SUCCEEDED",
                  started_at=f"2026-12-05T10:0{i}:00Z", completed_at=f"2026-12-05T10:0{i}:01Z",
                  duration_ms=10, row_count=1, total_row_count=1)

    # limit=0 → 返回空
    assert repo.list_runs(ACTOR,limit=0) == []

    # limit=201 → 截断到 200（实际只有 3 条，都返回）
    long_list = repo.list_runs(ACTOR,limit=201)
    assert len(long_list) == 3
