"""DP-019：备份恢复集成测试。

覆盖场景：
1. 备份 manifest 生成 + SHA-256 一致性
2. 跳过非持久化目录（.venv, node_modules, __pycache__, dist）
3. 空目录不备份
4. 备份路径越界（C 盘）拒绝
5. verify_backup 校验通过 / 哈希篡改失败
6. 恢复 dry_run=True → workspace 零变化
7. 恢复先自动备份当前状态（pre_restore_*）
8. 恢复覆盖 + 补齐
9. 恢复后关键文件哈希与备份一致
"""

from __future__ import annotations

import hashlib
import json
import shutil
import sqlite3
import time
from pathlib import Path
from typing import Any

import pytest


def _make_workspace(tmp_path: Path) -> Path:
    """造一个模拟运行时工作区。"""
    ws = tmp_path / "workspace"
    ws.mkdir(parents=True)
    (ws / "data").mkdir()
    (ws / "uploads").mkdir()
    (ws / "exports" / "run-abc").mkdir(parents=True)
    (ws / ".venv").mkdir()          # 应被跳过
    (ws / "__pycache__").mkdir()    # 应被跳过
    (ws / "node_modules").mkdir()   # 应被跳过
    (ws / "dist").mkdir()           # 应被跳过

    # 元数据库使用真实 SQLite，确保在线备份与完整性检查有有效输入。
    conn = sqlite3.connect(ws / "data" / "metadata.db")
    try:
        conn.execute("CREATE TABLE backup_probe (id INTEGER PRIMARY KEY, value TEXT)")
        conn.execute("INSERT INTO backup_probe(value) VALUES ('metadata')")
        conn.commit()
    finally:
        conn.close()
    # 上传文件
    (ws / "uploads" / "sales.csv").write_text("a,b\n1,2", encoding="utf-8")
    # 导出产物
    (ws / "exports" / "run-abc" / "result.csv").write_text("x,y\n3,4", encoding="utf-8")
    (ws / "exports" / "run-abc" / "evidence.md").write_text("# evidence", encoding="utf-8")
    # 被跳过的目录里放文件
    (ws / ".venv" / "bad.txt").write_text("should-not-backup", encoding="utf-8")
    (ws / "node_modules" / "nope.txt").write_text("nope", encoding="utf-8")
    # 空目录
    (ws / "exports" / "run-empty").mkdir()

    return ws


def _sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


# --------------------------------------------------------------------------
# 全部测试前先确认 BackupService 能导入（TDD 触发）
# --------------------------------------------------------------------------


def test_backup_service_imports():
    from datapilot.services.backup_service import BackupService
    assert hasattr(BackupService, "create_backup")
    assert hasattr(BackupService, "restore")
    assert hasattr(BackupService, "list_backups")
    assert hasattr(BackupService, "verify_backup")


# --------------------------------------------------------------------------
# 1. 备份 → manifest 生成 + SHA-256 正确
# --------------------------------------------------------------------------


