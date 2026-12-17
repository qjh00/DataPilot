"""DP-035 集成测试：预置指标模板应用（FR-013）API 端到端。

覆盖 13-increment-prd-v0.4-metric-templates.md §3.1 GWT 与 §5 测试设计：
- 正常：模板目录、5 模板应用、formula_text、指标可被 metric measure 查询使用
- 边界：自定义名称/时间字段、生成指标走既有编辑/删除链路、v2 响应形态
- 异常：EX-024 缺角色/类型不符、EX-025 重名、EX-027 字典/非 ready、EX-028 未知键
- 安全：注入样式字段/名称拒绝、失败零创建

全部走真实上传与真实 SQLite 读写，无模型调用。
"""

from __future__ import annotations

from tests.conftest import make_test_client

import sqlite3
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from datapilot.app import create_app
from datapilot.config import Settings

# 订单编号=文本，实付金额/数量/退货数量=数值，交易日期=日期
CSV_TEXT = (
    "订单编号,实付金额(元),数量,退货数量,交易日期\n"
    "A001,318.40,2,1,2026-12-01\n"
    "A002,100.00,1,0,2026-12-02\n"
    "A002,50.00,3,0,2026-12-03\n"
    "A003,200.00,1,1,2026-12-04\n"
)


def _app(tmp_path: Path) -> TestClient:
    return make_test_client(Settings(workspace_root=tmp_path))


def _upload(client: TestClient, csv_text: str = CSV_TEXT) -> str:
    response = client.post(
        "/api/v1/uploads",
        files={"file": ("orders.csv", csv_text.encode("utf-8"), "text/csv")},
    )
    assert response.status_code == 201, response.text
    confirmed = client.post(
        f"/api/v1/uploads/{response.json()['upload_id']}/confirm",
        json={"name": "订单数据"},
    )
    assert confirmed.status_code == 201, confirmed.text
    return confirmed.json()["dataset_id"]


def _detail(client: TestClient, dataset_id: str) -> dict[str, Any]:
    response = client.get(f"/api/v1/datasets/{dataset_id}")
    assert response.status_code == 200
    return response.json()


def _field_id(detail: dict[str, Any], source_name: str) -> str:
    for f in detail["fields"]:
        if f["source_name"] == source_name:
            return f["id"]
    raise AssertionError(f"字段不存在: {source_name}")


def _apply(
    client: TestClient,
    dataset_id: str,
    template_id: str,
    field_mapping: dict[str, str],
    **extra: Any,
) -> Any:
    return client.post(
        f"/api/v1/datasets/{dataset_id}/metrics/from-template",
        json={"template_id": template_id, "field_mapping": field_mapping, **extra},
    )


def _list_metrics(client: TestClient, dataset_id: str) -> list[dict[str, Any]]:
    response = client.get(f"/api/v1/datasets/{dataset_id}/metrics")
    assert response.status_code == 200
    return response.json()


def _set_dataset_column(client: TestClient, dataset_id: str, column: str, value: str) -> None:
    """直接改元数据库数据集行（模拟字典数据集 / 非 ready 状态）。"""
    db_path = client.app.state.metadata_db_path
    conn = sqlite3.connect(db_path)
    try:
        conn.execute(f"UPDATE datasets SET {column} = ? WHERE id = ?", (value, dataset_id))
        conn.commit()
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# GET /metric-templates：模板目录
# ---------------------------------------------------------------------------

class TestTemplateCatalog:
    def test_catalog_shape(self, tmp_path: Path) -> None:
        with _app(tmp_path) as client:
            response = client.get("/api/v1/metric-templates")
            assert response.status_code == 200, response.text
            templates = response.json()
            assert [t["template_id"] for t in templates] == [
                "T-01", "T-02", "T-03", "conversion_rate", "T-05",
            ]
            for t in templates:
                assert set(t.keys()) >= {
                    "template_id", "name", "description",
                    "kind", "scale", "roles",
                }
                for role in t["roles"]:
                    assert set(role.keys()) >= {
                        "role_id", "label", "expected_type",
                        "required", "suggest_keywords", "default_aggregation",
                    }

    def test_ratio_scale_values(self, tmp_path: Path) -> None:
        with _app(tmp_path) as client:
            templates = client.get("/api/v1/metric-templates").json()
            by_id = {t["template_id"]: t for t in templates}
            assert by_id["T-03"]["scale"] == 1
            assert by_id["conversion_rate"]["scale"] == 100
            assert by_id["T-05"]["scale"] == 100

    def test_ui10_count_ratio_copy_keeps_stable_id_and_formula(self, tmp_path: Path) -> None:
        with _app(tmp_path) as client:
            templates = client.get("/api/v1/metric-templates").json()
            t04 = next(t for t in templates if t["template_id"] == "conversion_rate")
            assert t04["name"] == "计数比值（同一筛选范围）"
            assert "分子、分母在同一时间与过滤条件下分别计数" in t04["description"]
            assert "不是带独立转化条件的转化率" in t04["description"]
            assert [r["default_aggregation"] for r in t04["roles"]] == [
                "count_distinct", "count_distinct",
            ]


