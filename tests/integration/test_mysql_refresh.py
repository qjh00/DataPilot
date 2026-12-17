"""FR-067 从 MySQL 刷新数据集集成测试（TC-MY-07，BR-107）。

覆盖：结构一致刷新 data_version+1、结构不一致整单拒绝列差异、非就绪 409、
未知字段拒绝。离线确定性测试（假驱动），零真实 MySQL。
"""

from __future__ import annotations

from tests.conftest import make_test_client

from pathlib import Path

from fastapi.testclient import TestClient

from datapilot.app import create_app
from datapilot.config import Settings
from datapilot.infrastructure.db.connection import connect_metadata
from datapilot.repositories.metadata_repository import MetadataRepository
from tests.fixtures.fake_mysql import FakeServer


def _patch_connector(monkeypatch, server: FakeServer) -> None:
    monkeypatch.setattr(
        "datapilot.infrastructure.datasources.mysql_source._default_connector",
        server.connector,
    )


def _app(tmp_path: Path) -> TestClient:
    return make_test_client(
            Settings(
                workspace_root=tmp_path,
                mysql_host="127.0.0.1",
                mysql_user="dp_ro",
                mysql_password="pw",
                mysql_database="sales",
            )
        )


def _import(client: TestClient, server: FakeServer) -> str:
    server.tables[("sales", "orders")] = [("A001", "10"), ("A002", "20")]
    server.columns[("sales", "orders")] = ["order_id", "amount"]
    response = client.post(
        "/api/v1/mysql/import",
        json={"database": "sales", "table": "orders", "name": "订单"},
    )
    assert response.status_code == 201, response.text
    return response.json()["dataset_id"]


def test_refresh_updates_data_and_version(tmp_path: Path, monkeypatch) -> None:
    server = FakeServer()
    _patch_connector(monkeypatch, server)
    with _app(tmp_path) as client:
        dataset_id = _import(client, server)

        server.tables[("sales", "orders")] = [("B001", "99")]
        response = client.post(
            f"/api/v1/datasets/{dataset_id}/mysql-refresh",
            json={"database": "sales", "table": "orders"},
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["data_version"] == 2
        assert body["row_count"] == 1

        preview = client.get(f"/api/v1/datasets/{dataset_id}/preview")
        rows = preview.json()["rows"]
        assert rows[0]["order_id"] == "B001"
        assert rows[0]["amount"] == "99"


def test_refresh_schema_mismatch_rejected(tmp_path: Path, monkeypatch) -> None:
    server = FakeServer()
    _patch_connector(monkeypatch, server)
    with _app(tmp_path) as client:
        dataset_id = _import(client, server)

        server.tables[("sales", "orders")] = [("B001", "99", "extra")]
        server.columns[("sales", "orders")] = ["order_id", "amount", "note"]
        response = client.post(
            f"/api/v1/datasets/{dataset_id}/mysql-refresh",
            json={"database": "sales", "table": "orders"},
        )
        assert response.status_code == 422, response.text
        error = response.json()["error"]
        assert error["code"] == "MYSQL_SCHEMA_MISMATCH"
        assert error["details"]["expected_columns"] == ["order_id", "amount"]
        assert error["details"]["actual_columns"] == ["order_id", "amount", "note"]

        # 数据未变化（BR-107 整单拒绝）
        detail = client.get(f"/api/v1/datasets/{dataset_id}")
        assert detail.json()["data_version"] == 1


def test_refresh_rejects_column_order_change(tmp_path: Path, monkeypatch) -> None:
    server = FakeServer()
    _patch_connector(monkeypatch, server)
    with _app(tmp_path) as client:
        dataset_id = _import(client, server)

        server.tables[("sales", "orders")] = [("10", "A001")]
        server.columns[("sales", "orders")] = ["amount", "order_id"]
        response = client.post(
            f"/api/v1/datasets/{dataset_id}/mysql-refresh",
            json={"database": "sales", "table": "orders"},
        )
        assert response.status_code == 422
        assert response.json()["error"]["code"] == "MYSQL_SCHEMA_MISMATCH"


def test_refresh_not_ready_returns_409(tmp_path: Path, monkeypatch) -> None:
    server = FakeServer()
    _patch_connector(monkeypatch, server)
    with _app(tmp_path) as client:
        dataset_id = _import(client, server)
        connection = connect_metadata(tmp_path / "data" / "metadata.db")
        try:
            MetadataRepository(connection).mark_dataset_loading(dataset_id)
        finally:
            connection.close()

        response = client.post(
            f"/api/v1/datasets/{dataset_id}/mysql-refresh",
            json={"database": "sales", "table": "orders"},
        )
        assert response.status_code == 409
        assert response.json()["error"]["code"] == "DATASET_NOT_READY"


def test_refresh_unknown_dataset_404(tmp_path: Path, monkeypatch) -> None:
    server = FakeServer()
    _patch_connector(monkeypatch, server)
    with _app(tmp_path) as client:
        response = client.post(
            "/api/v1/datasets/no-such-id/mysql-refresh",
            json={"database": "sales", "table": "orders"},
        )
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "DATASET_NOT_FOUND"


def test_refresh_request_unknown_field_rejected(tmp_path: Path, monkeypatch) -> None:
    server = FakeServer()
    _patch_connector(monkeypatch, server)
    with _app(tmp_path) as client:
        dataset_id = _import(client, server)
        response = client.post(
            f"/api/v1/datasets/{dataset_id}/mysql-refresh",
            json={"database": "sales", "table": "orders", "evil": 1},
        )
        assert response.status_code == 422