def test_create_backup_generates_manifest_and_sha256(tmp_path: Path):
    from datapilot.services.backup_service import BackupService
    ws = _make_workspace(tmp_path)
    backup_dir = ws / "backup"

    result = BackupService.create_backup(ws, backup_dir, name="test1")
    assert result.ok, f"备份失败：{result.error}"

    backup_path = Path(result.backup_path)
    assert backup_path.is_dir()

    manifest = json.loads((backup_path / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["version"] == "1"
    assert "generated_at" in manifest
    assert "files" in manifest

    # 3 个文件应该在清单里
    filenames = {f["relative_path"] for f in manifest["files"]}
    assert "data/metadata.db" in filenames
    assert "uploads/sales.csv" in filenames
    assert "exports/run-abc/result.csv" in filenames
    assert "exports/run-abc/evidence.md" in filenames

    # SHA-256 一致
    for finfo in manifest["files"]:
        actual = _sha(backup_path / finfo["relative_path"])
        assert actual == finfo["sha256"], f"哈希不符：{finfo['relative_path']}"

    # 清单里的文件数 = workspace 里被选中的文件数（跳过 .venv 等）
    assert len(manifest["files"]) == 4, f"应该 4 个文件，实际 {len(manifest['files'])}"


# --------------------------------------------------------------------------
# 2. 跳过非持久化目录
# --------------------------------------------------------------------------


def test_backup_skips_non_persistent_dirs(tmp_path: Path):
    from datapilot.services.backup_service import BackupService
    ws = _make_workspace(tmp_path)
    backup_dir = ws / "backup"

    result = BackupService.create_backup(ws, backup_dir)
    backup_path = Path(result.backup_path)

    manifest = json.loads((backup_path / "manifest.json").read_text(encoding="utf-8"))
    paths = {f["relative_path"] for f in manifest["files"]}

    # .venv / __pycache__ / node_modules / dist 不应出现
    for forbidden in (".venv", "__pycache__", "node_modules", "dist"):
        assert not any(p.startswith(forbidden + "/") or p == forbidden for p in paths), \
            f"{forbidden} 不应被备份"

    # 备份目录本身不应包含这些目录
    assert not (backup_path / ".venv").exists()
    assert not (backup_path / "node_modules").exists()


# --------------------------------------------------------------------------
# 3. 空目录不备份
# --------------------------------------------------------------------------


def test_backup_skips_empty_dirs(tmp_path: Path):
    from datapilot.services.backup_service import BackupService
    ws = _make_workspace(tmp_path)
    backup_dir = ws / "backup"

    result = BackupService.create_backup(ws, backup_dir)
    backup_path = Path(result.backup_path)

    # exports/run-empty 是空的 → 不应被复制
    assert not (backup_path / "exports" / "run-empty").exists()


# --------------------------------------------------------------------------
# 4. 备份路径越界（C 盘）被拒绝
# --------------------------------------------------------------------------


def test_backup_rejects_outside_workspace(tmp_path: Path):
    from datapilot.services.backup_service import BackupService
    ws = _make_workspace(tmp_path)

    # 模拟 C:\Windows\bad（测试环境 C 盘路径可能不存在，但路径校验应先拦截）
    bad_dir = ws.parent / "outside"
    # 用一个看似合法但不在 workspace_root 内的路径测试校验逻辑
    result = BackupService.create_backup(ws, bad_dir)
    # bad_dir 不在 workspace 内 → 应该拒绝（具体看实现的越界规则）
    # MVP 实现：backup_dir 必须是 workspace_root 的子目录
    # 所以 bad_dir = tmp_path / "outside" 不在 ws 下 → 拒绝
    assert not result.ok, f"越界路径应被拒绝，但返回了 ok"


# --------------------------------------------------------------------------
# 5. verify_backup：正常通过
# --------------------------------------------------------------------------


def test_verify_backup_passes_on_unchanged(tmp_path: Path):
    from datapilot.services.backup_service import BackupService
    ws = _make_workspace(tmp_path)
    backup_dir = ws / "backup"

    result = BackupService.create_backup(ws, backup_dir)
    verification = BackupService.verify_backup(Path(result.backup_path))

    assert verification.ok
    assert verification.file_count == 4
    assert verification.failed_files == []


# --------------------------------------------------------------------------
# 6. verify_backup：篡改一个文件 → 失败
# --------------------------------------------------------------------------


def test_verify_backup_fails_on_tamper(tmp_path: Path):
    from datapilot.services.backup_service import BackupService
    ws = _make_workspace(tmp_path)
    backup_dir = ws / "backup"

    result = BackupService.create_backup(ws, backup_dir)
    backup_path = Path(result.backup_path)

    # 篡改一个文件
    target = backup_path / "data" / "metadata.db"
    target.write_text("tampered!", encoding="utf-8")

    verification = BackupService.verify_backup(backup_path)
    assert not verification.ok
    assert verification.failed_files, "应该有失败的文件"


# --------------------------------------------------------------------------
# 7. 恢复 dry_run=True → workspace 零变化
# --------------------------------------------------------------------------


def test_restore_dry_run_does_not_modify_workspace(tmp_path: Path):
    from datapilot.services.backup_service import BackupService
    ws = _make_workspace(tmp_path)
    backup_dir = ws / "backup"

    # 备份
    result = BackupService.create_backup(ws, backup_dir)

    # 修改 workspace 里的文件
    original_hash = _sha(ws / "uploads" / "sales.csv")
    (ws / "uploads" / "sales.csv").write_text("modified!!", encoding="utf-8")
    assert _sha(ws / "uploads" / "sales.csv") != original_hash

    # dry_run=True
    BackupService.restore(
        Path(result.backup_path), ws,
        dry_run=True, auto_confirm=True,
    )

    # workspace 应该没变
    assert _sha(ws / "uploads" / "sales.csv") != original_hash, "dry_run 不应修改 workspace"


# --------------------------------------------------------------------------
# 8. 恢复：有现活数据时先自动备份（pre_restore_*）
# --------------------------------------------------------------------------


def test_restore_makes_pre_backup(tmp_path: Path):
    from datapilot.services.backup_service import BackupService
    ws = _make_workspace(tmp_path)
    backup_dir = ws / "backup"

    # 第一次备份
    result = BackupService.create_backup(ws, backup_dir)

    # 修改 workspace
    (ws / "uploads" / "sales.csv").write_text("modified", encoding="utf-8")

    # 恢复（auto_confirm=True 跳过确认）
    restore_result = BackupService.restore(
        Path(result.backup_path), ws,
        dry_run=False, auto_confirm=True,
    )
    assert restore_result.ok, f"恢复失败：{restore_result.error}"

    # backup_dir 下应该出现 pre_restore_* 目录
    pre_restore_dirs = list(backup_dir.glob("pre_restore_*"))
    assert len(pre_restore_dirs) >= 1, "恢复前应该自动备份当前状态"


# --------------------------------------------------------------------------
# 9. 恢复：覆盖 + 补齐
# --------------------------------------------------------------------------


def test_restore_overwrites_and_restores(tmp_path: Path):
    from datapilot.services.backup_service import BackupService
    ws = _make_workspace(tmp_path)
    backup_dir = ws / "backup"

    # SQLite 在线快照可能重排数据页，不要求恢复文件与源库逐字节相同；
    # 记录逻辑内容和普通文件哈希，恢复后同时核对快照清单哈希与完整性。
    conn = sqlite3.connect(ws / "data" / "metadata.db")
    try:
        original_metadata_rows = conn.execute("SELECT id, value FROM backup_probe ORDER BY id").fetchall()
    finally:
        conn.close()
    original_sales_hash = _sha(ws / "uploads" / "sales.csv")

    # 备份
    result = BackupService.create_backup(ws, backup_dir)
    backup_path = Path(result.backup_path)

    # 正常覆盖场景使用“可快照但已变化”的数据库；损坏库阻断恢复由
    # test_corrupt_current_database_blocks_restore_without_overwrite 单独覆盖。
    conn = sqlite3.connect(ws / "data" / "metadata.db")
    try:
        conn.execute("INSERT INTO backup_probe(value) VALUES ('after-backup')")
        conn.commit()
    finally:
        conn.close()
    (ws / "uploads" / "sales.csv").unlink()

    # 恢复
    restore_result = BackupService.restore(
        Path(result.backup_path), ws,
        dry_run=False, auto_confirm=True,
    )
    assert restore_result.ok

    manifest = json.loads((backup_path / "manifest.json").read_text(encoding="utf-8"))
    metadata_entry = next(item for item in manifest["files"] if item["relative_path"] == "data/metadata.db")
    assert _sha(ws / "data" / "metadata.db") == metadata_entry["sha256"]
    conn = sqlite3.connect(ws / "data" / "metadata.db")
    try:
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert conn.execute("SELECT id, value FROM backup_probe ORDER BY id").fetchall() == original_metadata_rows
    finally:
        conn.close()
    assert (ws / "uploads" / "sales.csv").exists()
    assert _sha(ws / "uploads" / "sales.csv") == original_sales_hash


# --------------------------------------------------------------------------
# 10. 恢复：哈希不符拒绝
# --------------------------------------------------------------------------


def test_restore_rejects_if_hash_mismatch(tmp_path: Path):
    from datapilot.services.backup_service import BackupService
    ws = _make_workspace(tmp_path)
    backup_dir = ws / "backup"

    result = BackupService.create_backup(ws, backup_dir)
    backup_path = Path(result.backup_path)

    # 篡改备份文件
    (backup_path / "uploads" / "sales.csv").write_text("bad", encoding="utf-8")

    # 恢复应该拒绝
    restore_result = BackupService.restore(
        backup_path, ws,
        dry_run=False, auto_confirm=True,
    )
    assert not restore_result.ok, "哈希不符应该拒绝恢复"
    err = (restore_result.error or "")
    assert "哈希" in err or "hash" in err.lower() or "mismatch" in err.lower(), \
        f"错误应包含哈希不符提示，实际：{err}"


# --------------------------------------------------------------------------
# 11. list_backups 可用
# --------------------------------------------------------------------------


def test_list_backups(tmp_path: Path):
    from datapilot.services.backup_service import BackupService
    ws = _make_workspace(tmp_path)
    backup_dir = ws / "backup"

    BackupService.create_backup(ws, backup_dir, name="a")
    time.sleep(0.01)
    BackupService.create_backup(ws, backup_dir, name="b")

    listings = BackupService.list_backups(backup_dir)
    assert len(listings) >= 2
    names = {b.name for b in listings}
    # 目录名格式 = {timestamp}_{name}，检查后缀
    assert any(n.endswith("_a") for n in names), f"应包含 name='a' 的备份，实际：{names}"
    assert any(n.endswith("_b") for n in names), f"应包含 name='b' 的备份，实际：{names}"
