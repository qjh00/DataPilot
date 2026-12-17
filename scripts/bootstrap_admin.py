"""DP-131：在显式指定的独立工作区初始化首个管理员。

用法（凭证只通过进程环境变量提供）：

    $env:DATAPILOT_BOOTSTRAP_ADMIN_USERNAME = "first-admin"
    $env:DATAPILOT_BOOTSTRAP_ADMIN_PASSWORD = "..."
    .\\.venv\\Scripts\\python.exe scripts\\bootstrap_admin.py `
        --workspace-root ".dp096/workspace"

退出码：0=成功；2=参数、工作区或凭证/校验错误；3=已有用户；
4=数据库、迁移或审计写入错误。不提供 force/reset/修改账号能力，
也不打印环境变量值、口令哈希或底层异常中的潜在敏感内容。
"""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from datapilot.api.errors import ApiError  # noqa: E402
from datapilot.infrastructure.db.connection import connect_metadata  # noqa: E402
from datapilot.infrastructure.db.migrations import (  # noqa: E402
    MigrationError,
    apply_migrations,
)
from datapilot.security.paths import (  # noqa: E402
    PathSecurityError,
    ensure_workspace_dirs,
)
from datapilot.services.account_service import AccountService  # noqa: E402

EXIT_SUCCESS = 0
EXIT_CONFIG = 2
EXIT_ALREADY_EXISTS = 3
EXIT_DATABASE = 4

_USERNAME_ENV = "DATAPILOT_BOOTSTRAP_ADMIN_USERNAME"
_PASSWORD_ENV = "DATAPILOT_BOOTSTRAP_ADMIN_PASSWORD"


class BootstrapConfigError(ValueError):
    """命令行、工作区或环境变量配置错误；消息必须是固定安全文案。"""


class _SafeArgumentParser(argparse.ArgumentParser):
    """丢弃 argparse 原始错误文本，避免把未知参数中的口令回显到终端。"""

    def error(self, message: str) -> None:  # noqa: ARG002 - 故意不使用原文
        raise BootstrapConfigError(
            "命令行参数无效；仅接受必需的 --workspace-root，不接受口令或重置参数"
        )


def _build_parser() -> argparse.ArgumentParser:
    parser = _SafeArgumentParser(
        description="仅在空用户库创建首个管理员；不提供重置或强制操作",
        allow_abbrev=False,
    )
    parser.add_argument(
        "--workspace-root",
        type=Path,
        required=True,
        help="独立工作区根目录（必须显式指定；拒绝项目根及项目 data 目录）",
    )
    return parser


def _emit(payload: dict[str, Any]) -> None:
    print(json.dumps(payload, ensure_ascii=False, sort_keys=True))


def _emit_error(code: str, message: str) -> None:
    _emit({"ok": False, "error": {"code": code, "message": message}})


def _validate_workspace_root(raw_root: Path) -> Path:
    root = raw_root.expanduser().resolve()
    development_data = (PROJECT_ROOT / "data").resolve()
    development_db = development_data / "metadata.db"
    target_db = (root / "data" / "metadata.db").resolve()

    if (
        root == PROJECT_ROOT
        or root == development_data
        or target_db == development_db
    ):
        raise BootstrapConfigError(
            "拒绝在项目默认开发工作区或项目 data 目录执行首个管理员初始化；"
            "请显式指定独立临时工作区"
        )
    if root.exists() and not root.is_dir():
        raise BootstrapConfigError("--workspace-root 必须是目录路径")
    return root


def _read_credentials() -> tuple[str, str]:
    username = os.environ.get(_USERNAME_ENV)
    password = os.environ.get(_PASSWORD_ENV)
    if username is None or password is None:
        missing = []
        if username is None:
            missing.append(_USERNAME_ENV)
        if password is None:
            missing.append(_PASSWORD_ENV)
        raise BootstrapConfigError(
            "缺少初始化环境变量：" + "、".join(missing)
            + "；口令只能通过环境变量提供"
        )
    return username, password


def main(argv: list[str] | None = None) -> int:
    try:
        args = _build_parser().parse_args(argv)
        workspace = _validate_workspace_root(args.workspace_root)
        username, password = _read_credentials()
    except BootstrapConfigError as exc:
        _emit_error("BOOTSTRAP_CONFIG_ERROR", str(exc))
        return EXIT_CONFIG
    except OSError:
        _emit_error(
            "BOOTSTRAP_CONFIG_ERROR",
            "工作区路径无法解析；请检查 --workspace-root",
        )
        return EXIT_CONFIG

    connection = None
    try:
        paths = ensure_workspace_dirs(workspace)
        db_path = paths.data / "metadata.db"
        if db_path.resolve() != (workspace / "data" / "metadata.db").resolve():
            raise PathSecurityError("元数据库路径越出指定工作区")

        connection = connect_metadata(db_path)
        apply_migrations(connection, backup_dir=paths.backup)
        connection.close()
        connection = None

        created = AccountService(db_path).bootstrap_first_admin(
            username=username,
            password=password,
        )
        _emit({"ok": True, **created})
        return EXIT_SUCCESS

    except ApiError as exc:
        if exc.status_code == 409:
            _emit_error(
                "BOOTSTRAP_ADMIN_EXISTS",
                "已存在用户；不会修改密码、角色或锁定状态",
            )
            return EXIT_ALREADY_EXISTS
        if exc.status_code == 400:
            # 现有用户名/口令校验消息为固定文案，不包含输入值。
            _emit_error(exc.code, exc.message)
            return EXIT_CONFIG
        _emit_error(
            "DATABASE_ERROR",
            "数据库、迁移或审计写入失败，初始化已回滚",
        )
        return EXIT_DATABASE
    except PathSecurityError:
        _emit_error(
            "BOOTSTRAP_CONFIG_ERROR",
            "工作区目录解析越界；拒绝在指定根目录之外创建数据库",
        )
        return EXIT_CONFIG
    except (sqlite3.Error, MigrationError, OSError):
        _emit_error(
            "DATABASE_ERROR",
            "数据库、迁移或工作区写入失败，未创建管理员",
        )
        return EXIT_DATABASE
    except Exception as exc:  # noqa: BLE001 - CLI 必须失败关闭且不回显异常原文
        _emit_error(
            "DATABASE_ERROR",
            f"初始化失败（{type(exc).__name__}），未确认创建管理员",
        )
        return EXIT_DATABASE
    finally:
        if connection is not None:
            try:
                connection.close()
            except sqlite3.Error:
                pass


if __name__ == "__main__":
    raise SystemExit(main())
