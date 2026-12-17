"""DP-113 迁移 0012/0013 集成测试（TC-113-01～18，AR-T24 / TC-COL-10）。

覆盖：权限协作三表结构与约束、datasets 归属/共享列、存量回填幂等、
DOWN 回滚可恢复、迁移前自动备份（fail-closed）、原子性与逐表对账。
"""

from __future__ import annotations

import shutil
import sqlite3
from pathlib import Path

import pytest

from datapilot.infrastructure.db.connection import connect_metadata
from datapilot.infrastructure.db.migrations import (
    DEFAULT_MIGRATIONS_DIR,
    MigrationChecksumError,
    MigrationError,
    apply_migrations,
    backfill_legacy_ownership,
    rollback_migration,
)

LEGACY_VERSIONS = [f"{i:04d}" for i in range(1, 12)]
T = "2026-12-01T00:00:00+00:00"


def _copy_sql(dst: Path, versions: list[str]) -> Path:
    dst.mkdir(parents=True, exist_ok=True)
    for path in DEFAULT_MIGRATIONS_DIR.glob("*.sql"):
        if path.name.split("_", 1)[0] in versions:
            shutil.copy(path, dst / path.name)
    return dst


def _copy_down(dst: Path, versions: list[str]) -> None:
    down = dst / "down"
    down.mkdir(parents=True, exist_ok=True)
    for version in versions:
        src = DEFAULT_MIGRATIONS_DIR / "down" / f"{version}_down.sql"
        if src.is_file():
            shutil.copy(src, down / src.name)


def _insert_user(conn: sqlite3.Connection, uid: str, name: str, created: str,
                 role: str = "admin") -> None:
    conn.execute(
        "INSERT INTO users (id, username, password_hash, salt, role, created_at, updated_at)"
        " VALUES (?, ?, 'hash', 'salt', ?, ?, ?)",
        (uid, name, role, created, created),
    )


def _insert_legacy_data(conn: sqlite3.Connection) -> None:
    """0011 版存量数据：跨 8 张表，用于回填与逐表对账。"""
    conn.execute(
        "INSERT INTO source_files (id, original_name, stored_relative_path, size_bytes,"
        " mime_type, sha256, created_at)"
        " VALUES ('sf1','orders.csv','data/uploads/o.csv',1,'text/csv',?,?)",
        ("a" * 64, T),
    )
    for did, name in (("ds1", "订单表"), ("ds2", "汇总表"), ("ds3", "字典表")):
        conn.execute(
            "INSERT INTO datasets (id, source_file_id, name, kind, status, created_at, updated_at)"
            " VALUES (?, 'sf1', ?, 'business', 'ready', ?, ?)",
            (did, name, T, T),
        )
    for fid, ordinal in (("f1", 0), ("f2", 1)):
        conn.execute(
            "INSERT INTO dataset_fields (id, dataset_id, ordinal, source_name,"
            " internal_name, inferred_type) VALUES (?, 'ds1', ?, ?, ?, 'number')",
            (fid, ordinal, f"col{ordinal}", f"c{ordinal}"),
        )
    conn.execute(
        "INSERT INTO metrics (id, dataset_id, name, definition_json, aggregation,"
        " status, created_at, updated_at)"
        " VALUES ('m1','ds1','销售额','{}','sum','active',?,?)",
        (T, T),
    )
    conn.execute(
        "INSERT INTO analysis_sessions (id, dataset_id, status, created_at, updated_at)"
        " VALUES ('as1','ds1','open',?,?)",
        (T, T),
    )
    conn.execute(
        "INSERT INTO conversation_turns (id, session_id, sequence, user_question, created_at)"
        " VALUES ('t1','as1',1,'q',?)",
        (T,),
    )
    conn.execute(
        "INSERT INTO runs (id, turn_id, dataset_id, data_version, state, client_turn_id)"
        " VALUES ('r1','t1','ds1',1,'SUCCEEDED','ct1')"
    )
    conn.execute(
        "INSERT INTO reports (id, dataset_id, data_version, period_type, period_start,"
        " period_end, status, created_at)"
        " VALUES ('rp1','ds1',1,'week','2026-11-24','2026-11-30','SUCCEEDED',?)",
        (T,),
    )


