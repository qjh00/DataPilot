"""FR-067 MySQL API 层安全专项（DP-103，TC-MY-04 延伸）。

覆盖：错误响应/日志不含密码、堆栈、绝对路径；预览行数钳制（BR-102）。
离线确定性测试（假驱动），零真实 MySQL。
"""

from __future__ import annotations

from tests.conftest import make_test_client

import logging
from pathlib import Path

from fastapi.testclient import TestClient

from datapilot.app import create_app
from datapilot.config import Settings

SECRET = "api-sec-77"


def _app(tmp_path: Path) -> TestClient:
    return make_test_client(
            Settings(
                workspace_root=tmp_path,
                mysql_host="127.0.0.1",
                mysql_user="dp_ro",
                mysql_password=SECRET,
                mysql_database="sales",
            )
        )


def _patch_broken_connector(monkeypatch, password: str = SECRET) -> None:
    def broken_connector(**kwargs):
        raise RuntimeError(
            f"Access denied (using password: YES) dsn=mysql://dp_ro:{password}@127.0.0.1"
            f" path=C:\\Users\\secret\\trace.txt Traceback (most recent call last)"
        )

    monkeypatch.setattr(
        "datapilot.infrastructure.datasources.mysql_source._default_connector",
        broken_connector,
    )


def test_error_payload_hides_credentials_and_paths(
    tmp_path: Path, monkeypatch
) -> None:
    _patch_broken_connector(monkeypatch)
    with _app(tmp_path) as client:
        response = client.post("/api/v1/mysql/test-connection")
        assert response.status_code == 502
        text = response.text
        assert SECRET not in text
        assert "Traceback" not in text
        assert "C:\\Users" not in text
        assert "mysql://" not in text
        error = response.json()["error"]
        assert error["code"] == "MYSQL_CONNECT_FAILED"
        assert error["message"] == (
            "无法连接 MySQL，请检查地址、账号、密码与服务状态"
        )


def test_logs_hide_credentials(tmp_path: Path, monkeypatch, caplog) -> None:
    _patch_broken_connector(monkeypatch)
    with caplog.at_level(logging.DEBUG):
        with _app(tmp_path) as client:
            client.post("/api/v1/mysql/test-connection")
    assert SECRET not in caplog.text


def test_preview_limit_clamped(tmp_path: Path, monkeypatch) -> None:
    from tests.fixtures.fake_mysql import FakeServer

    server = FakeServer()
    server.tables[("sales", "t1")] = [(i,) for i in range(100)]
    server.columns[("sales", "t1")] = ["n"]
    monkeypatch.setattr(
        "datapilot.infrastructure.datasources.mysql_source._default_connector",
        server.connector,
    )
    with _app(tmp_path) as client:
        response = client.get(
            "/api/v1/mysql/preview",
            params={"database": "sales", "table": "t1", "limit": 100},
        )
        assert response.status_code == 200
        # BR-102：预览上限 20 行，limit 参数被钳制
        assert response.json()["row_count"] <= 20


def test_get_on_import_endpoint_not_allowed(tmp_path: Path) -> None:
    with _app(tmp_path) as client:
        assert client.get("/api/v1/mysql/import").status_code == 405
