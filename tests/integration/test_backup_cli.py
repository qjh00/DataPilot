"""BE-001～BE-004：备份 CLI、SQLite WAL 一致性与清单安全测试。"""

from __future__ import annotations

import json
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[2]
CLI = PROJECT_ROOT / "scripts" / "backup_workspace.py"


def _workspace(tmp_path: Path) -> Path:
    ws = tmp_path / "workspace"
    (ws / "data").mkdir(parents=True)
    (ws / "uploads").mkdir()
    (ws / "exports").mkdir()
    conn = sqlite3.connect(ws / "data" / "metadata.db")
    try:
        conn.execute("CREATE TABLE probe (id INTEGER PRIMARY KEY, value TEXT)")
        conn.execute("INSERT INTO probe(value) VALUES ('original')")
        conn.commit()
    finally:
        conn.close()
    (ws / "uploads" / "sales.csv").write_text("a,b\n1,2", encoding="utf-8")
    (ws / "exports" / "result.csv").write_text("x,y\n3,4", encoding="utf-8")
    return ws


def _run_cli(*args: object) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(CLI), *(str(arg) for arg in args)],
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
        check=False,
    )


def _create(ws: Path) -> Path:
    from datapilot.services.backup_service import BackupService

    result = BackupService.create_backup(ws, ws / "backup", name="contract")
    assert result.ok, result.error
    return Path(result.backup_path)


def test_cli_create_verify_and_list(tmp_path: Path):
    ws = _workspace(tmp_path)
    created = _run_cli(
        "--workspace-root", ws,
        "--backup-dir", ws / "backup",
        "create", "--name", "cli",
    )
    assert created.returncode == 0, created.stderr
    payload = json.loads(created.stdout)
    assert payload["ok"] is True
    backup_path = Path(payload["backup_path"])
    assert (backup_path / "manifest.json").is_file()
    assert payload["file_count"] >= 3

    verified = _run_cli("verify", backup_path)
    assert verified.returncode == 0, verified.stderr
    assert json.loads(verified.stdout)["ok"] is True

    listed = _run_cli("--workspace-root", ws, "--backup-dir", ws / "backup", "list")
    assert listed.returncode == 0, listed.stderr
    assert any(item["path"] == str(backup_path) for item in json.loads(listed.stdout)["backups"])


def test_cli_rejects_outside_backup_dir(tmp_path: Path):
    ws = _workspace(tmp_path)
    outside = tmp_path / "outside-backup"
    result = _run_cli(
        "--workspace-root", ws,
        "--backup-dir", outside,
        "create",
    )
    assert result.returncode != 0
    assert not outside.exists() or not any(outside.iterdir())