def _legacy_upgraded(tmp_path: Path, with_admin: bool = True):
    """构建 0011 存量库 → 逐段应用 0012/0013，模拟真实升级时序。"""
    conn = connect_metadata(tmp_path / "data" / "metadata.db")
    migrations_dir = _copy_sql(tmp_path / "migrations", LEGACY_VERSIONS)
    apply_migrations(conn, migrations_dir)
    _insert_legacy_data(conn)

    _copy_sql(migrations_dir, ["0012"])
    apply_migrations(conn, migrations_dir)
    if with_admin:
        _insert_user(conn, "u1", "admin1", "2026-12-02T00:00:00+00:00")
        _insert_user(conn, "u2", "admin2", "2026-12-03T00:00:00+00:00")
    _copy_sql(migrations_dir, ["0013"])
    _copy_down(migrations_dir, ["0012", "0013"])
    apply_migrations(conn, migrations_dir)
    return conn, migrations_dir


def _table_names(conn: sqlite3.Connection) -> set[str]:
    return {
        row["name"]
        for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
    }


def _column_names(conn: sqlite3.Connection, table: str) -> set[str]:
    return {row["name"] for row in conn.execute(f"PRAGMA table_info({table})")}


# ---------- TC-113-01/02：全新应用与幂等 ----------

def test_tc113_01_fresh_apply_creates_auth_tables(tmp_path: Path) -> None:
    conn = connect_metadata(tmp_path / "data" / "metadata.db")
    try:
        applied = apply_migrations(conn)
        assert applied[-3:] == ["0013", "0014", "0015"]  # 清单随迁移数增长同步（DP-117）

        tables = _table_names(conn)
        assert {"users", "user_sessions", "audit_logs"} <= tables
        assert {"owner_user_id", "visibility"} <= _column_names(conn, "datasets")

        conn.execute(
            "INSERT INTO users (id, username, password_hash, salt, role,"
            " created_at, updated_at) VALUES ('u1','a','h','s','viewer',?,?)",
            (T, T),
        )
        conn.execute(
            "INSERT INTO user_sessions (id, user_id, token_hash, expires_at, created_at)"
            " VALUES ('s1','u1',?, '2026-12-02T00:00:00+00:00', ?)",
            ("b" * 64, T),
        )
        conn.execute(
            "INSERT INTO audit_logs (id, action, result, created_at)"
            " VALUES ('a1','login','success',?)",
            (T,),
        )
        count = conn.execute(
            "SELECT COUNT(*) AS c FROM schema_migrations"
        ).fetchone()["c"]
        assert count == 15  # 0001~0015（清单随迁移数增长同步，DP-117）
    finally:
        conn.close()


def test_tc113_02_apply_is_idempotent(tmp_path: Path) -> None:
    conn = connect_metadata(tmp_path / "data" / "metadata.db")
    try:
        apply_migrations(conn)
        owner_rows = conn.execute("SELECT COUNT(*) AS c FROM datasets").fetchone()["c"]
        assert apply_migrations(conn) == []
        assert conn.execute("SELECT COUNT(*) AS c FROM datasets").fetchone()["c"] == owner_rows
    finally:
        conn.close()


# ---------- TC-113-03/04/05：约束与外键 ----------

