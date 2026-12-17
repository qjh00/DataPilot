"""DP-029 集成契约测试：字段类型元数据链路 + FIX-01 字段清单接线。

守护对象（12-increment-prd-v0.3-field-type.md §3.2 / §5）：
- FIX-01：GET /api/v1/datasets/{id} 必须返回 fields 数组（前端「字段与质量」页签
  与 MetricsView 字段下拉都依赖它，此前接线缺失导致两处 UI 从未工作）。
- effective_type 全链路接管：默认 = inferred_type、type_source='inferred'；
  预览列类型、指标校验均以 effective_type 为准。
"""

from __future__ import annotations

from tests.conftest import make_test_client

from pathlib import Path

from fastapi.testclient import TestClient

from datapilot.app import create_app
from datapilot.config import Settings


def _app(tmp_path: Path):
    return make_test_client(Settings(workspace_root=tmp_path))


def _upload_and_confirm(client: TestClient, fixture_dir: Path, name: str = "测试数据集"):
    source = fixture_dir / "clean_small.csv"
    response = client.post(
        "/api/v1/uploads",
        files={"file": (source.name, source.read_bytes(), "text/csv")},
    )
    assert response.status_code == 201, response.text
    upload_id = response.json()["upload_id"]
    confirmed = client.post(
        f"/api/v1/uploads/{upload_id}/confirm", json={"name": name}
    )
    assert confirmed.status_code == 201, confirmed.text
    return confirmed.json()["dataset_id"]


def test_dataset_detail_exposes_fields_contract(tmp_path: Path, built_fixtures) -> None:
    """FIX-01：详情接口必须返回字段清单，键齐全、长度 = 列数。"""
    fixture_dir, _ = built_fixtures
    with _app(tmp_path) as client:
        dataset_id = _upload_and_confirm(client, fixture_dir)

        detail = client.get(f"/api/v1/datasets/{dataset_id}")
        assert detail.status_code == 200
        body = detail.json()

        fields = body["fields"]
        assert len(fields) == body["column_count"] == 8
        required_keys = {
            "id",
            "ordinal",
            "source_name",
            "internal_name",
            "inferred_type",
            "effective_type",
            "type_source",
            "type_updated_at",
            "missing_count",
            "non_null_count",
            "sample_values",
        }
        for field in fields:
            assert required_keys <= set(field.keys()), field
            # 未手动修正：生效类型 = 推断类型，来源 = inferred
            assert field["effective_type"] == field["inferred_type"]
            assert field["type_source"] == "inferred"
            assert isinstance(field["sample_values"], list)


def test_preview_column_type_follows_effective_type(
    tmp_path: Path, built_fixtures
) -> None:
    fixture_dir, _ = built_fixtures
    with _app(tmp_path) as client:
        dataset_id = _upload_and_confirm(client, fixture_dir)

        detail = client.get(f"/api/v1/datasets/{dataset_id}").json()
        preview = client.get(f"/api/v1/datasets/{dataset_id}/preview").json()

        by_name = {f["source_name"]: f for f in detail["fields"]}
        for column in preview["columns"]:
            assert column["type"] == by_name[column["name"]]["effective_type"]


def test_metric_validation_uses_effective_type(tmp_path: Path, built_fixtures) -> None:
    """指标校验按 effective_type 判定：数值聚合只对数值字段生效。"""
    fixture_dir, _ = built_fixtures
    with _app(tmp_path) as client:
        dataset_id = _upload_and_confirm(client, fixture_dir)
        fields = client.get(f"/api/v1/datasets/{dataset_id}").json()["fields"]

        text_field = next(f for f in fields if f["effective_type"] == "text")
        number_field = next(
            f for f in fields if f["effective_type"] in ("number", "integer", "real")
        )

        # 文本字段求和 → 422（校验读 effective_type）
        rejected = client.post(
            f"/api/v1/datasets/{dataset_id}/metrics",
            json={
                "name": "文本求和",
                "definition": {
                    "version": "v1",
                    "field_id": text_field["id"],
                    "aggregation": "sum",
                },
            },
        )
        assert rejected.status_code == 422
        assert "生效类型" in rejected.json()["detail"]

        # 数值字段求和 → 201
        accepted = client.post(
            f"/api/v1/datasets/{dataset_id}/metrics",
            json={
                "name": "金额合计",
                "definition": {
                    "version": "v1",
                    "field_id": number_field["id"],
                    "aggregation": "sum",
                },
            },
        )
        assert accepted.status_code == 201, accepted.text


def test_fields_present_for_summary_dataset(tmp_path: Path, built_fixtures) -> None:
    """任意 kind 的 ready 数据集都必须带字段清单（含汇总表）。"""
    fixture_dir, _ = built_fixtures
    with _app(tmp_path) as client:
        dataset_id = _upload_and_confirm(client, fixture_dir, name="汇总表")
        body = client.get(f"/api/v1/datasets/{dataset_id}").json()
        assert len(body["fields"]) == 8
        assert all(f["internal_name"] for f in body["fields"])
