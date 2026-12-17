from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


class PathSecurityError(ValueError):
    """路径越界或格式非法。"""


@dataclass(frozen=True)
class WorkspacePaths:
    root: Path
    data: Path
    exports: Path
    logs: Path
    backup: Path


def resolve_workspace_path(root: Path, relative_key: str) -> Path:
    """把工作区内的相对路径解析为真实绝对路径，并拒绝任何越界。"""
    if not isinstance(relative_key, str) or not relative_key.strip():
        raise PathSecurityError("路径不能为空")
    if "\x00" in relative_key:
        raise PathSecurityError("路径包含非法字符")

    requested = Path(relative_key)
    if requested.is_absolute() or requested.drive:
        raise PathSecurityError("不允许绝对路径或盘符路径")
    if any(part == ".." for part in requested.parts):
        raise PathSecurityError("不允许路径穿越")

    root_resolved = root.resolve()
    candidate = (root_resolved / requested).resolve()

    if candidate != root_resolved and not candidate.is_relative_to(root_resolved):
        raise PathSecurityError("路径越出工作区")
    return candidate


def ensure_workspace_dirs(root: Path) -> WorkspacePaths:
    """创建固定工作区目录；backup 不允许配置到工作区之外。"""
    root_resolved = root.resolve()
    directories: dict[str, Path] = {}

    for name in ("data", "exports", "logs", "backup"):
        directory = resolve_workspace_path(root_resolved, name)
        directory.mkdir(parents=True, exist_ok=True)
        directories[name] = directory

    return WorkspacePaths(root=root_resolved, **directories)
