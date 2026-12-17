"""DP-124 TDD：局域网绑定（host 放宽 + 启动 SEC-017 警告）。

先红：当前 config.validate_loopback_host 拒绝 0.0.0.0/局域网 IP，且无
is_bound_to_loopback 属性、lifespan 无 lan_binding_http_risk 警告。
实现后这些用例应转绿。
"""

from __future__ import annotations

import logging
from pathlib import Path

import pytest
from pydantic import ValidationError

from datapilot.config import Settings, load_settings
from tests.conftest import make_test_client

# ---------------------------------------------------------------------------
# TC-124-01/02：host 合法取值放宽（回环 ∪ 0.0.0.0 ∪ 合法 IPv4）
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("host", ["0.0.0.0", "192.168.1.10", "10.0.0.5"])
def test_lan_host_accepted(tmp_path: Path, host: str) -> None:
    settings = Settings(workspace_root=tmp_path, host=host)
    assert settings.host == host


@pytest.mark.parametrize("host", ["example.com", "999.1.1.1", "", "  "])
def test_non_ip_host_rejected(tmp_path: Path, host: str) -> None:
    with pytest.raises(ValidationError):
        Settings(workspace_root=tmp_path, host=host)


def test_loopback_still_accepted(tmp_path: Path) -> None:
    for host in ["127.0.0.1", "localhost", "::1"]:
        assert Settings(workspace_root=tmp_path, host=host).host == host


def test_default_host_still_loopback(tmp_path: Path) -> None:
    assert Settings(workspace_root=tmp_path).host == "127.0.0.1"


# ---------------------------------------------------------------------------
# TC-124-03：is_bound_to_loopback 暴露判定属性
# ---------------------------------------------------------------------------


def test_is_bound_to_loopback_property(tmp_path: Path) -> None:
    assert Settings(workspace_root=tmp_path, host="127.0.0.1").is_bound_to_loopback is True
    assert Settings(workspace_root=tmp_path, host="localhost").is_bound_to_loopback is True
    assert Settings(workspace_root=tmp_path, host="::1").is_bound_to_loopback is True
    assert Settings(workspace_root=tmp_path, host="0.0.0.0").is_bound_to_loopback is False
    assert Settings(workspace_root=tmp_path, host="192.168.1.10").is_bound_to_loopback is False


# ---------------------------------------------------------------------------
# TC-124-05：load_settings 环境变量通路
# ---------------------------------------------------------------------------


def test_load_settings_honors_lan_host_env(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("DATAPILOT_WORKSPACE_ROOT", str(tmp_path))
    monkeypatch.setenv("DATAPILOT_HOST", "0.0.0.0")
    settings = load_settings()
    assert settings.host == "0.0.0.0"
    assert settings.is_bound_to_loopback is False


# ---------------------------------------------------------------------------
# TC-124-04：create_app lifespan 暴露时打 SEC-017 警告
# ---------------------------------------------------------------------------


class _ListHandler(logging.Handler):
    """直接挂到 datapilot.app 的内存 handler。

    configure_logging 把 datapilot logger 设为 propagate=False，caplog（挂 root）
    抓不到；直接挂子 logger 的 handler 不依赖 propagate，可靠捕获。
    """

    def __init__(self) -> None:
        super().__init__()
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)


def _capture_app_warnings(tmp_path: Path, host: str) -> list[str]:
    settings = Settings(workspace_root=tmp_path, host=host)
    handler = _ListHandler()
    handler.setLevel(logging.WARNING)
    logger = logging.getLogger("datapilot.app")
    logger.addHandler(handler)
    try:
        with make_test_client(settings):
            pass
    finally:
        logger.removeHandler(handler)
    return [r.getMessage() for r in handler.records]


def test_app_lifespan_warns_on_lan_binding(tmp_path: Path) -> None:
    messages = _capture_app_warnings(tmp_path, "0.0.0.0")
    assert any("lan_binding_http_risk" in m for m in messages), (
        "非回环绑定时应打 lan_binding_http_risk SEC-017 警告"
    )


def test_app_lifespan_no_warning_on_loopback(tmp_path: Path) -> None:
    messages = _capture_app_warnings(tmp_path, "127.0.0.1")
    assert not any(
        "lan_binding_http_risk" in m for m in messages
    ), "回环绑定时不应打 lan_binding_http_risk 警告"
