"""分析库内部表管理。"""

from __future__ import annotations

import re
import sqlite3
from pathlib import Path
from typing import Iterable, Iterator, Sequence

INTERNAL_TABLE_PATTERN = re.compile(r"^ds_[0-9a-f]{32}$")
INTERNAL_COLUMN_PATTERN = re.compile(r"^c_[0-9]+$")


class AnalyticsCatalog:
    """只接受服务端生成的内部表名；用户表头不进入 SQL 标识符。"""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path

    def connect(self) -> sqlite3.Connection:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(
            self.db_path, timeout=5.0, isolation_level=None
        )
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA journal_mode = WAL")
        connection.execute("PRAGMA busy_timeout = 5000")
        connection.execute("PRAGMA synchronous = NORMAL")
        return connection

    @staticmethod
    def _validate_table(table_name: str) -> None:
        if not INTERNAL_TABLE_PATTERN.fullmatch(table_name):
            raise ValueError("非法内部表名")

    @staticmethod
    def _validate_column(column_name: str) -> None:
        if not INTERNAL_COLUMN_PATTERN.fullmatch(column_name):
            raise ValueError("非法内部列名")

    def read_column(
        self,
        connection: sqlite3.Connection,
        table_name: str,
        column_name: str,
    ) -> list[str | None]:
        """按 rowid 顺序读整列值（DP-030 字段类型修正的转换校验输入）。"""
        self._validate_table(table_name)
        self._validate_column(column_name)
        rows = connection.execute(
            f'SELECT "{column_name}" AS value FROM "{table_name}" ORDER BY rowid'
        ).fetchall()
        return [row["value"] for row in rows]

    def iter_rows(
        self,
        connection: sqlite3.Connection,
        table_name: str,
    ) -> Iterator[sqlite3.Row]:
        """按 rowid 顺序流式读全表（与 read_column 同序，保证行一一对应）。"""
        self._validate_table(table_name)
        return connection.execute(f'SELECT * FROM "{table_name}" ORDER BY rowid')

    def create_table(
        self, connection: sqlite3.Connection, table_name: str, column_count: int
    ) -> None:
        self._validate_table(table_name)
        if column_count <= 0:
            raise ValueError("列数必须大于 0")
        columns = ", ".join(f'"c_{index}" TEXT' for index in range(column_count))
        connection.execute(f'CREATE TABLE "{table_name}" ({columns})')

    def insert_rows(
        self,
        connection: sqlite3.Connection,
        table_name: str,
        rows: Iterable[Sequence[str | None]],
        column_count: int,
        *,
        batch_size: int = 1_000,
    ) -> None:
        self._validate_table(table_name)
        placeholders = ", ".join("?" for _ in range(column_count))
        statement = f'INSERT INTO "{table_name}" VALUES ({placeholders})'

        batch: list[Sequence[str | None]] = []
        for row in rows:
            if len(row) != column_count:
                raise ValueError("行字段数与表结构不一致")
            batch.append(row)
            if len(batch) >= batch_size:
                connection.executemany(statement, batch)
                batch.clear()
        if batch:
            connection.executemany(statement, batch)

    def drop_table(
        self, connection: sqlite3.Connection, table_name: str
    ) -> None:
        self._validate_table(table_name)
        connection.execute(f'DROP TABLE IF EXISTS "{table_name}"')

    def preview(
        self,
        connection: sqlite3.Connection,
        table_name: str,
        *,
        limit: int = 20,
    ) -> list[sqlite3.Row]:
        self._validate_table(table_name)
        if limit <= 0:
            raise ValueError("limit 必须大于 0")
        return list(
            connection.execute(
                f'SELECT * FROM "{table_name}" LIMIT ?', (limit,)
            )
        )

    def table_exists(
        self, connection: sqlite3.Connection, table_name: str
    ) -> bool:
        self._validate_table(table_name)
        row = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
            (table_name,),
        ).fetchone()
        return row is not None