def test_tc113_03_users_constraints(tmp_path: Path) -> None:
    conn = connect_metadata(tmp_path / "data" / "metadata.db")
    try:
        apply_migrations(conn)
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO users (id, username, password_hash, salt, role,"
                " created_at, updated_at) VALUES ('u1','a','h','s','root',?,?)",
                (T, T),
            )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO users (id, username, password_hash, salt, role,"
                " failed_login_count, created_at, updated_at)"
                " VALUES ('u1','a','h','s','admin',-1,?,?)",
                (T, T),
            )
        conn.execute(
            "INSERT INTO users (id, username, password_hash, salt, role,"
            " created_at, updated_at) VALUES ('u1','a','h','s','admin',?,?)",
            (T, T),
        )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO users (id, username, password_hash, salt, role,"
                " created_at, updated_at) VALUES ('u2','a','h','s','viewer',?,?)",
                (T, T),
            )
    finally:
        conn.close()


def test_tc113_04_user_sessions_constraints(tmp_path: Path) -> None:
    conn = connect_metadata(tmp_path / "data" / "metadata.db")
    try:
        apply_migrations(conn)
        conn.execute(
            "INSERT INTO users (id, username, password_hash, salt, role,"
            " created_at, updated_at) VALUES ('u1','a','h','s','admin',?,?)",
            (T, T),
        )
        conn.execute(
            "INSERT INTO user_sessions (id, user_id, token_hash, expires_at, created_at)"
            " VALUES ('s1','u1',?,'2026-12-02T00:00:00+00:00',?)",
            ("b" * 64, T),
        )
        with pytest.raises(sqlite3.IntegrityError):  # token_hash UNIQUE
            conn.execute(
                "INSERT INTO user_sessions (id, user_id, token_hash, expires_at, created_at)"
                " VALUES ('s2','u1',?,'2026-12-02T00:00:00+00:00',?)",
                ("b" * 64, T),
            )
        with pytest.raises(sqlite3.IntegrityError):  # token_hash 定长 64
            conn.execute(
                "INSERT INTO user_sessions (id, user_id, token_hash, expires_at, created_at)"
                " VALUES ('s3','u1','short','2026-12-02T00:00:00+00:00',?)",
                (T,),
            )
        with pytest.raises(sqlite3.IntegrityError):  # user_id 外键
            conn.execute(
                "INSERT INTO user_sessions (id, user_id, token_hash, expires_at, created_at)"
                " VALUES ('s4','ghost',?,'2026-12-02T00:00:00+00:00',?)",
                ("c" * 64, T),
            )
    finally:
        conn.close()


def test_tc113_05_datasets_owner_fk_and_visibility_check(tmp_path: Path) -> None:
    conn = connect_metadata(tmp_path / "data" / "metadata.db")
    try:
        apply_migrations(conn)
        conn.execute(
            "INSERT INTO source_files VALUES ('sf1','o.csv','data/o.csv',1,'text/csv',?,?)",
            ("a" * 64, T),
        )
        with pytest.raises(sqlite3.IntegrityError):  # owner 外键拦截
            conn.execute(
                "INSERT INTO datasets (id, source_file_id, name, kind, status,"
                " owner_user_id, created_at, updated_at)"
                " VALUES ('d1','sf1','n','business','ready','ghost',?,?)",
                (T, T),
            )
        with pytest.raises(sqlite3.IntegrityError):  # visibility 值域
            conn.execute(
                "INSERT INTO datasets (id, source_file_id, name, kind, status,"
                " visibility, created_at, updated_at)"
                " VALUES ('d1','sf1','n','business','ready','public',?,?)",
                (T, T),
            )
        conn.execute(  # NULL 合法（存量语义）
            "INSERT INTO datasets (id, source_file_id, name, kind, status,"
            " created_at, updated_at) VALUES ('d1','sf1','n','business','ready',?,?)",
            (T, T),
        )
    finally:
        conn.close()


# ---------- TC-113-06/07/08/18：回填幂等 ----------

