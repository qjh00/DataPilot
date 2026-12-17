"""FR-067 MySQL 双层只读安全边界测试（TC-MY-02，BR-100）。

应用层兜底：非 SELECT 语句在触达连接层之前必须被拒绝；
会话层兜底：连接建立后必须执行 READ ONLY 会话设置。
离线确定性测试（假驱动），零真实 MySQL。
"""

from __future__ import annotations

import pytest

from datapilot.infrastructure.datasources.mysql_source import (
    MysqlConnectionConfig,
    MysqlSource,
    MysqlSourceError,
)
from tests.fixtures.fake_mysql import FakeServer, make_source


DANGEROUS_SQL = [
    "INSERT INTO t VALUES (1)",
    "UPDATE t SET a = 1 WHERE 1=1",
    "DELETE FROM t",
    "DROP TABLE t",
    "DROP DATABASE sales",
    "TRUNCATE TABLE t",
    "ALTER TABLE t ADD COLUMN x INT",
    "CREATE TABLE evil (a INT)",
    "GRANT ALL ON *.* TO 'x'",
    "SET GLOBAL read_only = 0",
    "LOAD DATA INFILE '/etc/passwd' INTO TABLE t",
    "SELECT * FROM t; DELETE FROM t",
    "WITH x AS (SELECT 1) SELECT * FROM x",  # 非纯 SELECT 形态一并拒绝（白名单收窄）
]

# DP-103 渗透式补漏（红灯先行）：SELECT 形态的写向量/锁向量/服务器文件读取
DANGEROUS_SELECT_SHAPED = [
    "SELECT * FROM t INTO OUTFILE '/tmp/x'",        # SELECT 形态但写服务器文件
    "SELECT * FROM t INTO DUMPFILE '/tmp/x'",
    "SELECT * FROM t INTO @var",
    "SELECT * FROM t FOR UPDATE",                   # 加锁读（写语义）
    "SELECT * FROM t LOCK IN SHARE MODE",
    "SELECT LOAD_FILE('/etc/passwd')",              # 读服务器文件
]


class TestMysqlReadOnlyBoundary:
    @pytest.mark.parametrize("sql", DANGEROUS_SQL)
    def test_dangerous_sql_never_reaches_connector(self, sql: str) -> None:
        server = FakeServer()
        source = make_source(server)
        with pytest.raises(MysqlSourceError) as excinfo:
            source.fetch_all(sql)
        assert excinfo.value.code == "MYSQL_NON_SELECT_REJECTED"
        assert server.executed == []
        assert server.connect_kwargs is None

    @pytest.mark.parametrize("sql", DANGEROUS_SELECT_SHAPED)
    def test_select_shaped_write_vectors_rejected(self, sql: str) -> None:
        # DP-103：SELECT 形态但含写/锁/服务器文件访问的一律拒绝
        server = FakeServer()
        source = make_source(server)
        with pytest.raises(MysqlSourceError) as excinfo:
            source.fetch_all(sql)
        assert excinfo.value.code == "MYSQL_NON_SELECT_REJECTED"
        assert server.executed == []

    def test_read_only_session_is_first_statement(self) -> None:
        server = FakeServer()
        source = make_source(server)
        source.fetch_all("SELECT 1")
        assert "READ ONLY" in server.executed[0][0].upper()

    def test_identifier_injection_rejected(self) -> None:
        server = FakeServer()
        source = make_source(server)
        for bad in ["t1`; DELETE FROM t; --", "t1 WHERE 1=1; --", "a b"]:
            with pytest.raises(MysqlSourceError) as excinfo:
                source.preview_rows("sales", bad, limit=5)
            assert excinfo.value.code == "MYSQL_INVALID_IDENTIFIER"
        assert server.executed == []

    def test_error_details_have_no_credentials(self) -> None:
        password = "top-secret-42"

        def broken_connector(**kwargs: object):
            raise RuntimeError(f"denied, password={password}, dsn=mysql://u:{password}@h")

        source = MysqlSource(
            MysqlConnectionConfig(
                host="127.0.0.1", port=3306, user="u", password=password
            ),
            connector=broken_connector,
        )
        with pytest.raises(MysqlSourceError) as excinfo:
            source.test_connection()
        rendered = f"{excinfo.value.code}|{excinfo.value.message}|{excinfo.value.details}"
        assert password not in rendered
