import hashlib
import os
import subprocess
from pathlib import Path

import pytest

from datapilot.infrastructure.storage.file_storage import FileStorage, StorageError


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


def test_save_bytes_computes_hash_and_size(tmp_path: Path) -> None:
    storage = FileStorage(tmp_path)

    stored = storage.save_bytes("data/uploads/orders.txt", b"hello")

    assert stored.relative_path == "data/uploads/orders.txt"
    assert stored.size_bytes == 5
    assert stored.sha256 == hashlib.sha256(b"hello").hexdigest()
    assert (tmp_path / "data" / "uploads" / "orders.txt").read_bytes() == b"hello"


def test_open_and_delete(tmp_path: Path) -> None:
    storage = FileStorage(tmp_path)
    storage.save_bytes("data/uploads/orders.txt", b"hello")

    with storage.open("data/uploads/orders.txt") as handle:
        assert handle.read() == b"hello"

    assert storage.delete("data/uploads/orders.txt") is True
    assert storage.delete("data/uploads/orders.txt") is False
    assert storage.exists("data/uploads/orders.txt") is False


def test_overwrite_requires_explicit_flag(tmp_path: Path) -> None:
    storage = FileStorage(tmp_path)
    storage.save_bytes("data/uploads/orders.txt", b"one")

    with pytest.raises(FileExistsError):
        storage.save_bytes("data/uploads/orders.txt", b"two")

    replaced = storage.save_bytes(
        "data/uploads/orders.txt", b"two", overwrite=True
    )
    assert replaced.size_bytes == 3
    assert (tmp_path / "data" / "uploads" / "orders.txt").read_bytes() == b"two"


@pytest.mark.parametrize(
    "bad_key",
    [
        "",
        "../outside.txt",
        "data/../../outside.txt",
        r"C:\Windows\win.ini",
        "C:relative.txt",
        "//server/share/file.txt",
        "data/\x00.txt",
        "data/.tmp-x.part",
        "data/metadata.db",
        "other/uploads/a.txt",
    ],
)
def test_rejects_unsafe_or_reserved_keys(tmp_path: Path, bad_key: str) -> None:
    storage = FileStorage(tmp_path)

    with pytest.raises(StorageError):
        storage.save_bytes(bad_key, b"x")


def test_rejects_directory_link_escape(tmp_path: Path) -> None:
    outside = tmp_path.parent / f"{tmp_path.name}-outside"
    outside.mkdir()
    storage = FileStorage(tmp_path)
    link = tmp_path / "data" / "link"
    _create_directory_link(link, outside)

    with pytest.raises(StorageError):
        storage.save_bytes("data/link/secret.txt", b"x")


def test_interrupted_write_leaves_no_final_or_partial_file(tmp_path: Path) -> None:
    storage = FileStorage(tmp_path)

    class BrokenStream:
        def read(self, size: int = -1) -> bytes:
            raise OSError("simulated interruption")

    with pytest.raises(OSError):
        storage.save_stream("data/uploads/broken.txt", BrokenStream())

    assert not (tmp_path / "data" / "uploads" / "broken.txt").exists()
    partials = list((tmp_path / "data" / "uploads").glob(".tmp-*.part"))
    assert partials == []


def test_cleanup_partials_removes_only_temp_files(tmp_path: Path) -> None:
    storage = FileStorage(tmp_path)
    uploads = tmp_path / "data" / "uploads"
    uploads.mkdir(parents=True, exist_ok=True)
    (uploads / ".tmp-orphan.part").write_bytes(b"partial")
    (uploads / "keep.txt").write_bytes(b"keep")

    removed = storage.cleanup_partials("data")

    assert removed == 1
    assert not (uploads / ".tmp-orphan.part").exists()
    assert (uploads / "keep.txt").exists()


def test_backup_area_is_fixed_inside_workspace(tmp_path: Path) -> None:
    storage = FileStorage(tmp_path)

    stored = storage.save_bytes("backup/backup.bin", b"backup")

    assert stored.relative_path == "backup/backup.bin"
    assert (tmp_path / "backup" / "backup.bin").read_bytes() == b"backup"
