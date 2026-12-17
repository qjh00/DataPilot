"""SQLite 只读连接：三层兜底，防止查询工作进程写入或越权读取。

三层不能互相替代：
1. URI ``mode=ro``：文件级只读，任何写磁盘的操作直接抛 OperationalError。
2. ``PRAGMA query_only = ON``：语句级拒绝所有写（DDL/DML/PRAGMA 写）。
3. ``set_authorizer``：只允许针对指定内部表的 SELECT / READ / FUNCTION；
   拒绝 ATTACH、读 sqlite_master、读其他表、load_extension 等。

注意：authorizer 必须允许 action 20(READ)/21(SELECT)/31(FUNCTION)，
否则合法 SELECT 会在列读取阶段被拒（SQLite 对每列读取触发 READ）。
``PRAGMA query_only`` 必须在 ``set_authorizer`` 之前执行，否则 authorizer
会把该 PRAGMA 当作写操作拒绝。
"""
from __future__ import annotations

import sqlite3
from pathlib import Path

SQLITE_OK = 0
SQLITE_DENY = 1
SQLITE_SELECT = 21
SQLITE_READ = 20
SQLITE_FUNCTION = 31

# 明确拒绝的危险函数：load_extension 可加载任意本地扩展（.dll/.so）
_DENY_FUNCTIONS = frozenset({"load_extension"})


def connect_read_only(
    db_path: Path, allowed_table: str | tuple[str, ...]
) -> sqlite3.Connection:
    """打开只读连接，仅允许读取 ``allowed_table``。

    Args:
        db_path: 分析库文件路径。
        allowed_table: 授权读取的内部表名（如 ds_<32位hex>）；DP-057 起
            可传元组（联合查询主表 + 关联表），每张表同样受列级白名单约束。

    Returns:
        已配置 query_only 与 authorizer 的只读连接。
    """
    if isinstance(allowed_table, str):
        allowed_tables = frozenset({allowed_table})
    else:
        allowed_tables = frozenset(allowed_table)
    # SQLite URI 要求路径用正斜杠；Windows 反斜杠必须替换，否则 mode=ro 不生效
    uri = "file:" + str(db_path).replace("\\", "/") + "?mode=ro"
    conn = sqlite3.connect(uri, uri=True)

    # 顺序关键：先 query_only，再 set_authorizer
    conn.execute("PRAGMA query_only = ON")

    def authorizer(action: int, arg1, arg2, db_name, trigger) -> int:
        # arg1 对 READ 是真实表名（别名已被 SQLite 解析回原表）
        if action == SQLITE_FUNCTION:
            return SQLITE_DENY if arg1 in _DENY_FUNCTIONS else SQLITE_OK
        if action == SQLITE_SELECT:
            return SQLITE_OK
        if action == SQLITE_READ:
            return SQLITE_OK if arg1 in allowed_tables else SQLITE_DENY
        # 其余（ATTACH/DELETE/UPDATE/INSERT/CREATE/DROP/PRAGMA 写 等）一律拒绝
        return SQLITE_DENY

    conn.set_authorizer(authorizer)
    return conn
