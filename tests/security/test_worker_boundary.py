"""DP-007 安全边界测试：只读连接、进程树终止、密钥隔离。

对应开发计划 DP-007 测试要求与 AR-T06 轻量口径：
- 写操作 / ATTACH / 读 sqlite_master / 越权读其他表 被只读连接拒绝；
- 超时通过 Windows Job Object 终止进程树；
- 子进程环境不继承模型 API Key；
- 异常 SQL 抛 WorkerError，不返回部分结果。

注意：本测试只证明「确定性程序层」的只读与隔离，不宣称 OS 沙箱能力。
"""
from __future__ import annotations

import os
import sqlite3
import subprocess
import sys

import pytest

from datapilot.domain.query.query_plan import (
    ExecutionField,
    OutputColumn,
    QueryPlan,
)
from datapilot.infrastructure.analytics.sqlite_catalog import AnalyticsCatalog
from datapilot.worker.worker_client import (
    WorkerError,
    assign_process_to_job,
    close_handle,
    create_job_object,
    run_query,
    sanitize_environ,
)

DATASET_ID = "ds_test"
TABLE = "ds_0123456789abcdef0123456789abcdef"
OTHER_TABLE = "ds_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"

FIELDS = [
    ExecutionField("order_id", "c_0", "text", 0),
    ExecutionField("amount", "c_1", "real", 1),
]

SAMPLE_ROWS = [("A001", "100.00"), ("A002", "200.00")]


def _load_db(tmp_path, rows=SAMPLE_ROWS):
    db_path = tmp_path / "analytics.db"
    cat = AnalyticsCatalog(db_path)
    conn = cat.connect()
    try:
        cat.create_table(conn, TABLE, len(FIELDS))
        cat.insert_rows(conn, TABLE, rows, len(FIELDS))
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    finally:
        conn.close()
    return db_path


def _plan(data_sql: str, *, count_sql: str | None = None) -> QueryPlan:
    return QueryPlan(
        dataset_id=DATASET_ID,
        internal_table_name=TABLE,
        data_sql=data_sql,
        data_params=(),
        count_sql=count_sql if count_sql is not None else f'SELECT count(*) FROM "{TABLE}"',
        count_params=(),
        output_columns=(OutputColumn("c", None, None, "integer"),),
    )


def _table_row_count(db_path) -> int:
    conn = sqlite3.connect(db_path)
    try:
        return conn.execute(f'SELECT count(*) FROM "{TABLE}"').fetchone()[0]
    finally:
        conn.close()


def _table_exists(db_path, table: str) -> bool:
    conn = sqlite3.connect(db_path)
    try:
        row = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)
        ).fetchone()
        return row is not None
    finally:
        conn.close()


# ---------- 只读连接：写 / 元数据 / 越权 ----------


def test_drop_table_is_blocked_and_data_preserved(tmp_path):
    db_path = _load_db(tmp_path)

    with pytest.raises(WorkerError):
        run_query(db_path, _plan(f'DROP TABLE "{TABLE}"'), timeout_seconds=10, max_result_rows=500)

    assert _table_exists(db_path, TABLE)
    assert _table_row_count(db_path) == 2


def test_insert_is_blocked(tmp_path):
    db_path = _load_db(tmp_path)

    with pytest.raises(WorkerError):
        run_query(
            db_path,
            _plan(f'INSERT INTO "{TABLE}" VALUES ("x", "1")'),
            timeout_seconds=10,
            max_result_rows=500,
        )

    assert _table_row_count(db_path) == 2


def test_attach_database_is_blocked(tmp_path):
    db_path = _load_db(tmp_path)
    other = tmp_path / "spy.db"

    with pytest.raises(WorkerError):
        run_query(
            db_path,
            _plan(f'ATTACH DATABASE "{other}" AS spy'),
            timeout_seconds=10,
            max_result_rows=500,
        )


