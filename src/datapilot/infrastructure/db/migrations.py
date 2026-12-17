from __future__ import annotations

import hashlib
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from ...domain.models import utc_now_iso

DEFAULT_MIGRATIONS_DIR = Path(__file__).parent / "migrations"


class MigrationError(RuntimeError):
    """迁移无法安全执行。"""


class MigrationChecksumError(MigrationError):
    """已应用迁移文件被修改。"""


def _discover(migrations_dir: Path) -> list[tuple[str, Path]]:
    if not migrations_dir.is_dir():
        raise MigrationError(f"迁移目录不存在: {migrations_dir}")

    discovered: list[tuple[str, Path]] = []
    seen: set[str] = set()

    for path in sorted(migrations_dir.glob("*.sql")):
        version = path.name.split("_", 1)[0]
        if not version.isdigit():
            raise MigrationError(f"迁移文件名必须以数字版本开头: {path.name}")
        if version in seen:
            raise MigrationError(f"迁移版本重复: {version}")
        seen.add(version)
        discovered.append((version, path))

    if not discovered:
        raise MigrationError("没有可执行的迁移文件")
    return discovered


def _split_statements(sql: str) -> list[str]:
    """按完整语句拆分，避免 executescript 的隐式提交。"""
    statements: list[str] = []
    buffer = ""

    for line in sql.splitlines(keepends=True):
        buffer += line
        if sqlite3.complete_statement(buffer):
            statement = buffer.strip()
            if statement:
                statements.append(statement)
            buffer = ""

    tail = buffer.strip()
    if tail:
        statements.append(tail)
    return statements