def test_tc113_06_no_admin_backfill_then_converges(tmp_path: Path) -> None:
    conn, _ = _legacy_upgraded(tmp_path, with_admin=False)
    try:
        rows = conn.execute(
            "SELECT id, owner_user_id, visibility FROM datasets ORDER BY id"
        ).fetchall()
        assert [row["visibility"] for row in rows] == ["team"] * 3
        assert [row["owner_user_id"] for row in rows] == [None] * 3  # 无管理员不报错、不瞎归

        # 首个管理员建立后，幂等例程收敛（Q-C4）
        _insert_user(conn, "u9", "late-admin", "2026-12-05T00:00:00+00:00")
        result = backfill_legacy_ownership(conn)
        assert result == {"visibility_marked": 0, "owner_assigned": 3}
        owners = {
            row["owner_user_id"]
            for row in conn.execute("SELECT owner_user_id FROM datasets")
        }
        assert owners == {"u9"}
    finally:
        conn.close()


def test_tc113_07_owner_backfills_to_earliest_admin(tmp_path: Path) -> None:
    conn, _ = _legacy_upgraded(tmp_path, with_admin=True)
    try:
        owners = {
            row["owner_user_id"]
            for row in conn.execute("SELECT owner_user_id FROM datasets")
        }
        assert owners == {"u1"}  # created_at 最早的管理员（确定性）
        visibility = {
            row["visibility"]
            for row in conn.execute("SELECT visibility FROM datasets")
        }
        assert visibility == {"team"}
    finally:
        conn.close()


def test_tc113_08_backfill_repeatable_and_never_flips_private(tmp_path: Path) -> None:
    conn, _ = _legacy_upgraded(tmp_path, with_admin=True)
    try:
        conn.execute(
            "INSERT INTO datasets (id, source_file_id, name, kind, status,"
            " owner_user_id, visibility, created_at, updated_at)"
            " VALUES ('new1','sf1','新私有','business','ready','u1','private',?,?)",
            (T, T),
        )
        for _ in range(3):
            backfill_legacy_ownership(conn)
        row = conn.execute(
            "SELECT owner_user_id, visibility FROM datasets WHERE id = 'new1'"
        ).fetchone()
        assert row["visibility"] == "private"
        assert row["owner_user_id"] == "u1"
        assert conn.execute(
            "SELECT COUNT(*) AS c FROM datasets WHERE visibility = 'team'"
        ).fetchone()["c"] == 3
    finally:
        conn.close()


def test_tc113_18_unmarked_new_row_is_not_flipped_to_team(tmp_path: Path) -> None:
    conn, _ = _legacy_upgraded(tmp_path, with_admin=True)
    try:
        conn.execute(
            "INSERT INTO datasets (id, source_file_id, name, kind, status,"
            " owner_user_id, created_at, updated_at)"
            " VALUES ('new2','sf1','漏写共享态','business','ready','u1',?,?)",
            (T, T),
        )
        backfill_legacy_ownership(conn)
        row = conn.execute(
            "SELECT visibility FROM datasets WHERE id = 'new2'"
        ).fetchone()
        assert row["visibility"] is None  # 不翻 'team'：NULL 视同 private（防泄露）
    finally:
        conn.close()


# ---------- TC-113-09/10/11/12：DOWN 回滚 ----------

def test_tc113_09_rollback_0013_keeps_users_and_audit(tmp_path: Path) -> None:
    conn, migrations_dir = _legacy_upgraded(tmp_path, with_admin=True)
    try:
        conn.execute(
            "INSERT INTO audit_logs (id, actor_user_id, action, result, created_at)"
            " VALUES ('a1','u1','dataset.delete','success',?)",
            (T,),
        )
        assert rollback_migration(conn, migrations_dir) == "0013"

        rows = conn.execute("SELECT owner_user_id, visibility FROM datasets").fetchall()
        assert all(row["owner_user_id"] is None and row["visibility"] is None for row in rows)
        assert conn.execute("SELECT COUNT(*) AS c FROM users").fetchone()["c"] == 2
        assert conn.execute("SELECT COUNT(*) AS c FROM audit_logs").fetchone()["c"] == 1
        assert conn.execute(
            "SELECT COUNT(*) AS c FROM schema_migrations WHERE version = '0013'"
        ).fetchone()["c"] == 0
    finally:
        conn.close()


