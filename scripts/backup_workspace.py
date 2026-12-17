"""DataPilot 持久化工作区备份/恢复命令行入口。

示例：
    python scripts/backup_workspace.py create --name pre-deploy
    python scripts/backup_workspace.py verify backup/20261212_120000_pre-deploy
    python scripts/backup_workspace.py restore backup/20261212_120000_pre-deploy --dry-run
    python scripts/backup_workspace.py restore backup/20261212_120000_pre-deploy --yes

只处理 data/、uploads/、exports/，不读取或备份 .env。
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from datapilot.services.backup_service import BackupService  # noqa: E402


def _print(payload: dict) -> None:
    print(json.dumps(payload, ensure_ascii=False, indent=2))


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="DataPilot 工作区备份与恢复")
    parser.add_argument(
        "--workspace-root",
        type=Path,
        default=PROJECT_ROOT,
        help="项目工作区根目录，默认是本脚本所在项目根",
    )
    parser.add_argument(
        "--backup-dir",
        type=Path,
        default=None,
        help="备份根目录，默认 <workspace>/backup；必须位于工作区内",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    create = subparsers.add_parser("create", help="创建一致性备份")
    create.add_argument("--name", default=None, help="可选备份名称（不含路径分隔符）")

    verify = subparsers.add_parser("verify", help="只读校验备份")
    verify.add_argument("backup_path", type=Path)

    list_cmd = subparsers.add_parser("list", help="列出可识别的备份")
    list_cmd.add_argument("--limit", type=int, default=20)

    restore = subparsers.add_parser("restore", help="校验并恢复备份")
    restore.add_argument("backup_path", type=Path)
    restore.add_argument("--dry-run", action="store_true", help="只校验，不生成 pre-restore 备份、不覆盖")
    restore.add_argument("--yes", action="store_true", help="确认真实覆盖恢复；dry-run 不需要")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    workspace = args.workspace_root.resolve()
    backup_dir = (args.backup_dir or (workspace / "backup")).resolve()

    try:
        if args.command == "create":
            result = BackupService.create_backup(workspace, backup_dir, args.name)
            _print(asdict(result))
            return 0 if result.ok else 1

        if args.command == "verify":
            result = BackupService.verify_backup(args.backup_path)
            _print(asdict(result))
            return 0 if result.ok else 1

        if args.command == "list":
            backups = BackupService.list_backups(backup_dir)
            _print({
                "ok": True,
                "backups": [asdict(item) for item in backups[: max(0, args.limit)]],
            })
            return 0

        if args.command == "restore":
            if not args.dry_run and not args.yes:
                _print({
                    "ok": False,
                    "error": "真实恢复会覆盖数据；请先停止后端并使用 --yes，或先执行 --dry-run",
                })
                return 2
            result = BackupService.restore(
                args.backup_path,
                workspace,
                dry_run=args.dry_run,
                auto_confirm=args.yes,
            )
            payload = asdict(result)
            payload["dry_run"] = args.dry_run
            _print(payload)
            return 0 if result.ok else 1

        raise AssertionError(args.command)
    except Exception as exc:  # noqa: BLE001 - CLI 需要把可读错误转为非零退出码
        _print({"ok": False, "error": f"{type(exc).__name__}: {exc}"})
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
