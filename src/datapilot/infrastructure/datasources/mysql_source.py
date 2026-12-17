"""MySQL 本地只读数据源适配器（FR-067，快照导入模式）。

安全边界（BR-100/103/104）：
- 应用层只读：仅允许纯 SELECT 单语句，非 SELECT 在触达连接层之前被拒绝；
- 会话层只读：连接建立后立即执行 `SET SESSION TRANSACTION READ ONLY`；
- 标识符白名单：库名/表名仅允许 `[\\w$]`（含中日韩文字）且 ≤64 字符，SQL 内反引号转义；
- 值参数化：所有查询值通过占位符传入，永不进入 SQL 字符串；
- 凭据脱敏：错误信息与日志不出现密码原文（redact）。
"""

from __future__ import annotations

import csv
import re
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass
from datetime import date, datetime, time
from decimal import Decimal
from pathlib import Path
from typing import Any, Callable, Iterable, Iterator, TextIO

# 错误码（与 27 号增量规格 §6 对应）
MYSQL_NOT_CONFIGURED = "MYSQL_NOT_CONFIGURED"
MYSQL_CONNECT_FAILED = "MYSQL_CONNECT_FAILED"
MYSQL_INVALID_IDENTIFIER = "MYSQL_INVALID_IDENTIFIER"
MYSQL_NON_SELECT_REJECTED = "MYSQL_NON_SELECT_REJECTED"
MYSQL_QUERY_FAILED = "MYSQL_QUERY_FAILED"
MYSQL_ROW_LIMIT = "MYSQL_ROW_LIMIT"

_IDENTIFIER_PATTERN = re.compile(r"^[\w$]{1,64}$", re.UNICODE)
_SELECT_PATTERN = re.compile(r"^\s*SELECT\b", re.IGNORECASE)
# SELECT 形态但带写/锁/服务器文件访问语义的一律拒绝（DP-103 渗透补漏）
_SELECT_FORBIDDEN_PATTERNS = [
    re.compile(r"\bINTO\s+(OUTFILE|DUMPFILE|@)", re.IGNORECASE),
    re.compile(r"\bFOR\s+UPDATE\b", re.IGNORECASE),
    re.compile(r"\bLOCK\s+IN\s+SHARE\s+MODE\b", re.IGNORECASE),
    re.compile(r"\bLOAD_FILE\s*\(", re.IGNORECASE),
]
# 脱敏：DSN/URL、Windows 路径、堆栈起始（BR-103）
_DSN_PATTERN = re.compile(r"[A-Za-z][A-Za-z0-9+.\-]*://\S+")
_WIN_PATH_PATTERN = re.compile(r"\b[A-Za-z]:[\\/]\S*")
_TRACEBACK_MARKER = "Traceback"

READ_ONLY_SESSION_SQL = "SET SESSION TRANSACTION READ ONLY"

DEFAULT_CONNECT_TIMEOUT = 10
DEFAULT_READ_TIMEOUT = 60


