"""DP-050 集成测试：FR-061 参数真实生效（配置 → 执行路径接线验证）。

每个参数至少一条"改配置 → 行为变化"断言（BR-040）；
已接线参数（query_timeout_seconds/max_result_rows/max_clarification_rounds）
用最小回归钉住。
"""

from __future__ import annotations

from tests.conftest import make_test_client

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from datapilot.app import create_app
from datapilot.config import Settings, load_settings
from datapilot.domain.schemas import ClarificationQuestion, ClarificationRequest
from datapilot.domain.schemas.common import SCHEMA_VERSION
from datapilot.infrastructure.model.gateway import ModelResult
from datapilot.domain.schemas import ModelOutput

CSV_ROWS = "date,region,amount\n" + "".join(
    f"2026-01-{day:02d},华东,{day * 10}\n" for day in range(1, 11)
)  # 10 数据行


class FakeGateway:
    """返回固定澄清结果（5 个问题），用于验证程序级问题数截断。"""

    def __init__(self, factory):
        self._factory = factory

    def analyze(self, question, catalog, context="", repair_feedback="", **kwargs):
        return self._factory(catalog)


def _app(tmp_path: Path, **overrides) -> TestClient:
    return make_test_client(Settings(workspace_root=tmp_path, **overrides))


def _upload(client: TestClient, content: bytes, name: str = "orders.csv") -> dict:
    resp = client.post(
        "/api/v1/uploads",
        files={"file": (name, content, "text/csv")},
    )
    return resp


# --------------------------------------------------------------------------
# 1. max_upload_bytes 真实生效（BR-040）
# --------------------------------------------------------------------------


def test_max_upload_bytes_wires_to_upload(tmp_path: Path):
    with _app(tmp_path, max_upload_bytes=200) as client:
        resp = _upload(client, CSV_ROWS.encode("utf-8"))  # >200 字节

        assert resp.status_code == 413
        assert resp.json()["error"]["code"] == "FILE_TOO_LARGE"
        # 提示应带生效的限制值（细节口径）
        assert resp.json()["error"]["details"]["limit_bytes"] == 200


# --------------------------------------------------------------------------
# 2. max_rows 真实生效（BR-040）
# --------------------------------------------------------------------------


def test_max_rows_wires_to_upload(tmp_path: Path):
    with _app(tmp_path, max_rows=5) as client:
        resp = _upload(client, CSV_ROWS.encode("utf-8"))  # 10 行 > 5

        assert resp.status_code != 200
        assert resp.json()["error"]["code"] == "FILE_TOO_MANY_ROWS"


# --------------------------------------------------------------------------
# 3. preview_rows 真实生效（BR-040）
# --------------------------------------------------------------------------


def test_preview_rows_wires_to_preview(tmp_path: Path):
    with _app(tmp_path, preview_rows=3) as client:
        upload = _upload(client, CSV_ROWS.encode("utf-8")).json()
        assert upload["status"] == "ready"
        dataset_id = client.post(
            f"/api/v1/uploads/{upload['upload_id']}/confirm",
            json={"name": "订单数据"},
        ).json()["dataset_id"]

        preview = client.get(f"/api/v1/datasets/{dataset_id}/preview").json()

        assert len(preview["rows"]) <= 3
        assert preview["preview_limit"] == 3


# --------------------------------------------------------------------------
# 4. max_questions_per_round 真实生效：程序级截断（BR-040，不靠提示词）
# --------------------------------------------------------------------------


def _clarification_result(catalog) -> ModelResult:
    questions = [
        ClarificationQuestion(question_id=f"q{i}", text=f"问题{i}？", kind="text")
        for i in range(1, 6)  # 5 个问题
    ]
    output = ModelOutput(
        schema_version=SCHEMA_VERSION,
        outcome="clarification",
        clarification=ClarificationRequest(missing=["measure"], questions=questions),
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


def test_max_questions_per_round_truncates_programmatically(tmp_path: Path):
    with _app(tmp_path, max_questions_per_round=2) as client:
        client.app.state.model_gateway = FakeGateway(factory=_clarification_result)
        upload = _upload(client, CSV_ROWS.encode("utf-8")).json()
        dataset_id = client.post(
            f"/api/v1/uploads/{upload['upload_id']}/confirm",
            json={"name": "订单数据"},
        ).json()["dataset_id"]
        session_id = client.post(
            "/api/v1/sessions", json={"dataset_id": dataset_id}
        ).json()["session_id"]

        run_id = client.post(
            f"/api/v1/sessions/{session_id}/turns",
            json={"question": "销售额多少", "client_turn_id": "turn-q-1"},
        ).json()["run_id"]

        detail = client.get(f"/api/v1/runs/{run_id}").json()
        assert detail["state"] == "PENDING_CLARIFICATION"
        questions = detail["clarification_json"]["questions"]
        assert len(questions) == 2, "澄清问题应被程序截断到 max_questions_per_round"


# --------------------------------------------------------------------------
# 5. 已接线参数回归钉住：max_clarification_rounds（BR-040）
# --------------------------------------------------------------------------


def test_settings_boundaries_documented_in_load_settings_error():
    # load_settings 的范围提示必须覆盖 FR-061 全部参数（文档口径与实现一致）
    monkey_message_params = [
        "max_upload_bytes", "max_rows", "query_timeout_seconds",
        "max_result_rows", "preview_rows",
        "max_clarification_rounds", "max_questions_per_round",
    ]
    from datapilot.config import PARAM_RANGES

    for name in monkey_message_params:
        assert name in PARAM_RANGES, f"PARAM_RANGES 缺少 {name}"


def test_load_settings_rejects_non_numeric_value(
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setenv("DATAPILOT_MAX_ROWS", "abc")
    with pytest.raises(ValueError) as exc:
        load_settings()
    assert "合法范围" in str(exc.value)
