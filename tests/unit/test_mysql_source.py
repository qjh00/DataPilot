"""FR-067 MySQL 只读数据源适配器单元测试（TC-MY-01/03/04/10）。

约定：离线确定性测试，零真实 MySQL（假驱动注入），零 API。
TDD：先红后绿（DP-099）。
"""

from __future__ import annotations

import csv
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from datapilot.infrastructure.datasources.mysql_source import (
    MysqlConnectionConfig,
    MysqlSource,
    MysqlSourceError,
    quote_identifier,
    stringify_value,
    validate_identifier,
    write_snapshot_csv,
)
from tests.fixtures.fake_mysql import TEST_PASSWORD, FakeServer, make_source

PASSWORD = TEST_PASSWORD


@pytest.fixture()
def server() -> FakeServer:
    return FakeServer()


# ---- TC-MY-01 标识符校验 ------------------------------------------------------


class TestIdentifierValidation:
    @pytest.mark.parametrize(
        "name",
        ["sales", "sales_db", "T1", "a$b", "订单表_备份", "x" * 64],
    )
    def test_valid_identifier_passes(self, name: str) -> None:
        assert validate_identifier(name) == name

    @pytest.mark.parametrize(
        "name",
        [
            "",
            "a b",
            "a;drop",
            "a`b",
            "a'b",
            'a"b',
            "a.b",
            "a--b",
            "x" * 65,
            "库.表",
        ],
    )
    def test_invalid_identifier_rejected(self, name: str) -> None:
        with pytest.raises(MysqlSourceError) as excinfo:
            validate_identifier(name)
        assert excinfo.value.code == "MYSQL_INVALID_IDENTIFIER"

    def test_quote_identifier_wraps_backticks(self) -> None:
        assert quote_identifier("sales") == "`sales`"

    def test_injected_identifier_never_reaches_connector(
        self, server: FakeServer
    ) -> None:
        source = make_source(server)
        with pytest.raises(MysqlSourceError):
            source.preview_rows("sales", "t1`; DROP TABLE x; --", limit=5)
        assert server.connect_kwargs is None


# ---- TC-MY-02 应用层只读（详见 tests/security/test_mysql_readonly.py） --------


class TestSelectOnlyGuard:
    @pytest.mark.parametrize(
        "sql",
        [
            "INSERT INTO t VALUES (1)",
            "UPDATE t SET a=1",
            "DELETE FROM t",
            "DROP TABLE t",
            "ALTER TABLE t ADD c INT",
            "CREATE TABLE t (a INT)",
            "SELECT 1; DROP TABLE t",
            "/*c*/ DELETE FROM t",
            "TRUNCATE TABLE t",
        ],
    )
    def test_non_select_rejected_before_connection(self, sql: str) -> None:
        source = make_source(FakeServer())
        with pytest.raises(MysqlSourceError) as excinfo:
            source.fetch_all(sql)
        assert excinfo.value.code == "MYSQL_NON_SELECT_REJECTED"

    @pytest.mark.parametrize("sql", ["SELECT 1", "  select 1", "SELECT * FROM t"])
    def test_select_allowed(self, sql: str, server: FakeServer) -> None:
        source = make_source(server)
        source.fetch_all(sql)
        assert server.executed  # 到达连接层


# ---- TC-MY-03 行分批读取与行数上限 -------------------------------------------


class TestTableRead:
    def test_batches_streamed_in_chunks(self, server: FakeServer) -> None:
        rows = [(f"r{i}", i) for i in range(25)]
        server.tables[("sales", "t1")] = rows
        server.columns[("sales", "t1")] = ["name", "n"]
        source = make_source(server)
        with source.read_table("sales", "t1", max_rows=100, batch_size=10) as reader:
            assert reader.columns == ["name", "n"]
            batches = list(reader.batches())
        assert [len(b) for b in batches] == [10, 10, 5]
        assert batches[0][0] == ["r0", "0"]  # 值已字符串化

    def test_row_limit_aborts_import(self, server: FakeServer) -> None:
        rows = [(i,) for i in range(10)]
        server.tables[("sales", "t1")] = rows
        server.columns[("sales", "t1")] = ["n"]
        source = make_source(server)
        with source.read_table("sales", "t1", max_rows=5, batch_size=2) as reader:
            with pytest.raises(MysqlSourceError) as excinfo:
                list(reader.batches())
        assert excinfo.value.code == "MYSQL_ROW_LIMIT"

    def test_preview_limits_rows(self, server: FakeServer) -> None:
        rows = [(i,) for i in range(50)]
        server.tables[("sales", "t1")] = rows
        server.columns[("sales", "t1")] = ["n"]
        source = make_source(server)
        columns, preview = source.preview_rows("sales", "t1", limit=20)
        assert columns == ["n"]
        assert len(preview) == 20

    def test_list_tables_estimates(self, server: FakeServer) -> None:
        server.schema_rows = [("t1", 10000, 44), ("t2", 5, 3)]
        source = make_source(server)
        tables = source.list_tables("sales")
        assert tables == [
            {"table_name": "t1", "estimated_rows": 10000, "column_count": 44},
            {"table_name": "t2", "estimated_rows": 5, "column_count": 3},
        ]

    def test_connections_closed_after_read(self, server: FakeServer) -> None:
        server.tables[("sales", "t1")] = [(1,)]
        server.columns[("sales", "t1")] = ["n"]
        source = make_source(server)
        with source.read_table("sales", "t1", max_rows=10) as reader:
            list(reader.batches())
        assert server.connections_closed == 1