def _ensure_migrations_table(connection: sqlite3.Connection) -> None:
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS schema_migrations (
            version TEXT PRIMARY KEY,
            checksum TEXT NOT NULL,
            applied_at TEXT NOT NULL
        )
        """
    )


def _down_path(directory: Path, version: str) -> Path:
    return directory / "down" / f"{version}_down.sql"


def _backup_before_migration(connection: sqlite3.Connection, backup_dir: Path) -> None:
    """迁移前自动备份元数据库到工作区 backup/（DP-113，AR-T18）。

    仅当库内已有业务表（非全新空库）时备份；备份失败即拒绝迁移（fail-closed）。
    使用 sqlite3 backup API 获取 WAL（预写日志）一致快照。
    """
    count = connection.execute(
        "SELECT COUNT(*) FROM sqlite_master WHERE type = 'table' "
        "AND name NOT LIKE 'sqlite_%' AND name != 'schema_migrations'"
    ).fetchone()[0]
    if count == 0:
        return

    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%f")
    target_dir = Path(backup_dir) / f"pre_migration_{timestamp}"
    try:
        target_dir.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(target_dir / "metadata.db") as target:
            connection.backup(target)
    except (OSError, sqlite3.Error) as exc:
        raise MigrationError("迁移前自动备份失败，拒绝执行迁移") from exc


def apply_migrations(
    connection: sqlite3.Connection,
    migrations_dir: Path | None = None,
    backup_dir: Path | None = None,
) -> list[str]:
    """应用未执行迁移；每个迁移单独事务，失败全部回滚。

    backup_dir 提供且存在待应用迁移时，先备份到 backup/pre_migration_<UTC 时间戳>/
    （全新空库跳过）；备份失败拒绝迁移。
    """
    directory = migrations_dir or DEFAULT_MIGRATIONS_DIR
    discovered = _discover(directory)

    _ensure_migrations_table(connection)
    applied_rows = {
        row["version"]: row["checksum"]
        for row in connection.execute(
            "SELECT version, checksum FROM schema_migrations"
        )
    }

    files_by_version = dict(discovered)
    for version in applied_rows:
        if version not in files_by_version:
            raise MigrationError(f"已应用迁移文件缺失: {version}")

    if backup_dir is not None and any(
        version not in applied_rows for version, _ in discovered
    ):
        _backup_before_migration(connection, Path(backup_dir))

    applied_now: list[str] = []
    for version, path in discovered:
        checksum = hashlib.sha256(path.read_bytes()).hexdigest()

        if version in applied_rows:
            if applied_rows[version] != checksum:
                raise MigrationChecksumError(
                    f"迁移 {version} 已被修改，拒绝启动"
                )
            continue

        statements = _split_statements(path.read_text(encoding="utf-8"))
        if not statements:
            raise MigrationError(f"迁移 {version} 没有可执行语句")

        connection.execute("BEGIN IMMEDIATE")
        try:
            for statement in statements:
                connection.execute(statement)
            connection.execute(
                "INSERT INTO schema_migrations (version, checksum, applied_at) "
                "VALUES (?, ?, ?)",
                (version, checksum, utc_now_iso()),
            )
        except sqlite3.Error as exc:
            connection.rollback()
            raise MigrationError(f"迁移 {version} 执行失败") from exc
        except BaseException:
            connection.rollback()
            raise
        else:
            connection.commit()
            applied_now.append(version)

    return applied_now


def rollback_migration(
    connection: sqlite3.Connection,
    migrations_dir: Path | None = None,
    version: str | None = None,
) -> str:
    """回滚最新已应用迁移（LIFO 顺序保护）。

    执行 migrations/down/<version>_down.sql 并移除 schema_migrations 登记；
    仅允许回滚最新已应用版本；down 文件缺失即拒绝。down 文件不登记校验和
    （已知限制，回滚属运维操作，up 校验和已覆盖防篡改主路径）。
    """
    directory = migrations_dir or DEFAULT_MIGRATIONS_DIR
    _ensure_migrations_table(connection)
    applied = [
        row[0]
        for row in connection.execute(
            "SELECT version FROM schema_migrations ORDER BY rowid"
        )
    ]
    if not applied:
        raise MigrationError("没有已应用的迁移可回滚")

    target = version or applied[-1]
    if target not in applied:
        raise MigrationError(f"迁移 {target} 未应用，无法回滚")
    if target != applied[-1]:
        raise MigrationError(f"仅允许回滚最新已应用迁移: {applied[-1]}")

    down_file = _down_path(directory, target)
    if not down_file.is_file():
        raise MigrationError(f"缺少回滚脚本: {down_file.name}")

    statements = _split_statements(down_file.read_text(encoding="utf-8"))
    if not statements:
        raise MigrationError(f"回滚脚本 {target} 没有可执行语句")

    connection.execute("BEGIN IMMEDIATE")
    try:
        for statement in statements:
            connection.execute(statement)
        connection.execute(
            "DELETE FROM schema_migrations WHERE version = ?", (target,)
        )
    except sqlite3.Error as exc:
        connection.rollback()
        raise MigrationError(f"迁移 {target} 回滚失败") from exc
    except BaseException:
        connection.rollback()
        raise
    else:
        connection.commit()
    return target


_VISIBILITY_BACKFILL_SQL = (
    "UPDATE datasets SET visibility = 'team' "
    "WHERE visibility IS NULL AND owner_user_id IS NULL"
)
_OWNER_BACKFILL_SQL = (
    "UPDATE datasets SET owner_user_id = ("
    "SELECT id FROM users WHERE role = 'admin' ORDER BY created_at, id LIMIT 1"
    ") WHERE owner_user_id IS NULL "
    "AND EXISTS (SELECT 1 FROM users WHERE role = 'admin')"
)


def backfill_legacy_ownership(connection: sqlite3.Connection) -> dict[str, int]:
    """幂等回填存量共享态与归属（DP-113，DEC-20261210-100 口径）。

    仅回填"两列都未标记"（owner_user_id IS NULL 且 visibility IS NULL）的
    存量行，任意重复执行结果不变；无管理员时只标共享态，归属留 NULL，
    由启动接线在首个管理员建立后自动收敛（Q-C4）。
    """
    connection.execute("BEGIN IMMEDIATE")
    try:
        visibility_marked = connection.execute(_VISIBILITY_BACKFILL_SQL).rowcount
        owner_assigned = connection.execute(_OWNER_BACKFILL_SQL).rowcount
    except BaseException:
        connection.rollback()
        raise
    else:
        connection.commit()
    return {
        "visibility_marked": visibility_marked,
        "owner_assigned": owner_assigned,
    }
