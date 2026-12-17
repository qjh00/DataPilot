"""DP-012 集成测试：指标 CRUD API + semantic_service + orchestrator 加载。

遵循现有集成测试模式：tmp_path + _app() + built_fixtures。
"""

from __future__ import annotations

from tests.conftest import make_test_client

from pathlib import Path

from fastapi.testclient import TestClient

from datapilot.app import create_app
from datapilot.config import Settings
from datapilot.infrastructure.db.connection import connect_metadata
from datapilot.repositories.metadata_repository import MetadataRepository
from datapilot.services.semantic_service import load_metrics_for_dataset


def _app(tmp_path: Path) -> TestClient:
    return make_test_client(Settings(workspace_root=tmp_path))


def _prepare_ready_dataset(client: TestClient) -> dict:
    """上传 CSV → confirm → 用 MetadataRepository 查字段列表 → 返回 dataset + fields。"""
    csv_content = (
        "order_id,channel,amount,order_date,status\n"
        "1,JD,100.00,2026-11-01,completed\n"
        "2,TM,200.50,2026-11-02,completed\n"
        "3,JD,50.00,2026-11-03,pending\n"
        "4,DY,300.00,2026-11-04,completed\n"
        "5,JD,150.25,2026-11-05,completed\n"
        "6,TM,175.00,2026-11-06,completed\n"
        "7,DY,225.75,2026-11-07,completed\n"
        "8,JD,80.00,2026-11-08,pending\n"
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

    # 用 MetadataRepository 查字段（GET /datasets/{id} 端点不返回 fields 详情）
    conn = client.app.state.metadata_db_path
    with connect_metadata(conn) as db_conn:
        fields = MetadataRepository(db_conn).list_dataset_fields(dataset_id)

    return {
        "dataset_id": dataset_id,
        "fields": [
            {
                "id": f.id,
                "source_name": f.source_name,
                "effective_type": f.effective_type,
            }
            for f in fields
        ],
    }


# ---------------------------------------------------------------------------
# 指标 CRUD API
# ---------------------------------------------------------------------------


def test_create_list_update_delete(tmp_path: Path) -> None:
    with _app(tmp_path) as client:
        ds = _prepare_ready_dataset(client)
        dataset_id = ds["dataset_id"]
        fid = ds["fields"][0]["id"]

        # 1. 空列表
        r = client.get(f"/api/v1/datasets/{dataset_id}/metrics")
        assert r.status_code == 200, r.text
        assert r.json() == []

        # 2. 创建
        r = client.post(
            f"/api/v1/datasets/{dataset_id}/metrics",
            json={
                "name": "销售金额",
                "description": "有效订单商品金额总和",
                "definition": {
                    "version": "v1",
                    "field_id": fid,
                    "aggregation": "sum",
                },
                "time_field_id": None,
            },
        )
        assert r.status_code == 201, r.text
        metric = r.json()
        metric_id = metric["metric_id"]
        assert metric["name"] == "销售金额"
        assert metric["definition"]["aggregation"] == "sum"

        # 3. 列表可见
        r = client.get(f"/api/v1/datasets/{dataset_id}/metrics")
        assert r.status_code == 200
        assert len(r.json()) == 1
        assert r.json()[0]["metric_id"] == metric_id

        # 4. 详情
        r = client.get(f"/api/v1/metrics/{metric_id}")
        assert r.status_code == 200
        assert r.json()["name"] == "销售金额"

        # 5. 更新描述
        r = client.put(
            f"/api/v1/metrics/{metric_id}",
            json={
                "name": "销售金额（已更新）",
                "description": "新说明",
                "definition": metric["definition"],
            },
        )
        assert r.status_code == 200, r.text
        assert r.json()["name"] == "销售金额（已更新）"
        assert r.json()["description"] == "新说明"

        # 6. 删除
        r = client.delete(f"/api/v1/metrics/{metric_id}")
        assert r.status_code == 204

        # 7. 列表为空
        r = client.get(f"/api/v1/datasets/{dataset_id}/metrics")
        assert r.status_code == 200
        assert r.json() == []


def test_create_duplicate_name_rejected(tmp_path: Path) -> None:
    with _app(tmp_path) as client:
        ds = _prepare_ready_dataset(client)
        dataset_id = ds["dataset_id"]
        fid = ds["fields"][0]["id"]

        r = client.post(
            f"/api/v1/datasets/{dataset_id}/metrics",
            json={
                "name": "A",
                "definition": {"version": "v1", "field_id": fid, "aggregation": "sum"},
            },
        )
        assert r.status_code == 201

        r = client.post(
            f"/api/v1/datasets/{dataset_id}/metrics",
            json={
                "name": "A",
                "definition": {"version": "v1", "field_id": fid, "aggregation": "sum"},
            },
        )
        assert r.status_code == 422, r.text


def test_create_unknown_field_rejected(tmp_path: Path) -> None:
    with _app(tmp_path) as client:
        ds = _prepare_ready_dataset(client)
        dataset_id = ds["dataset_id"]

        r = client.post(
            f"/api/v1/datasets/{dataset_id}/metrics",
            json={
                "name": "X",
                "definition": {
                    "version": "v1",
                    "field_id": "bad",
                    "aggregation": "sum",
                },
            },
        )
        assert r.status_code == 422, r.text


def test_create_text_sum_rejected(tmp_path: Path) -> None:
    """对文本字段求 sum 应被后端拒绝。"""
    with _app(tmp_path) as client:
        ds = _prepare_ready_dataset(client)
        dataset_id = ds["dataset_id"]
        text_field_id = None
        for f in ds["fields"]:
            if f["source_name"] == "channel":
                text_field_id = f["id"]
                break
        assert text_field_id is not None

        r = client.post(
            f"/api/v1/datasets/{dataset_id}/metrics",
            json={
                "name": "X",
                "definition": {
                    "version": "v1",
                    "field_id": text_field_id,
                    "aggregation": "sum",
                },
            },
        )
        assert r.status_code == 422, r.text


def test_unknown_dataset_404(tmp_path: Path) -> None:
    with _app(tmp_path) as client:
        r = client.get("/api/v1/datasets/not_exist/metrics")
        assert r.status_code == 404


def test_unknown_metric_404(tmp_path: Path) -> None:
    with _app(tmp_path) as client:
        r = client.get("/api/v1/metrics/not_exist")
        assert r.status_code == 404
        r = client.put("/api/v1/metrics/not_exist", json={"name": "X"})
        assert r.status_code == 404
        r = client.delete("/api/v1/metrics/not_exist")
        assert r.status_code == 404


# ---------------------------------------------------------------------------
# semantic_service 加载验证
# ---------------------------------------------------------------------------


def test_semantic_service_loads_metrics(tmp_path: Path) -> None:
    with _app(tmp_path) as client:
        ds = _prepare_ready_dataset(client)
        dataset_id = ds["dataset_id"]
        amount_field_id = None
        for f in ds["fields"]:
            if f["source_name"] == "amount":
                amount_field_id = f["id"]
                break
        assert amount_field_id is not None

        r = client.post(
            f"/api/v1/datasets/{dataset_id}/metrics",
            json={
                "name": "销售金额",
                "description": "",
                "definition": {
                    "version": "v1",
                    "field_id": amount_field_id,
                    "aggregation": "sum",
                },
            },
        )
        assert r.status_code == 201
        metric_id = r.json()["metric_id"]

        metrics = load_metrics_for_dataset(
            client.app.state.metadata_db_path,
            dataset_id,
        )
        assert metric_id in metrics
        assert metrics[metric_id].field_id == amount_field_id
        assert metrics[metric_id].aggregation == "sum"


def test_multiple_metrics_via_semantic_service(tmp_path: Path) -> None:
    with _app(tmp_path) as client:
        ds = _prepare_ready_dataset(client)
        dataset_id = ds["dataset_id"]
        fid = ds["fields"][0]["id"]

        for i, agg in enumerate(["sum", "count"]):
            r = client.post(
                f"/api/v1/datasets/{dataset_id}/metrics",
                json={
                    "name": f"指标{i}",
                    "definition": {
                        "version": "v1",
                        "field_id": fid,
                        "aggregation": agg,
                    },
                },
            )
            assert r.status_code == 201

        metrics = load_metrics_for_dataset(
            client.app.state.metadata_db_path,
            dataset_id,
        )
        assert len(metrics) == 2


# ---------------------------------------------------------------------------
# UI10 FR-14/17/18：同字段比值、历史兼容与 v1 说明一致性
# ---------------------------------------------------------------------------


def _field_id(ds: dict, source_name: str) -> str:
    return next(f["id"] for f in ds["fields"] if f["source_name"] == source_name)


def _v2(field_id: str, *, denominator_id: str | None = None) -> dict:
    return {
        "version": "v2",
        "kind": "ratio",
        "scale": 100,
        "numerator": {"field_id": field_id, "aggregation": "count_distinct"},
        "denominator": {
            "field_id": denominator_id or field_id,
            "aggregation": "count_distinct",
        },
    }


class TestUI10SameFieldRatioAPI:
    def test_create_same_field_returns_422_and_zero_write(self, tmp_path: Path) -> None:
        with _app(tmp_path) as client:
            ds = _prepare_ready_dataset(client)
            dataset_id = ds["dataset_id"]
            field_id = _field_id(ds, "order_id")

            response = client.post(
                f"/api/v1/datasets/{dataset_id}/metrics",
                json={"name": "同字段比值", "definition": _v2(field_id)},
            )

            assert response.status_code == 422, response.text
            assert "分子和分母不能使用同一字段" in response.json()["detail"]
            assert _list_metric_rows(client, dataset_id) == []

    def test_update_same_field_returns_422_and_zero_update(self, tmp_path: Path) -> None:
        with _app(tmp_path) as client:
            ds = _prepare_ready_dataset(client)
            dataset_id = ds["dataset_id"]
            order_id = _field_id(ds, "order_id")
            channel_id = _field_id(ds, "channel")
            created = client.post(
                f"/api/v1/datasets/{dataset_id}/metrics",
                json={
                    "name": "合法比值",
                    "description": "保持不变",
                    "definition": _v2(order_id, denominator_id=channel_id),
                },
            )
            assert created.status_code == 201, created.text
            original = created.json()

            response = client.put(
                f"/api/v1/metrics/{original['metric_id']}",
                json={"name": "不应写入", "definition": _v2(order_id)},
            )

            assert response.status_code == 422, response.text
            assert "分子和分母不能使用同一字段" in response.json()["detail"]
            unchanged = client.get(f"/api/v1/metrics/{original['metric_id']}").json()
            assert unchanged["name"] == "合法比值"
            assert unchanged["description"] == "保持不变"
            assert unchanged["definition"] == original["definition"]

    def test_distinct_fields_create_and_update_remain_legal(self, tmp_path: Path) -> None:
        with _app(tmp_path) as client:
            ds = _prepare_ready_dataset(client)
            dataset_id = ds["dataset_id"]
            order_id = _field_id(ds, "order_id")
            channel_id = _field_id(ds, "channel")

            created = client.post(
                f"/api/v1/datasets/{dataset_id}/metrics",
                json={
                    "name": "合法比值",
                    "definition": _v2(order_id, denominator_id=channel_id),
                },
            )
            assert created.status_code == 201, created.text

            updated = client.put(
                f"/api/v1/metrics/{created.json()['metric_id']}",
                json={"name": "合法比值改名"},
            )
            assert updated.status_code == 200, updated.text
            assert updated.json()["name"] == "合法比值改名"


class TestUI10LegacySameFieldRatioReadOnly:
    def test_existing_same_field_definition_is_not_rewritten_or_blocked(self, tmp_path: Path) -> None:
        with _app(tmp_path) as client:
            ds = _prepare_ready_dataset(client)
            dataset_id = ds["dataset_id"]
            field_id = _field_id(ds, "order_id")
            definition = _v2(field_id)
            metric_id = _insert_metric_row(client, dataset_id, "历史同字段", definition)

            response = client.get(f"/api/v1/datasets/{dataset_id}/metrics")
            assert response.status_code == 200, response.text
            assert len(response.json()) == 1
            assert response.json()[0]["definition"] == definition

            semantic = load_metrics_for_dataset(client.app.state.metadata_db_path, dataset_id)
            assert metric_id in semantic

            renamed = client.put(
                f"/api/v1/metrics/{metric_id}",
                json={"name": "历史口径待确认", "description": "仅核对，不改定义"},
            )
            assert renamed.status_code == 200, renamed.text
            assert renamed.json()["definition"] == definition
            assert renamed.json()["description"] == "仅核对，不改定义"

            deleted = client.delete(f"/api/v1/metrics/{metric_id}")
            assert deleted.status_code == 204


class TestUI10V1GeneratedDescription:
    def test_create_without_description_generates_initial_definition_text(self, tmp_path: Path) -> None:
        with _app(tmp_path) as client:
            ds = _prepare_ready_dataset(client)
            dataset_id = ds["dataset_id"]
            amount_id = _field_id(ds, "amount")

            response = client.post(
                f"/api/v1/datasets/{dataset_id}/metrics",
                json={
                    "name": "销售金额",
                    "definition": {"version": "v1", "field_id": amount_id, "aggregation": "sum"},
                },
            )

            assert response.status_code == 201, response.text
            assert response.json()["description"] == "销售金额：SUM(amount)"

    def test_empty_description_also_gets_generated_initial_text(self, tmp_path: Path) -> None:
        with _app(tmp_path) as client:
            ds = _prepare_ready_dataset(client)
            dataset_id = ds["dataset_id"]
            amount_id = _field_id(ds, "amount")

            response = client.post(
                f"/api/v1/datasets/{dataset_id}/metrics",
                json={
                    "name": "销售金额",
                    "description": "   ",
                    "definition": {"version": "v1", "field_id": amount_id, "aggregation": "sum"},
                },
            )

            assert response.status_code == 201, response.text
            assert response.json()["description"] == "销售金额：SUM(amount)"

    def test_system_description_tracks_name_field_and_aggregation(self, tmp_path: Path) -> None:
        with _app(tmp_path) as client:
            ds = _prepare_ready_dataset(client)
            dataset_id = ds["dataset_id"]
            amount_id = _field_id(ds, "amount")
            channel_id = _field_id(ds, "channel")
            created = _create_v1(client, dataset_id, "销售金额", amount_id, "sum")
            metric_id = created["metric_id"]

            renamed = client.put(f"/api/v1/metrics/{metric_id}", json={"name": "订单金额合计"})
            assert renamed.status_code == 200, renamed.text
            assert renamed.json()["description"] == "订单金额合计：SUM(amount)"

            changed_field = client.put(
                f"/api/v1/metrics/{metric_id}",
                json={
                    "definition": {"version": "v1", "field_id": channel_id, "aggregation": "count"},
                },
            )
            assert changed_field.status_code == 200, changed_field.text
            assert changed_field.json()["description"] == "订单金额合计：COUNT(channel)"

            changed_agg = client.put(
                f"/api/v1/metrics/{metric_id}",
                json={
                    "definition": {"version": "v1", "field_id": amount_id, "aggregation": "avg"},
                    # 前端实时同步后的新公式原文也不能被误认为用户自定义说明。
                    "description": "订单金额合计：AVG(amount)",
                },
            )
            assert changed_agg.status_code == 200, changed_agg.text
            assert changed_agg.json()["description"] == "订单金额合计：AVG(amount)"
            assert changed_agg.json().get("description_warning") is None

    def test_empty_legacy_description_is_filled_when_definition_changes(self, tmp_path: Path) -> None:
        with _app(tmp_path) as client:
            ds = _prepare_ready_dataset(client)
            dataset_id = ds["dataset_id"]
            amount_id = _field_id(ds, "amount")
            order_id = _field_id(ds, "order_id")
            created = _create_v1(client, dataset_id, "旧指标", amount_id, "sum", description=None)
            # 模拟旧实现留下的空说明。
            _set_metric_description(client, created["metric_id"], None)

            updated = client.put(
                f"/api/v1/metrics/{created['metric_id']}",
                json={"definition": {"version": "v1", "field_id": order_id, "aggregation": "count_distinct"}},
            )

            assert updated.status_code == 200, updated.text
            assert updated.json()["description"] == "旧指标：COUNT_DISTINCT(order_id)"

    def test_custom_description_is_preserved_with_review_warning(self, tmp_path: Path) -> None:
        with _app(tmp_path) as client:
            ds = _prepare_ready_dataset(client)
            dataset_id = ds["dataset_id"]
            amount_id = _field_id(ds, "amount")
            order_id = _field_id(ds, "order_id")
            created = _create_v1(
                client, dataset_id, "自定义指标", amount_id, "sum",
                description="仅统计已完成订单的金额",
            )

            updated = client.put(
                f"/api/v1/metrics/{created['metric_id']}",
                json={
                    "name": "自定义指标新名称",
                    "definition": {"version": "v1", "field_id": order_id, "aggregation": "count"},
                },
            )

            assert updated.status_code == 200, updated.text
            assert updated.json()["description"] == "仅统计已完成订单的金额"
            assert updated.json().get("description_warning") == "指标定义已变化，请核对说明"

    def test_custom_description_name_change_also_warns(self, tmp_path: Path) -> None:
        with _app(tmp_path) as client:
            ds = _prepare_ready_dataset(client)
            dataset_id = ds["dataset_id"]
            amount_id = _field_id(ds, "amount")
            created = _create_v1(
                client, dataset_id, "自定义指标", amount_id, "sum", description="自定义说明",
            )

            updated = client.put(f"/api/v1/metrics/{created['metric_id']}", json={"name": "新名称"})

            assert updated.status_code == 200, updated.text
            assert updated.json()["description"] == "自定义说明"
            assert updated.json()["description_warning"] == "指标定义已变化，请核对说明"

    def test_unchanged_v1_definition_has_no_description_warning(self, tmp_path: Path) -> None:
        with _app(tmp_path) as client:
            ds = _prepare_ready_dataset(client)
            dataset_id = ds["dataset_id"]
            amount_id = _field_id(ds, "amount")
            created = _create_v1(
                client, dataset_id, "自定义指标", amount_id, "sum", description="自定义说明",
            )

            updated = client.put(
                f"/api/v1/metrics/{created['metric_id']}",
                json={"name": "自定义指标", "description": "自定义说明"},
            )

            assert updated.status_code == 200, updated.text
            assert updated.json()["description"] == "自定义说明"
            assert updated.json().get("description_warning") is None

    def test_explicitly_cleared_custom_description_stays_empty(self, tmp_path: Path) -> None:
        with _app(tmp_path) as client:
            ds = _prepare_ready_dataset(client)
            dataset_id = ds["dataset_id"]
            amount_id = _field_id(ds, "amount")
            order_id = _field_id(ds, "order_id")
            created = _create_v1(
                client, dataset_id, "自定义指标", amount_id, "sum", description="自定义说明",
            )

            updated = client.put(
                f"/api/v1/metrics/{created['metric_id']}",
                json={
                    "description": None,
                    "definition": {"version": "v1", "field_id": order_id, "aggregation": "count"},
                },
            )

            assert updated.status_code == 200, updated.text
            assert updated.json()["description"] == ""
            assert updated.json().get("description_warning") is None


def _list_metric_rows(client: TestClient, dataset_id: str) -> list[dict]:
    response = client.get(f"/api/v1/datasets/{dataset_id}/metrics")
    assert response.status_code == 200, response.text
    return response.json()


def _create_v1(
    client: TestClient, dataset_id: str, name: str, field_id: str, aggregation: str,
    *, description: str | None = None,
) -> dict:
    body = {
        "name": name,
        "definition": {"version": "v1", "field_id": field_id, "aggregation": aggregation},
    }
    if description is not None:
        body["description"] = description
    response = client.post(f"/api/v1/datasets/{dataset_id}/metrics", json=body)
    assert response.status_code == 201, response.text
    return response.json()


def _insert_metric_row(
    client: TestClient, dataset_id: str, name: str, definition: dict,
) -> str:
    import json
    import uuid

    from datapilot.infrastructure.db.connection import connect_metadata, transaction

    metric_id = uuid.uuid4().hex
    now = "2026-12-16T00:00:00+00:00"
    definition_json = json.dumps(definition, separators=(",", ":"), ensure_ascii=False)
    with connect_metadata(client.app.state.metadata_db_path) as conn:
        with transaction(conn):
            conn.execute(
                """
                INSERT INTO metrics
                    (id, dataset_id, name, description, definition_json, aggregation,
                     time_field_id, status, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, NULL, 'active', ?, ?)
                """,
                (
                    metric_id, dataset_id, name, "历史说明", definition_json,
                    definition["numerator"]["aggregation"], now, now,
                ),
            )
    return metric_id


def _set_metric_description(client: TestClient, metric_id: str, description: str | None) -> None:
    from datapilot.infrastructure.db.connection import connect_metadata, transaction

    with connect_metadata(client.app.state.metadata_db_path) as conn:
        with transaction(conn):
            conn.execute("UPDATE metrics SET description = ? WHERE id = ?", (description, metric_id))
