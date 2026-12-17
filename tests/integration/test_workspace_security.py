from pathlib import Path

from datapilot.config import Settings
from datapilot.security.paths import ensure_workspace_dirs


def test_backup_directory_is_always_inside_workspace(tmp_path: Path) -> None:
    settings = Settings(workspace_root=tmp_path)

    paths = ensure_workspace_dirs(settings.workspace_root)

    assert paths.backup == (tmp_path / "backup").resolve()
    assert paths.backup.is_relative_to(settings.workspace_root.resolve())


def test_workspace_directories_are_distinct(tmp_path: Path) -> None:
    paths = ensure_workspace_dirs(tmp_path)
    directories = {paths.data, paths.exports, paths.logs, paths.backup}

    assert len(directories) == 4
