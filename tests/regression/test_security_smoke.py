"""DP-020：安全边界 smoke test。

不重复 tests/security/ 已覆盖的危险 SQL 拦截（DP-006/DP-007 已验收）。
只测 **CSV 公式注入、BackupService 越界、路径安全、错误脱敏** 这几条边界。
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

import pytest

from datapilot.services.backup_service import BackupService


PROJECT_ROOT = Path(__file__).resolve().parents[2]


# --------------------------------------------------------------------------
# 1. CSV 公式注入转义（DP-016 边界回归）
# --------------------------------------------------------------------------


class TestCsvFormulaInjectionBlocked:
    def test_sum_command_prefix_blocked(self) -> None:
        from datapilot.infrastructure.exports.csv_exporter import _safety_escape
        out = _safety_escape("=SUM(CMD|'whoami')")
        assert not out.startswith("=") or out.startswith("\uFEFF=")

    def test_plus_prefix_blocked(self) -> None:
        from datapilot.infrastructure.exports.csv_exporter import _safety_escape
        out = _safety_escape("+12345")
        assert not out.startswith("+") or out.startswith("\uFEFF+")

    def test_at_prefix_blocked(self) -> None:
        from datapilot.infrastructure.exports.csv_exporter import _safety_escape
        out = _safety_escape("@SUM(A1)")
        assert not out.startswith("@") or out.startswith("\uFEFF@")

    def test_normal_text_not_modified(self) -> None:
        from datapilot.infrastructure.exports.csv_exporter import _safety_escape
        out = _safety_escape("正常文本")
        assert out == "正常文本"


# --------------------------------------------------------------------------
# 3. BackupService 越界拒绝（DP-019 边界回归）
# --------------------------------------------------------------------------


class TestBackupBoundary:
    def test_backup_dir_outside_workspace_rejected(self, tmp_path: Path) -> None:
        ws = tmp_path / "workspace"
        ws.mkdir()
        outside = tmp_path / "outside"
        outside.mkdir()
        result = BackupService.create_backup(ws, outside)
        assert not result.ok, "备份路径越界应被拒绝"

    def test_backup_skips_venv_and_node_modules(self, tmp_path: Path) -> None:
        ws = tmp_path / "workspace"
        ws.mkdir()
        (ws / "data").mkdir()
        conn = sqlite3.connect(ws / "data" / "metadata.db")
        try:
            conn.execute("CREATE TABLE smoke_probe (id INTEGER PRIMARY KEY)")
            conn.commit()
        finally:
            conn.close()
        (ws / ".venv").mkdir()
        (ws / ".venv" / "bad.txt").write_text("nope", encoding="utf-8")
        (ws / "node_modules").mkdir()
        (ws / "node_modules" / "nope.txt").write_text("nope", encoding="utf-8")

        backup_dir = ws / "backup"
        result = BackupService.create_backup(ws, backup_dir)
        assert result.ok

        manifest = json.loads((Path(result.backup_path) / "manifest.json").read_text(encoding="utf-8"))
        paths = {f["relative_path"] for f in manifest["files"]}
        assert not any(p.startswith(".venv/") for p in paths)
        assert not any(p.startswith("node_modules/") for p in paths)


# --------------------------------------------------------------------------
# 4. PathSecurity 边界回归
# --------------------------------------------------------------------------


class TestPathSecurityRegression:
    def test_path_traversal_rejected(self, tmp_path: Path) -> None:
        from datapilot.security.paths import resolve_workspace_path, PathSecurityError
        root = tmp_path / "ws"
        root.mkdir()
        # ../../../etc/passwd → 抛出 PathSecurityError
        try:
            resolve_workspace_path(root, "../../../etc/passwd")
            assert False, "应抛 PathSecurityError"
        except PathSecurityError:
            pass  # 预期

    def test_normal_path_passes(self, tmp_path: Path) -> None:
        from datapilot.security.paths import resolve_workspace_path
        root = tmp_path / "ws"
        root.mkdir()
        target = resolve_workspace_path(root, "data/metadata.db")
        assert str(target).startswith(str(root.resolve()))


# --------------------------------------------------------------------------
# 5. RunRepository 错误脱敏回归（DP-017 边界）
# --------------------------------------------------------------------------


class TestErrorDetailTruncation:
    def test_error_detail_truncated_to_200(self) -> None:
        """RunRepository 的 list_runs 用 SUBSTR(..., 1, 200) 截断 error_detail。

        这里直接测原始 SQL 模板是否含截断逻辑。
        """
        from datapilot.repositories.run_repository import RunRepository
        import inspect
        src = inspect.getsource(RunRepository.list_runs)
        # 确认有截断关键字
        assert "SUBSTR" in src.upper() or "LEFT(" in src.upper(), \
            "list_runs 应包含 error_detail 截断逻辑（SUBSTR 或 LEFT）"
