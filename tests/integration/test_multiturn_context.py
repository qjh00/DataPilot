"""DP-085 集成测试：多轮追问上下文传入模型（FR-066 子能力 A）。

用 FakeGateway 断言第二轮 analyze() 收到非空 context（BR-075/076），
turn.context_snapshot_json 落库（BR-077），EX-064/065 降级路径。
"""

from __future__ import annotations

from tests.conftest import make_test_client

import json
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
    RefusalRequest,
)
from datapilot.domain.schemas.analysis_intent import AbsoluteTimeRange
from datapilot.domain.schemas.common import SCHEMA_VERSION
from datapilot.infrastructure.db.connection import connect_metadata
from datapilot.infrastructure.model.gateway import ModelResult


def _app(tmp_path: Path) -> TestClient:
    return make_test_client(Settings(workspace_root=tmp_path))


def _model_result(output: ModelOutput) -> ModelResult:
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


def _analysis_result(catalog: DatasetCatalog) -> ModelResult:
    field = next(f for f in catalog.fields if f.name == "amount")
    intent = AnalysisIntent(
        schema_version=SCHEMA_VERSION,
        dataset_id=catalog.dataset_id,
        measure=FieldMeasure(kind="field", field_id=field.field_id, aggregation="sum"),
        dimensions=[],
        filters=[],
        order_by=[],
        comparison=None,
    )
    return _model_result(
        ModelOutput(schema_version=SCHEMA_VERSION, outcome="analysis", analysis=intent)
    )


def _january_sales_result(catalog: DatasetCatalog) -> ModelResult:
    amount = next(f for f in catalog.fields if f.name == "amount")
    order_date = next(f for f in catalog.fields if f.name == "order_date")
    intent = AnalysisIntent(
        schema_version=SCHEMA_VERSION,
        dataset_id=catalog.dataset_id,
        measure=FieldMeasure(kind="field", field_id=amount.field_id, aggregation="sum"),
        dimensions=[],
        time_range=AbsoluteTimeRange(
            field_id=order_date.field_id,
            kind="absolute",
            start="2026-01-01",
            end="2026-01-31",
        ),
        filters=[],
        order_by=[],
        comparison=None,
    )
    return _model_result(
        ModelOutput(schema_version=SCHEMA_VERSION, outcome="analysis", analysis=intent)
    )


def _refusal_result() -> ModelResult:
    return _model_result(
        ModelOutput(
            schema_version=SCHEMA_VERSION,
            outcome="refusal",
            refusal=RefusalRequest(
                schema_version=SCHEMA_VERSION,
                reason_code="OUT_OF_SCOPE",
                message="超出范围",
            ),
        )
    )


class FakeGateway:
    def __init__(self, *, results: list[ModelResult]) -> None:
        self._results = list(results)
        self.calls: list[dict[str, Any]] = []

    def analyze(
        self, question: str, catalog: DatasetCatalog, context: str = "",
        repair_feedback: str = "", **kwargs,
    ) -> ModelResult:
        self.calls.append({"question": question, "context": context})
        item = self._results.pop(0)
        return item(catalog) if callable(item) else item


@pytest.fixture
def ready_client(tmp_path: Path, built_fixtures):
    fixture_dir, _ = built_fixtures
    with _app(tmp_path) as client:
        upload = client.post(
            "/api/v1/uploads",
            files={"file": ("clean_small.csv", (fixture_dir / "clean_small.csv").read_bytes(), "text/csv")},
        ).json()
        dataset_id = client.post(
            f"/api/v1/uploads/{upload['upload_id']}/confirm", json={"name": "订单数据"}
        ).json()["dataset_id"]
        client.app.state.dataset_id = dataset_id
        yield client


def _submit(
    client: TestClient,
    session_id: str,
    question: str,
    turn: str,
    *,
    reset_context: bool | None = None,
) -> str:
    body = {"question": question, "client_turn_id": turn}
    if reset_context is not None:
        body["reset_context"] = reset_context
    resp = client.post(
        f"/api/v1/sessions/{session_id}/turns",
        json=body,
    )
    assert resp.status_code == 202, resp.text
    return resp.json()["run_id"]


def _turn_context(client: TestClient, session_id: str, sequence: int) -> str | None:
    with connect_metadata(client.app.state.metadata_db_path) as conn:
        row = conn.execute(
            "SELECT context_snapshot_json FROM conversation_turns"
            " WHERE session_id = ? AND sequence = ?",
            (session_id, sequence),
        ).fetchone()
        return row["context_snapshot_json"] if row else None


# ---------------------------------------------------------------------------
# BR-075/076/077：第二轮收到上一轮上下文
# ---------------------------------------------------------------------------


