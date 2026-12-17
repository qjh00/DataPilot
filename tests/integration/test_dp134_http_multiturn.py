"""DP-134：scripted model + 真实 HTTP ASGI 编排的 T-002/T-006 执行链。

重要边界：模型输出由测试脚本固定，零 Token；鉴权、会话、澄清、调度、
QueryPolicy、SQLite worker、结果和 history 都是真实实现。本文件不是真实 AI Evals。
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from datapilot.domain.catalog import DatasetCatalog
from datapilot.domain.schemas import (
    AnalysisIntent,
    ClarificationQuestion,
    ClarificationRequest,
    ModelOutput,
)
from datapilot.domain.schemas.common import SCHEMA_VERSION
from datapilot.infrastructure.model.gateway import ModelResult
from tests.conftest import make_test_client
from datapilot.config import Settings

CSV_SHA256 = "cef8ab9caf99bd9bf5ec159ad8bfee337c50bafc380d457c3d2d17701d3d6353"


def _result(output: ModelOutput) -> ModelResult:
    return ModelResult(
        output=output,
        model_id="dp134-scripted-gateway",
        prompt_id="intent.parse_intent",
        prompt_version="v14",
        prompt_sha256="0" * 64,
        duration_ms=0,
        usage={},
        raw_text="{}",
    )


def _intent(catalog: DatasetCatalog, *, days: int | None, by_channel: bool):
    amount = next(f for f in catalog.fields if f.name == "商品净销售额(元)")
    trade_date = next(f for f in catalog.fields if f.name == "交易日期")
    channel = next(f for f in catalog.fields if f.name == "渠道")
    return AnalysisIntent.model_validate(
        {
            "schema_version": SCHEMA_VERSION,
            "dataset_id": catalog.dataset_id,
            "measure": {"kind": "field", "field_id": amount.field_id, "aggregation": "sum"},
            "dimensions": [{"field_id": channel.field_id}] if by_channel else [],
            "time_range": None if days is None else {
                "kind": "relative",
                "field_id": trade_date.field_id,
                "value": days,
                "unit": "day",
                "anchor": "dataset_max_date",
            },
            "filters": [],
            "order_by": [],
            "limit": None,
        }
    )


def _analysis(catalog, *, days=None, by_channel=True):
    return _result(ModelOutput(
        schema_version=SCHEMA_VERSION,
        outcome="analysis",
        analysis=_intent(catalog, days=days, by_channel=by_channel),
    ))


def _clarification(catalog):
    amount = next(f for f in catalog.fields if f.name == "商品净销售额(元)")
    return _result(ModelOutput(
        schema_version=SCHEMA_VERSION,
        outcome="clarification",
        clarification=ClarificationRequest(
            schema_version=SCHEMA_VERSION,
            missing=["metric"],
            questions=[ClarificationQuestion(
                question_id="q_metric",
                text="请选择销售指标",
                kind="single_choice",
                option_ids=[amount.field_id],
            )],
        ),
    ))


class ScriptedGateway:
    scripted_model = True

    def __init__(self, responses):
        self._responses = list(responses)
        self.calls = []

    def analyze(self, question: str, catalog: DatasetCatalog, **kwargs):
        self.calls.append({"question": question, "context": kwargs.get("context", "")})
        response = self._responses.pop(0)
        return response(catalog) if callable(response) else response


@pytest.fixture
def real_csv_client(tmp_path: Path):
    raw_path = os.environ.get("DP134_REAL_CSV_PATH")
    if not raw_path:
        pytest.skip("设置 DP134_REAL_CSV_PATH 后执行真实 CSV HTTP 编排")
    source = Path(raw_path)
    if hashlib.sha256(source.read_bytes()).hexdigest() != CSV_SHA256:
        raise AssertionError("DP134_REAL_CSV_PATH 的 SHA-256 不匹配")

    client = make_test_client(Settings(workspace_root=tmp_path))
    with client:
        with source.open("rb") as handle:
            upload = client.post(
                "/api/v1/uploads",
                files={"file": ("dp134_source.csv", handle, "text/csv")},
            )
        assert upload.status_code in {200, 201}, upload.text
        upload_id = upload.json()["upload_id"]
        confirmed = client.post(
            f"/api/v1/uploads/{upload_id}/confirm", json={"name": "DP134 固定销售数据"}
        )
        assert confirmed.status_code in {200, 201}, confirmed.text
        dataset_id = confirmed.json()["dataset_id"]
        session = client.post("/api/v1/sessions", json={"dataset_id": dataset_id})
        assert session.status_code in {200, 201}, session.text
        session_id = session.json()["session_id"]
        client.app.state.dp134_dataset_id = dataset_id
        client.app.state.dp134_session_id = session_id
        yield client


def _submit(client: TestClient, turn_id: str) -> str:
    response = client.post(
        f"/api/v1/sessions/{client.app.state.dp134_session_id}/turns",
        json={"question": "DP134 固定意图问题", "client_turn_id": turn_id},
    )
    assert response.status_code == 202, response.text
    return response.json()["run_id"]


def _run(client: TestClient, run_id: str) -> dict[str, Any]:
    response = client.get(f"/api/v1/runs/{run_id}")
    assert response.status_code == 200, response.text
    return response.json()


def test_t002_scripted_two_turn_relative_time_http(real_csv_client):
    client = real_csv_client
    gateway = ScriptedGateway([
        lambda cat: _analysis(cat, days=None, by_channel=True),
        lambda cat: _analysis(cat, days=7, by_channel=True),
    ])
    client.app.state.model_gateway = gateway

    first_id = _submit(client, "dp134-t002-r1")
    first = _run(client, first_id)
    assert first["state"] == "SUCCEEDED", first.get("error")

    second_id = _submit(client, "dp134-t002-r2")
    second = _run(client, second_id)
    assert second["state"] == "SUCCEEDED", second.get("error")
    assert second.get("error_code") is None

    result = client.get(f"/api/v1/runs/{second_id}/result")
    assert result.status_code == 200, result.text
    payload = result.json()
    actual = {row[0]: pytest.approx(float(row[1]), abs=0.02) for row in payload["rows"]}
    expected = {
        "京东": 9283.92,
        "天猫": 16094.52,
        "抖音商城": 5767.91,
        "拼多多": 7184.36,
        "淘宝": 16699.87,
        "自营商城": 3048.19,
    }
    assert actual == expected
    assert payload["answer_total_row_count"] == 6

    history = client.get(
        f"/api/v1/sessions/{client.app.state.dp134_session_id}/turns"
    ).json()["items"]
    # 既有 GET turns 契约为最新在前（sequence DESC），不是时间正序。
    assert [item["run"]["run_id"] for item in history] == [second_id, first_id]
    assert [item["sequence"] for item in history] == [2, 1]
    assert len(gateway.calls) == 2
    print("DP134_ASGI_EVIDENCE " + json.dumps({
        "scenario": "T-002",
        "model_gateway": "scripted",
        "runs": [
            {"run_id": first_id, "state": first["state"]},
            {"run_id": second_id, "state": second["state"], "error_code": second.get("error_code")},
        ],
        "answer_rows": payload["row_count"],
        "answer_total_row_count": payload["answer_total_row_count"],
        "amounts_by_channel": {row[0]: round(float(row[1]), 2) for row in payload["rows"]},
        "history_run_ids": [item["run"]["run_id"] for item in history],
        "history_sequences": [item["sequence"] for item in history],
    }, ensure_ascii=False), flush=True)


def test_t006_scripted_clarify_resume_30_days_http(real_csv_client):
    client = real_csv_client
    dataset_id = client.app.state.dp134_dataset_id
    detail = client.get(f"/api/v1/datasets/{dataset_id}").json()
    amount_id = next(f["id"] for f in detail["fields"] if f["source_name"] == "商品净销售额(元)")
    gateway = ScriptedGateway([
        _clarification,
        lambda cat: _analysis(cat, days=30, by_channel=False),
    ])
    client.app.state.model_gateway = gateway

    run_id = _submit(client, "dp134-t006-r1")
    pending = _run(client, run_id)
    assert pending["state"] == "PENDING_CLARIFICATION", pending.get("error")
    question = pending["clarification_json"]["questions"][0]

    clarified = client.post(
        f"/api/v1/runs/{run_id}/clarify",
        json={"answers": [{"question_id": question["question_id"], "option_id": amount_id}]},
    )
    assert clarified.status_code == 202, clarified.text
    assert clarified.json()["run_id"] == run_id

    final = _run(client, run_id)
    assert final["state"] == "SUCCEEDED", final.get("error")
    assert final["clarification_round"] == 1
    event_types = {event["event_type"] for event in final["events"]}
    assert "run.clarification_answered" in event_types
    assert "clarification.resumed" in event_types

    result = client.get(f"/api/v1/runs/{run_id}/result").json()
    assert result["row_count"] == 1
    assert float(result["rows"][0][0]) == pytest.approx(219803.13, abs=0.02)

    history = client.get(
        f"/api/v1/sessions/{client.app.state.dp134_session_id}/turns"
    ).json()["items"]
    assert len(history) == 1
    assert history[0]["run"]["run_id"] == run_id
    assert len(gateway.calls) == 2
    print("DP134_ASGI_EVIDENCE " + json.dumps({
        "scenario": "T-006",
        "model_gateway": "scripted",
        "run_id": run_id,
        "before_clarification_state": pending["state"],
        "final_state": final["state"],
        "clarification_round": final["clarification_round"],
        "events": ["run.clarification_answered", "clarification.resumed"],
        "answer_rows": result["row_count"],
        "total_amount": round(float(result["rows"][0][0]), 2),
        "history_run_ids": [item["run"]["run_id"] for item in history],
    }, ensure_ascii=False), flush=True)
