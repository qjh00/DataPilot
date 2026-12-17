"""DP-044 API 集成测试：POST /api/v1/runs/{run_id}/feedback（FR-053 用户反馈）。

复用 test_run_history 的 ready_app + FakeGateway 模式；
非可评价状态用直接落库的种子 run 构造（确定性，不依赖运行时状态竞态）。
"""

from __future__ import annotations

from tests.conftest import make_test_client

from pathlib import Path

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
from datapilot.infrastructure.db.connection import connect_metadata
from datapilot.infrastructure.model.gateway import ModelResult

NOW = "2026-12-08T10:00:00+00:00"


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


def _submit_turn(client: TestClient, session_id: str, question: str, client_turn_id: str):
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


def _analysis_result(catalog: DatasetCatalog) -> ModelResult:
    field = _find_field(catalog, "amount")
    intent = AnalysisIntent(
        schema_version=SCHEMA_VERSION,
        dataset_id=catalog.dataset_id,
        measure=FieldMeasure(kind="field", field_id=field.field_id, aggregation="sum"),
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


@pytest.fixture
def ready_app(tmp_path: Path, built_fixtures):
    fixture_dir, _ = built_fixtures
    with _app(tmp_path) as client:
        dataset_id = _upload_and_confirm(client, fixture_dir)
        client.app.state.dataset_id = dataset_id
        yield client


def _succeeded_run(client: TestClient, question: str, turn_id: str) -> str:
    """走完整链路造一个真实 SUCCEEDED run。"""
    client.app.state.model_gateway = FakeGateway(factory=_analysis_result)
    session_id = _create_session(client, client.app.state.dataset_id)
    return _submit_turn(client, session_id, question, turn_id).json()["run_id"]


def _seed_run_with_state(
    client: TestClient, *, run_id: str, state: str, dataset_id: str = "ds-seed"
) -> None:
    """直接落库构造指定状态的 run（补齐外键链，确定性）。"""
    db_path = client.app.state.metadata_db_path
    with connect_metadata(db_path) as conn:
        conn.execute(
            "INSERT OR IGNORE INTO source_files (id, original_name,"
            " stored_relative_path, size_bytes, mime_type, sha256, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (f"src-{dataset_id}", "seed.csv", f"data/uploads/{dataset_id}.csv", 10,
             "text/csv", "b" * 64, NOW),
        )
        conn.execute(
            "INSERT OR IGNORE INTO datasets (id, source_file_id, name, kind, status,"
            " created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (dataset_id, f"src-{dataset_id}", "种子数据", "business", "ready", NOW, NOW),
        )
        conn.execute(
            "INSERT INTO analysis_sessions (id, dataset_id, status, created_at, updated_at)"
            " VALUES (?, ?, ?, ?, ?)",
            (f"sess-{run_id}", dataset_id, "ACTIVE", NOW, NOW),
        )
        conn.execute(
            "INSERT INTO conversation_turns (id, session_id, sequence, user_question, created_at)"
            " VALUES (?, ?, ?, ?, ?)",
            (f"turn-{run_id}", f"sess-{run_id}", 1, "种子问题", NOW),
        )
        conn.execute(
            "INSERT INTO runs (id, turn_id, dataset_id, data_version, state, client_turn_id)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (run_id, f"turn-{run_id}", dataset_id, 1, state, f"client-{run_id}"),
        )


# --------------------------------------------------------------------------
# 1. 路由存在
# --------------------------------------------------------------------------


def test_feedback_route_exists():
    from datapilot.api.runs import router

    route_paths = [getattr(r, "path", "") for r in router.routes]
    assert any(p.endswith("/feedback") for p in route_paths), "router 应包含 feedback 端点"


# --------------------------------------------------------------------------
# 2. 正常：SUCCEEDED 提交「无用 + 原因」→ 200，详情/列表可见
# --------------------------------------------------------------------------