def test_followup_turn_receives_previous_context(ready_client: TestClient) -> None:
    client = ready_client
    gateway = FakeGateway(results=[_analysis_result, _analysis_result])
    client.app.state.model_gateway = gateway

    dataset_id = client.app.state.dataset_id
    session_id = client.post("/api/v1/sessions", json={"dataset_id": dataset_id}).json()[
        "session_id"
    ]
    _submit(client, session_id, "最近30天各渠道销售额", "t-1")
    # UI11 后只有显式勾选“继承上一轮查询条件”才读取 previous。
    _submit(client, session_id, "按渠道拆一下", "t-2", reset_context=False)

    # 首轮无 previous；reset 标记只进快照，不进入模型上下文（EX-064/FR-21）
    assert json.loads(gateway.calls[0]["context"] or "{}") == {}
    # 第二轮携带 previous（问题 + intent + 受限结果摘要）
    ctx = json.loads(gateway.calls[1]["context"] or "{}")
    prev = ctx["previous"]
    assert prev["question"] == "最近30天各渠道销售额"
    assert prev["intent"]["measure"]["aggregation"] == "sum"
    assert "rows" not in json.dumps(ctx)
    assert "reset_context" not in ctx
    # BR-077：快照落 turn，并记录本次未禁用继承
    snapshot = json.loads(_turn_context(client, session_id, 2) or "{}")
    assert snapshot["previous"]["question"] == "最近30天各渠道销售额"
    assert snapshot["reset_context"] is False


# ---------------------------------------------------------------------------
# UI10 FR-20/21/22：一次性禁用继承，不删除历史，不改变会话设置
# ---------------------------------------------------------------------------


def test_reset_context_skips_previous_only_for_that_turn(
    ready_client: TestClient,
) -> None:
    client = ready_client
    gateway = FakeGateway(
        results=[_analysis_result, _analysis_result, _analysis_result]
    )
    client.app.state.model_gateway = gateway

    dataset_id = client.app.state.dataset_id
    session_id = client.post(
        "/api/v1/sessions", json={"dataset_id": dataset_id}
    ).json()["session_id"]
    first_run = _submit(client, session_id, "最近30天各渠道销售额", "reset-1")
    reset_run = _submit(
        client,
        session_id,
        "重新看销售额",
        "reset-2",
        reset_context=True,
    )
    followup_run = _submit(
        client, session_id, "按渠道拆一下", "reset-3", reset_context=False
    )

    assert [call["question"] for call in gateway.calls] == [
        "最近30天各渠道销售额",
        "重新看销售额",
        "按渠道拆一下",
    ]
    reset_model_context = json.loads(gateway.calls[1]["context"] or "{}")
    assert "previous" not in reset_model_context
    assert "reset_context" not in reset_model_context

    followup_model_context = json.loads(gateway.calls[2]["context"] or "{}")
    assert followup_model_context["previous"]["question"] == "重新看销售额"
    assert followup_model_context["previous"]["intent"]["measure"]["aggregation"] == "sum"

    first_snapshot = json.loads(_turn_context(client, session_id, 1) or "{}")
    reset_snapshot = json.loads(_turn_context(client, session_id, 2) or "{}")
    followup_snapshot = json.loads(_turn_context(client, session_id, 3) or "{}")
    assert first_snapshot["reset_context"] is True
    assert reset_snapshot["reset_context"] is True
    assert "previous" not in reset_snapshot
    assert "最近30天各渠道销售额" not in json.dumps(reset_snapshot, ensure_ascii=False)
    assert followup_snapshot["reset_context"] is False
    assert followup_snapshot["previous"]["question"] == "重新看销售额"

    history = client.get(f"/api/v1/sessions/{session_id}/turns").json()
    assert history["total"] == 3
    assert [item["sequence"] for item in history["items"]] == [3, 2, 1]
    assert [item["question"] for item in history["items"]] == [
        "按渠道拆一下",
        "重新看销售额",
        "最近30天各渠道销售额",
    ]
    assert {first_run, reset_run, followup_run} == {
        item["run"]["run_id"] for item in history["items"]
    }
    session = client.get(f"/api/v1/sessions/{session_id}").json()
    assert session["dataset_id"] == dataset_id
    assert session["status"] == "ACTIVE"