def test_reading_sqlite_master_is_blocked(tmp_path):
    db_path = _load_db(tmp_path)

    with pytest.raises(WorkerError):
        run_query(
            db_path,
            _plan(f"SELECT sql FROM sqlite_master WHERE name='{TABLE}'"),
            timeout_seconds=10,
            max_result_rows=500,
        )


def test_reading_other_internal_table_is_blocked(tmp_path):
    """authorizer 只放行计划指定的内部表；同库其他内部表不可读。"""
    db_path = _load_db(tmp_path)
    # 直接建第二张表（绕过目录校验，仅用于构造越权目标）；
    # 用自动提交连接，避免未决事务导致后续 checkpoint/读取锁库。
    conn = sqlite3.connect(db_path, isolation_level=None)
    try:
        conn.execute(f'CREATE TABLE "{OTHER_TABLE}" (secret TEXT)')
        conn.execute(f"INSERT INTO \"{OTHER_TABLE}\" VALUES ('topsecret')")
    finally:
        conn.close()

    with pytest.raises(WorkerError):
        run_query(
            db_path,
            _plan(
                f'SELECT secret FROM "{OTHER_TABLE}"',
                count_sql=f'SELECT count(*) FROM "{OTHER_TABLE}"',
            ),
            timeout_seconds=10,
            max_result_rows=500,
        )


# ---------- 异常不返回部分结果 ----------


def test_malformed_sql_raises_worker_error(tmp_path):
    db_path = _load_db(tmp_path)

    with pytest.raises(WorkerError) as exc_info:
        run_query(db_path, _plan("THIS IS NOT SQL"), timeout_seconds=10, max_result_rows=500)

    assert exc_info.value.kind in ("crash", "parse")


# ---------- 子进程密钥隔离 ----------


def test_child_env_strips_model_api_keys():
    env = {
        "PATH": os.environ.get("PATH", ""),
        "SYSTEMROOT": os.environ.get("SYSTEMROOT", ""),
        "DASHSCOPE_API_KEY": "fake-dashscope-key",
        "DEEPSEEK_API_KEY": "fake-deepseek-key",
        "DATAPILOT_PORT": "9000",
    }

    clean = sanitize_environ(env)

    assert "DASHSCOPE_API_KEY" not in clean
    assert "DEEPSEEK_API_KEY" not in clean
    # 非密钥变量原样保留
    assert clean["PATH"] == env["PATH"]
    assert clean["SYSTEMROOT"] == env["SYSTEMROOT"]
    assert clean["DATAPILOT_PORT"] == "9000"


def test_run_query_succeeds_with_fake_keys_present(tmp_path, monkeypatch):
    """父进程存在假密钥时，正常查询不受影响（子进程已被剥离密钥）。"""
    monkeypatch.setenv("DASHSCOPE_API_KEY", "fake-key-should-not-leak")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "fake-key-should-not-leak")
    db_path = _load_db(tmp_path)

    result = run_query(
        db_path,
        _plan(f'SELECT count(*) FROM "{TABLE}"'),
        timeout_seconds=10,
        max_result_rows=500,
    )

    assert result.row_count == 1
    assert int(result.rows[0][0]) == 2


# ---------- Job Object 进程树终止（决策点 A：ctypes 零依赖） ----------


@pytest.mark.skipif(os.name != "nt", reason="Windows Job Object 仅在 Windows 生效")
def test_job_object_kills_process_when_handle_closed():
    job = create_job_object()
    child = None
    try:
        child = subprocess.Popen(
            [sys.executable, "-c", "import time; time.sleep(60)"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        assign_process_to_job(job, child.pid)
        assert child.poll() is None  # 确认子进程在运行

        close_handle(job)  # KILL_ON_JOB_CLOSE：关闭句柄即杀光进程树

        try:
            child.wait(timeout=8)
        except subprocess.TimeoutExpired:
            pytest.fail("关闭 Job 句柄后子进程未在 8 秒内退出，进程树终止失效")
        assert child.poll() is not None
    finally:
        if child is not None and child.poll() is None:
            child.kill()
            try:
                child.wait(timeout=5)
            except Exception:
                pass
