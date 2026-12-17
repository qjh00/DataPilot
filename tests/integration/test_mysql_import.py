"""FR-067 MySQL 导入编排集成测试（TC-MY-05/06/09）。

覆盖：快照→create_upload→数据集全链路、失败回滚无残留、未配置降级不影响文件导入。
离线确定性测试（假驱动），零真实 MySQL。
"""

from __future__ import annotations

from tests.conftest import make_test_client

from datetime import datetime
from decimal import Decimal
from pathlib import Path

from fastapi.testclient import TestClient

from datapilot.app import create_app
from datapilot.config import Settings
from tests.fixtures.fake_mysql import FakeConnection, FakeCursor, FakeServer


def _app(tmp_path: Path, **settings_kwargs) -> TestClient:
    # _env_file=None：隔离开发者本地 .env（测试配置自包含，2026-12-10 回归修复）
    return make_test_client(Settings(workspace_root=tmp_path, _env_file=None, **settings_kwargs))


def _patch_connector(monkeypatch, server: FakeServer) -> None:
    monkeypatch.setattr(
        "datapilot.infrastructure.datasources.mysql_source._default_connector",
        server.connector,
    )


def _configured(tmp_path: Path) -> dict:
    return {
        "mysql_host": "127.0.0.1",
        "mysql_user": "dp_ro",
        "mysql_password": "pw",
        "mysql_database": "sales",
    }


class FlakyCursor(FakeCursor):
    """读到第二批即抛错（模拟网络中断），用于回滚验证。"""

    def __init__(self, server: FakeServer) -> None:
        super().__init__(server)
        self._calls = 0

    def fetchmany(self, size):
        self._calls += 1
        if self._calls > 1:
            raise RuntimeError("connection reset by peer")
        return super().fetchmany(size)


class FlakyConnection(FakeConnection):
    def cursor(self):
        return FlakyCursor(self._server)


def test_import_end_to_end_with_value_fidelity(tmp_path: Path, monkeypatch) -> None:
    server = FakeServer()
    server.tables[("sales", "orders")] = [
        ("A001", Decimal("12.34"), datetime(2026, 1, 2, 3, 4, 5), None),
        ("A002", Decimal("0.5"), None, '含,逗号和"引号"'),
    ]
    server.columns[("sales", "orders")] = ["order_id", "amount", "when", "note"]
    _patch_connector(monkeypatch, server)

    with _app(tmp_path, **_configured(tmp_path)) as client:
        response = client.post(
            "/api/v1/mysql/import",
            json={"database": "sales", "table": "orders", "name": "订单"},
        )
        assert response.status_code == 201, response.text
        body = response.json()
        assert body["row_count"] == 2
        assert body["column_count"] == 4
        dataset_id = body["dataset_id"]

        preview = client.get(f"/api/v1/datasets/{dataset_id}/preview")
        assert preview.status_code == 200
        rows = preview.json()["rows"]
        # 保真口径独立手写（TC-MY-10 对照精神）
        assert rows[0]["amount"] == "12.34"
        assert rows[0]["when"] == "2026-01-02 03:04:05"
        assert rows[0]["note"] in ("", None)
        assert rows[1]["note"] == '含,逗号和"引号"'


def test_import_row_limit_rejected_and_no_dataset(tmp_path: Path, monkeypatch) -> None:
    server = FakeServer()
    server.tables[("sales", "big")] = [(i,) for i in range(10)]
    server.columns[("sales", "big")] = ["n"]
    _patch_connector(monkeypatch, server)

    with _app(tmp_path, max_rows=5, **_configured(tmp_path)) as client:
        response = client.post(
            "/api/v1/mysql/import",
            json={"database": "sales", "table": "big"},
        )
        assert response.status_code == 422, response.text
        assert response.json()["error"]["code"] == "MYSQL_ROW_LIMIT"
        listing = client.get("/api/v1/datasets")
        assert listing.json()["datasets"] == []


def test_import_midread_failure_rolls_back(tmp_path: Path, monkeypatch) -> None:
    server = FakeServer()
    server.tables[("sales", "t1")] = [(i,) for i in range(20)]
    server.columns[("sales", "t1")] = ["n"]

    def flaky_connector(**kwargs):
        return FlakyConnection(server)

    monkeypatch.setattr(
        "datapilot.infrastructure.datasources.mysql_source._default_connector",
        flaky_connector,
    )

    with _app(tmp_path, **_configured(tmp_path)) as client:
        response = client.post(
            "/api/v1/mysql/import",
            json={"database": "sales", "table": "t1", "name": "中断"},
        )
        assert response.status_code == 502, response.text
        assert response.json()["error"]["code"] == "MYSQL_QUERY_FAILED"
        assert "password" not in response.text.lower()
        listing = client.get("/api/v1/datasets")
        assert listing.json()["datasets"] == []


def test_unconfigured_mysql_degrades_gracefully(tmp_path: Path, monkeypatch) -> None:
    # TC-MY-09：未配置 MySQL → 明确提示；文件导入链路不受影响
    with _app(tmp_path) as client:
        response = client.post(
            "/api/v1/mysql/import",
            json={"database": "sales", "table": "t1"},
        )
        assert response.status_code == 400, response.text
        assert response.json()["error"]["code"] == "MYSQL_NOT_CONFIGURED"

        csv_bytes = "a,b\n1,2\n".encode("utf-8")
        upload = client.post(
            "/api/v1/uploads",
            files={"file": ("ok.csv", csv_bytes, "text/csv")},
        )
        assert upload.status_code == 201, upload.text


def test_invalid_identifier_rejected(tmp_path: Path, monkeypatch) -> None:
    server = FakeServer()
    _patch_connector(monkeypatch, server)
    with _app(tmp_path, **_configured(tmp_path)) as client:
        response = client.post(
            "/api/v1/mysql/import",
            json={"database": "sales", "table": "t1`; DROP TABLE x; --"},
        )
        assert response.status_code == 400
        assert response.json()["error"]["code"] == "MYSQL_INVALID_IDENTIFIER"
        assert server.executed == []
