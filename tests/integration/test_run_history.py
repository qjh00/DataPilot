"""DP-017 API 集成测试：GET /api/v1/runs 列表端点。

复用 AnalysisRun 测试的 ready_app + FakeGateway 模式。
"""

from __future__ import annotations

from tests.conftest import make_test_client

from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from datapilot.app import create_app
from datapilot.config import Settings
from datapilot.domain.catalog import DatasetCatalog
from datapilot.domain.schemas import (
    AnalysisIntent,
    FieldMeasure,
    ModelOutput,
    Filter,
    RefusalRequest,
)
from datapilot.domain.schemas.common import SCHEMA_VERSION
from datapilot.infrastructure.model.gateway import ModelResult


def _app(tmp_path: Path) -> TestClient:
    return make_test_client(Settings(workspace_root=tmp_path))


def _upload_and_confirm(
    client: TestClient, fixture_dir: Path, csv_name: str = "clean_small.csv"
) -> str:
    upload = client.post(
        "/api/v1/uploads",
        files={"file": (csv_name, (fixture_dir / csv_name).read_bytes(), "text/csv")},
    ).json()
    return client.post(
        f"/api/v1/uploads/{upload['upload_id']}/confirm",
        json={"name": "订单数据"},
    ).json()["dataset_id"]


def _create_session(client: TestClient, dataset_id: str) -> str:
    return client.post("/api/v1/sessions", json={"dataset_id": dataset_id}).json()[
        "session_id"
    ]


def _submit_turn(
    client: TestClient, session_id: str, question: str, client_turn_id: str
) -> Any:
    return client.post(
        f"/api/v1/sessions/{session_id}/turns",
        json={"question": question, "client_turn_id": client_turn_id},
    )


def _find_field(catalog: DatasetCatalog, name: str):
    for field in catalog.fields:
        if field.name == name:
            return field
    raise AssertionError(f"目录中不存在字段: {name}")


class FakeGateway:
    def __init__(self, factory):
        self._factory = factory

    def analyze(self, question, catalog, context="", repair_feedback="", **kwargs):
        return self._factory(catalog)


