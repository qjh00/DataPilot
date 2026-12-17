"""DP-030 集成测试：字段类型手动修正（FR-004）API 端到端。

覆盖 12-increment-prd-v0.3-field-type.md §3.1 的 GWT 与 §5 测试设计：
- 正常：修正成功 → data_version+1、值规范化、时间过滤/数值聚合语义生效、AI 链路取生效类型
- 边界：幂等同类型修正、指标影响清单
- 异常：EX-021 转换失败零改动 + 失败行示例、EX-022 运行中/字典/不可查询拒绝、EX-023 物化失败回滚
- 安全：目标类型白名单拒绝注入串

全部走真实上传确认、真实 SQLite 读写；模型侧注入 FakeGateway（不发网络请求）。
"""

from __future__ import annotations

from tests.conftest import make_test_client

import sqlite3
from pathlib import Path
from typing import Any, Callable

import pytest
from fastapi.testclient import TestClient

from datapilot.app import create_app
from datapilot.config import Settings
from datapilot.domain.catalog import DatasetCatalog
from datapilot.domain.schemas import (
    AnalysisIntent,
    FieldMeasure,
    ModelOutput,
)
from datapilot.domain.schemas.common import SCHEMA_VERSION
from datapilot.infrastructure.analytics.sqlite_catalog import AnalyticsCatalog
from datapilot.infrastructure.model.gateway import ModelResult

# order_date / amount 被推断为 text（带斜杠日期、带千分位数值），qty 含 N/A
CSV_TEXT = (
    "order_id,order_date,amount,qty\n"
    'A001,2026/12/01,"1,234.5",1\n'
    'A002,2026/12/02,"2,345",N/A\n'
    'A003,2026年12月3日,"3,000",3\n'
    'A004,,"4,000",\n'
)


def _app(tmp_path: Path) -> TestClient:
    return make_test_client(Settings(workspace_root=tmp_path))