def test_tc113_10_rollback_0012_drops_schema_keeps_data(tmp_path: Path) -> None:
    conn, migrations_dir = _legacy_upgraded(tmp_path, with_admin=True)
    try:
        rollback_migration(conn, migrations_dir)
        rollback_migration(conn, migrations_dir)

        tables = _table_names(conn)
        assert not {"users", "user_sessions", "audit_logs"} & tables
        columns = _column_names(conn, "datasets")
        assert not {"owner_user_id", "visibility"} & columns
        assert conn.execute("SELECT COUNT(*) AS c FROM datasets").fetchone()["c"] == 3
        names = {row["name"] for row in conn.execute("SELECT name FROM datasets")}
        assert names == {"订单表", "汇总表", "字典表"}
        assert conn.execute("SELECT COUNT(*) AS c FROM reports").fetchone()["c"] == 1
    finally:
        conn.close()


def test_tc113_11_rollback_then_reapply_matches_first_apply(tmp_path: Path) -> None:
    conn, migrations_dir = _legacy_upgraded(tmp_path, with_admin=True)
    try:
        rollback_migration(conn, migrations_dir)
        rollback_migration(conn, migrations_dir)
        applied = apply_migrations(conn, migrations_dir)
        assert applied == ["0012", "0013"]
        assert {"users", "user_sessions", "audit_logs"} <= _table_names(conn)
        assert conn.execute("SELECT COUNT(*) AS c FROM datasets").fetchone()["c"] == 3
    finally:
        conn.close()


def test_tc113_12_rollback_refuses_bad_targets(tmp_path: Path) -> None:
    conn, migrations_dir = _legacy_upgraded(tmp_path, with_admin=True)
    try:
        with pytest.raises(MigrationError):  # 非最新版本
            rollback_migration(conn, migrations_dir, version="0012")
        with pytest.raises(MigrationError):  # 未应用版本
            rollback_migration(conn, migrations_dir, version="0099")
    finally:
        conn.close()

    # down 文件缺失
    tmp2 = tmp_path / "case2"
    conn2 = connect_metadata(tmp2 / "data" / "metadata.db")
    dir2 = _copy_sql(tmp2 / "migrations", LEGACY_VERSIONS + ["0012"])
    try:
        apply_migrations(conn2, dir2)
        with pytest.raises(MigrationError):
            rollback_migration(conn2, dir2)
    finally:
        conn2.close()


# ---------- TC-113-13/14：原子性与校验和 ----------

def test_tc113_13_bad_migration_rolls_back_atomically(tmp_path: Path) -> None:
    migrations_dir = _copy_sql(tmp_path / "migrations", LEGACY_VERSIONS)
    (migrations_dir / "0012_bad.sql").write_text(
        "CREATE TABLE should_rollback (id TEXT);\n"
        "CREATE TABLE broken (;\n",
        encoding="utf-8",
    )
    conn = connect_metadata(tmp_path / "data" / "metadata.db")
    try:
        with pytest.raises(MigrationError):
            apply_migrations(conn, migrations_dir)
        assert "should_rollback" not in _table_names(conn)
        assert conn.execute(
            "SELECT COUNT(*) AS c FROM schema_migrations WHERE version = '0012'"
        ).fetchone()["c"] == 0
    finally:
        conn.close()


def test_tc113_14_tampered_up_file_is_rejected(tmp_path: Path) -> None:
    migrations_dir = _copy_sql(tmp_path / "migrations", LEGACY_VERSIONS + ["0012", "0013"])
    _copy_down(migrations_dir, ["0012", "0013"])
    conn = connect_metadata(tmp_path / "data" / "metadata.db")
    try:
        apply_migrations(conn, migrations_dir)
        target = migrations_dir / "0012_add_auth_tables.sql"
        target.write_text(target.read_text(encoding="utf-8") + "\n-- tampered\n", encoding="utf-8")
        with pytest.raises(MigrationChecksumError):
            apply_migrations(conn, migrations_dir)
    finally:
        conn.close()


