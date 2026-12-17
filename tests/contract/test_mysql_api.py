"""FR-067 MySQL 导入 API 契约测试（TC-MY-08）。

固化 4 个接口的请求/响应结构；断言任何响应不含密码/连接串（BR-103）。
离线确定性测试（假驱动），零真实 MySQL。
"""

from __future__ import annotations

from tests.conftest import make_test_client

from pathlib import Path

from fastapi.testclient import TestClient

from datapilot.app import create_app
from datapilot.config import Settings
from tests.fixtures.fake_mysql import TEST_PASSWORD, FakeServer, make_source  # noqa: F401

SECRET = "contract-secret-9"


def _configured_app(tmp_path: Path, server: FakeServer) -> TestClient:
    settings = Settings(
        workspace_root=tmp_path,
        mysql_host="127.0.0.1",
        mysql_user="dp_ro",
        mysql_password=SECRET,
        mysql_database="sales",
    )
    client = make_test_client(settings)
    client.__enter__()
    client.app.state.mysql_fake_server = server  # 仅测试标记
    return client


def _patch_connector(monkeypatch, server: FakeServer) -> None:
    monkeypatch.setattr(
        "datapilot.infrastructure.datasources.mysql_source._default_connector",
        server.connector,
    )


def test_test_connection_contract(tmp_path: Path, monkeypatch) -> None:
    server = FakeServer()
    _patch_connector(monkeypatch, server)
    with _configured_app(tmp_path, server) as client:
        response = client.post("/api/v1/mysql/test-connection")
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["ok"] is True
        assert body["configured"] is True
        assert SECRET not in response.text
        assert "password" not in response.text.lower()
        assert "dsn" not in response.text.lower()


def test_tables_and_preview_contract(tmp_path: Path, monkeypatch) -> None:
    server = FakeServer()
    server.schema_rows = [("t1", 100, 3)]
    server.tables[("sales", "t1")] = [("A001", "10.5", "2026-01-02")]
    server.columns[("sales", "t1")] = ["order_id", "amount", "when"]
    _patch_connector(monkeypatch, server)

    with _configured_app(tmp_path, server) as client:
        tables = client.get("/api/v1/mysql/tables")
        assert tables.status_code == 200, tables.text
        payload = tables.json()
        assert payload["database"] == "sales"
        assert payload["tables"] == [
            {"table_name": "t1", "estimated_rows": 100, "column_count": 3}
        ]

        preview = client.get(
            "/api/v1/mysql/preview",
            params={"database": "sales", "table": "t1"},
        )
        assert preview.status_code == 200, preview.text
        body = preview.json()
        assert body["columns"] == ["order_id", "amount", "when"]
        assert body["rows"] == [["A001", "10.5", "2026-01-02"]]
        assert body["table"] == "t1"
        assert SECRET not in preview.text


def test_import_contract_shape(tmp_path: Path, monkeypatch) -> None:
    server = FakeServer()
    server.tables[("sales", "t1")] = [("A001",), ("A002",)]
    server.columns[("sales", "t1")] = ["order_id"]
    _patch_connector(monkeypatch, server)

    with _configured_app(tmp_path, server) as client:
        response = client.post(
            "/api/v1/mysql/import",
            json={"database": "sales", "table": "t1", "name": "MySQL 订单"},
        )
        assert response.status_code == 201, response.text
        body = response.json()
        assert body["name"] == "MySQL 订单"
        assert body["status"] == "ready"
        assert body["row_count"] == 2
        assert body["column_count"] == 1
        assert body["data_version"] == 1
        assert SECRET not in response.text
        assert "password" not in response.text.lower()
        # BR-109：来源登记口径 mysql:<库>.<表>（在数据集详情中核对）
        detail = client.get(f"/api/v1/datasets/{body['dataset_id']}")
        assert (
            detail.json()["source_file"]["original_name"] == "mysql:sales.t1.csv"
        )
        assert SECRET not in detail.text


def test_import_rejects_unknown_fields(tmp_path: Path, monkeypatch) -> None:
    server = FakeServer()
    _patch_connector(monkeypatch, server)
    with _configured_app(tmp_path, server) as client:
        response = client.post(
            "/api/v1/mysql/import",
            json={"database": "sales", "table": "t1", "evil": 1},
        )
        assert response.status_code == 422