def _upload(client: TestClient) -> str:
    response = client.post(
        "/api/v1/uploads",
        files={"file": ("orders.csv", CSV_TEXT.encode("utf-8"), "text/csv")},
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


def _field(detail: dict[str, Any], source_name: str) -> dict[str, Any]:
    for field in detail["fields"]:
        if field["source_name"] == source_name:
            return field
    raise AssertionError(f"字段不存在: {source_name}")


def _patch_type(
    client: TestClient, dataset_id: str, field_id: str, target_type: str
) -> Any:
    return client.patch(
        f"/api/v1/datasets/{dataset_id}/fields/{field_id}/type",
        json={"target_type": target_type},
    )


def _column_values(
    client: TestClient, detail: dict[str, Any], source_name: str
) -> list[str | None]:
    """从分析库读取该字段当前值（验证规范化结果）。"""
    field = _field(detail, source_name)
    db_path = client.app.state.workspace_paths.data / "analytics.db"
    connection = sqlite3.connect(db_path)
    connection.row_factory = sqlite3.Row
    try:
        rows = connection.execute(
            f'SELECT "{field["internal_name"]}" AS value'
            f' FROM "{detail["internal_table_name"]}" ORDER BY rowid'
        ).fetchall()
        return [row["value"] for row in rows]
    finally:
        connection.close()


# ---------------------------------------------------------------------------
# 正常：修正生效（BR-021/022/023）
# ---------------------------------------------------------------------------


def test_correct_date_column_normalizes_and_bumps_version(tmp_path: Path) -> None:
    with _app(tmp_path) as client:
        dataset_id = _upload(client)
        before = _detail(client, dataset_id)
        assert _field(before, "order_date")["inferred_type"] == "text"

        response = _patch_type(client, dataset_id, _field(before, "order_date")["id"], "date")
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["changed"] is True
        assert body["inferred_type"] == "text"  # 推断类型永不改写（审计）
        assert body["effective_type"] == "date"
        assert body["type_source"] == "manual"
        assert body["data_version"] == 2
        assert body["previous_data_version"] == 1
        assert body["converted_rows"] == 3  # 1 个空值不计
        assert body["total_non_null"] == 3

        after = _detail(client, dataset_id)
        assert after["data_version"] == 2
        field = _field(after, "order_date")
        assert field["effective_type"] == "date"
        assert field["type_source"] == "manual"
        assert field["inferred_type"] == "text"
        assert field["type_updated_at"]

        # BR-022 值规范化：日期统一为 YYYY-MM-DD，缺失值（NULL）原样保留
        assert _column_values(client, after, "order_date") == [
            "2026-12-01",
            "2026-12-02",
            "2026-12-03",
            None,
        ]

        # "后续查询按日期处理"：SQLite date() 能解析 → 时间过滤命中正确行
        db_path = client.app.state.workspace_paths.data / "analytics.db"
        connection = sqlite3.connect(db_path)
        try:
            count = connection.execute(
                f'SELECT COUNT(*) FROM "{after["internal_table_name"]}"'
                f" WHERE date(\"{field['internal_name']}\") >= date('2026-12-02')"
            ).fetchone()[0]
        finally:
            connection.close()
        assert count == 2


def test_correct_number_column_normalizes_for_aggregation(tmp_path: Path) -> None:
    with _app(tmp_path) as client:
        dataset_id = _upload(client)
        before = _detail(client, dataset_id)
        amount = _field(before, "amount")
        assert amount["inferred_type"] == "text"

        response = _patch_type(client, dataset_id, amount["id"], "number")
        assert response.status_code == 200, response.text
        assert response.json()["converted_rows"] == 4

        after = _detail(client, dataset_id)
        values = _column_values(client, after, "amount")
        # BR-022：去千分位、保留精度；规范化前这些值会被数值守卫静默跳过
        assert values == ["1234.5", "2345", "3000", "4000"]

        db_path = client.app.state.workspace_paths.data / "analytics.db"
        connection = sqlite3.connect(db_path)
        try:
            total = connection.execute(
                f'SELECT SUM(CAST("{amount["internal_name"]}" AS REAL))'
                f' FROM "{after["internal_table_name"]}"'
            ).fetchone()[0]
        finally:
            connection.close()
        assert total == pytest.approx(1234.5 + 2345 + 3000 + 4000)


def test_same_type_correction_is_noop(tmp_path: Path) -> None:
    with _app(tmp_path) as client:
        dataset_id = _upload(client)
        field = _field(_detail(client, dataset_id), "order_id")

        response = _patch_type(client, dataset_id, field["id"], "text")
        assert response.status_code == 200
        body = response.json()
        assert body["changed"] is False
        assert body["data_version"] == 1  # 不动数据、不升版本
        assert body["affected_metrics"] == []


# ---------------------------------------------------------------------------
# AI 链路：模型可见目录与查询管线取生效类型（AI-003）
# ---------------------------------------------------------------------------


class FakeGateway:
    def __init__(self, factory: Callable[[DatasetCatalog], ModelResult]) -> None:
        self._factory = factory
        self.calls: list[tuple[str, DatasetCatalog, str]] = []

    def analyze(self, question: str, catalog: DatasetCatalog, context: str = "", repair_feedback: str = "", **kwargs) -> ModelResult:
        self.calls.append((question, catalog, context))
        return self._factory(catalog)


def _find_field(catalog: DatasetCatalog, name: str):
    for field in catalog.fields:
        if field.name == name:
            return field
    raise AssertionError(f"目录中不存在字段: {name}")


def test_model_catalog_and_run_use_corrected_types(tmp_path: Path) -> None:
    with _app(tmp_path) as client:
        dataset_id = _upload(client)
        before = _detail(client, dataset_id)
        _patch_type(client, dataset_id, _field(before, "order_date")["id"], "date")
        _patch_type(client, dataset_id, _field(before, "amount")["id"], "number")

        captured: dict[str, Any] = {}

        def factory(catalog: DatasetCatalog) -> ModelResult:
            captured["date_type"] = _find_field(catalog, "order_date").effective_type
            captured["amount_type"] = _find_field(catalog, "amount").effective_type
            field = _find_field(catalog, "amount")
            intent = AnalysisIntent(
                schema_version=SCHEMA_VERSION,
                dataset_id=catalog.dataset_id,
                measure=FieldMeasure(
                    kind="field", field_id=field.field_id, aggregation="sum"
                ),
                dimensions=[],
                filters=[],
                order_by=[],
                comparison=None,
            )
            output = ModelOutput(
                schema_version=SCHEMA_VERSION, outcome="analysis", analysis=intent
            )
            return ModelResult(
                output=output,
                model_id="fake-model",
                prompt_id="intent.parse_intent",
                prompt_version="v1",
                prompt_sha256="a" * 64,
                duration_ms=10,
                usage={},
                raw_text="{}",
            )

        client.app.state.model_gateway = FakeGateway(factory)
        session_id = client.post(
            "/api/v1/sessions", json={"dataset_id": dataset_id}
        ).json()["session_id"]
        response = client.post(
            f"/api/v1/sessions/{session_id}/turns",
            json={"question": "金额合计", "client_turn_id": "turn-fix-1"},
        )
        assert response.status_code == 202, response.text
        run_id = response.json()["run_id"]

        # AI 链路：模型可见目录携带生效类型
        assert captured["date_type"] == "date"
        assert captured["amount_type"] == "number"

        run = client.get(f"/api/v1/runs/{run_id}").json()
        assert run["state"] == "SUCCEEDED"

        # 数值聚合生效：规范化后的值全部参与计算（独立计算 1234.5+2345+3000+4000）
        result = client.get(f"/api/v1/runs/{run_id}/result").json()
        assert result["rows"][0][0] == pytest.approx(1234.5 + 2345 + 3000 + 4000)

        # BR-023：run 固化修正后的数据版本（两次修正 = 版本 1 → 3）
        evidence = client.get(f"/api/v1/runs/{run_id}/evidence").json()
        assert evidence["data_version"] == 3


# ---------------------------------------------------------------------------
# 边界：指标影响（BR-024，只报告不改动）
# ---------------------------------------------------------------------------


def test_affected_metrics_reported_and_definition_untouched(tmp_path: Path) -> None:
    with _app(tmp_path) as client:
        dataset_id = _upload(client)
        before = _detail(client, dataset_id)
        amount = _field(before, "amount")

        # 先修正为 number，才能建 sum 指标
        assert _patch_type(client, dataset_id, amount["id"], "number").status_code == 200
        created = client.post(
            f"/api/v1/datasets/{dataset_id}/metrics",
            json={
                "name": "金额合计",
                "definition": {
                    "version": "v1",
                    "field_id": amount["id"],
                    "aggregation": "sum",
                },
            },
        )
        assert created.status_code == 201, created.text
        metric_id = created.json()["metric_id"]
        definition_before = created.json()["definition"]

        # 再改回 text：sum 指标变为不合法，必须提示
        response = _patch_type(client, dataset_id, amount["id"], "text")
        assert response.status_code == 200
        impacts = response.json()["affected_metrics"]
        assert len(impacts) == 1
        assert impacts[0]["metric_id"] == metric_id
        assert impacts[0]["name"] == "金额合计"
        assert impacts[0]["valid"] is False
        assert impacts[0]["reason"]

        # BR-024：指标定义本身不被改动
        after = client.get(f"/api/v1/metrics/{metric_id}").json()
        assert after["definition"] == definition_before
        assert after["status"] == "active"


# ---------------------------------------------------------------------------
# 异常：EX-021 转换失败零改动 + 失败行示例
# ---------------------------------------------------------------------------


def test_conversion_failure_returns_rows_and_changes_nothing(tmp_path: Path) -> None:
    with _app(tmp_path) as client:
        dataset_id = _upload(client)
        before = _detail(client, dataset_id)
        qty = _field(before, "qty")
        values_before = _column_values(client, before, "qty")

        response = _patch_type(client, dataset_id, qty["id"], "number")
        assert response.status_code == 422
        error = response.json()["error"]
        assert error["code"] == "FIELD_TYPE_CONVERSION_FAILED"
        assert "未做任何修改" in error["message"]
        details = error["details"]
        assert details["failed_count"] == 1
        assert details["total_non_null"] == 3
        failures = details["failures"]
        assert len(failures) == 1
        assert failures[0]["row_no"] == 2  # 数据行序号（不含表头）
        assert failures[0]["value"] == "N/A"
        assert failures[0]["reason"]

        # 零改动：版本、生效类型、数据全部不变
        after = _detail(client, dataset_id)
        assert after["data_version"] == 1
        assert _field(after, "qty")["effective_type"] == "text"
        assert _field(after, "qty")["type_source"] == "inferred"
        assert _column_values(client, after, "qty") == values_before


# ---------------------------------------------------------------------------
# 异常：EX-022 运行中 / 数据字典 / 不可查询字段拒绝
# ---------------------------------------------------------------------------


def test_dictionary_dataset_rejected(tmp_path: Path) -> None:
    with _app(tmp_path) as client:
        dataset_id = _upload(client)
        field = _field(_detail(client, dataset_id), "order_date")

        db_path = client.app.state.workspace_paths.data / "metadata.db"
        connection = sqlite3.connect(db_path)
        try:
            connection.execute(
                "UPDATE datasets SET kind = 'dictionary' WHERE id = ?", (dataset_id,)
            )
            connection.commit()
        finally:
            connection.close()

        response = _patch_type(client, dataset_id, field["id"], "date")
        assert response.status_code == 422
        assert response.json()["error"]["code"] == "FIELD_NOT_CORRECTABLE"


def test_non_queryable_field_rejected(tmp_path: Path) -> None:
    with _app(tmp_path) as client:
        dataset_id = _upload(client)
        field = _field(_detail(client, dataset_id), "order_date")

        db_path = client.app.state.workspace_paths.data / "metadata.db"
        connection = sqlite3.connect(db_path)
        try:
            connection.execute(
                "UPDATE dataset_fields SET is_queryable = 0 WHERE id = ?",
                (field["id"],),
            )
            connection.commit()
        finally:
            connection.close()

        response = _patch_type(client, dataset_id, field["id"], "date")
        assert response.status_code == 422
        assert response.json()["error"]["code"] == "FIELD_NOT_CORRECTABLE"


def test_run_in_progress_blocks_correction(tmp_path: Path) -> None:
    from datapilot.domain.schemas import (
        ClarificationQuestion,
        ClarificationRequest,
    )

    with _app(tmp_path) as client:
        dataset_id = _upload(client)
        field = _field(_detail(client, dataset_id), "order_date")

        def factory(catalog: DatasetCatalog) -> ModelResult:
            clarification = ClarificationRequest(
                schema_version=SCHEMA_VERSION,
                missing=["measure"],
                questions=[
                    ClarificationQuestion(
                        question_id="q1", text="要查询什么", kind="text"
                    )
                ],
            )
            output = ModelOutput(
                schema_version=SCHEMA_VERSION,
                outcome="clarification",
                clarification=clarification,
            )
            return ModelResult(
                output=output,
                model_id="fake-model",
                prompt_id="intent.parse_intent",
                prompt_version="v1",
                prompt_sha256="a" * 64,
                duration_ms=10,
                usage={},
                raw_text="{}",
            )

        client.app.state.model_gateway = FakeGateway(factory)
        session_id = client.post(
            "/api/v1/sessions", json={"dataset_id": dataset_id}
        ).json()["session_id"]
        submitted = client.post(
            f"/api/v1/sessions/{session_id}/turns",
            json={"question": "随便问", "client_turn_id": "turn-fix-2"},
        )
        assert submitted.status_code == 202, submitted.text

        # BR-025：等待澄清的 run 也算进行中，禁止修正
        response = _patch_type(client, dataset_id, field["id"], "date")
        assert response.status_code == 409
        assert response.json()["error"]["code"] == "RUN_IN_PROGRESS"


# ---------------------------------------------------------------------------
# 异常：EX-023 物化失败回滚（零改动）
# ---------------------------------------------------------------------------


def test_materialization_failure_rolls_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(self, connection, table_name, rows, column_count, **kwargs):
        raise RuntimeError("injected failure")

    with _app(tmp_path) as client:
        dataset_id = _upload(client)
        field = _field(_detail(client, dataset_id), "order_date")

        monkeypatch.setattr(AnalyticsCatalog, "insert_rows", boom)
        response = _patch_type(client, dataset_id, field["id"], "date")
        assert response.status_code == 500
        assert response.json()["error"]["code"] == "INTERNAL_ERROR"

        monkeypatch.undo()
        after = _detail(client, dataset_id)
        assert after["data_version"] == 1
        assert _field(after, "order_date")["effective_type"] == "text"


# ---------------------------------------------------------------------------
# 安全：目标类型白名单（SEC：不接受任意表达式/SQL）
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "target_type",
    ["boolean", "integer", "number; DROP TABLE datasets", "text' OR '1'='1", ""],
)
def test_invalid_target_type_rejected(tmp_path: Path, target_type: str) -> None:
    with _app(tmp_path) as client:
        dataset_id = _upload(client)
        field = _field(_detail(client, dataset_id), "order_date")
        response = _patch_type(client, dataset_id, field["id"], target_type)
        assert response.status_code == 422


def test_injection_style_value_stays_data(tmp_path: Path) -> None:
    """注入样式文本只是数据：text 修正后原样保留，不被解释（SEC-009）。"""
    with _app(tmp_path) as client:
        dataset_id = _upload(client)
        detail = _detail(client, dataset_id)
        order_id = _field(detail, "order_id")
        response = _patch_type(client, dataset_id, order_id["id"], "text")
        assert response.status_code == 200
        assert _column_values(client, _detail(client, dataset_id), "order_id") == [
            "A001",
            "A002",
            "A003",
            "A004",
        ]