# ---------------------------------------------------------------------------
# 正常：模板应用
# ---------------------------------------------------------------------------

class TestApplyTemplates:
    def test_apply_sales_template(self, tmp_path: Path) -> None:
        with _app(tmp_path) as client:
            dataset_id = _upload(client)
            detail = _detail(client, dataset_id)
            response = _apply(client, dataset_id, "T-01", {
                "amount": _field_id(detail, "实付金额(元)"),
            })
            assert response.status_code == 201, response.text
            body = response.json()
            assert body["template_id"] == "T-01"
            assert body["formula_text"] == "SUM(实付金额(元))"
            metric = body["metric"]
            assert metric["name"] == "销售额"
            assert metric["definition"]["version"] == "v1"
            assert metric["definition"]["aggregation"] == "sum"
            assert "来自模板 T-01" in metric["description"]
            assert "SUM(实付金额(元))" in metric["description"]

    def test_apply_with_custom_name_and_time_field(self, tmp_path: Path) -> None:
        with _app(tmp_path) as client:
            dataset_id = _upload(client)
            detail = _detail(client, dataset_id)
            response = _apply(
                client, dataset_id, "T-01",
                {"amount": _field_id(detail, "实付金额(元)")},
                name="销售额（实付）",
                time_field_id=_field_id(detail, "交易日期"),
            )
            assert response.status_code == 201, response.text
            metric = response.json()["metric"]
            assert metric["name"] == "销售额（实付）"
            assert metric["time_field_id"] == _field_id(detail, "交易日期")

    def test_apply_ratio_template_and_query(self, tmp_path: Path) -> None:
        """GWT：客单价模板生成 v2 指标，metric measure 查询结果与手算一致。"""
        from datapilot.domain.query.query_plan import ExecutionCatalog, ExecutionField
        from datapilot.domain.schemas.analysis_intent import AnalysisIntent, MetricMeasure
        from datapilot.services.query_builder import build_query
        from datapilot.services.semantic_service import load_metrics_for_dataset

        with _app(tmp_path) as client:
            dataset_id = _upload(client)
            detail = _detail(client, dataset_id)
            response = _apply(client, dataset_id, "T-03", {
                "amount": _field_id(detail, "实付金额(元)"),
                "order_id": _field_id(detail, "订单编号"),
            })
            assert response.status_code == 201, response.text
            body = response.json()
            assert body["formula_text"] == "SUM(实付金额(元)) ÷ COUNT_DISTINCT(订单编号)"
            assert body["metric"]["definition"]["version"] == "v2"

            metrics = load_metrics_for_dataset(
                client.app.state.metadata_db_path, dataset_id
            )
            metric_id = next(iter(metrics))
            catalog = ExecutionCatalog(
                dataset_id=dataset_id,
                internal_table_name=detail["internal_table_name"],
                fields=tuple(
                    ExecutionField(f["id"], f["internal_name"], f["effective_type"], f["ordinal"])
                    for f in detail["fields"]
                ),
                metrics={metric_id: metrics[metric_id]},  # type: ignore[arg-type]
            )
            intent = AnalysisIntent(
                schema_version="1.0",
                dataset_id=dataset_id,
                measure=MetricMeasure(kind="metric", metric_id=metric_id),
                dimensions=[],
                time_range=None,
                filters=[],
                order_by=[],
            )
            plan = build_query(intent, catalog)
            conn = sqlite3.connect(
                client.app.state.workspace_paths.data / "analytics.db"
            )
            try:
                value = conn.execute(plan.data_sql, plan.data_params).fetchall()[0][0]
            finally:
                conn.close()
            # 手算：(318.40+100.00+50.00+200.00) ÷ 去重订单 3 = 668.40/3
            assert value == pytest.approx(668.40 / 3)

    def test_apply_refund_rate_v2_shape(self, tmp_path: Path) -> None:
        with _app(tmp_path) as client:
            dataset_id = _upload(client)
            detail = _detail(client, dataset_id)
            response = _apply(client, dataset_id, "T-05", {
                "refund_qty": _field_id(detail, "退货数量"),
                "sales_qty": _field_id(detail, "数量"),
            })
            assert response.status_code == 201, response.text
            definition = response.json()["metric"]["definition"]
            assert definition["version"] == "v2"
            assert definition["kind"] == "ratio"
            assert definition["scale"] == 100
            assert definition["numerator"]["aggregation"] == "sum"
            assert definition["denominator"]["aggregation"] == "sum"

    def test_created_metric_editable_and_deletable(self, tmp_path: Path) -> None:
        """BR-026：模板生成的指标 = 普通指标（走既有编辑/删除链路）。"""
        with _app(tmp_path) as client:
            dataset_id = _upload(client)
            detail = _detail(client, dataset_id)
            created = _apply(client, dataset_id, "T-02", {
                "order_id": _field_id(detail, "订单编号"),
            })
            assert created.status_code == 201, created.text
            metric_id = created.json()["metric"]["metric_id"]

            updated = client.put(
                f"/api/v1/metrics/{metric_id}", json={"name": "订单总数"}
            )
            assert updated.status_code == 200, updated.text
            assert updated.json()["name"] == "订单总数"

            deleted = client.delete(f"/api/v1/metrics/{metric_id}")
            assert deleted.status_code == 204
            assert _list_metrics(client, dataset_id) == []


