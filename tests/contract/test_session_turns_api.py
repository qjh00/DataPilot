"""DP-087 契约测试：GET /sessions/{id}/turns 会话历史（FR-066 子能力 B）。

覆盖：分页列表契约、脱敏口径（BR-078：无 executed_sql/intent 明文）、
EX-066（结果产物缺失时 result_available=false 不报 500）、404。
"""

from __future__ import annotations

from tests.conftest import make_test_client

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from datapilot.app import create_app
from datapilot.config import Settings
from datapilot.domain.catalog import DatasetCatalog
from datapilot.domain.schemas import AnalysisIntent, FieldMeasure, ModelOutput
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


class FakeGateway:
    def __init__(self) -> None:
        self.calls = 0

    def analyze(self, question, catalog: DatasetCatalog, **kwargs) -> ModelResult:
        self.calls += 1
        field = next(f for f in catalog.fields if f.name == "amount")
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
        return _model_result(
            ModelOutput(
                schema_version=SCHEMA_VERSION, outcome="analysis", analysis=intent
            )
        )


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
        client.app.state.model_gateway = FakeGateway()
        session_id = client.post(
            "/api/v1/sessions", json={"dataset_id": dataset_id}
        ).json()["session_id"]
        client.app.state.session_id = session_id
        yield client


def _submit(client: TestClient, question: str, turn: str) -> str:
    resp = client.post(
        f"/api/v1/sessions/{client.app.state.session_id}/turns",
        json={"question": question, "client_turn_id": turn},
    )
    assert resp.status_code == 202, resp.text
    return resp.json()["run_id"]


# ---------------------------------------------------------------------------
# UI10 FR-20/21：reset_context 请求契约
# ---------------------------------------------------------------------------


def test_omitted_inherit_context_defaults_to_independent_turn(
    ready_client: TestClient,
) -> None:
    client = ready_client
    resp = client.post(
        f"/api/v1/sessions/{client.app.state.session_id}/turns",
        json={"question": "默认独立提问", "client_turn_id": "inherit-default"},
    )
    assert resp.status_code == 202, resp.text
    run_id = resp.json()["run_id"]
    with connect_metadata(client.app.state.metadata_db_path) as conn:
        row = conn.execute(
            "SELECT t.context_snapshot_json FROM conversation_turns t"
            " JOIN runs r ON r.turn_id = t.id WHERE r.id = ?",
            (run_id,),
        ).fetchone()
    snapshot = json.loads(row["context_snapshot_json"])
    assert snapshot["reset_context"] is True
    assert "previous" not in snapshot


def test_inherit_context_true_is_accepted_and_recorded(
    ready_client: TestClient,
) -> None:
    client = ready_client
    resp = client.post(
        f"/api/v1/sessions/{client.app.state.session_id}/turns",
        json={
            "question": "继承上一轮",
            "client_turn_id": "inherit-true",
            "inherit_context": True,
        },
    )
    assert resp.status_code == 202, resp.text
    run_id = resp.json()["run_id"]
    with connect_metadata(client.app.state.metadata_db_path) as conn:
        row = conn.execute(
            "SELECT t.context_snapshot_json FROM conversation_turns t"
            " JOIN runs r ON r.turn_id = t.id WHERE r.id = ?",
            (run_id,),
        ).fetchone()
    snapshot = json.loads(row["context_snapshot_json"])
    assert snapshot["reset_context"] is False


def test_conflicting_inherit_and_reset_controls_are_rejected(
    ready_client: TestClient,
) -> None:
    client = ready_client
    resp = client.post(
        f"/api/v1/sessions/{client.app.state.session_id}/turns",
        json={
            "question": "冲突控制",
            "client_turn_id": "inherit-conflict",
            "inherit_context": True,
            "reset_context": True,
        },
    )
    assert resp.status_code == 422, resp.text


def test_reset_context_true_accepted_and_recorded(ready_client: TestClient) -> None:
    client = ready_client
    resp = client.post(
        f"/api/v1/sessions/{client.app.state.session_id}/turns",
        json={
            "question": "独立提问",
            "client_turn_id": "reset-contract-true",
            "reset_context": True,
        },
    )
    assert resp.status_code == 202, resp.text
    run_id = resp.json()["run_id"]
    with connect_metadata(client.app.state.metadata_db_path) as conn:
        row = conn.execute(
            "SELECT t.context_snapshot_json FROM conversation_turns t"
            " JOIN runs r ON r.turn_id = t.id WHERE r.id = ?",
            (run_id,),
        ).fetchone()
    snapshot = json.loads(row["context_snapshot_json"])
    assert snapshot["reset_context"] is True
    assert "previous" not in snapshot