def _analysis_result(catalog: DatasetCatalog, filters=None) -> ModelResult:
    field = _find_field(catalog, "amount")
    intent = AnalysisIntent(
        schema_version=SCHEMA_VERSION,
        dataset_id=catalog.dataset_id,
        measure=FieldMeasure(kind="field", field_id=field.field_id, aggregation="sum"),
        dimensions=[],
        filters=filters or [],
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


def _refusal_result(catalog: DatasetCatalog) -> ModelResult:
    refusal = RefusalRequest(
        schema_version=SCHEMA_VERSION, reason_code="OUT_OF_SCOPE", message="超出范围"
    )
    output = ModelOutput(
        schema_version=SCHEMA_VERSION, outcome="refusal", refusal=refusal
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


@pytest.fixture
def ready_app(tmp_path: Path, built_fixtures):
    fixture_dir, _ = built_fixtures
    with _app(tmp_path) as client:
        dataset_id = _upload_and_confirm(client, fixture_dir)
        client.app.state.dataset_id = dataset_id
        yield client


def _trigger_run(client: TestClient, question: str, turn_id: str, factory):
    """用给定 factory 触发一个 run，返回 run_id + client。"""
    client.app.state.model_gateway = FakeGateway(factory=factory)
    dataset_id = client.app.state.dataset_id
    session_id = _create_session(client, dataset_id)
    run_id = _submit_turn(client, session_id, question, turn_id).json()["run_id"]
    return run_id, client


# --------------------------------------------------------------------------
# 1. import 触发：预期 ModuleNotFoundError（红）
# --------------------------------------------------------------------------


def test_import_runs_list_endpoint():
    from datapilot.api.runs import router

    # 列表端点应该在 router.routes 里
    route_paths = [getattr(r, "path", "") for r in router.routes]
    assert any("/runs" in p for p in route_paths), "router 应包含 /runs 列表端点"


# --------------------------------------------------------------------------
# 2. 空库返回 total=0 + items=[]
# --------------------------------------------------------------------------


def test_list_runs_on_empty_database(ready_app: TestClient):
    client = ready_app
    resp = client.get("/api/v1/runs")
    assert resp.status_code == 200
    body = resp.json()
    assert body["total"] == 0
    assert body["items"] == []


# --------------------------------------------------------------------------
# 3. 5 条不同状态 run → 列表全查到
# --------------------------------------------------------------------------


def test_list_runs_multiple_states(ready_app: TestClient):
    client = ready_app

    # SUCCEEDED
    run_id_succ, _ = _trigger_run(
        client, "销售额总和", "turn-succ-1", _analysis_result
    )
    # REFUSED
    run_id_ref, _ = _trigger_run(
        client, "预测股价", "turn-ref-1", _refusal_result
    )
    # FAILED（故意让 QueryBuilder 抛错）
    def _make_fail(_catalog):
        # 用非法 field_id 让 build 抛错
        from datapilot.domain.schemas import AnalysisIntent, FieldMeasure, ModelOutput
        bad_intent = AnalysisIntent(
            schema_version=SCHEMA_VERSION,
            dataset_id="bad",
            measure=FieldMeasure(kind="field", field_id="not-exist", aggregation="sum"),
            dimensions=[], filters=[], order_by=[], comparison=None,
        )
        return ModelResult(
            output=ModelOutput(
                schema_version=SCHEMA_VERSION, outcome="analysis", analysis=bad_intent
            ),
            model_id="fake", prompt_id="x", prompt_version="v1",
            prompt_sha256="a" * 64, duration_ms=10, usage={}, raw_text="{}",
        )

    run_id_fail, _ = _trigger_run(client, "某个问题", "turn-fail-1", _make_fail)

    resp = client.get("/api/v1/runs")
    assert resp.status_code == 200
    body = resp.json()
    assert body["total"] >= 3

    item_ids = [i["run_id"] for i in body["items"]]
    assert run_id_succ in item_ids
    assert run_id_ref in item_ids
    # failed run 也应该在列表里
    assert run_id_fail in item_ids

    # 每个 item 有必要字段
    for item in body["items"]:
        assert "run_id" in item
        assert "state" in item
        assert "question" in item
        assert "dataset_id" in item
        assert "started_at" in item


# --------------------------------------------------------------------------
# 4. 过滤：state
# --------------------------------------------------------------------------


def test_list_runs_filter_by_state(ready_app: TestClient):
    client = ready_app
    _trigger_run(client, "Q1", "turn-filter-s1", _analysis_result)
    _trigger_run(client, "Q2", "turn-filter-s2", _analysis_result)
    _trigger_run(client, "Q3", "turn-filter-s3", _refusal_result)

    resp = client.get("/api/v1/runs?state=SUCCEEDED")
    assert resp.status_code == 200
    body = resp.json()
    assert body["total"] == 2
    assert all(i["state"] == "SUCCEEDED" for i in body["items"])


# --------------------------------------------------------------------------
# 5. 过滤：dataset_id
# --------------------------------------------------------------------------


def test_list_runs_filter_by_dataset(ready_app: TestClient):
    client = ready_app
    dataset_id = client.app.state.dataset_id
    _trigger_run(client, "Q1", "turn-ds-1", _analysis_result)
    _trigger_run(client, "Q2", "turn-ds-2", _analysis_result)

    resp = client.get(f"/api/v1/runs?dataset_id={dataset_id}")
    assert resp.status_code == 200
    body = resp.json()
    assert body["total"] == 2
    assert all(i["dataset_id"] == dataset_id for i in body["items"])


# --------------------------------------------------------------------------
# 6. 分页
# --------------------------------------------------------------------------


def test_list_runs_pagination(ready_app: TestClient):
    client = ready_app
    for i in range(3):
        _trigger_run(client, f"Q{i}", f"turn-pg-{i}", _analysis_result)

    resp = client.get("/api/v1/runs?limit=2&offset=0")
    assert resp.status_code == 200
    body = resp.json()
    assert len(body["items"]) == 2
    assert body["offset"] == 0

    resp2 = client.get("/api/v1/runs?limit=2&offset=2")
    assert resp2.status_code == 200
    body2 = resp2.json()
    assert len(body2["items"]) == 1  # 剩 1 条


# --------------------------------------------------------------------------
# 7. 列表不含敏感字段（executed_sql）
# --------------------------------------------------------------------------


def test_list_runs_does_not_expose_executed_sql(ready_app: TestClient):
    client = ready_app
    _trigger_run(client, "Q1", "turn-safe-1", _analysis_result)

    resp = client.get("/api/v1/runs")
    body = resp.json()
    for item in body["items"]:
        assert "executed_sql" not in item
        assert "intent_json" not in item
        assert "prompt_hash" not in item


# --------------------------------------------------------------------------
# 8. keyword 过滤（匹配 question 或 executed_sql）
# --------------------------------------------------------------------------


def test_list_runs_filter_by_keyword(ready_app: TestClient):
    client = ready_app
    _trigger_run(client, "销售额总和", "turn-kw-1", _analysis_result)
    _trigger_run(client, "别的问题", "turn-kw-2", _analysis_result)

    resp = client.get("/api/v1/runs?keyword=销售额")
    assert resp.status_code == 200
    body = resp.json()
    assert body["total"] >= 1
    assert any("销售额" in i["question"] for i in body["items"])


# --------------------------------------------------------------------------
# 9. 默认 limit 50，最大 200
# --------------------------------------------------------------------------


def test_list_runs_limit_default_and_max(ready_app: TestClient):
    client = ready_app
    # 默认不传 limit
    resp = client.get("/api/v1/runs")
    body = resp.json()
    assert body["limit"] == 50

    # 传超大 limit 应被截断到 200（后端约束）
    resp2 = client.get("/api/v1/runs?limit=99999")
    body2 = resp2.json()
    assert body2["limit"] <= 200  # 至少不会因为溢出报错


# --------------------------------------------------------------------------
# 10. count_runs 独立可用（不依赖 list_runs 结果）
# --------------------------------------------------------------------------


def test_total_matches_filtered_count(ready_app: TestClient):
    client = ready_app
    _trigger_run(client, "Q1", "turn-total-1", _analysis_result)
    _trigger_run(client, "Q2", "turn-total-2", _analysis_result)
    _trigger_run(client, "Q3", "turn-total-3", _refusal_result)

    # SUCCEEDED 过滤
    succ = client.get("/api/v1/runs?state=SUCCEEDED&limit=1")
    succ_body = succ.json()
    assert succ_body["total"] >= 2  # count 应该正确反映过滤后的总数
