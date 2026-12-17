"""FR-067 MySQL 连接配置单元测试（BR-101/103）。

约定：密码以 SecretStr（pydantic 密文字符串，repr/日志自动打码）保存，
主机仅允许回环地址；未配置时不影响其他功能。
"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from datapilot.config import Settings


def test_defaults_unconfigured(tmp_path) -> None:
    # _env_file=None：隔离开发者本地 .env（默认值断言不读外部配置，2026-12-10 回归修复）
    settings = Settings(workspace_root=tmp_path, _env_file=None)

    assert settings.mysql_host == ""
    assert settings.mysql_port == 3306
    assert settings.mysql_configured is False


@pytest.mark.parametrize("host", ["127.0.0.1", "localhost", "::1"])
def test_loopback_mysql_host_accepted(tmp_path, host: str) -> None:
    settings = Settings(
        workspace_root=tmp_path,
        mysql_host=host,
        mysql_user="dp_ro",
        mysql_password="pw",
    )

    assert settings.mysql_configured is True


@pytest.mark.parametrize("host", ["192.168.1.10", "db.example.com", "0.0.0.0"])
def test_non_loopback_mysql_host_rejected(tmp_path, host: str) -> None:
    with pytest.raises(ValidationError):
        Settings(workspace_root=tmp_path, mysql_host=host, mysql_user="dp_ro")


def test_password_is_secret_str_and_masked(tmp_path) -> None:
    secret = "top-secret-42"
    settings = Settings(
        workspace_root=tmp_path,
        mysql_host="127.0.0.1",
        mysql_user="dp_ro",
        mysql_password=secret,
    )

    assert settings.mysql_password.get_secret_value() == secret
    assert secret not in repr(settings)
    assert secret not in str(settings.model_dump())


def test_host_without_user_not_configured(tmp_path) -> None:
    settings = Settings(workspace_root=tmp_path, mysql_host="127.0.0.1", _env_file=None)

    assert settings.mysql_configured is False