class MysqlSourceError(Exception):
    """MySQL 数据源错误（消息已脱敏，可直接用于 API 错误映射）。"""

    def __init__(self, code: str, message: str, details: dict[str, Any] | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details or {}


@dataclass(frozen=True)
class MysqlConnectionConfig:
    """MySQL 连接配置（密码仅驻留内存，禁止写入日志/响应）。"""

    host: str
    port: int = 3306
    user: str = ""
    password: str = ""
    database: str = ""

    @property
    def configured(self) -> bool:
        return bool(self.host.strip() and self.user.strip())


def redact(text: str, secret: str, max_length: int = 200) -> str:
    """脱敏：移除密码原文、DSN/URL、路径、堆栈，截断长度（BR-103）。"""
    cleaned = text
    if _TRACEBACK_MARKER in cleaned:
        cleaned = cleaned.split(_TRACEBACK_MARKER, 1)[0]
    cleaned = _DSN_PATTERN.sub("***", cleaned)
    cleaned = _WIN_PATH_PATTERN.sub("***", cleaned)
    if secret:
        cleaned = cleaned.replace(secret, "***")
    cleaned = "".join(ch for ch in cleaned if ch.isprintable() or ch in " \t")
    if len(cleaned) > max_length:
        cleaned = cleaned[: max_length - 3] + "..."
    return cleaned


def validate_identifier(name: str, *, kind: str = "名称") -> str:
    """标识符白名单校验（BR-104）：仅 `\\w$` 字符（含中文）且 ≤64 字符。"""
    if not isinstance(name, str) or not _IDENTIFIER_PATTERN.fullmatch(name):
        raise MysqlSourceError(
            MYSQL_INVALID_IDENTIFIER,
            f"MySQL {kind}不合法：仅允许字母/数字/下划线/美元符（可含中文），长度 1~64",
            {"kind": kind},
        )
    return name


def quote_identifier(name: str, *, kind: str = "名称") -> str:
    """校验后反引号转义（合法字符集内不可能存在反引号，双保险）。"""
    validate_identifier(name, kind=kind)
    return f"`{name}`"


def ensure_select_only(sql: str) -> None:
    """应用层只读兜底（BR-100）：仅允许纯 SELECT 单语句。"""
    if not isinstance(sql, str) or not _SELECT_PATTERN.match(sql):
        raise MysqlSourceError(
            MYSQL_NON_SELECT_REJECTED,
            "仅允许 SELECT 查询语句",
        )
    if ";" in sql:
        raise MysqlSourceError(
            MYSQL_NON_SELECT_REJECTED,
            "仅允许单条 SELECT 查询语句",
        )
    for pattern in _SELECT_FORBIDDEN_PATTERNS:
        if pattern.search(sql):
            raise MysqlSourceError(
                MYSQL_NON_SELECT_REJECTED,
                "查询包含写入/锁定/服务器文件访问语义，已拒绝",
            )


def stringify_value(value: object) -> str | None:
    """MySQL 值 → 快照文本（None → 空单元格；日期/小数保真；二进制拒绝）。"""
    if value is None:
        return None
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, datetime):
        return value.isoformat(sep=" ")
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, time):
        return value.isoformat()
    if isinstance(value, bytes):
        try:
            return value.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise MysqlSourceError(
                MYSQL_QUERY_FAILED,
                "表包含无法按 UTF-8 解码的二进制列，暂不支持导入",
            ) from exc
    if isinstance(value, (int, float, Decimal)):
        return str(value)
    return str(value)


def write_snapshot_csv(
    target: "Path | TextIO[str]",
    columns: list[str],
    batches: Iterable[list[list[str | None]]],
) -> int:
    """写 CSV 快照（UTF-8，标准 csv 转义；None → 空单元格），返回写入行数。

    target 可为路径或已打开的文本流（DP-100：流式写临时快照文件）。
    """
    if isinstance(target, (str, Path)):
        with Path(target).open("w", encoding="utf-8", newline="") as fh:
            return _write_snapshot_rows(fh, columns, batches)
    return _write_snapshot_rows(target, columns, batches)


def _write_snapshot_rows(
    fh: "TextIO[str]",
    columns: list[str],
    batches: Iterable[list[list[str | None]]],
) -> int:
    written = 0
    writer = csv.writer(fh)
    writer.writerow(columns)
    for batch in batches:
        for row in batch:
            writer.writerow(["" if cell is None else cell for cell in row])
            written += 1
    return written


