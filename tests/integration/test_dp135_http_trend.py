"""DP-135：scripted gateway + 真实 ASGI/worker/history/chart/export。

零真实模型调用。固定意图只替代模型理解，不替代目录校验、安全、执行和结果契约。
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from datapilot.config import Settings
from datapilot.domain.schemas import AnalysisIntent, ModelOutput
from datapilot.domain.schemas.common import SCHEMA_VERSION
from datapilot.infrastructure.model.gateway import ModelResult
from tests.conftest import make_test_client

CSV_SHA = "cef8ab9caf99bd9bf5ec159ad8bfee337c50bafc380d457c3d2d17701d3d6353"


class ScriptedGateway:
    scripted_model = True

    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def analyze(self, question, catalog, **kwargs):
        self.calls.append(question)
        response = self.responses.pop(0)
        return response(catalog) if callable(response) else response


def _model_result(intent):
    return ModelResult(
        output=ModelOutput(
            schema_version=SCHEMA_VERSION, outcome="analysis", analysis=intent
        ),
        model_id="dp135-scripted", prompt_id="intent.parse_intent",
        prompt_version="v14", prompt_sha256="0" * 64,
        duration_ms=0, usage={}, raw_text="{}",
    )


def _intent(catalog, grain="month", relative=None, legacy=False, *, empty_filter=False, extra_dimension=False, non_date_grain=False):
    amount = next(f for f in catalog.fields if f.name == "商品净销售额(元)")
    date_field = next(f for f in catalog.fields if f.name == "交易日期")
    channel = next(f for f in catalog.fields if f.name == "渠道")
    if legacy:
        dimensions = [{"field_id": channel.field_id}]
    elif non_date_grain:
        dimensions = [{"field_id": amount.field_id, "grain": grain}]
    else:
        dimensions = [{"field_id": date_field.field_id, "grain": grain}]
    time_range = None
    if relative:
        value, unit = relative
        time_range = {
            "kind": "relative", "field_id": date_field.field_id,
            "value": value, "unit": unit, "anchor": "dataset_max_date",
        }
    filters = []
    if empty_filter:
        filters.append({"field_id": channel.field_id, "op": "eq", "value": "不存在的渠道"})
    if extra_dimension:
        dimensions.append({"field_id": channel.field_id})
    return _model_result(AnalysisIntent.model_validate({
        "schema_version": SCHEMA_VERSION, "dataset_id": catalog.dataset_id,
        "measure": {"kind": "field", "field_id": amount.field_id, "aggregation": "sum"},
        "dimensions": dimensions, "time_range": time_range,
        "filters": filters, "order_by": [], "limit": None,
    }))


@pytest.fixture
def trend_client(tmp_path: Path):
    raw = os.environ.get("DP135_REAL_CSV_PATH")
    if not raw:
        pytest.skip("设置 DP135_REAL_CSV_PATH 后运行 DP-135 HTTP 验收")
    source = Path(raw)
    if hashlib.sha256(source.read_bytes()).hexdigest() != CSV_SHA:
        raise AssertionError("DP135 CSV hash mismatch")
    client = make_test_client(Settings(workspace_root=tmp_path))
    with client:
        with source.open("rb") as handle:
            upload = client.post("/api/v1/uploads", files={"file": ("dp135.csv", handle, "text/csv")})
        assert upload.status_code in {200, 201}, upload.text
        confirmed = client.post(
            f"/api/v1/uploads/{upload.json()['upload_id']}/confirm",
            json={"name": "DP135 趋势固定数据"},
        )
        assert confirmed.status_code in {200, 201}, confirmed.text
        dataset_id = confirmed.json()["dataset_id"]
        session = client.post("/api/v1/sessions", json={"dataset_id": dataset_id})
        assert session.status_code in {200, 201}, session.text
        client.app.state.dp135_session_id = session.json()["session_id"]
        yield client


def _submit(client: TestClient, key: str) -> str:
    response = client.post(
        f"/api/v1/sessions/{client.app.state.dp135_session_id}/turns",
        json={"question": "DP135 固定意图", "client_turn_id": key},
    )
    assert response.status_code == 202, response.text
    return response.json()["run_id"]


def _result(client, run_id):
    response = client.get(f"/api/v1/runs/{run_id}/result")
    assert response.status_code == 200, response.text
    return response.json()


def test_scripted_http_month_week_quarter_range_history_chart_and_export(trend_client):
    client = trend_client
    scenarios = [
        ("m", "month", None, 15),
        ("w", "week", None, 64),
        ("q", "quarter", None, 6),
        ("m30", "month", (30, "day"), 2),
        ("legacy", "month", None, 6),
    ]
    gateway = ScriptedGateway([
        lambda c, grain=grain, relative=relative, legacy=(key == "legacy"): _intent(
            c, grain=grain, relative=relative, legacy=legacy
        )
        for key, grain, relative, _ in scenarios
    ])
    client.app.state.model_gateway = gateway
    evidence = []
    run_ids = []
    for key, grain, relative, expected_rows in scenarios:
        run_id = _submit(client, f"dp135-{key}")
        run_ids.append(run_id)
        run = client.get(f"/api/v1/runs/{run_id}").json()
        assert run["state"] == "SUCCEEDED", run.get("error")
        result = _result(client, run_id)
        assert result["row_count"] == expected_rows
        if key != "legacy":
            period = result["columns"][0]
            assert period["semantic"] == "time_period"
            assert period["time_grain"] == grain
            assert result["answer_total_row_count"] == expected_rows
            chart = client.get(f"/api/v1/runs/{run_id}/chart").json()
            assert chart["available"] is True, chart
            assert chart["chart_type"] == "line"
        else:
            assert "semantic" not in result["columns"][0]
            assert "time_grain" not in result["columns"][0]

        exported = client.post(f"/api/v1/runs/{run_id}/exports")
        assert exported.status_code in {200, 201, 202}, exported.text
        evidence.append({"key": key, "run_id": run_id, "rows": result["row_count"]})

    history = client.get(
        f"/api/v1/sessions/{client.app.state.dp135_session_id}/turns"
    ).json()["items"]
    assert [item["run"]["run_id"] for item in history] == list(reversed(run_ids))
    assert len(gateway.calls) == 5
    print("DP135_HTTP_EVIDENCE " + json.dumps({
        "model_calls": 0, "scripted_intent_calls": len(gateway.calls),
        "runs": evidence, "history": len(history),
    }, ensure_ascii=False))


def test_scripted_http_empty_and_unsupported_intents(trend_client):
    client = trend_client
    gateway = ScriptedGateway([
        lambda c: _intent(c, empty_filter=True),
        lambda c: _intent(c, extra_dimension=True),
        lambda c: _intent(c, non_date_grain=True),
    ])
    client.app.state.model_gateway = gateway

    empty_id = _submit(client, "dp135-empty")
    empty_run = client.get(f"/api/v1/runs/{empty_id}").json()
    assert empty_run["state"] == "EMPTY", empty_run.get("error")
    empty_result = _result(client, empty_id)
    assert empty_result["rows"] == []
    assert empty_result["answer_total_row_count"] == 0
    assert empty_result["answer_total_known"] is True

    rejected_id = _submit(client, "dp135-extra-dim")
    rejected = client.get(f"/api/v1/runs/{rejected_id}").json()
    assert rejected["state"] == "FAILED"
    assert rejected["error"]["code"] in {"QUERY_BUILD_FAILED", "SEMANTIC_VALIDATION_FAILED"}
    assert not rejected.get("result_available")

    non_date_id = _submit(client, "dp135-non-date-grain")
    non_date = client.get(f"/api/v1/runs/{non_date_id}").json()
    assert non_date["state"] == "FAILED"
    assert non_date["error"]["code"] in {"QUERY_BUILD_FAILED", "SEMANTIC_VALIDATION_FAILED"}
    assert non_date["error"]["message"] == "无法生成查询"
    assert "Traceback" not in json.dumps(non_date, ensure_ascii=False)
    assert not non_date.get("result_available")


def test_invalid_grain_is_rejected_before_model_or_query():
    with pytest.raises(ValidationError):
        AnalysisIntent.model_validate({
            "schema_version": SCHEMA_VERSION, "dataset_id": "ds",
            "measure": {"kind": "rows"},
            "dimensions": [{"field_id": "d", "grain": "year"}],
        })