def test_reset_context_removes_inherited_date_filter_from_executed_sql(
    ready_client: TestClient,
) -> None:
    """TR-4.2：固定第二轮意图本身无时间条件，reset 后 SQL 不得再带上轮 1 月条件。"""
    client = ready_client
    gateway = FakeGateway(results=[_january_sales_result, _analysis_result])
    client.app.state.model_gateway = gateway
    session_id = client.post(
        "/api/v1/sessions", json={"dataset_id": client.app.state.dataset_id}
    ).json()["session_id"]

    first_run = _submit(client, session_id, "2026年1月销售额", "sql-reset-1")
    second_run = _submit(
        client, session_id, "总销售额是多少", "sql-reset-2", reset_context=True
    )
    first = client.get(f"/api/v1/runs/{first_run}/evidence")
    second = client.get(f"/api/v1/runs/{second_run}/evidence")
    assert first.status_code == second.status_code == 200
    first_sql = first.json()["executed_sql"]
    second_sql = second.json()["executed_sql"]
    # QueryBuilder 使用绑定参数，日期值不会内联；比较 WHERE 日期谓词是否存在。
    assert first_sql.count("?") >= 2
    assert "c_1 >= ?" in first_sql and "c_1 <= ?" in first_sql
    assert "WHERE" not in second_sql
    assert second.json()["query_scope"]["time_range"] is None
    assert second.json()["query_scope"]["available"] is True
    first_result = client.get(f"/api/v1/runs/{first_run}/result").json()
    second_result = client.get(f"/api/v1/runs/{second_run}/result").json()
    # 独立夹具逐行求和：200+150+100+90+500+240+450+0=1730。
    assert first_result["rows"][0][0] == 1730.0
    assert second_result["rows"][0][0] == 1730.0


def test_consecutive_reset_context_each_turn_independent(
    ready_client: TestClient,
) -> None:
    client = ready_client
    gateway = FakeGateway(results=[_analysis_result] * 3)
    client.app.state.model_gateway = gateway
    dataset_id = client.app.state.dataset_id
    session_id = client.post(
        "/api/v1/sessions", json={"dataset_id": dataset_id}
    ).json()["session_id"]

    _submit(client, session_id, "问题一", "reset-consecutive-1")
    _submit(
        client, session_id, "问题二", "reset-consecutive-2", reset_context=False
    )
    # 第三次省略控制字段，验证默认恢复为独立提问，而非沿用第二次的选择。
    _submit(client, session_id, "问题三", "reset-consecutive-3")

    assert "previous" in json.loads(gateway.calls[1]["context"] or "{}")
    assert "previous" not in json.loads(gateway.calls[2]["context"] or "{}")
    snapshots = [
        json.loads(_turn_context(client, session_id, sequence) or "{}")
        for sequence in (1, 2, 3)
    ]
    assert [item["reset_context"] for item in snapshots] == [True, False, True]


# ---------------------------------------------------------------------------
# EX-064：上一轮拒答 → 无继承
# ---------------------------------------------------------------------------


def test_refused_turn_provides_no_context(ready_client: TestClient) -> None:
    client = ready_client
    gateway = FakeGateway(results=[_refusal_result(), _analysis_result])
    client.app.state.model_gateway = gateway

    dataset_id = client.app.state.dataset_id
    session_id = client.post("/api/v1/sessions", json={"dataset_id": dataset_id}).json()[
        "session_id"
    ]
    _submit(client, session_id, "删除所有订单", "t-1")
    _submit(client, session_id, "销售额是多少", "t-2")

    ctx = json.loads(gateway.calls[1]["context"] or "{}")
    assert "previous" not in ctx


# ---------------------------------------------------------------------------
# EX-065：继承源 intent 损坏 → 降级 + context.degraded 事件，不阻塞
# ---------------------------------------------------------------------------


def test_corrupt_previous_degrades_and_records_event(ready_client: TestClient) -> None:
    client = ready_client
    gateway = FakeGateway(results=[_analysis_result, _analysis_result])
    client.app.state.model_gateway = gateway

    dataset_id = client.app.state.dataset_id
    session_id = client.post("/api/v1/sessions", json={"dataset_id": dataset_id}).json()[
        "session_id"
    ]
    run1 = _submit(client, session_id, "最近30天各渠道销售额", "t-1")
    # 注入损坏的 intent_json（模拟历史数据损坏）
    with connect_metadata(client.app.state.metadata_db_path) as conn:
        conn.execute("UPDATE runs SET intent_json = '{ 损坏' WHERE id = ?", (run1,))
    run2 = _submit(
        client, session_id, "按渠道拆一下", "t-2", reset_context=False
    )

    ctx = json.loads(gateway.calls[1]["context"] or "{}")
    assert "previous" not in ctx  # 降级为无上下文
    # 提问照常完成（不阻塞）
    assert client.get(f"/api/v1/runs/{run2}").json()["state"] == "SUCCEEDED"
    # context.degraded 事件有据可查（脱敏：payload 不含快照内容）
    events = client.get(f"/api/v1/runs/{run2}").json()["events"]
    assert any(e["event_type"] == "context.degraded" for e in events)