class _TableReader(AbstractContextManager["_TableReader"]):
    """流式读取 MySQL 表：列名 + 分批行（fetchmany），行数超限即中止（BR-102）。"""

    def __init__(
        self,
        source: "MysqlSource",
        database: str,
        table: str,
        *,
        max_rows: int,
        batch_size: int,
    ) -> None:
        self._source = source
        self._database = database
        self._table = table
        self._max_rows = max_rows
        self._batch_size = batch_size
        self._ctx: Any = None
        self._cursor: Any = None
        self.columns: list[str] = []

    def __enter__(self) -> "_TableReader":
        db = quote_identifier(self._database, kind="库名")
        tbl = quote_identifier(self._table, kind="表名")
        self._ctx = self._source._connection()
        connection = self._ctx.__enter__()
        try:
            self._cursor = connection.cursor()
            self._cursor.execute(f"SELECT * FROM {db}.{tbl}")
            if self._cursor.description is None:
                raise MysqlSourceError(
                    MYSQL_QUERY_FAILED, "表读取失败：无结果集元数据"
                )
            self.columns = [str(desc[0]) for desc in self._cursor.description]
        except MysqlSourceError:
            self._ctx.__exit__(None, None, None)
            raise
        except Exception as exc:
            self._ctx.__exit__(None, None, None)
            raise self._source._query_error(exc) from exc
        return self

    def batches(self) -> Iterator[list[list[str | None]]]:
        count = 0
        try:
            while True:
                rows = self._cursor.fetchmany(self._batch_size)
                if not rows:
                    return
                count += len(rows)
                if count > self._max_rows:
                    raise MysqlSourceError(
                        MYSQL_ROW_LIMIT,
                        f"表行数超过上限 {self._max_rows} 行，已中止导入",
                        {"max_rows": self._max_rows},
                    )
                yield [
                    [stringify_value(value) for value in row] for row in rows
                ]
        except MysqlSourceError:
            raise
        except Exception as exc:
            raise self._source._query_error(exc) from exc

    def __exit__(self, *args: object) -> None:
        try:
            if self._cursor is not None:
                self._cursor.close()
        finally:
            if self._ctx is not None:
                self._ctx.__exit__(*args)