def test_submit_useless_with_reason(ready_app: TestClient):
    client = ready_app
    run_id = _succeeded_run(client, "销售额总和", "turn-fb-1")

    resp = client.post(
        f"/api/v1/runs/{run_id}/feedback",
        json={"rating": "useless", "reason": "metric_error"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["run_id"] == run_id
    assert body["rating"] == "useless"
    assert body["reason"] == "metric_error"
    assert body["created_at"]
    assert body["updated_at"]

    # run 详情携带反馈（只增不改）
    detail = client.get(f"/api/v1/runs/{run_id}").json()
    assert detail["feedback"]["rating"] == "useless"
    assert detail["feedback"]["reason"] == "metric_error"

    # 执行记录列表携带反馈字段
    listing = client.get("/api/v1/runs").json()
    item = next(i for i in listing["items"] if i["run_id"] == run_id)
    assert item["feedback_rating"] == "useless"
    assert item["feedback_reason"] == "metric_error"


# --------------------------------------------------------------------------
# 3. 正常：「无用」未选原因 → 未分类（PRD 验收 2）
# --------------------------------------------------------------------------


def test_submit_useless_without_reason_marks_unclassified(ready_app: TestClient):
    client = ready_app
    run_id = _succeeded_run(client, "销售额总和", "turn-fb-2")

    resp = client.post(f"/api/v1/runs/{run_id}/feedback", json={"rating": "useless"})
    assert resp.status_code == 200
    assert resp.json()["reason"] == "unclassified"


# --------------------------------------------------------------------------
# 4. 正常：「有用」reason 固定 NULL（BR-034，传了也忽略）
# --------------------------------------------------------------------------


def test_submit_useful_stores_null_reason(ready_app: TestClient):
    client = ready_app
    run_id = _succeeded_run(client, "销售额总和", "turn-fb-3")

    resp = client.post(
        f"/api/v1/runs/{run_id}/feedback",
        json={"rating": "useful", "reason": "other"},
    )
    assert resp.status_code == 200
    assert resp.json()["rating"] == "useful"
    assert resp.json()["reason"] is None


# --------------------------------------------------------------------------
# 5. 边界：覆盖式提交（Q2=A）——一 run 一条，最后一次为准
# --------------------------------------------------------------------------


def test_submit_feedback_overwrites(ready_app: TestClient):
    client = ready_app
    run_id = _succeeded_run(client, "销售额总和", "turn-fb-4")

    first = client.post(
        f"/api/v1/runs/{run_id}/feedback",
        json={"rating": "useless", "reason": "data_error"},
    ).json()
    second = client.post(
        f"/api/v1/runs/{run_id}/feedback",
        json={"rating": "useful"},
    ).json()

    assert second["rating"] == "useful"
    assert second["created_at"] == first["created_at"]  # 首次时间保留

    detail = client.get(f"/api/v1/runs/{run_id}").json()
    assert detail["feedback"]["rating"] == "useful"

    # DB 中仍只有一行
    with connect_metadata(client.app.state.metadata_db_path) as conn:
        count = conn.execute(
            "SELECT COUNT(*) AS c FROM feedback WHERE run_id = ?", (run_id,)
        ).fetchone()["c"]
    assert count == 1


# --------------------------------------------------------------------------
# 6. 异常：404 run 不存在
# --------------------------------------------------------------------------


def test_submit_feedback_unknown_run_returns_404(ready_app: TestClient):
    client = ready_app
    resp = client.post(
        "/api/v1/runs/missing-run/feedback", json={"rating": "useful"}
    )
    assert resp.status_code == 404
    assert resp.json()["error"]["code"] == "RUN_NOT_FOUND"


# --------------------------------------------------------------------------
# 7. 异常：状态闸门全矩阵（EX-032）——非可评价状态 409，SUCCEEDED/EMPTY 放行
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "state",
    [
        "CREATED",
        "PARSING",
        "GENERATING",
        "VALIDATING",
        "EXECUTING",
        "VERIFYING",
        "PENDING_CLARIFICATION",
        "REFUSED",
        "TIMED_OUT",
        "FAILED",
    ],
)
def test_submit_feedback_rejected_for_non_rateable_states(
    ready_app: TestClient, state: str
):
    client = ready_app
    run_id = f"seed-{state.lower()}"
    _seed_run_with_state(client, run_id=run_id, state=state)

    resp = client.post(f"/api/v1/runs/{run_id}/feedback", json={"rating": "useful"})
    assert resp.status_code == 409
    assert resp.json()["error"]["code"] == "FEEDBACK_NOT_AVAILABLE"


@pytest.mark.parametrize("state", ["SUCCEEDED", "EMPTY"])
def test_submit_feedback_allowed_for_rateable_states(ready_app: TestClient, state: str):
    client = ready_app
    run_id = f"seed-ok-{state.lower()}"
    _seed_run_with_state(client, run_id=run_id, state=state)

    resp = client.post(f"/api/v1/runs/{run_id}/feedback", json={"rating": "useful"})
    assert resp.status_code == 200


# --------------------------------------------------------------------------
# 8. 异常：非法枚举 422（EX-033，Pydantic + 服务端双重校验）
# --------------------------------------------------------------------------


def test_submit_feedback_invalid_rating_returns_422(ready_app: TestClient):
    client = ready_app
    run_id = _succeeded_run(client, "销售额总和", "turn-fb-8")
    resp = client.post(
        f"/api/v1/runs/{run_id}/feedback", json={"rating": "not-a-rating"}
    )
    assert resp.status_code == 422


def test_submit_feedback_invalid_reason_returns_422(ready_app: TestClient):
    client = ready_app
    run_id = _succeeded_run(client, "销售额总和", "turn-fb-9")
    resp = client.post(
        f"/api/v1/runs/{run_id}/feedback",
        json={"rating": "useless", "reason": "not-a-reason"},
    )
    assert resp.status_code == 422


# --------------------------------------------------------------------------
# 9. 安全：反馈不改变任何分析产物（BR-035）
# --------------------------------------------------------------------------


def test_feedback_does_not_change_result_or_evidence(ready_app: TestClient):
    client = ready_app
    run_id = _succeeded_run(client, "销售额总和", "turn-fb-10")

    result_before = client.get(f"/api/v1/runs/{run_id}/result").json()
    evidence_before = client.get(f"/api/v1/runs/{run_id}/evidence").json()

    resp = client.post(
        f"/api/v1/runs/{run_id}/feedback",
        json={"rating": "useless", "reason": "data_error"},
    )
    assert resp.status_code == 200

    result_after = client.get(f"/api/v1/runs/{run_id}/result").json()
    evidence_after = client.get(f"/api/v1/runs/{run_id}/evidence").json()
    assert result_after == result_before
    assert evidence_after == evidence_before


# --------------------------------------------------------------------------
# 10. 审计：feedback.submitted 事件，payload 只含枚举值（BR-036）
# --------------------------------------------------------------------------


def test_feedback_event_recorded_with_enum_payload(ready_app: TestClient):
    client = ready_app
    run_id = _succeeded_run(client, "销售额总和", "turn-fb-11")

    client.post(
        f"/api/v1/runs/{run_id}/feedback",
        json={"rating": "useless", "reason": "irrelevant"},
    )

    events = client.get(f"/api/v1/runs/{run_id}").json()["events"]
    feedback_events = [e for e in events if e["event_type"] == "feedback.submitted"]
    assert len(feedback_events) == 1
    payload = feedback_events[0]["payload"]
    assert payload == {"rating": "useless", "reason": "irrelevant"}