# ---- TC-MY-04 凭据脱敏 --------------------------------------------------------


class TestCredentialRedaction:
    def test_error_message_never_contains_password(self, server: FakeServer) -> None:
        def broken_connector(**kwargs: object) -> FakeConnection:
            raise RuntimeError(f"Access denied for user 'dp_ro' using password: {PASSWORD}")

        config = MysqlConnectionConfig(
            host="127.0.0.1", port=3306, user="dp_ro", password=PASSWORD
        )
        source = MysqlSource(config, connector=broken_connector)
        with pytest.raises(MysqlSourceError) as excinfo:
            source.test_connection()
        text = f"{excinfo.value.message} {excinfo.value.details}"
        assert PASSWORD not in text

    def test_redact_truncates_and_strips(self) -> None:
        from datapilot.infrastructure.datasources.mysql_source import redact

        raw = f"err {PASSWORD} " + "x" * 500
        cleaned = redact(raw, PASSWORD)
        assert PASSWORD not in cleaned
        assert len(cleaned) <= 200


# ---- TC-MY-10 值字符串化与 CSV 快照保真 --------------------------------------


class TestValueFidelity:
    @pytest.mark.parametrize(
        "value,expected",
        [
            (None, None),
            ("abc", "abc"),
            ("含,逗号", "含,逗号"),
            ('引"号', '引"号'),
            ("换\n行", "换\n行"),
            (42, "42"),
            (3.14, "3.14"),
            (Decimal("12.34"), "12.34"),
            (Decimal("12.3400"), "12.3400"),
            (datetime(2026, 1, 2, 3, 4, 5), "2026-01-02 03:04:05"),
            (date(2026, 1, 2), "2026-01-02"),
            (True, "1"),
            (False, "0"),
            (b"hello", "hello"),
        ],
    )
    def test_stringify_value(self, value: object, expected: str | None) -> None:
        assert stringify_value(value) == expected

    def test_binary_non_utf8_rejected(self) -> None:
        with pytest.raises(MysqlSourceError) as excinfo:
            stringify_value(b"\xff\xfe\x00")
        assert excinfo.value.code == "MYSQL_QUERY_FAILED"

    def test_csv_snapshot_round_trip(self, tmp_path: Path) -> None:
        # 期望值独立手写（对照口径不来自被测代码）
        columns = ["name", "amount", "when", "note"]
        batches = [
            [
                ["含,逗号", "12.34", "2026-01-02 03:04:05", '引"号'],
                ["换\n行", None, "2026-01-02", ""],
            ]
        ]
        target = tmp_path / "snapshot.csv"
        write_snapshot_csv(target, columns, batches)
        with target.open("r", encoding="utf-8", newline="") as fh:
            rows = list(csv.reader(fh))
        assert rows[0] == ["name", "amount", "when", "note"]
        assert rows[1] == ["含,逗号", "12.34", "2026-01-02 03:04:05", '引"号']
        assert rows[2] == ["换\n行", "", "2026-01-02", ""]


# ---- 连接参数（BR-103/BR-105） -------------------------------------------------


class TestConnectionParams:
    def test_connector_receives_expected_params(self, server: FakeServer) -> None:
        source = make_source(server)
        source.test_connection()
        kwargs = server.connect_kwargs or {}
        assert kwargs["host"] == "127.0.0.1"
        assert kwargs["port"] == 3306
        assert kwargs["user"] == "dp_ro"
        assert kwargs["password"] == PASSWORD
        assert kwargs["connect_timeout"] == 10

    def test_read_only_session_enforced_on_connect(self, server: FakeServer) -> None:
        source = make_source(server)
        source.test_connection()
        first_sql = server.executed[0][0]
        assert "READ ONLY" in first_sql.upper()
