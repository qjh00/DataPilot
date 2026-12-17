"""FR-067 测试用 MySQL 假驱动（fake driver）。

模拟 DBAPI 2.0 连接/游标：记录执行的 SQL、按 SQL 形态返回预置结果，
使 MySQL 适配器测试零真实数据库、零网络、可确定性复现。
"""

from __future__ import annotations

from datapilot.infrastructure.datasources.mysql_source import (
    MysqlConnectionConfig,
    MysqlSource,
)

TEST_PASSWORD = "s3cret-p@ss"


class FakeCursor:
    def __init__(self, server: "FakeServer") -> None:
        self._server = server
        self.description = None
        self._rows: list[tuple] = []
        self._position = 0

    def __enter__(self) -> "FakeCursor":
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    def execute(self, sql: str, params: tuple | None = None) -> int:
        self._server.executed.append((sql, params or ()))
        normalized = sql.strip().upper()
        if normalized.startswith("SET "):
            self._rows = []
            self.description = None
        elif normalized.startswith("SELECT 1"):
            self._rows = [(1,)]
            self.description = (("1",),)
        elif "INFORMATION_SCHEMA.TABLES" in normalized:
            self._rows = list(self._server.schema_rows)
            self.description = (("TABLE_NAME",), ("TABLE_ROWS",), ("COLUMN_COUNT",))
        elif normalized.startswith("SELECT * FROM"):
            table = self._server.resolve_table(sql)
            rows = self._server.tables.get(table, [])
            if params:
                rows = rows[: int(params[0])]
            self._rows = [tuple(row) for row in rows]
            columns = self._server.columns.get(table, [])
            self.description = tuple((name,) for name in columns)
        else:
            raise AssertionError(f"假驱动收到未预期 SQL: {sql}")
        self._position = 0
        return len(self._rows)

    def fetchall(self) -> list[tuple]:
        return list(self._rows)

    def fetchmany(self, size: int) -> list[tuple]:
        batch = self._rows[self._position : self._position + size]
        self._position += len(batch)
        return list(batch)

    def close(self) -> None:
        self._server.cursors_closed += 1


class FakeConnection:
    def __init__(self, server: "FakeServer") -> None:
        self._server = server

    def cursor(self) -> FakeCursor:
        return FakeCursor(self._server)

    def close(self) -> None:
        self._server.connections_closed += 1


class FakeServer:
    """极简 MySQL 假实现：表数据 + schema 元数据 + 调用记录。"""

    def __init__(self) -> None:
        self.tables: dict[tuple[str, str], list[tuple]] = {}
        self.columns: dict[tuple[str, str], list[str]] = {}
        self.schema_rows: list[tuple] = []
        self.executed: list[tuple[str, tuple]] = []
        self.cursors_closed = 0
        self.connections_closed = 0
        self.connect_kwargs: dict | None = None

    def connector(self, **kwargs: object) -> FakeConnection:
        self.connect_kwargs = dict(kwargs)
        return FakeConnection(self)

    @staticmethod
    def resolve_table(sql: str) -> tuple[str, str]:
        # 解析 `db`.`tbl` 或裸 tbl 形态（假驱动约定，仅测试用）
        body = sql.split("FROM", 1)[1].split("LIMIT")[0].strip()
        if "`.`" in body:
            db, tbl = body.split("`.`")
            return (db.strip("`"), tbl.strip("`"))
        return ("", body.strip("`"))


def make_source(server: FakeServer) -> MysqlSource:
    config = MysqlConnectionConfig(
        host="127.0.0.1",
        port=3306,
        user="dp_ro",
        password=TEST_PASSWORD,
        database="sales",
    )
    return MysqlSource(config, connector=server.connector)