# ---------- TC-113-15/16：迁移前自动备份 ----------

def test_tc113_15_backup_before_migration_and_skip_on_fresh(tmp_path: Path) -> None:
    conn = connect_metadata(tmp_path / "data" / "metadata.db")
    migrations_dir = _copy_sql(tmp_path / "migrations", LEGACY_VERSIONS)
    apply_migrations(conn, migrations_dir)
    _insert_legacy_data(conn)

    backup_root = tmp_path / "backup"
    backup_root.mkdir()
    _copy_sql(migrations_dir, ["0012", "0013"])
    apply_migrations(conn, migrations_dir, backup_dir=backup_root)

    backups = list(backup_root.glob("pre_migration_*"))
    assert len(backups) == 1
    snapshot = backups[0] / "metadata.db"
    assert snapshot.is_file()
    snap_conn = sqlite3.connect(snapshot)
    snap_conn.row_factory = sqlite3.Row
    try:
        assert snap_conn.execute("SELECT COUNT(*) AS c FROM datasets").fetchone()["c"] == 3
        assert "users" not in _table_names(snap_conn)  # 迁移前状态
    finally:
        snap_conn.close()
        conn.close()

    # 全新空库：无存量可保，跳过备份
    fresh_backup = tmp_path / "backup2"
    fresh_backup.mkdir()
    conn2 = connect_metadata(tmp_path / "data2" / "metadata.db")
    try:
        apply_migrations(conn2, DEFAULT_MIGRATIONS_DIR, backup_dir=fresh_backup)
        assert list(fresh_backup.glob("pre_migration_*")) == []
    finally:
        conn2.close()


def test_tc113_16_backup_failure_blocks_migration(tmp_path: Path) -> None:
    conn = connect_metadata(tmp_path / "data" / "metadata.db")
    migrations_dir = _copy_sql(tmp_path / "migrations", LEGACY_VERSIONS)
    apply_migrations(conn, migrations_dir)
    _insert_legacy_data(conn)
    _copy_sql(migrations_dir, ["0012", "0013"])

    bad_backup_dir = tmp_path / "not_a_dir"
    bad_backup_dir.write_text("我是文件不是目录", encoding="utf-8")
    with pytest.raises(MigrationError):
        apply_migrations(conn, migrations_dir, backup_dir=bad_backup_dir)

    assert "users" not in _table_names(conn)  # 迁移未执行
    assert conn.execute(
        "SELECT COUNT(*) AS c FROM schema_migrations WHERE version = '0012'"
    ).fetchone()["c"] == 0
    conn.close()


# ---------- TC-113-17：存量逐表对账 ----------

def test_tc113_17_no_row_lost_across_tables(tmp_path: Path) -> None:
    conn = connect_metadata(tmp_path / "data" / "metadata.db")
    migrations_dir = _copy_sql(tmp_path / "migrations", LEGACY_VERSIONS)
    apply_migrations(conn, migrations_dir)
    _insert_legacy_data(conn)

    def counts() -> dict[str, int]:
        return {
            table: conn.execute(f"SELECT COUNT(*) AS c FROM {table}").fetchone()["c"]
            for table in ("source_files", "datasets", "dataset_fields", "metrics",
                          "analysis_sessions", "conversation_turns", "runs", "reports")
        }

    before = counts()
    _copy_sql(migrations_dir, ["0012", "0013"])
    apply_migrations(conn, migrations_dir)
    assert counts() == before
    assert {row["name"] for row in conn.execute("SELECT name FROM datasets")} == {
        "订单表", "汇总表", "字典表"
    }
    conn.close()
