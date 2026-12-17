"""DP-019：受控备份/恢复服务。

设计原则：
- 零第三方依赖（只用标准库 json / hashlib / pathlib / shutil / tempfile）
- 备份路径必须在 workspace_root 内（拒绝任何 C 盘越界写入）
- 恢复默认 dry_run=False；auto_confirm=False 且 workspace 有现活数据时抛异常
- 恢复先哈希校验 → 任何一个文件不符 → 整次恢复拒绝
- 恢复过程用临时目录，异常时不影响原数据
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import sqlite3
import tempfile
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any


MANIFEST_VERSION = "1"
SKIP_DIRS = frozenset({
    ".venv", "__pycache__", "node_modules", "dist",
    ".git", ".pytest_cache", ".mypy_cache", ".ruff_cache",
})
SKIP_FILES = frozenset({".DS_Store", "Thumbs.db", "__pycache__"})

# 只备份这些持久化目录；backup/ 自身、日志和缓存不在范围内。
BACKUP_SUB_DIRS = ("data", "uploads", "exports")
ALLOWED_TOP_DIRS = frozenset(BACKUP_SUB_DIRS)
SQLITE_SNAPSHOT_FILES = frozenset({"data/metadata.db", "data/analytics.db"})
SQLITE_SIDECAR_SUFFIXES = ("-wal", "-shm", "-journal")


# ---------------------------------------------------------------------------
# 数据类
# ---------------------------------------------------------------------------


@dataclass
class _FileEntry:
    relative_path: str
    sha256: str
    bytes: int


@dataclass
class BackupResult:
    ok: bool
    backup_path: str | None = None
    file_count: int = 0
    error: str | None = None
    warnings: list[str] = field(default_factory=list)


@dataclass
class VerificationResult:
    ok: bool
    file_count: int = 0
    failed_files: list[str] = field(default_factory=list)
    error: str | None = None


@dataclass
class RestoreResult:
    ok: bool
    restored_count: int = 0
    pre_backup_path: str | None = None
    error: str | None = None
    warnings: list[str] = field(default_factory=list)


@dataclass
class BackupInfo:
    path: str
    name: str
    generated_at: str
    file_count: int


# ---------------------------------------------------------------------------
# Helper
# ---------------------------------------------------------------------------


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _safe_rel(path: Path, root: Path) -> str:
    """计算相对路径，用正斜杠。"""
    return path.relative_to(root).as_posix()


def _iter_persistent_files(workspace_root: Path) -> list[Path]:
    """遍历需要备份的文件；备份目录、缓存和 SQLite 旁路文件不进入清单。"""
    results: list[Path] = []
    for sub in BACKUP_SUB_DIRS:
        sub_path = workspace_root / sub
        if not sub_path.is_dir():
            continue
        for p in sub_path.rglob("*"):
            if not p.is_file():
                continue
            rel = _safe_rel(p, workspace_root)
            parts = set(Path(rel).parts)
            if parts & SKIP_DIRS:
                continue
            if p.name in SKIP_FILES:
                continue
            if rel.startswith("data/") and p.name.endswith(SQLITE_SIDECAR_SUFFIXES):
                continue
            results.append(p)
    return sorted(results, key=lambda item: _safe_rel(item, workspace_root))


def _validate_backup_name(name: str) -> None:
    if not name or name in {".", ".."}:
        raise ValueError("备份名称不能为空或仅为 . / ..")
    if any(char in name for char in ("/", "\\", "\x00")) or ".." in Path(name).parts:
        raise ValueError("备份名称不能包含路径分隔符或目录穿越")
    if not re.fullmatch(r"[\w.\-\u4e00-\u9fff]{1,64}", name, flags=re.UNICODE):
        raise ValueError("备份名称仅允许 1～64 个中文、字母、数字、点、下划线或连字符")


def _validate_manifest_shape(manifest: Any) -> list[dict[str, Any]]:
    if not isinstance(manifest, dict):
        raise ValueError("manifest.json 顶层必须是对象")
    if manifest.get("version") != MANIFEST_VERSION:
        raise ValueError(f"不支持的备份清单版本：{manifest.get('version')!r}")
    files = manifest.get("files")
    if not isinstance(files, list):
        raise ValueError("manifest.files 必须是数组")
    if not files:
        raise ValueError("manifest.files 不能为空")
    if not isinstance(manifest.get("file_count"), int) or isinstance(manifest.get("file_count"), bool):
        raise ValueError("manifest.file_count 必须是整数")
    if manifest["file_count"] != len(files):
        raise ValueError(
            f"file_count 与 files 数量不一致：{manifest['file_count']} != {len(files)}"
        )

    seen: set[str] = set()
    for index, finfo in enumerate(files):
        if not isinstance(finfo, dict):
            raise ValueError(f"files[{index}] 必须是对象")
        rel = finfo.get("relative_path")
        digest = finfo.get("sha256")
        size = finfo.get("bytes")
        if not isinstance(rel, str) or not rel:
            raise ValueError(f"files[{index}].relative_path 缺失")
        if (
            rel.startswith(("/", "\\"))
            or "\\" in rel
            or "\x00" in rel
            or PurePosixPath(rel).as_posix() != rel
        ):
            raise ValueError(f"非法备份相对路径：{rel!r}")
        parts = PurePosixPath(rel).parts
        if not parts or parts[0] not in ALLOWED_TOP_DIRS or any(
            part in {"", ".", ".."} for part in parts
        ):
            raise ValueError(f"备份路径越出允许的持久化目录：{rel}")
        if rel in seen:
            raise ValueError(f"清单包含重复路径：{rel}")
        seen.add(rel)
        if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise ValueError(f"{rel} 的 SHA-256 格式非法")
        if size is not None and (
            not isinstance(size, int) or isinstance(size, bool) or size < 0
        ):
            raise ValueError(f"{rel} 的 bytes 必须是非负整数或 null")
    return files


def _resolve_manifest_file(backup_path: Path, relative_path: str) -> Path:
    root = backup_path.resolve()
    target = (root / relative_path).resolve()
    if target != root and not target.is_relative_to(root):
        raise ValueError(f"备份文件路径越界：{relative_path}")
    return target


def _resolve_workspace_file(workspace_root: Path, relative_path: str) -> Path:
    """校验真实目标路径，避免工作区中的目录链接把恢复写到根目录外。"""
    root = workspace_root.resolve()
    target = (root / relative_path).resolve()
    if target != root and not target.is_relative_to(root):
        raise ValueError(f"恢复目标路径越界：{relative_path}")
    return target


def _copy_sqlite_snapshot(src: Path, dst: Path) -> None:
    """生成独立一致性快照；损坏库不能伪装成已校验的普通备份。"""
    dst.parent.mkdir(parents=True, exist_ok=True)
    source: sqlite3.Connection | None = None
    target: sqlite3.Connection | None = None
    try:
        source = sqlite3.connect(src.resolve().as_uri() + "?mode=ro", uri=True, timeout=10)
        target = sqlite3.connect(dst)
        source.backup(target)
        row = target.execute("PRAGMA integrity_check").fetchone()
        if not row or row[0] != "ok":
            raise sqlite3.DatabaseError(f"integrity_check={row[0] if row else 'missing'}")
    except sqlite3.DatabaseError as exc:
        raise RuntimeError(f"SQLite 一致性快照失败：{src.name}: {exc}") from exc
    finally:
        if target is not None:
            target.close()
        if source is not None:
            source.close()


def _copy_persistent_file(src: Path, dst: Path, rel: str) -> None:
    if rel in SQLITE_SNAPSHOT_FILES:
        _copy_sqlite_snapshot(src, dst)
        return
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)


def _assert_sqlite_integrity(path: Path, rel: str) -> None:
    conn = sqlite3.connect(path)
    try:
        try:
            row = conn.execute("PRAGMA integrity_check").fetchone()
        except sqlite3.DatabaseError as exc:
            raise RuntimeError(f"SQLite 完整性检查失败：{rel}: {exc}") from exc
    finally:
        conn.close()
    if not row or row[0] != "ok":
        raise RuntimeError(f"SQLite 完整性检查失败：{rel}: {row[0] if row else 'missing'}")


def _write_manifest(target: Path, workspace_root: Path, entries: list[_FileEntry], warnings: list[str]) -> None:
    manifest = {
        "version": MANIFEST_VERSION,
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "workspace_root": str(workspace_root),
        "file_count": len(entries),
        "files": [entry.__dict__ for entry in entries],
    }
    if warnings:
        manifest["warnings"] = warnings
    (target / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def _create_backup_at(workspace_root: Path, target: Path) -> BackupResult:
    sources = _iter_persistent_files(workspace_root)
    if not sources:
        raise RuntimeError("没有可备份的持久化文件，拒绝生成空备份")

    entries: list[_FileEntry] = []
    for src in sources:
        rel = _safe_rel(src, workspace_root)
        dst = target / rel
        _copy_persistent_file(src, dst, rel)
        digest = _sha256(dst)
        size = dst.stat().st_size
        if size == 0 and src.stat().st_size > 0:
            raise RuntimeError(f"备份文件为空：{rel}")
        entries.append(_FileEntry(relative_path=rel, sha256=digest, bytes=size))

    _write_manifest(target, workspace_root, entries, [])
    return BackupResult(
        ok=True,
        backup_path=str(target),
        file_count=len(entries),
    )


# ---------------------------------------------------------------------------
# BackupService
# ---------------------------------------------------------------------------


class BackupService:
    """受控备份/恢复服务类。所有方法为类方法，不保持状态。"""

    @classmethod
    def _validate_in_workspace(cls, target: Path, workspace_root: Path) -> None:
        """确保 target 在 workspace_root 内（防止越界写入）。"""
        try:
            target.resolve().relative_to(workspace_root.resolve())
        except ValueError as exc:
            raise PermissionError(
                f"路径越界：{target} 不在 workspace_root {workspace_root} 内"
            ) from exc

    @classmethod
    def create_backup(
        cls,
        workspace_root: Path,
        backup_dir: Path,
        name: str | None = None,
    ) -> BackupResult:
        """创建经过哈希校验的一致性备份；失败时不留下可被识别的半成品目录。"""
        temporary: Path | None = None
        try:
            ws = Path(workspace_root).resolve()
            if not ws.is_dir():
                raise ValueError(f"工作区不存在：{ws}")
            if name:
                _validate_backup_name(name)
            bk_root = Path(backup_dir).resolve()
            cls._validate_in_workspace(bk_root, ws)
            cls._validate_in_workspace(bk_root, ws / "backup")
            bk_root.mkdir(parents=True, exist_ok=True)

            ts = time.strftime("%Y%m%d_%H%M%S", time.localtime())
            base_name = f"{ts}_{name}" if name else ts
            final = bk_root / base_name
            if final.exists():
                final = bk_root / f"{base_name}_{uuid.uuid4().hex[:8]}"
            temporary = bk_root / f".tmp-{base_name}-{uuid.uuid4().hex[:8]}"
            temporary.mkdir(parents=True, exist_ok=False)

            result = _create_backup_at(ws, temporary)
            verification = cls.verify_backup(temporary)
            if not verification.ok:
                raise RuntimeError(f"新备份自检失败：{verification.error or verification.failed_files[:3]}")
            temporary.rename(final)
            temporary = None
            return BackupResult(
                ok=True,
                backup_path=str(final),
                file_count=result.file_count,
                warnings=result.warnings,
            )
        except Exception as exc:  # noqa: BLE001
            if temporary is not None:
                shutil.rmtree(temporary, ignore_errors=True)
            return BackupResult(ok=False, error=f"{type(exc).__name__}: {exc}")

    @classmethod
    def verify_backup(cls, backup_path: Path) -> VerificationResult:
        """校验备份清单 + 所有文件 SHA-256。只读。"""
        try:
            bp = Path(backup_path).resolve()
            manifest_path = bp / "manifest.json"
            if not manifest_path.is_file():
                return VerificationResult(ok=False, error="manifest.json 缺失")

            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            files = _validate_manifest_shape(manifest)
            failed: list[str] = []
            for finfo in files:
                rel = finfo["relative_path"]
                target = _resolve_manifest_file(bp, rel)
                if not target.is_file():
                    failed.append(f"{rel}：文件缺失")
                    continue
                actual_size = target.stat().st_size
                expected_size = finfo.get("bytes")
                if expected_size is not None and actual_size != expected_size:
                    failed.append(f"{rel}：大小/哈希校验失败（{actual_size} != {expected_size} bytes）")
                    continue
                actual = _sha256(target)
                if actual != finfo["sha256"]:
                    failed.append(f"{rel}：哈希不符")

            return VerificationResult(
                ok=not failed,
                file_count=len(files),
                failed_files=failed,
            )
        except Exception as exc:  # noqa: BLE001
            return VerificationResult(ok=False, error=f"{type(exc).__name__}: {exc}")

    @classmethod
    def restore(
        cls,
        backup_path: Path,
        workspace_root: Path,
        *,
        dry_run: bool = False,
        auto_confirm: bool = False,
    ) -> RestoreResult:
        """校验后恢复持久化文件；真实覆盖前生成可校验的恢复前备份。

        不删除备份中不存在的其他数据文件，避免误删新版本数据；只覆盖/补齐清单内文件。
        调用方必须先停止后端，避免 Windows 文件占用和恢复期间的新写入。
        """
        staging: Path | None = None
        rollback_dir: Path | None = None
        pre_dir: Path | None = None
        moved: list[tuple[Path, Path]] = []
        attempted: list[Path] = []
        pre_backup_path: str | None = None
        try:
            bp = Path(backup_path).resolve()
            ws = Path(workspace_root).resolve()
            if not ws.is_dir():
                raise ValueError(f"工作区不存在：{ws}")

            vr = cls.verify_backup(bp)
            if not vr.ok:
                detail = vr.error or "；".join(vr.failed_files[:5])
                return RestoreResult(ok=False, error=f"备份校验失败：{detail}")

            manifest = json.loads((bp / "manifest.json").read_text(encoding="utf-8"))
            files = _validate_manifest_shape(manifest)

            if dry_run:
                return RestoreResult(ok=True, restored_count=0)

            has_current_data = bool(_iter_persistent_files(ws))
            if has_current_data and not auto_confirm:
                return RestoreResult(
                    ok=False,
                    error="真实恢复会覆盖现有数据；必须明确确认（CLI 使用 --yes），或先执行 dry-run",
                )

            backup_root = ws / "backup"
            cls._validate_in_workspace(backup_root, ws)
            backup_root.mkdir(parents=True, exist_ok=True)
            ts = time.strftime("%Y%m%d_%H%M%S", time.localtime())
            pre_dir = backup_root / f"pre_restore_{ts}_{uuid.uuid4().hex[:6]}"
            pre_result = _create_backup_at(ws, pre_dir) if has_current_data else None
            if pre_result is not None:
                pre_verify = cls.verify_backup(pre_dir)
                if not pre_verify.ok:
                    shutil.rmtree(pre_dir, ignore_errors=True)
                    raise RuntimeError("恢复前备份自检失败，已拒绝覆盖")
                pre_backup_path = str(pre_dir)

            staging = Path(tempfile.mkdtemp(prefix=".restore-stage-", dir=backup_root))
            for finfo in files:
                rel = finfo["relative_path"]
                src = _resolve_manifest_file(bp, rel)
                dst = staging / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dst)
                expected_size = finfo.get("bytes")
                if (
                    (expected_size is not None and dst.stat().st_size != expected_size)
                    or _sha256(dst) != finfo["sha256"]
                ):
                    raise RuntimeError(f"恢复临时区校验失败：{rel}")
                if rel in SQLITE_SNAPSHOT_FILES:
                    _assert_sqlite_integrity(dst, rel)

            rollback_dir = Path(tempfile.mkdtemp(prefix=".restore-old-", dir=backup_root))

            def move_aside(dst: Path) -> None:
                if not dst.is_file():
                    return
                rel = _safe_rel(dst, ws)
                old = rollback_dir / rel
                old.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(dst), str(old))
                moved.append((dst, old))

            for finfo in files:
                rel = finfo["relative_path"]
                if rel in SQLITE_SNAPSHOT_FILES:
                    # 旧 WAL/SHM 必须与主库一起移走；若后续失败，再一起移回。
                    for suffix in SQLITE_SIDECAR_SUFFIXES:
                        move_aside(_resolve_workspace_file(ws, f"{rel}{suffix}"))
                dst = _resolve_workspace_file(ws, rel)
                move_aside(dst)
                dst.parent.mkdir(parents=True, exist_ok=True)
                attempted.append(dst)
                shutil.copy2(staging / rel, dst)

            for finfo in files:
                rel = finfo["relative_path"]
                dst = _resolve_workspace_file(ws, rel)
                if _sha256(dst) != finfo["sha256"]:
                    raise RuntimeError(f"恢复后目标文件哈希不符：{rel}")
                if rel in SQLITE_SNAPSHOT_FILES:
                    try:
                        _assert_sqlite_integrity(dst, rel)
                    except RuntimeError as exc:
                        raise RuntimeError(f"恢复后{exc}") from exc

            shutil.rmtree(rollback_dir, ignore_errors=True)
            rollback_dir = None
            return RestoreResult(
                ok=True,
                restored_count=len(files),
                pre_backup_path=pre_backup_path,
                warnings=pre_result.warnings if pre_result else [],
            )
        except Exception as exc:  # noqa: BLE001
            if pre_backup_path is None and pre_dir is not None and pre_dir.exists():
                shutil.rmtree(pre_dir, ignore_errors=True)
            rollback_errors: list[str] = []
            # 先删除本次尝试写入的新文件；原本存在的文件随后从 old 移回。
            for dst in reversed(attempted):
                rel = _safe_rel(dst, ws)
                targets = [dst]
                if rel in SQLITE_SNAPSHOT_FILES:
                    targets.extend(
                        _resolve_workspace_file(ws, f"{rel}{suffix}")
                        for suffix in SQLITE_SIDECAR_SUFFIXES
                    )
                for target in targets:
                    try:
                        if target.is_file():
                            target.unlink()
                    except OSError as rollback_exc:
                        rollback_errors.append(f"{target.name}: {type(rollback_exc).__name__}")
            for dst, old in reversed(moved):
                try:
                    if dst.exists():
                        dst.unlink()
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.move(str(old), str(dst))
                except OSError as rollback_exc:
                    rollback_errors.append(f"{dst.name}: {type(rollback_exc).__name__}")
            if not rollback_errors and rollback_dir is not None:
                shutil.rmtree(rollback_dir, ignore_errors=True)
                rollback_dir = None
                moved.clear()
            message = f"{type(exc).__name__}: {exc}"
            if pre_backup_path:
                message += f"；恢复前备份：{pre_backup_path}"
            if rollback_errors:
                message += f"；自动回滚未完全成功：{rollback_errors}"
            return RestoreResult(ok=False, error=message, pre_backup_path=pre_backup_path)
        finally:
            if staging is not None:
                shutil.rmtree(staging, ignore_errors=True)
            if rollback_dir is not None and not moved:
                shutil.rmtree(rollback_dir, ignore_errors=True)

    @classmethod
    def list_backups(cls, backup_dir: Path) -> list[BackupInfo]:
        """列出 backup_dir 下所有备份。按时间倒序。"""
        bk_root = Path(backup_dir)
        if not bk_root.is_dir():
            return []

        results: list[BackupInfo] = []
        for d in sorted(bk_root.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True):
            if not d.is_dir():
                continue
            manifest_path = d / "manifest.json"
            if not manifest_path.is_file():
                continue
            try:
                manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
                results.append(BackupInfo(
                    path=str(d),
                    name=d.name,
                    generated_at=manifest.get("generated_at", ""),
                    file_count=manifest.get("file_count", 0),
                ))
            except (json.JSONDecodeError, OSError):
                continue
        return results