class MysqlSource:
    """MySQL 只读数据源：连接、库表枚举、预览、流式读取。"""

    def __init__(
        self,
        config: MysqlConnectionConfig,
        *,
        connector: Callable[..., Any] | None = None,
        connect_timeout: int = DEFAULT_CONNECT_TIMEOUT,
        read_timeout: int = DEFAULT_READ_TIMEOUT,
    ) -> None:
        self._config = config
        self._connector = connector or _default_connector
        self._connect_timeout = connect_timeout
        self._read_timeout = read_timeout

    # ---- 连接管理 --------------------------------------------------------

    @contextmanager
    def _connection(self) -> Iterator[Any]:
        if not self._config.configured:
            raise MysqlSourceError(
                MYSQL_NOT_CONFIGURED,
                "未配置 MySQL 连接参数（DATAPILOT_MYSQL_HOST/USER）",
            )
        try:
            connection = self._connector(
                host=self._config.host,
                port=self._config.port,
                user=self._config.user,
                password=self._config.password,
                database=self._config.database or None,
                connect_timeout=self._connect_timeout,
                read_timeout=self._read_timeout,
                charset="utf8mb4",
                autocommit=True,
            )
        except Exception as exc:
            raise MysqlSourceError(
                MYSQL_CONNECT_FAILED,
                "无法连接 MySQL，请检查地址、账号、密码与服务状态",
                {"cause": self._safe_cause(exc)},
            ) from exc
        try:
            # 会话层只读兜底（BR-100）
            cursor = connection.cursor()
            try:
                cursor.execute(READ_ONLY_SESSION_SQL)
            finally:
                cursor.close()
            yield connection
        except MysqlSourceError:
            raise
        except Exception as exc:
            raise self._query_error(exc) from exc
        finally:
            try:
                connection.close()
            except Exception:
                pass

    def _safe_cause(self, exc: Exception) -> str:
        return redact(str(exc), self._config.password)

    def _query_error(self, exc: Exception) -> MysqlSourceError:
        return MysqlSourceError(
            MYSQL_QUERY_FAILED,
            "MySQL 查询执行失败",
            {"cause": self._safe_cause(exc)},
        )

    def _select(self, sql: str, params: tuple = ()) -> list[tuple]:
        ensure_select_only(sql)
        with self._connection() as connection:
            cursor = connection.cursor()
            try:
                cursor.execute(sql, params)
                return list(cursor.fetchall())
            except Exception as exc:
                raise self._query_error(exc) from exc
            finally:
                cursor.close()

    # ---- 公开能力 --------------------------------------------------------

    def test_connection(self) -> dict[str, Any]:
        """测试连接（SELECT 1）。"""
        rows = self._select("SELECT 1")
        return {"ok": bool(rows)}

    def list_databases(self) -> list[str]:
        """列出账号可见的非系统库。"""
        rows = self._select(
            "SELECT SCHEMA_NAME FROM information_schema.SCHEMATA "
            "WHERE SCHEMA_NAME NOT IN "
            "('information_schema','mysql','performance_schema','sys') "
            "ORDER BY SCHEMA_NAME"
        )
        return [str(row[0]) for row in rows]

    def list_tables(self, database: str) -> list[dict[str, Any]]:
        """列出库内表及行数/列数估计（information_schema 统计值为估计）。"""
        validate_identifier(database, kind="库名")
        rows = self._select(
            "SELECT t.TABLE_NAME, t.TABLE_ROWS, COUNT(c.COLUMN_NAME) AS COLUMN_COUNT "
            "FROM information_schema.TABLES t "
            "JOIN information_schema.COLUMNS c "
            "ON c.TABLE_SCHEMA = t.TABLE_SCHEMA AND c.TABLE_NAME = t.TABLE_NAME "
            "WHERE t.TABLE_SCHEMA = %s AND t.TABLE_TYPE = 'BASE TABLE' "
            "GROUP BY t.TABLE_NAME, t.TABLE_ROWS "
            "ORDER BY t.TABLE_NAME",
            (database,),
        )
        return [
            {
                "table_name": str(row[0]),
                "estimated_rows": int(row[1]) if row[1] is not None else 0,
                "column_count": int(row[2]) if row[2] is not None else 0,
            }
            for row in rows
        ]

    def preview_rows(
        self, database: str, table: str, *, limit: int = 20
    ) -> tuple[list[str], list[list[str | None]]]:
        """预览前 N 行（BR-102：默认 20）。"""
        db = quote_identifier(database, kind="库名")
        tbl = quote_identifier(table, kind="表名")
        with self._connection() as connection:
            cursor = connection.cursor()
            try:
                cursor.execute(f"SELECT * FROM {db}.{tbl} LIMIT %s", (int(limit),))
                columns = [str(d[0]) for d in (cursor.description or ())]
                rows = [
                    [stringify_value(value) for value in row]
                    for row in cursor.fetchall()
                ]
                return columns, rows
            except MysqlSourceError:
                raise
            except Exception as exc:
                raise self._query_error(exc) from exc
            finally:
                cursor.close()

    def read_table(
        self,
        database: str,
        table: str,
        *,
        max_rows: int,
        batch_size: int = 1_000,
    ) -> _TableReader:
        """流式读取整表（fetchmany 分批；行数超 max_rows 中止，BR-102）。"""
        validate_identifier(database, kind="库名")
        validate_identifier(table, kind="表名")
        return _TableReader(
            self, database, table, max_rows=max_rows, batch_size=batch_size
        )

    def fetch_all(self, sql: str, params: tuple = ()) -> list[tuple]:
        """执行受控 SELECT（非 SELECT 拒绝，BR-100 应用层兜底）。"""
        return self._select(sql, params)


def _default_connector(**kwargs: Any) -> Any:
    """默认驱动：PyMySQL（延迟导入，单测无需安装）。"""
    import pymysql

    return pymysql.connect(**kwargs)
