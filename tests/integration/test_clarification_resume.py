"""DP-089 集成测试：澄清结构化应答 + 同 run 恢复（FR-066 子能力 D）。

覆盖：BR-079（答案校验）、BR-080（同 run 恢复 + 2 轮上限）、EX-068（非法答案）、
BR-077（问答事件可审计）、澄清问答进入重解析上下文（提示词 v11 输入侧）。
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
    ClarificationQuestion,
    ClarificationRequest,
    FieldMeasure,
    ModelOutput,
    RefusalRequest,
)
from datapilot.domain.schemas.common import SCHEMA_VERSION
from datapilot.infrastructure.db.connection import connect_metadata
from datapilot.infrastructure.model.gateway import ModelResult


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


def _clar_result(catalog: DatasetCatalog) -> ModelResult:
    """缺指标的澄清：选项用真实字段 ID（与生产口径一致）。"""
    amount = next(f for f in catalog.fields if f.name == "amount")
    clar = ClarificationRequest(
        schema_version=SCHEMA_VERSION,
        missing=["metric"],
        questions=[
            ClarificationQuestion(
                question_id="q1",
                text="要查询哪个指标？",
                kind="single_choice",
                option_ids=[amount.field_id],
            )
        ],
    )
    return _model_result(
        ModelOutput(
            schema_version=SCHEMA_VERSION,
            outcome="clarification",
            clarification=clar,
        )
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
    """按序返回结果；元素可为 callable(catalog) 工厂。"""

    def __init__(self, results: list[Any]) -> None:
        self._results = list(results)
        self.calls: list[dict[str, Any]] = []

    def analyze(self, question: str, catalog: DatasetCatalog, **kwargs) -> ModelResult:
        self.calls.append({"question": question, "context": kwargs.get("context", "")})
        item = self._results.pop(0)
        return item(catalog) if callable(item) else item


@pytest.fixture
def ready_client(tmp_path: Path, built_fixtures):
    fixture_dir, _ = built_fixtures
    client = make_test_client(Settings(workspace_root=tmp_path))
    with client:
        upload = client.post(
            "/api/v1/uploads",
            files={
                "file": (
                    "clean_small.csv",
                    (fixture_dir / "clean_small.csv").read_bytes(),
                    "text/csv",
                )
            },
        ).json()
        dataset_id = client.post(
            f"/api/v1/uploads/{upload['upload_id']}/confirm", json={"name": "订单数据"}
        ).json()["dataset_id"]
        client.app.state.dataset_id = dataset_id
        session_id = client.post(
            "/api/v1/sessions", json={"dataset_id": dataset_id}
        ).json()["session_id"]
        client.app.state.session_id = session_id
        yield client


def _submit(
    client: TestClient,
    question: str,
    turn: str,
    *,
    reset_context: bool | None = None,
) -> str:
    body = {"question": question, "client_turn_id": turn}
    if reset_context is not None:
        body["reset_context"] = reset_context
    resp = client.post(
        f"/api/v1/sessions/{client.app.state.session_id}/turns",
        json=body,
    )
    assert resp.status_code == 202, resp.text
    return resp.json()["run_id"]


def _field_id_by_name(client: TestClient, name: str) -> str:
    detail = client.get(f"/api/v1/datasets/{client.app.state.dataset_id}").json()
    return next(f["id"] for f in detail["fields"] if f["source_name"] == name)


# ---------------------------------------------------------------------------
# BR-080：同 run 恢复
# ---------------------------------------------------------------------------


def test_clarify_resume_same_run_succeeds(ready_client: TestClient) -> None:
    client = ready_client
    gateway = FakeGateway([_clar_result, _analysis_result])
    client.app.state.model_gateway = gateway

    run_id = _submit(client, "最近的销售情况怎么样？", "c-1")
    assert client.get(f"/api/v1/runs/{run_id}").json()["state"] == "PENDING_CLARIFICATION"

    amount_id = _field_id_by_name(client, "amount")
    resp = client.post(
        f"/api/v1/runs/{run_id}/clarify",
        json={"answers": [{"question_id": "q1", "option_id": amount_id}]},
    )
    assert resp.status_code == 202, resp.text
    assert resp.json()["run_id"] == run_id

    run = client.get(f"/api/v1/runs/{run_id}").json()
    # 同 run 恢复并成功，不创建新 run
    assert run["state"] == "SUCCEEDED"
    assert run["clarification_round"] == 1

    # BR-077：问答事件可审计（question_id/option_id + 问题/目录标签）
    answered = [e for e in run["events"] if e["event_type"] == "run.clarification_answered"]
    assert len(answered) == 1
    payload = answered[0]["payload"]
    assert payload["answers"][0]["question_id"] == "q1"
    assert payload["answers"][0]["option_id"] == amount_id
    assert payload["answers"][0]["question"] == "要查询哪个指标？"

    # 重解析上下文含澄清问答块（提示词 v11【澄清问答使用规则】输入）
    ctx = json.loads(gateway.calls[1]["context"] or "{}")
    assert ctx["clarifications"][0]["question"] == "要查询哪个指标？"
    assert ctx["clarifications"][0]["answer"] == "amount"  # label = source_name


# ---------------------------------------------------------------------------
# BR-080：2 轮上限 → REFUSED(NEED_MORE_INFO)
# ---------------------------------------------------------------------------


def test_two_round_limit_refuses(ready_client: TestClient) -> None:
    client = ready_client
    gateway = FakeGateway([_clar_result, _clar_result, _clar_result])
    client.app.state.model_gateway = gateway

    run_id = _submit(client, "最近的销售情况怎么样？", "c-2")
    amount_id = _field_id_by_name(client, "amount")
    answer = {"answers": [{"question_id": "q1", "option_id": amount_id}]}

    # 第 1 轮应答 → 仍澄清（round 2）
    assert client.post(f"/api/v1/runs/{run_id}/clarify", json=answer).status_code == 202
    run = client.get(f"/api/v1/runs/{run_id}").json()
    assert run["state"] == "PENDING_CLARIFICATION"
    assert run["clarification_round"] == 2

    # 第 2 轮应答 → 模型第 3 次澄清 → 超限 REFUSED(NEED_MORE_INFO)
    assert client.post(f"/api/v1/runs/{run_id}/clarify", json=answer).status_code == 202
    run = client.get(f"/api/v1/runs/{run_id}").json()
    assert run["state"] == "REFUSED"
    assert run["error"]["code"] == "NEED_MORE_INFO"
    types = [e["event_type"] for e in run["events"]]
    assert "run.max_clarification_exceeded" in types
    assert types.count("run.clarification_answered") == 2

    # 超限后不可再应答
    assert client.post(f"/api/v1/runs/{run_id}/clarify", json=answer).status_code == 409


# ---------------------------------------------------------------------------
# BR-079 / EX-068：非法答案
# ---------------------------------------------------------------------------


def test_invalid_option_rejected_state_unchanged(ready_client: TestClient) -> None:
    client = ready_client
    gateway = FakeGateway([_clar_result, _analysis_result])
    client.app.state.model_gateway = gateway

    run_id = _submit(client, "最近的销售情况怎么样？", "c-3")
    resp = client.post(
        f"/api/v1/runs/{run_id}/clarify",
        json={"answers": [{"question_id": "q1", "option_id": "not-a-field"}]},
    )
    assert resp.status_code == 422
    run = client.get(f"/api/v1/runs/{run_id}").json()
    assert run["state"] == "PENDING_CLARIFICATION"  # 状态不变，可重新应答


def test_missing_answer_rejected(ready_client: TestClient) -> None:
    client = ready_client
    client.app.state.model_gateway = FakeGateway([_clar_result, _analysis_result])
    run_id = _submit(client, "最近的销售情况怎么样？", "c-4")
    resp = client.post(f"/api/v1/runs/{run_id}/clarify", json={"answers": []})
    assert resp.status_code == 422
    assert client.get(f"/api/v1/runs/{run_id}").json()["state"] == "PENDING_CLARIFICATION"


def test_clarify_on_non_pending_run_409(ready_client: TestClient) -> None:
    client = ready_client
    client.app.state.model_gateway = FakeGateway([_analysis_result])
    run_id = _submit(client, "所有订单的销售金额合计是多少？", "c-5")
    assert client.get(f"/api/v1/runs/{run_id}").json()["state"] == "SUCCEEDED"
    resp = client.post(
        f"/api/v1/runs/{run_id}/clarify",
        json={"answers": [{"question_id": "q1", "option_id": "x"}]},
    )
    assert resp.status_code == 409


def test_clarify_unknown_run_404(ready_client: TestClient) -> None:
    resp = ready_client.post(
        "/api/v1/runs/not-exist/clarify",
        json={"answers": [{"question_id": "q1", "option_id": "x"}]},
    )
    assert resp.status_code == 404


# ---------------------------------------------------------------------------
# EX-064：应答后重解析上下文叠加多轮继承（previous 仍在）
# ---------------------------------------------------------------------------


def test_resume_context_keeps_previous(ready_client: TestClient) -> None:
    """首轮成功 → 第二轮澄清 → 应答后重解析：上下文同时含 previous 与 clarifications。"""
    client = ready_client
    gateway = FakeGateway([_analysis_result, _clar_result, _analysis_result])
    client.app.state.model_gateway = gateway

    _submit(client, "所有订单的销售金额合计是多少？", "c-6")
    # 本用例专门验证“显式继承 + 同 run 澄清”；UI11 默认已改为不继承。
    run2 = _submit(client, "按渠道拆一下？", "c-7", reset_context=False)
    amount_id = _field_id_by_name(client, "amount")
    assert (
        client.post(
            f"/api/v1/runs/{run2}/clarify",
            json={"answers": [{"question_id": "q1", "option_id": amount_id}]},
        ).status_code
        == 202
    )
    ctx = json.loads(gateway.calls[2]["context"] or "{}")
    assert ctx["previous"]["question"] == "所有订单的销售金额合计是多少？"
    assert ctx["clarifications"][0]["answer"] == "amount"


def test_reset_context_keeps_same_run_clarification_on_resume(
    ready_client: TestClient,
) -> None:
    """FR-20：reset 只屏蔽 previous，不清空本 run 已确认答案。"""
    client = ready_client
    gateway = FakeGateway([_analysis_result, _clar_result, _analysis_result])
    client.app.state.model_gateway = gateway

    _submit(client, "所有订单的销售金额合计是多少？", "c-reset-previous")
    run2 = _submit(
        client,
        "按渠道拆一下？",
        "c-reset-clarify",
        reset_context=True,
    )
    amount_id = _field_id_by_name(client, "amount")
    resp = client.post(
        f"/api/v1/runs/{run2}/clarify",
        json={"answers": [{"question_id": "q1", "option_id": amount_id}]},
    )
    assert resp.status_code == 202, resp.text
    assert resp.json()["run_id"] == run2

    ctx = json.loads(gateway.calls[2]["context"] or "{}")
    assert "previous" not in ctx
    assert "reset_context" not in ctx
    assert ctx["clarifications"][0]["question"] == "要查询哪个指标？"
    assert ctx["clarifications"][0]["answer"] == "amount"

    run = client.get(f"/api/v1/runs/{run2}").json()
    assert run["state"] == "SUCCEEDED"
    answered = [
        event
        for event in run["events"]
        if event["event_type"] == "run.clarification_answered"
    ]
    assert len(answered) == 1