def test_cli_restore_dry_run_keeps_workspace(tmp_path: Path):
    ws = _workspace(tmp_path)
    backup_path = _create(ws)
    sales = ws / "uploads" / "sales.csv"
    sales.write_text("changed", encoding="utf-8")

    result = _run_cli(
        "--workspace-root", ws,
        "restore", backup_path, "--dry-run",
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["dry_run"] is True
    assert sales.read_text(encoding="utf-8") == "changed"


def test_wal_database_snapshot_contains_committed_rows(tmp_path: Path):
    ws = _workspace(tmp_path)
    db_path = ws / "data" / "analytics.db"
    conn = sqlite3.connect(db_path)
    try:
        assert conn.execute("PRAGMA journal_mode=WAL").fetchone()[0].lower() == "wal"
        conn.execute("CREATE TABLE wal_probe (id INTEGER PRIMARY KEY, value TEXT)")
        conn.execute("INSERT INTO wal_probe(value) VALUES ('committed-in-wal')")
        conn.commit()
        assert (ws / "data" / "analytics.db-wal").exists()

        backup_path = _create(ws)
        manifest = json.loads((backup_path / "manifest.json").read_text(encoding="utf-8"))
        names = {entry["relative_path"] for entry in manifest["files"]}
        assert "data/analytics.db" in names
        assert not any(name.endswith(("-wal", "-shm", "-journal")) for name in names)

        with sqlite3.connect(backup_path / "data" / "analytics.db") as restored:
            value = restored.execute("SELECT value FROM wal_probe").fetchone()[0]
            integrity = restored.execute("PRAGMA integrity_check").fetchone()[0]
        assert value == "committed-in-wal"
        assert integrity == "ok"
    finally:
        conn.close()


@pytest.mark.parametrize("bad_path", [
    "../outside.txt",
    "/absolute/outside.txt",
    "C:/outside.txt",
    "data/../metadata.db",
    "secret.txt",
    "data\\metadata.db",
])
def test_verify_rejects_unsafe_manifest_paths(tmp_path: Path, bad_path: str):
    from datapilot.services.backup_service import BackupService

    backup_path = _create(_workspace(tmp_path))
    manifest_path = backup_path / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["files"][0]["relative_path"] = bad_path
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    result = BackupService.verify_backup(backup_path)
    assert not result.ok
    assert result.error or result.failed_files


def test_verify_rejects_wrong_file_count_and_size(tmp_path: Path):
    from datapilot.services.backup_service import BackupService

    backup_path = _create(_workspace(tmp_path))
    manifest_path = backup_path / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["file_count"] += 1
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    assert not BackupService.verify_backup(backup_path).ok

    manifest["file_count"] = len(manifest["files"])
    manifest["files"][0]["bytes"] += 1
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    assert not BackupService.verify_backup(backup_path).ok


def test_restore_copy_failure_rolls_back_database_sidecars(tmp_path: Path, monkeypatch):
    from datapilot.services import backup_service as backup_module
    from datapilot.services.backup_service import BackupService

    ws = _workspace(tmp_path)
    backup_path = _create(ws)
    wal = ws / "data" / "metadata.db-wal"
    shm = ws / "data" / "metadata.db-shm"
    wal.write_bytes(b"old-wal-must-return")
    shm.write_bytes(b"old-shm-must-return")
    original_db = (ws / "data" / "metadata.db").read_bytes()
    original_sales = (ws / "uploads" / "sales.csv").read_bytes()
    # 该文件在备份中存在、恢复前被删除；若中途失败，不应留下半恢复的新副本。
    (ws / "exports" / "result.csv").unlink()

    real_copy2 = backup_module.shutil.copy2

    def fail_on_sales_copy(src, dst, *args, **kwargs):
        if Path(dst) == ws / "uploads" / "sales.csv":
            # 旧 journal 原本不存在；回滚必须清掉本次恢复过程中新生成的旁路文件。
            (ws / "data" / "metadata.db-journal").write_bytes(b"new-journal-must-be-removed")
            raise OSError("injected restore copy failure")
        return real_copy2(src, dst, *args, **kwargs)

    monkeypatch.setattr(backup_module.shutil, "copy2", fail_on_sales_copy)
    result = BackupService.restore(backup_path, ws, auto_confirm=True)
    assert not result.ok
    assert result.pre_backup_path
    assert "恢复前备份" in result.error
    assert (ws / "data" / "metadata.db").read_bytes() == original_db
    assert wal.read_bytes() == b"old-wal-must-return"
    # SQLite 快照连接可能更新 SHM 头部；这里验证旧 SHM 被移回且未丢失，而非固定其字节。
    assert shm.is_file() and shm.stat().st_size > 0
    assert not (ws / "data" / "metadata.db-journal").exists()
    assert (ws / "uploads" / "sales.csv").read_bytes() == original_sales
    assert not (ws / "exports" / "result.csv").exists()


def test_legacy_manifest_without_bytes_verifies_and_restores(tmp_path: Path):
    from datapilot.services.backup_service import BackupService

    ws = _workspace(tmp_path)
    backup_path = _create(ws)
    manifest_path = backup_path / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    for entry in manifest["files"]:
        entry.pop("bytes", None)
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    verified = BackupService.verify_backup(backup_path)
    assert verified.ok, verified.error or verified.failed_files

    sales = ws / "uploads" / "sales.csv"
    sales.write_text("changed", encoding="utf-8")
    restored = BackupService.restore(backup_path, ws, auto_confirm=True)
    assert restored.ok, restored.error
    assert sales.read_text(encoding="utf-8") == "a,b\n1,2"


def test_restore_requires_explicit_confirmation_at_service_layer(tmp_path: Path):
    from datapilot.services.backup_service import BackupService

    ws = _workspace(tmp_path)
    backup_path = _create(ws)
    sales = ws / "uploads" / "sales.csv"
    sales.write_text("must-not-change", encoding="utf-8")

    result = BackupService.restore(backup_path, ws)
    assert not result.ok
    assert "明确确认" in result.error
    assert sales.read_text(encoding="utf-8") == "must-not-change"
    assert not list((ws / "backup").glob("pre_restore_*"))


def test_create_rejects_backup_root_inside_persistent_data(tmp_path: Path):
    from datapilot.services.backup_service import BackupService

    ws = _workspace(tmp_path)
    nested = ws / "data" / "backup"
    result = BackupService.create_backup(ws, nested)
    assert not result.ok
    assert "越界" in result.error
    assert not nested.exists()


def test_corrupt_current_database_blocks_restore_without_overwrite(tmp_path: Path):
    from datapilot.services.backup_service import BackupService

    ws = _workspace(tmp_path)
    backup_path = _create(ws)
    corrupt = b"corrupt-current-database"
    (ws / "data" / "metadata.db").write_bytes(corrupt)
    sales = ws / "uploads" / "sales.csv"
    sales.write_text("keep-until-manual-incident-copy", encoding="utf-8")

    result = BackupService.restore(backup_path, ws, auto_confirm=True)
    assert not result.ok
    assert "一致性快照失败" in result.error
    assert (ws / "data" / "metadata.db").read_bytes() == corrupt
    assert sales.read_text(encoding="utf-8") == "keep-until-manual-incident-copy"
    assert not list((ws / "backup").glob("pre_restore_*"))


def test_restore_rejects_corrupt_sqlite_in_staging_before_moving_current_data(tmp_path: Path):
    from datapilot.services.backup_service import BackupService

    ws = _workspace(tmp_path)
    backup_path = _create(ws)
    corrupt = b"hash-valid-but-not-sqlite"
    (backup_path / "data" / "metadata.db").write_bytes(corrupt)
    manifest_path = backup_path / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    entry = next(item for item in manifest["files"] if item["relative_path"] == "data/metadata.db")
    import hashlib
    entry["sha256"] = hashlib.sha256(corrupt).hexdigest()
    entry["bytes"] = len(corrupt)
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    original_db = (ws / "data" / "metadata.db").read_bytes()
    result = BackupService.restore(backup_path, ws, auto_confirm=True)
    assert not result.ok
    assert "完整性检查失败" in result.error
    assert (ws / "data" / "metadata.db").read_bytes() == original_db


def test_pre_restore_backup_has_verifiable_manifest(tmp_path: Path):
    from datapilot.services.backup_service import BackupService

    ws = _workspace(tmp_path)
    backup_path = _create(ws)
    (ws / "uploads" / "sales.csv").write_text("changed", encoding="utf-8")

    result = BackupService.restore(backup_path, ws, auto_confirm=True)
    assert result.ok, result.error
    assert result.pre_backup_path
    pre_path = Path(result.pre_backup_path)
    assert (pre_path / "manifest.json").is_file()
    verification = BackupService.verify_backup(pre_path)
    assert verification.ok, verification.error or verification.failed_files
