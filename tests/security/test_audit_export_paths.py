"""DP-075 安全测试：审计文件下载路径逃逸防护（EX-057 / BR-065）。

断言：路径穿越、绝对路径、盘符路径、非白名单文件名、符号链接/目录联接逃逸
均被拒绝（400 INVALID_PATH）；合法文件名但不存在 → 404，不泄露路径细节。
用例均为单段路径（URL 编码），避免 HTTP 客户端对点段（dot segment）自动归一化。
"""

from __future__ import annotations

from tests.conftest import make_test_client

import os
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from datapilot.app import create_app
from datapilot.config import Settings


def _app(tmp_path: Path) -> TestClient:
    return make_test_client(Settings(workspace_root=tmp_path))


# ---------------------------------------------------------------------------
# EX-057：路径逃逸 / 非法文件名一律拒绝
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "evil_name",
    [
        "%252e%252e",  # 双重编码的 ..
        "C:%5Cevil.json",  # Windows 盘符绝对路径
        "not-an-audit-file.txt",  # 非白名单文件名
    ],
)
def test_download_rejects_path_escape(tmp_path: Path, evil_name: str) -> None:
    with _app(tmp_path) as client:
        r = client.get(f"/api/v1/audit-exports/{evil_name}")
        assert r.status_code == 400, (evil_name, r.status_code, r.text)
        assert r.json()["error"]["code"] == "INVALID_PATH"


@pytest.mark.parametrize(
    "evil_name",
    [
        "%252e%252e%252f%252e%252e%252fmetadata.db",  # ../../metadata.db（斜杠被解码）
        "%252Fetc%252Fpasswd",  # /etc/passwd（斜杠被解码）
    ],
)
def test_download_traversal_with_decoded_slash_is_rejected(
    tmp_path: Path, evil_name: str
) -> None:
    """含斜杠的穿越请求可能在服务端被解码成多段路径（路由不匹配 → 404），
    EX-057 允许 400/404，但绝不能 200、绝不能命中文件内容。"""
    with _app(tmp_path) as client:
        r = client.get(f"/api/v1/audit-exports/{evil_name}")
        assert r.status_code in (400, 404), (evil_name, r.status_code, r.text)
        assert "metadata" not in r.text and "root:" not in r.text


def test_download_legit_name_missing_is_404(tmp_path: Path) -> None:
    with _app(tmp_path) as client:
        r = client.get("/api/v1/audit-exports/audit_20260101_000000.json")
        assert r.status_code == 404
        assert r.json()["error"]["code"] == "AUDIT_FILE_NOT_FOUND"


# ---------------------------------------------------------------------------
# 符号链接 / 目录联接逃逸（Windows 下创建失败则跳过，不误报）
# ---------------------------------------------------------------------------


def _make_link_or_skip(link: Path, target: Path) -> None:
    """尽量创建符号链接；无权限时退化为目录联接（junction）；再失败则跳过。"""
    try:
        os.symlink(target, link, target_is_directory=True)
        return
    except (OSError, NotImplementedError):
        pass
    try:
        subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(link), str(target)],
            check=True,
            capture_output=True,
        )
    except (OSError, subprocess.CalledProcessError):
        pytest.skip("当前环境无法创建符号链接/目录联接")


def test_download_rejects_link_escape(tmp_path: Path) -> None:
    with _app(tmp_path) as client:
        # 工作区外的目标
        secret_dir = tmp_path.parent / "outside_secret"
        secret_dir.mkdir(exist_ok=True)
        (secret_dir / "secret.json").write_text('{"leak": 1}', encoding="utf-8")

        audit_dir = tmp_path / "exports" / "audit"
        audit_dir.mkdir(parents=True, exist_ok=True)
        link = audit_dir / "audit_20260101_000000.json"
        _make_link_or_skip(link, secret_dir)

        r = client.get("/api/v1/audit-exports/audit_20260101_000000.json")
        assert r.status_code == 400, (r.status_code, r.text)
        assert r.json()["error"]["code"] == "INVALID_PATH"
        assert "leak" not in r.text
