"""DP-071 契约测试：指标变更历史查询 API（FR-014）。

- GET /api/v1/metrics/{metric_id}/revisions          → 版本列表（新版本在前，平铺字段）
- GET /api/v1/metrics/{metric_id}/revisions/{revision} → 版本快照详情
TDD 先红后绿：接口尚未实现，先固定契约期望。
"""

from __future__ import annotations

from tests.conftest import make_test_client

from pathlib import Path

from fastapi.testclient import TestClient

from datapilot.app import create_app
from datapilot.config import Settings
from datapilot.infrastructure.db.connection import connect_metadata
from datapilot.repositories.metadata_repository import MetadataRepository


def _app(tmp_path: Path, **settings_kwargs) -> TestClient:
    return make_test_client(Settings(workspace_root=tmp_path, **settings_kwargs))


def _prepare_ready_dataset(client: TestClient) -> tuple[str, str]:
    csv_content = (
        "order_id,channel,amount\n1,JD,100.00\n2,TM,200.50\n3,JD,50.00\n"
    ).encode("utf-8")
    r = client.post(
        "/api/v1/uploads",
        files={"file": ("test.csv", csv_content, "text/csv")},
    )
    assert r.status_code == 201, r.text
    upload_id = r.json()["upload_id"]
    r = client.post(f"/api/v1/uploads/{upload_id}/confirm", json={"name": "test"})
    assert r.status_code in (200, 201), r.text
    dataset_id = r.json()["dataset_id"]
    with connect_metadata(client.app.state.metadata_db_path) as db_conn:
        fields = MetadataRepository(db_conn).list_dataset_fields(dataset_id)
    return dataset_id, fields[0].id


def _create_metric(client: TestClient, dataset_id: str, fid: str):
    r = client.post(
        f"/api/v1/datasets/{dataset_id}/metrics",
        json={
            "name": "销售金额",
            "description": "金额总和",
            "definition": {"version": "v1", "field_id": fid, "aggregation": "sum"},
            "time_field_id": None,
        },
    )
    assert r.status_code == 201, r.text
    return r.json()


def test_list_revisions_contract(tmp_path: Path) -> None:
    with _app(tmp_path) as client:
        dataset_id, fid = _prepare_ready_dataset(client)
        metric = _create_metric(client, dataset_id, fid)
        metric_id = metric["metric_id"]
        client.put(
            f"/api/v1/metrics/{metric_id}",
            json={"name": "销售金额 v2", "definition": metric["definition"]},
        )

        r = client.get(f"/api/v1/metrics/{metric_id}/revisions")
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["metric_id"] == metric_id
        assert body["total"] == 2
        items = body["items"]
        assert [i["revision"] for i in items] == [2, 1]  # 新版本在前
        for item in items:
            assert set(item.keys()) == {
                "revision",
                "change_type",
                "change_summary",
                "operator",
                "effective_at",
                "created_at",
            }
        assert items[0]["change_type"] == "updated"
        assert items[0]["change_summary"] == "修改：名称"
        assert items[0]["operator"] == "本地用户"
        assert items[1]["change_type"] == "created"


def test_get_revision_detail_contract(tmp_path: Path) -> None:
    with _app(tmp_path) as client:
        dataset_id, fid = _prepare_ready_dataset(client)
        metric = _create_metric(client, dataset_id, fid)
        metric_id = metric["metric_id"]

        r = client.get(f"/api/v1/metrics/{metric_id}/revisions/1")
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["metric_id"] == metric_id
        assert body["revision"] == 1
        assert body["change_type"] == "created"
        snapshot = body["snapshot"]
        assert snapshot["name"] == "销售金额"
        assert snapshot["definition"] == {
            "version": "v1",
            "field_id": fid,
            "aggregation": "sum",
        }
        assert snapshot["status"] == "active"


def test_revision_not_found_returns_404(tmp_path: Path) -> None:
    with _app(tmp_path) as client:
        dataset_id, fid = _prepare_ready_dataset(client)
        metric = _create_metric(client, dataset_id, fid)
        metric_id = metric["metric_id"]

        r = client.get(f"/api/v1/metrics/{metric_id}/revisions/99")
        assert r.status_code == 404, r.text


def test_unknown_metric_history_returns_404(tmp_path: Path) -> None:
    """EX-059：无任何历史的指标 → 404，不返回空列表掩盖问题。"""
    with _app(tmp_path) as client:
        r = client.get("/api/v1/metrics/no-such-metric/revisions")
        assert r.status_code == 404, r.text


def test_deleted_metric_history_still_queryable(tmp_path: Path) -> None:
    """Q6=A：删除指标后历史保留、仍可查询。"""
    with _app(tmp_path) as client:
        dataset_id, fid = _prepare_ready_dataset(client)
        metric = _create_metric(client, dataset_id, fid)
        metric_id = metric["metric_id"]
        r = client.delete(f"/api/v1/metrics/{metric_id}")
        assert r.status_code == 204, r.text

        r = client.get(f"/api/v1/metrics/{metric_id}/revisions")
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["total"] == 2
        assert body["items"][0]["change_type"] == "deleted"

        r = client.get(f"/api/v1/metrics/{metric_id}/revisions/2")
        assert r.status_code == 200, r.text
        assert r.json()["snapshot"]["name"] == "销售金额"
