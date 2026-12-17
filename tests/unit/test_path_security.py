import os
import subprocess
from pathlib import Path

import pytest

from datapilot.security.paths import (
    PathSecurityError,
    ensure_workspace_dirs,
    resolve_workspace_path,
)


def _create_directory_link(link: Path, target: Path) -> None:
    try:
        os.symlink(target, link, target_is_directory=True)
        return
    except (OSError, NotImplementedError):
        pass

    if os.name == "nt":
        result = subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(link), str(target)],
            capture_output=True,
        )
        if result.returncode == 0:
            return

    pytest.skip("当前环境无法创建符号链接或目录联接")


def test_resolves_valid_relative_path(tmp_path: Path) -> None:
    resolved = resolve_workspace_path(tmp_path, "data/2026/orders.csv")

    assert resolved == (tmp_path / "data" / "2026" / "orders.csv").resolve()


@pytest.mark.parametrize(
    "bad_path",
    [
        "",
        "   ",
        "../outside.txt",
        "data/../../outside.txt",
        r"C:\Windows\win.ini",
        "C:relative.txt",
        "//server/share/file.txt",
        "data/\x00.txt",
    ],
)
def test_rejects_unsafe_paths(tmp_path: Path, bad_path: str) -> None:
    with pytest.raises(PathSecurityError):
        resolve_workspace_path(tmp_path, bad_path)


def test_rejects_symlink_escape(tmp_path: Path) -> None:
    outside = tmp_path.parent / f"{tmp_path.name}-outside"
    outside.mkdir()
    link = tmp_path / "link"
    _create_directory_link(link, outside)

    with pytest.raises(PathSecurityError):
        resolve_workspace_path(tmp_path, "link/secret.txt")


def test_ensure_workspace_dirs(tmp_path: Path) -> None:
    paths = ensure_workspace_dirs(tmp_path)
    root = tmp_path.resolve()

    for name in ("data", "exports", "logs", "backup"):
        directory = getattr(paths, name)
        assert directory.is_dir()
        assert directory.resolve().is_relative_to(root)

    assert paths.backup == root / "backup"