# ---------------------------------------------------------------------------
# 异常（EX-024/025/027/028）：拒绝且零创建
# ---------------------------------------------------------------------------

class TestApplyErrors:
    def test_missing_required_role_rejected(self, tmp_path: Path) -> None:
        with _app(tmp_path) as client:
            dataset_id = _upload(client)
            detail = _detail(client, dataset_id)
            response = _apply(client, dataset_id, "T-03", {
                "amount": _field_id(detail, "实付金额(元)"),
            })
            assert response.status_code == 422
            assert "缺少" in response.json()["detail"]
            assert _list_metrics(client, dataset_id) == []

    def test_type_mismatch_rejected(self, tmp_path: Path) -> None:
        with _app(tmp_path) as client:
            dataset_id = _upload(client)
            detail = _detail(client, dataset_id)
            response = _apply(client, dataset_id, "T-01", {
                "amount": _field_id(detail, "订单编号"),  # 文本字段配金额角色
            })
            assert response.status_code == 422
            assert "类型" in response.json()["detail"]
            assert _list_metrics(client, dataset_id) == []

    def test_duplicate_name_rejected(self, tmp_path: Path) -> None:
        with _app(tmp_path) as client:
            dataset_id = _upload(client)
            detail = _detail(client, dataset_id)
            first = _apply(client, dataset_id, "T-01", {
                "amount": _field_id(detail, "实付金额(元)"),
            })
            assert first.status_code == 201
            second = _apply(client, dataset_id, "T-01", {
                "amount": _field_id(detail, "实付金额(元)"),
            })
            assert second.status_code == 422
            assert "已存在" in second.json()["detail"] or "重复" in second.json()["detail"]
            assert len(_list_metrics(client, dataset_id)) == 1

    def test_unknown_template_rejected(self, tmp_path: Path) -> None:
        with _app(tmp_path) as client:
            dataset_id = _upload(client)
            response = _apply(client, dataset_id, "T-99", {})
            assert response.status_code == 422
            assert _list_metrics(client, dataset_id) == []

    def test_unknown_role_key_rejected(self, tmp_path: Path) -> None:
        with _app(tmp_path) as client:
            dataset_id = _upload(client)
            detail = _detail(client, dataset_id)
            response = _apply(client, dataset_id, "T-01", {
                "amount": _field_id(detail, "实付金额(元)"),
                "evil": _field_id(detail, "数量"),
            })
            assert response.status_code == 422
            assert "角色" in response.json()["detail"]
            assert _list_metrics(client, dataset_id) == []

    def test_dictionary_dataset_rejected(self, tmp_path: Path) -> None:
        with _app(tmp_path) as client:
            dataset_id = _upload(client)
            _set_dataset_column(client, dataset_id, "kind", "dictionary")
            detail = _detail(client, dataset_id)
            response = _apply(client, dataset_id, "T-01", {
                "amount": _field_id(detail, "实付金额(元)"),
            })
            assert response.status_code in (400, 422)
            assert _list_metrics(client, dataset_id) == []

    def test_not_ready_dataset_rejected(self, tmp_path: Path) -> None:
        with _app(tmp_path) as client:
            dataset_id = _upload(client)
            _set_dataset_column(client, dataset_id, "status", "parsing")
            detail = _detail(client, dataset_id)
            response = _apply(client, dataset_id, "T-01", {
                "amount": _field_id(detail, "实付金额(元)"),
            })
            assert response.status_code in (400, 422)
            assert _list_metrics(client, dataset_id) == []

    def test_ui10_same_field_count_ratio_rejected_zero_write(self, tmp_path: Path) -> None:
        with _app(tmp_path) as client:
            dataset_id = _upload(client)
            detail = _detail(client, dataset_id)
            order_id = _field_id(detail, "订单编号")

            response = _apply(client, dataset_id, "T-04", {
                "numerator_id": order_id,
                "denominator_id": order_id,
            })

            assert response.status_code == 422, response.text
            assert "分子和分母不能使用同一字段" in response.json()["detail"]
            assert _list_metrics(client, dataset_id) == []

    def test_ui10_distinct_count_ratio_fields_accepted(self, tmp_path: Path) -> None:
        csv_with_two_text_ids = (
            "订单编号,客户编号,实付金额(元)\n"
            "A001,U001,318.40\n"
            "A002,U002,100.00\n"
        )
        with _app(tmp_path) as client:
            dataset_id = _upload(client, csv_with_two_text_ids)
            detail = _detail(client, dataset_id)

            response = _apply(client, dataset_id, "T-04", {
                "numerator_id": _field_id(detail, "订单编号"),
                "denominator_id": _field_id(detail, "客户编号"),
            }, name="订单/客户计数比")

            assert response.status_code == 201, response.text
            definition = response.json()["metric"]["definition"]
            assert definition["numerator"]["field_id"] != definition["denominator"]["field_id"]
            assert len(_list_metrics(client, dataset_id)) == 1

    def test_ui10_conversion_rate_alias_uses_same_validation(self, tmp_path: Path) -> None:
        with _app(tmp_path) as client:
            dataset_id = _upload(client)
            detail = _detail(client, dataset_id)
            order_id = _field_id(detail, "订单编号")

            response = _apply(client, dataset_id, "conversion_rate", {
                "numerator_id": order_id,
                "denominator_id": order_id,
            })

            assert response.status_code == 422, response.text
            assert "分子和分母不能使用同一字段" in response.json()["detail"]
            assert _list_metrics(client, dataset_id) == []


