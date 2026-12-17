from __future__ import annotations

import hashlib
import io
import os
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

from ...security.paths import (
    PathSecurityError,
    ensure_workspace_dirs,
    resolve_workspace_path,
)

ALLOWED_AREAS = ("data", "exports", "backup")
PARTIAL_PREFIX = ".tmp-"
PARTIAL_SUFFIX = ".part"
RESERVED_DATA_FILE = "metadata.db"


class StorageError(ValueError):
    """文件存储边界或写入错误。"""


class StoragePathError(StorageError):
    """存储路径非法或越界。"""


@dataclass(frozen=True, slots=True)
class StoredFile:
    relative_path: str
    size_bytes: int
    sha256: str


class FileStorage:
    """工作区内的受控文件存储，只接受程序生成的相对键。"""

    def __init__(self, workspace_root: Path) -> None:
        paths = ensure_workspace_dirs(workspace_root)
        self.workspace_root = paths.root
        self._areas = {
            "data": paths.data,
            "exports": paths.exports,
            "backup": paths.backup,
        }

    def _area_root(self, area: str) -> Path:
        if area not in self._areas:
            raise StoragePathError(f"不允许的存储区域: {area}")
        return self._areas[area]

    def _area_for_key(self, relative_key: str) -> str:
        if not isinstance(relative_key, str) or not relative_key.strip():
            raise StoragePathError("存储路径不能为空")

        parts = Path(relative_key).parts
        if not parts or parts[0] not in ALLOWED_AREAS:
            raise StoragePathError("存储路径必须位于 data/exports/backup 内")
        return parts[0]

    def resolve(self, relative_key: str) -> Path:
        area = self._area_for_key(relative_key)

        try:
            target = resolve_workspace_path(self.workspace_root, relative_key)
        except PathSecurityError as exc:
            raise StoragePathError(str(exc)) from exc

        area_root = self._area_root(area)
        if target == area_root:
            raise StoragePathError("必须指定文件名，不能直接写目录")
        if not target.is_relative_to(area_root):
            raise StoragePathError("路径越出存储区域")
        if Path(relative_key).name.startswith(PARTIAL_PREFIX):
            raise StoragePathError("不允许使用临时文件前缀")

        metadata_db = (self._areas["data"] / RESERVED_DATA_FILE).resolve()
        if target == metadata_db:
            raise StoragePathError("不允许写入元数据库文件")
        return target

    def save_bytes(
        self, relative_key: str, data: bytes, *, overwrite: bool = False
    ) -> StoredFile:
        return self.save_stream(relative_key, io.BytesIO(data), overwrite=overwrite)

    def save_stream(
        self,
        relative_key: str,
        stream: BinaryIO,
        *,
        overwrite: bool = False,
    ) -> StoredFile:
        target = self.resolve(relative_key)
        if target.is_dir():
            raise StorageError("目标路径是目录")
        if target.exists() and not overwrite:
            raise FileExistsError(f"文件已存在: {relative_key}")

        target.parent.mkdir(parents=True, exist_ok=True)
        file_descriptor, temp_name = tempfile.mkstemp(
            prefix=PARTIAL_PREFIX,
            suffix=PARTIAL_SUFFIX,
            dir=str(target.parent),
        )
        temp_path = Path(temp_name)
        digest = hashlib.sha256()
        size_bytes = 0

        try:
            with os.fdopen(file_descriptor, "wb") as handle:
                while True:
                    chunk = stream.read(1024 * 1024)
                    if not chunk:
                        break
                    if isinstance(chunk, str):
                        raise TypeError("文件流必须返回 bytes")
                    handle.write(chunk)
                    digest.update(chunk)
                    size_bytes += len(chunk)
                handle.flush()
                os.fsync(handle.fileno())

            os.replace(temp_path, target)
        except BaseException:
            try:
                temp_path.unlink()
            except FileNotFoundError:
                pass
            raise

        return StoredFile(
            relative_path=target.relative_to(self.workspace_root).as_posix(),
            size_bytes=size_bytes,
            sha256=digest.hexdigest(),
        )

    def open(self, relative_key: str) -> BinaryIO:
        target = self.resolve(relative_key)
        if not target.is_file():
            raise FileNotFoundError(relative_key)
        return target.open("rb")

    def exists(self, relative_key: str) -> bool:
        return self.resolve(relative_key).is_file()

    def delete(self, relative_key: str) -> bool:
        target = self.resolve(relative_key)
        if not target.exists():
            return False
        if target.is_dir():
            raise StorageError("不能删除目录")
        target.unlink()
        return True

    def cleanup_partials(
        self, area: str | None = None, *, older_than_seconds: float = 0
    ) -> int:
        areas = [area] if area is not None else list(self._areas)
        removed = 0

        for name in areas:
            root = self._area_root(name)
            root_resolved = root.resolve()
            for path in root.rglob(f"{PARTIAL_PREFIX}*{PARTIAL_SUFFIX}"):
                resolved = path.resolve()
                if not resolved.is_relative_to(root_resolved):
                    continue
                try:
                    age = time.time() - resolved.stat().st_mtime
                    if older_than_seconds <= 0 or age >= older_than_seconds:
                        resolved.unlink()
                        removed += 1
                except FileNotFoundError:
                    continue

        return removed
