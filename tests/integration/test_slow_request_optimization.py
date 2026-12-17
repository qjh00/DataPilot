"""DP-126 慢请求优化：调度、用量归因与非关键收尾顺序。

全部使用假模型和真实本地 SQLite/QueryWorker，不发起真实模型请求。
"""

from __future__ import annotations

import asyncio
import sqlite3
from types import SimpleNamespace

from fastapi import BackgroundTasks

from datapilot.api import sessions as sessions_api
from datapilot.api.sessions import SubmitTurnRequest
from datapilot.domain.schemas import AnalysisIntent, ModelOutput
from datapilot.domain.schemas.common import SCHEMA_VERSION
from datapilot.infrastructure.model.gateway import ModelResult
from datapilot.services.explanation_service import ExplanationService
from tests.integration.test_analysis_run import (
    FakeGateway,
    _analysis_result,
    _app,
    _create_session,
    _model_result,
    _submit_turn,
    _upload_and_confirm,
)


def _db_events(db_path, run_id: str) -> list[dict]:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        return [
            dict(row)
            for row in conn.execute(
                "SELECT event_type, payload_json FROM run_events"
                " WHERE run_id=? ORDER BY sequence",
                (run_id,),
            )
        ]
    finally:
        conn.close()


def test_intent_model_usage_is_recorded_on_run(tmp_path, built_fixtures) -> None:
    fixture_dir, _ = built_fixtures
    with _app(tmp_path) as client:
        dataset_id = _upload_and_confirm(client, fixture_dir)
        result = _analysis_result_for_usage(client, dataset_id)
        client.app.state.model_gateway = FakeGateway(result=result)
        session_id = _create_session(client, dataset_id)
        run_id = _submit_turn(client, session_id, "销售额合计", "perf-usage-1").json()[
            "run_id"
        ]
        run = client.get(f"/api/v1/runs/{run_id}").json()
        assert run["state"] == "SUCCEEDED"

    events = _db_events(tmp_path / "data" / "metadata.db", run_id)
    calls = [e for e in events if e["event_type"] == "model.call"]
    intent = [e for e in calls if '"stage": "intent"' in e["payload_json"]]
    assert len(intent) == 1
    assert '"prompt_tokens": 11' in intent[0]["payload_json"]
    assert '"completion_tokens": 22' in intent[0]["payload_json"]
    assert '"cached_tokens": 7' in intent[0]["payload_json"]
    assert '"prompt_version": "v1"' in intent[0]["payload_json"]


def _analysis_result_for_usage(client, dataset_id: str) -> ModelResult:
    # 通过真实目录构造合法意图，避免测试绕过字段解析。
    from datapilot.repositories.metadata_repository import MetadataRepository
    from datapilot.infrastructure.db.connection import connect_metadata
    from datapilot.domain.catalog import CatalogField, DatasetCatalog

    with connect_metadata(client.app.state.metadata_db_path) as conn:
        fields = MetadataRepository(conn).list_dataset_fields(dataset_id)
    amount = next(f for f in fields if f.source_name == "amount")
    catalog = DatasetCatalog(
        dataset_id=dataset_id,
        fields=(CatalogField(amount.id, amount.source_name, "number"),),
        metrics=(),
    )
    result = _analysis_result(catalog)
    return ModelResult(
        output=result.output,
        model_id=result.model_id,
        prompt_id=result.prompt_id,
        prompt_version=result.prompt_version,
        prompt_sha256=result.prompt_sha256,
        duration_ms=123,
        usage={
            "prompt_tokens": 11,
            "completion_tokens": 22,
            "total_tokens": 33,
            "cached_tokens": 7,
        },
        raw_text=result.raw_text,
    )


def test_chart_finishes_before_on_demand_explanation_model_call(
    tmp_path, built_fixtures, monkeypatch
) -> None:
    fixture_dir, _ = built_fixtures
    observed: list[bool] = []

    with _app(tmp_path) as client:
        dataset_id = _upload_and_confirm(client, fixture_dir)
        client.app.state.model_gateway = FakeGateway(
            factory=lambda catalog: _analysis_result(catalog)
        )
        session_id = _create_session(client, dataset_id)
        db_path = client.app.state.metadata_db_path

        original = ExplanationService.generate_and_validate

        def check_chart_first(service, **kwargs):
            events = _db_events(db_path, kwargs["run_id"])
            observed.append(
                any(e["event_type"].startswith("chart.") for e in events)
            )
            return None, "model_timeout"

        monkeypatch.setattr(
            ExplanationService, "generate_and_validate", check_chart_first
        )
        run_id = _submit_turn(client, session_id, "销售额合计", "perf-order-1").json()[
            "run_id"
        ]
        assert client.get(f"/api/v1/runs/{run_id}").json()["state"] == "SUCCEEDED"
        assert observed == [], "FR-074：首查不得自动调用解释模型"
        generated = client.post(f"/api/v1/runs/{run_id}/explanation")
        assert generated.status_code == 200
        assert generated.json()["status"] == "unavailable"
        assert original is not None

    assert observed == [True], "按需解释模型调用前必须已经完成图表收尾"


def test_submit_turn_schedules_new_run_without_inline_execution(monkeypatch) -> None:
    class Conversation:
        def submit_turn(
            self, session_id, question, client_turn_id, *, reset_context=False
        ):
            return "run-scheduled", True

    class Orchestrator:
        def __init__(self) -> None:
            self.calls: list[str] = []

        def execute_run(self, run_id: str) -> None:
            self.calls.append(run_id)

    class Dispatcher:
        def run_and_wait(self, func, run_id):
            func(run_id)

    orchestrator = Orchestrator()
    monkeypatch.setattr(sessions_api, "_conversation_service", lambda request: Conversation())
    monkeypatch.setattr(sessions_api, "_orchestrator", lambda request: orchestrator)
    request = SimpleNamespace(
        app=SimpleNamespace(state=SimpleNamespace(analysis_dispatcher=Dispatcher()))
    )
    tasks = BackgroundTasks()

    response = sessions_api.submit_turn(
        "session-1",
        SubmitTurnRequest(question="销售额", client_turn_id="turn-1"),
        request,
        actor=object(),
        guard_actor=object(),
        background_tasks=tasks,
    )

    assert response.status_code == 202
    assert response.body == b'{"run_id":"run-scheduled"}'
    assert orchestrator.calls == []
    asyncio.run(tasks())
    assert orchestrator.calls == ["run-scheduled"]