# ---------------------------------------------------------------------------
# 安全：注入样式输入、名称边界（拒绝且零创建）
# ---------------------------------------------------------------------------

class TestApplySecurity:
    def test_injection_style_field_id_rejected(self, tmp_path: Path) -> None:
        with _app(tmp_path) as client:
            dataset_id = _upload(client)
            response = _apply(client, dataset_id, "T-01", {
                "amount": 'f_x"; DROP TABLE metrics;--',
            })
            assert response.status_code == 422
            # metrics 表仍在（注入未生效）
            assert _list_metrics(client, dataset_id) == []

    def test_injection_style_template_id_rejected(self, tmp_path: Path) -> None:
        with _app(tmp_path) as client:
            dataset_id = _upload(client)
            response = _apply(client, dataset_id, "T-01'; DROP TABLE metrics;--", {})
            assert response.status_code == 422
            assert _list_metrics(client, dataset_id) == []

    def test_name_too_long_rejected(self, tmp_path: Path) -> None:
        with _app(tmp_path) as client:
            dataset_id = _upload(client)
            detail = _detail(client, dataset_id)
            response = _apply(
                client, dataset_id, "T-01",
                {"amount": _field_id(detail, "实付金额(元)")},
                name="甲" * 65,
            )
            assert response.status_code == 422
            assert _list_metrics(client, dataset_id) == []