@pytest.mark.parametrize("value", ["true", "false", 1, 0, None])
def test_reset_context_rejects_non_boolean(
    ready_client: TestClient, value: object
) -> None:
    client = ready_client
    resp = client.post(
        f"/api/v1/sessions/{client.app.state.session_id}/turns",
        json={
            "question": "独立提问",
            "client_turn_id": f"reset-contract-invalid-{value}",
            "reset_context": value,
        },
    )
    assert resp.status_code == 422, resp.text
    assert client.get(
        f"/api/v1/sessions/{client.app.state.session_id}/turns"
    ).json()["total"] == 0


def test_reset_context_request_rejects_unknown_fields(ready_client: TestClient) -> None:
    client = ready_client
    resp = client.post(
        f"/api/v1/sessions/{client.app.state.session_id}/turns",
        json={
            "question": "独立提问",
            "client_turn_id": "reset-contract-unknown",
            "reset_context": True,
            "unknown_control": "must-be-rejected",
        },
    )
    assert resp.status_code == 422, resp.text
    assert client.get(
        f"/api/v1/sessions/{client.app.state.session_id}/turns"
    ).json()["total"] == 0


# ---------------------------------------------------------------------------
# 列表契约
# ---------------------------------------------------------------------------


def test_turns_list_contract(ready_client: TestClient) -> None:
    client = ready_client
    _submit(client, "最近30天各渠道销售额", "h-1")
    _submit(client, "按渠道拆一下", "h-2")

    resp = client.get(f"/api/v1/sessions/{client.app.state.session_id}/turns")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["session_id"] == client.app.state.session_id
    assert body["total"] == 2
    assert body["limit"] == 50
    assert body["offset"] == 0

    items = body["items"]
    assert [i["sequence"] for i in items] == [2, 1]  # 倒序（最新在前）
    first = items[0]
    assert first["question"] == "按渠道拆一下"
    assert first["turn_id"]
    assert first["created_at"]
    run = first["run"]
    assert run["run_id"]
    assert run["state"] in ("SUCCEEDED", "EMPTY")
    assert run["result_available"] is True
    assert run["evidence_available"] is True


def test_turns_list_desensitized(ready_client: TestClient) -> None:
    """BR-078：列表不回显 executed_sql / intent_json / 错误明细。"""
    client = ready_client
    _submit(client, "最近30天各渠道销售额", "h-3")
    resp = client.get(f"/api/v1/sessions/{client.app.state.session_id}/turns")
    raw = resp.text
    assert "executed_sql" not in raw
    assert "intent_json" not in raw
    assert "error_detail" not in raw
    assert "SELECT" not in raw


def test_turns_list_pagination(ready_client: TestClient) -> None:
    client = ready_client
    for i in range(3):
        _submit(client, f"问题{i}", f"p-{i}")
    resp = client.get(
        f"/api/v1/sessions/{client.app.state.session_id}/turns?limit=2&offset=1"
    )
    body = resp.json()
    assert body["total"] == 3
    assert len(body["items"]) == 2
    assert body["limit"] == 2
    assert body["offset"] == 1


# ---------------------------------------------------------------------------
# EX-066：结果产物缺失 → result_available=false，不报 500
# ---------------------------------------------------------------------------


def test_missing_result_artifact_marks_unavailable(ready_client: TestClient) -> None:
    client = ready_client
    run_id = _submit(client, "最近30天各渠道销售额", "h-4")
    with connect_metadata(client.app.state.metadata_db_path) as conn:
        conn.execute("DELETE FROM result_artifacts WHERE run_id = ?", (run_id,))

    resp = client.get(f"/api/v1/sessions/{client.app.state.session_id}/turns")
    assert resp.status_code == 200
    run = resp.json()["items"][0]["run"]
    assert run["state"] in ("SUCCEEDED", "EMPTY")
    assert run["result_available"] is False  # 产物缺失 → 不可用
    assert run["evidence_available"] is True  # 证据在 run 行上仍可用


# ---------------------------------------------------------------------------
# 空会话 / 404
# ---------------------------------------------------------------------------


def test_empty_session_returns_empty_items(ready_client: TestClient) -> None:
    client = ready_client
    resp = client.get(f"/api/v1/sessions/{client.app.state.session_id}/turns")
    assert resp.status_code == 200
    assert resp.json()["items"] == []
    assert resp.json()["total"] == 0


def test_unknown_session_404(ready_client: TestClient) -> None:
    resp = ready_client.get("/api/v1/sessions/not-exist/turns")
    assert resp.status_code == 404
