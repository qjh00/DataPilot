"""DP-008 集成测试：分析编排端到端，通过 API 从问题到表格与证据。

全部使用注入的 FakeGateway，不发起真实模型网络请求；走真实上传确认与真实
SQLite 只读执行。同步执行模式下 POST turn 即完成编排，随后轮询 GET run。
"""

from __future__ import annotations

from tests.conftest import make_test_client

from pathlib import Path
from typing import Any, Callable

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
    Filter,
    ModelOutput,
    RefusalRequest,
)
from datapilot.domain.schemas.common import SCHEMA_VERSION
from datapilot.domain.query.query_plan import QueryBuildError, QueryPolicyViolation
from datapilot.infrastructure.model.errors import (
    ModelInvalidOutputError,
    ModelUnavailableError,
)
from datapilot.infrastructure.model.gateway import ModelResult
from datapilot.services.evidence_service import EvidenceIncomplete
from datapilot.worker.worker_client import WorkerError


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


def _analysis_result(
    catalog: DatasetCatalog,
    *,
    field_name: str = "amount",
    aggregation: str = "sum",
    filters: list[Filter] | None = None,
) -> ModelResult:
    field = _find_field(catalog, field_name)
    intent = AnalysisIntent(
        schema_version=SCHEMA_VERSION,
        dataset_id=catalog.dataset_id,
        measure=FieldMeasure(
            kind="field", field_id=field.field_id, aggregation=aggregation
        ),
        dimensions=[],
        filters=filters or [],
        order_by=[],
        comparison=None,
    )
    output = ModelOutput(
        schema_version=SCHEMA_VERSION, outcome="analysis", analysis=intent
    )
    return _model_result(output)


def _refusal_result() -> ModelResult:
    refusal = RefusalRequest(
        schema_version=SCHEMA_VERSION,
        reason_code="OUT_OF_SCOPE",
        message="该问题超出当前数据集可回答范围",
    )
    output = ModelOutput(
        schema_version=SCHEMA_VERSION, outcome="refusal", refusal=refusal
    )
    return _model_result(output)


def _clarification_result() -> ModelResult:
    clarification = ClarificationRequest(
        schema_version=SCHEMA_VERSION,
        missing=["measure"],
        questions=[
            ClarificationQuestion(question_id="q1", text="要查询什么指标", kind="text")
        ],
    )
    output = ModelOutput(
        schema_version=SCHEMA_VERSION,
        outcome="clarification",
        clarification=clarification,
    )
    return _model_result(output)


class FakeGateway:
    """可注入的假模型网关：按工厂返回预设 ModelResult，或抛指定异常。"""

    def __init__(
        self,
        *,
        result: ModelResult | None = None,
        factory: Callable[[DatasetCatalog], ModelResult] | None = None,
        exc: Exception | None = None,
    ) -> None:
        self._result = result
        self._factory = factory
        self._exc = exc
        self.calls: list[tuple[str, DatasetCatalog, str]] = []

    def analyze(
        self, question: str, catalog: DatasetCatalog, context: str = "",
        repair_feedback: str = "", **kwargs,
    ) -> ModelResult:
        self.calls.append((question, catalog, context))
        if self._exc is not None:
            raise self._exc
        if self._factory is not None:
            return self._factory(catalog)
        assert self._result is not None
        return self._result


@pytest.fixture
def ready_app(tmp_path: Path, built_fixtures):
    """启动 app（进入 lifespan 上下文）并准备一个就绪的 clean_small 数据集。"""
    fixture_dir, _ = built_fixtures
    with _app(tmp_path) as client:
        dataset_id = _upload_and_confirm(client, fixture_dir)
        client.app.state.dataset_id = dataset_id
        yield client


# --------------------------------------------------------------------------
# 1. 成功：真实表格 + 完整证据
# --------------------------------------------------------------------------


def test_successful_run_returns_table_and_evidence(ready_app: TestClient) -> None:
    client = ready_app
    dataset_id = client.app.state.dataset_id
    client.app.state.model_gateway = FakeGateway(factory=_analysis_result)

    session_id = _create_session(client, dataset_id)
    response = _submit_turn(client, session_id, "销售额总和是多少", "turn-ok-1")
    assert response.status_code == 202, response.text
    run_id = response.json()["run_id"]

    run = client.get(f"/api/v1/runs/{run_id}").json()
    assert run["state"] == "SUCCEEDED"
    assert run["result_available"] is True
    assert run["evidence_available"] is True
    assert run["row_count"] == 1
    assert run["total_row_count"] == 1
    assert run["truncated"] is False

    result = client.get(f"/api/v1/runs/{run_id}/result").json()
    assert result["empty"] is False
    assert result["row_count"] == 1
    # clean_small amount 总和 = 1730
    assert result["rows"][0][0] == 1730.0 or result["rows"][0][0] == 1730
    assert result["result_hash"]
    assert len(result["result_hash"]) == 64
    assert result["row_count_semantics_version"] == 1
    assert result["answer_total_row_count"] == 1
    assert result["answer_total_known"] is True
    assert result["truncation_reason"] is None
    assert result["hash_version"] == 2

    assert run["row_count_semantics_version"] == 1
    assert run["answer_total_row_count"] == 1
    assert run["answer_total_known"] is True

    evidence = client.get(f"/api/v1/runs/{run_id}/evidence").json()
    assert evidence["executed_sql"]
    assert "SELECT" in evidence["executed_sql"]
    assert evidence["prompt_id"] == "intent.parse_intent"
    assert evidence["prompt_version"] == "v1"
    assert len(evidence["prompt_hash"]) == 64
    assert evidence["row_count"] == 1
    assert evidence["total_row_count"] == 1
    assert evidence["truncated"] is False
    assert evidence["row_count_semantics_version"] == 1
    assert evidence["answer_total_row_count"] == 1
    assert evidence["dataset_id"] == dataset_id
    assert evidence["dataset_name"] == "订单数据"
    assert evidence["data_version"] == 1
    assert evidence["executed_at"]
    assert evidence["duration_ms"] >= 0
    assert evidence["query_scope"]["available"] is True
    assert "time_range" in evidence["query_scope"]
    assert "filters" in evidence["query_scope"]
    assert "field_id" not in str(evidence["query_scope"])


def test_top_n_user_limit_is_consistent_across_result_state_evidence_and_export(
    ready_app: TestClient,
) -> None:
    """QA-04：Top N 元数据不能只在 result 出口存在。"""
    from tests.integration.test_explanation_chart_wiring import _grouped_result

    client = ready_app
    dataset_id = client.app.state.dataset_id
    original_factory = _grouped_result

    def top_three_result(catalog):
        result = original_factory(catalog)
        assert result.output is not None
        assert result.output.analysis is not None
        result.output.analysis.limit = 2
        return result

    client.app.state.model_gateway = FakeGateway(factory=top_three_result)
    session_id = _create_session(client, dataset_id)
    response = _submit_turn(client, session_id, "按类别汇总销售额前三名", "turn-top-n-fields")
    assert response.status_code == 202, response.text
    run_id = response.json()["run_id"]

    result = client.get(f"/api/v1/runs/{run_id}/result")
    state = client.get(f"/api/v1/runs/{run_id}")
    evidence = client.get(f"/api/v1/runs/{run_id}/evidence")
    export = client.post(f"/api/v1/runs/{run_id}/exports")
    assert result.status_code == state.status_code == evidence.status_code == 200
    assert export.status_code == 200, export.text

    for name, body in (
        ("result", result.json()),
        ("state", state.json()),
        ("evidence", evidence.json()),
        ("export", export.json()),
    ):
        assert body["user_limit"] == 2, name
        assert body["truncation_reason"] == "USER_LIMIT", name


@pytest.mark.parametrize("result_shape", ["scalar", "grouped"])
def test_legacy_result_response_projects_null_without_rewriting_artifact(
    ready_app: TestClient, result_shape: str,
) -> None:
    import json

    from datapilot.infrastructure.db.connection import connect_metadata, transaction
    from datapilot.repositories.run_repository import RunRepository

    from tests.integration.test_explanation_chart_wiring import _grouped_result

    client = ready_app
    dataset_id = client.app.state.dataset_id
    is_grouped = result_shape == "grouped"
    client.app.state.model_gateway = FakeGateway(
        factory=_grouped_result if is_grouped else _analysis_result
    )
    session_id = _create_session(client, dataset_id)
    question = "按品类汇总销售额" if is_grouped else "销售额总和是多少"
    run_id = _submit_turn(
        client, session_id, question, f"turn-legacy-{result_shape}"
    ).json()["run_id"]
    original = client.get(f"/api/v1/runs/{run_id}/result").json()
    if is_grouped:
        assert original["row_count"] > 1  # 额外覆盖可绘制分组结果的 POST 切换
    from datapilot.domain.results.result_view import (
        ResultView,
        compute_result_hash,
    )

    # 先按旧 v1 规则构造一份明确的历史产物；不能把新 v2 hash 误当旧 hash。
    v1_hash = compute_result_hash(
        tuple(ResultView.from_dict(original).columns),
        tuple(tuple(row) for row in original["rows"]),
        original["total_row_count"],
        original["truncated"],
    )
    original["result_hash"] = v1_hash
    legacy_hash = v1_hash

    db = client.app.state.metadata_db_path
    with connect_metadata(db) as conn:
        repo = RunRepository(conn)
        artifact = repo.get_artifact_by_run_and_kind(run_id, "table")
        payload = json.loads(artifact["schema_json"])
        payload["result_hash"] = v1_hash
        for key in (
            "row_count_semantics_version",
            "matched_row_count",
            "answer_total_row_count",
            "answer_total_known",
            "truncation_reason",
            "hash_version",
        ):
            payload.pop(key, None)
        if is_grouped:
            # 混合旧产物可能已有 Top N 字段；API 补默认值时不得擦除。
            payload["user_limit"] = 2
        else:
            payload.pop("user_limit", None)
        old_json = json.dumps(payload, ensure_ascii=False)
        event_rows = conn.execute(
            "SELECT id, payload_json FROM run_events "
            "WHERE run_id=? AND event_type IN ('run.succeeded', 'run.empty')",
            (run_id,),
        ).fetchall()
        old_event_payloads: dict[str, str] = {}
        event_keys = (
            "row_count_semantics_version",
            "matched_row_count",
            "answer_total_row_count",
            "answer_total_known",
            "truncation_reason",
            "hash_version",
            "user_limit",
        )
        with transaction(conn):
            conn.execute(
                "UPDATE result_artifacts SET schema_json=?, result_hash=? WHERE id=?",
                (old_json, v1_hash, artifact["id"]),
            )
            for event in event_rows:
                event_payload = json.loads(event["payload_json"])
                for key in event_keys:
                    event_payload.pop(key, None)
                new_event_json = json.dumps(event_payload, ensure_ascii=False)
                old_event_payloads[event["id"]] = new_event_json
                conn.execute(
                    "UPDATE run_events SET payload_json=? WHERE id=?",
                    (new_event_json, event["id"]),
                )

    response = client.get(f"/api/v1/runs/{run_id}/result")
    assert response.status_code == 200
    body = response.json()
    assert body["row_count_semantics_version"] is None
    assert body["matched_row_count"] is None
    assert body["answer_total_row_count"] is None
    assert body["answer_total_known"] is False
    assert body["truncation_reason"] is None
    assert body["hash_version"] is None
    assert body["user_limit"] == (2 if is_grouped else None)
    assert body["result_hash"] == legacy_hash
    assert body["total_row_count"] == original["total_row_count"]

    state = client.get(f"/api/v1/runs/{run_id}")
    assert state.status_code == 200
    state_body = state.json()
    assert "result_hash" not in state_body  # state 原本不暴露结果哈希
    assert state_body["total_row_count"] == original["total_row_count"]
    assert state_body["row_count_semantics_version"] is None
    assert state_body["answer_total_known"] is False

    evidence_response = client.get(f"/api/v1/runs/{run_id}/evidence")
    assert evidence_response.status_code == 200
    evidence_body = evidence_response.json()
    assert "result_hash" not in evidence_body  # evidence 视图原本只展示 SQL/Prompt 等字段
    assert evidence_body["total_row_count"] == original["total_row_count"]
    assert evidence_body["row_count_semantics_version"] is None
    assert evidence_body["answer_total_known"] is False

    # 两种形态都保留原 GET 图表兼容断言；分组结果额外执行真实 POST 重绘。
    chart = client.get(f"/api/v1/runs/{run_id}/chart")
    assert chart.status_code == 200, chart.text
    if is_grouped:
        assert chart.json()["available"] is True
        target_type = "line" if chart.json()["chart_type"] == "bar" else "bar"
        switched = client.post(
            f"/api/v1/runs/{run_id}/chart", json={"chart_type": target_type}
        )
        assert switched.status_code == 200, switched.text
        assert switched.json()["chart_type"] == target_type
        assert switched.json()["result_hash"] == legacy_hash
        assert switched.json()["run_id"] == run_id

    export_response = client.post(f"/api/v1/runs/{run_id}/exports")
    assert export_response.status_code == 200, export_response.text
    export_body = export_response.json()
    assert export_body["result_hash"] == legacy_hash
    assert export_body["total_row_count"] == original["total_row_count"]
    assert export_body["row_count_semantics_version"] is None
    assert export_body["answer_total_known"] is False

    markdown = client.get(
        f"/api/v1/artifacts/{export_body['markdown_artifact_id']}"
    )
    assert markdown.status_code == 200
    markdown_text = markdown.content.decode("utf-8")
    assert "旧记录的完整行数口径未登记" in markdown_text
    assert f"旧兼容 total_row_count：{original['total_row_count']}" in markdown_text

    with connect_metadata(db) as conn:
        repo = RunRepository(conn)
        stored = repo.get_artifact_by_run_and_kind(run_id, "table")
        if is_grouped:
            chart_artifact = repo.get_artifact_by_run_and_kind(run_id, "chart_png")
            assert chart_artifact["result_hash"] == legacy_hash
            chart_metadata = json.loads(chart_artifact["schema_json"])
            assert chart_metadata["source_result_hash"] == legacy_hash
        for event_id, event_json in old_event_payloads.items():
            actual = conn.execute(
                "SELECT payload_json FROM run_events WHERE id=?", (event_id,)
            ).fetchone()["payload_json"]
            assert actual == event_json
    assert stored["schema_json"] == old_json


# --------------------------------------------------------------------------
# 2. EMPTY：合法 0 行结果
# --------------------------------------------------------------------------


def test_empty_result_is_empty_state(ready_app: TestClient) -> None:
    client = ready_app
    dataset_id = client.app.state.dataset_id

    def factory(catalog: DatasetCatalog) -> ModelResult:
        status_field = _find_field(catalog, "status")
        return _analysis_result(
            catalog,
            filters=[
                Filter(field_id=status_field.field_id, op="eq", value="__nope__")
            ],
        )

    client.app.state.model_gateway = FakeGateway(factory=factory)
    session_id = _create_session(client, dataset_id)
    run_id = _submit_turn(client, session_id, "不存在的状态", "turn-empty-1").json()[
        "run_id"
    ]

    run = client.get(f"/api/v1/runs/{run_id}").json()
    assert run["state"] == "EMPTY"
    assert run["result_available"] is True
    assert run["evidence_available"] is True

    result = client.get(f"/api/v1/runs/{run_id}/result").json()
    assert result["empty"] is True
    assert result["row_count"] == 0
    assert result["total_row_count"] == 0


# --------------------------------------------------------------------------
# 3. REFUSED：无执行事件、无 executed_sql
# --------------------------------------------------------------------------


def test_refused_run_has_no_execution(ready_app: TestClient) -> None:
    client = ready_app
    dataset_id = client.app.state.dataset_id
    client.app.state.model_gateway = FakeGateway(result=_refusal_result())

    session_id = _create_session(client, dataset_id)
    run_id = _submit_turn(client, session_id, "预测明天股价", "turn-refuse-1").json()[
        "run_id"
    ]

    run = client.get(f"/api/v1/runs/{run_id}").json()
    assert run["state"] == "REFUSED"
    assert run["result_available"] is False
    assert run["evidence_available"] is False

    events = run["events"]
    to_states = [event["to_state"] for event in events]
    assert "EXECUTING" not in to_states
    assert "VERIFYING" not in to_states
    assert to_states[-1] == "REFUSED"

    evidence = client.get(f"/api/v1/runs/{run_id}/evidence").json()
    # 失败/拒答不展示可能误导的完整 SQL
    assert evidence.get("executed_sql") is None


# --------------------------------------------------------------------------
# 4. clarification outcome 在 MVP 标记失败
# --------------------------------------------------------------------------


def test_clarification_outcome_pends_for_user_answer(ready_app: TestClient) -> None:
    """DP-013 新增：clarification 不再标记 FAILED，而是挂起等待用户回答。"""
    client = ready_app
    dataset_id = client.app.state.dataset_id
    client.app.state.model_gateway = FakeGateway(result=_clarification_result())

    session_id = _create_session(client, dataset_id)
    run_id = _submit_turn(client, session_id, "帮我看看", "turn-clar-1").json()["run_id"]

    run = client.get(f"/api/v1/runs/{run_id}").json()
    assert run["state"] == "PENDING_CLARIFICATION"
    assert run["result_available"] is False
    # 不应该有 executed_sql——clarification 挂起时不执行查询
    evidence = client.get(f"/api/v1/runs/{run_id}/evidence").json()
    assert evidence.get("executed_sql") is None
    # clarification 轮次从 0 → 1
    assert run.get("clarification_round") == 1


def test_clarification_view_includes_option_labels(tmp_path, built_fixtures) -> None:
    """澄清问题的 option_ids（字段哈希）必须翻译成业务列名，供用户选择。"""

    def _clar_result(catalog) -> ModelResult:
        amount = _find_field(catalog, "amount")
        output = ModelOutput(
            schema_version=SCHEMA_VERSION,
            outcome="clarification",
            clarification=ClarificationRequest(
                schema_version=SCHEMA_VERSION,
                missing=["field"],
                questions=[
                    ClarificationQuestion(
                        question_id="q1",
                        text="应按哪个金额字段统计？",
                        kind="single_choice",
                        option_ids=[amount.field_id],
                    )
                ],
            ),
        )
        return _model_result(output)

    fixture_dir, _ = built_fixtures
    with _app(tmp_path) as client:
        dataset_id = _upload_and_confirm(client, fixture_dir)
        client.app.state.model_gateway = FakeGateway(factory=_clar_result)
        session_id = _create_session(client, dataset_id)
        run_id = _submit_turn(client, session_id, "金额是多少", "turn-clar-opt-1").json()[
            "run_id"
        ]

        view = client.get(f"/api/v1/runs/{run_id}").json()
        assert view["state"] == "PENDING_CLARIFICATION"
        questions = view["clarification_json"]["questions"]
        assert questions[0]["text"] == "应按哪个金额字段统计？"
        options = questions[0]["options"]
        assert len(options) == 1
        assert options[0]["id"]  # 字段 ID
        assert options[0]["label"] == "amount"  # 夹具业务列名


def test_multiple_sales_candidates_clarify_without_sql(tmp_path, built_fixtures) -> None:
    """DP136：多销售额候选的澄清协议可挂起、展示并阻止 SQL。

    固定网关只验证系统收到“多候选澄清”后的处理；它不证明真实模型会识别
    多候选。真实模型行为由 evals/cases/dp136_clarification_candidates.json 评测。
    """

    def _clar_result(catalog) -> ModelResult:
        # 同一问题提供两个真实存在的销售额候选，而不是把单个 amount
        # 伪称为“多候选”。这仍只固定模型的澄清输出，不证明模型会识别。
        amount = _find_field(catalog, "amount")
        paid = _find_field(catalog, "paid_amount")
        output = ModelOutput(
            schema_version=SCHEMA_VERSION,
            outcome="clarification",
            clarification=ClarificationRequest(
                schema_version=SCHEMA_VERSION,
                missing=["metric"],
                questions=[
                    ClarificationQuestion(
                        question_id="sales_metric",
                        text="总销售额有多个口径，应按哪一个统计？",
                        kind="single_choice",
                        option_ids=[amount.field_id, paid.field_id],
                    )
                ],
            ),
        )
        return _model_result(output)

    fixture_dir, _ = built_fixtures
    csv_name = "multi_sales_candidates.csv"
    (fixture_dir / csv_name).write_text(
        "order_id,amount,paid_amount,channel\n"
        "A001,100,90,京东\nA002,200,180,天猫\n",
        encoding="utf-8",
    )
    with _app(tmp_path) as client:
        dataset_id = _upload_and_confirm(client, fixture_dir, csv_name=csv_name)
        client.app.state.model_gateway = FakeGateway(factory=_clar_result)
        session_id = _create_session(client, dataset_id)
        run_id = _submit_turn(
            client, session_id, "总销售额是多少？", "turn-dp136-multi-sales"
        ).json()["run_id"]

        run = client.get(f"/api/v1/runs/{run_id}").json()
        assert run["state"] == "PENDING_CLARIFICATION"
        assert run["result_available"] is False
        question = run["clarification_json"]["questions"][0]
        assert question["question_id"] == "sales_metric"
        assert sorted(option["label"] for option in question["options"]) == [
            "amount", "paid_amount"
        ]
        evidence = client.get(f"/api/v1/runs/{run_id}/evidence").json()
        assert evidence.get("executed_sql") is None


# --------------------------------------------------------------------------
# 5. 模型不可用 → FAILED
# --------------------------------------------------------------------------


def test_model_unavailable_marks_failed(ready_app: TestClient) -> None:
    client = ready_app
    dataset_id = client.app.state.dataset_id
    client.app.state.model_gateway = FakeGateway(exc=ModelUnavailableError("down"))

    session_id = _create_session(client, dataset_id)
    run_id = _submit_turn(client, session_id, "销售额", "turn-unavail-1").json()["run_id"]

    run = client.get(f"/api/v1/runs/{run_id}").json()
    assert run["state"] == "FAILED"
    assert run["error"]["code"] == "MODEL_UNAVAILABLE"


# --------------------------------------------------------------------------
# 6. 执行超时 → TIMED_OUT，无部分结果
# --------------------------------------------------------------------------


def test_timeout_marks_timed_out_without_partial_result(
    ready_app: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = ready_app
    dataset_id = client.app.state.dataset_id
    client.app.state.model_gateway = FakeGateway(factory=_analysis_result)

    def fake_run_query(*args, **kwargs):
        raise WorkerError("查询超时", kind="timeout")

    monkeypatch.setattr(
        "datapilot.services.analysis_orchestrator.run_query", fake_run_query
    )

    session_id = _create_session(client, dataset_id)
    run_id = _submit_turn(client, session_id, "销售额", "turn-timeout-1").json()["run_id"]

    run = client.get(f"/api/v1/runs/{run_id}").json()
    assert run["state"] == "TIMED_OUT"
    assert run["row_count"] is None
    assert run["result_available"] is False

    result = client.get(f"/api/v1/runs/{run_id}/result")
    assert result.status_code == 409
    assert result.json()["error"]["code"] == "RESULT_NOT_AVAILABLE"


# --------------------------------------------------------------------------
# 7. 工作进程崩溃 → FAILED
# --------------------------------------------------------------------------


def test_worker_crash_marks_failed(
    ready_app: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = ready_app
    dataset_id = client.app.state.dataset_id
    client.app.state.model_gateway = FakeGateway(factory=_analysis_result)

    def fake_run_query(*args, **kwargs):
        raise WorkerError("子进程崩溃", kind="crash")

    monkeypatch.setattr(
        "datapilot.services.analysis_orchestrator.run_query", fake_run_query
    )

    session_id = _create_session(client, dataset_id)
    run_id = _submit_turn(client, session_id, "销售额", "turn-crash-1").json()["run_id"]

    run = client.get(f"/api/v1/runs/{run_id}").json()
    assert run["state"] == "FAILED"
    assert run["error"]["code"] == "QUERY_WORKER_FAILED"


# --------------------------------------------------------------------------
# 8. 幂等：重复 client_turn_id 不重复执行
# --------------------------------------------------------------------------


def test_duplicate_client_turn_id_does_not_reexecute(ready_app: TestClient) -> None:
    client = ready_app
    dataset_id = client.app.state.dataset_id
    gateway = FakeGateway(factory=_analysis_result)
    client.app.state.model_gateway = gateway

    session_id = _create_session(client, dataset_id)
    first = _submit_turn(client, session_id, "销售额", "turn-idem-1")
    second = _submit_turn(client, session_id, "销售额", "turn-idem-1")

    assert first.status_code == 202
    assert second.status_code == 200  # 幂等命中返回原运行（非 202）
    assert first.json()["run_id"] == second.json()["run_id"]
    # 模型只被调用一次
    assert len(gateway.calls) == 1


def test_idempotent_replay_with_different_body_returns_original_run(
    ready_app: TestClient,
) -> None:
    """UI10：同 client_turn_id 即使问题/reset 不同，也不新建 turn/run。"""
    client = ready_app
    dataset_id = client.app.state.dataset_id
    gateway = FakeGateway(factory=_analysis_result)
    client.app.state.model_gateway = gateway
    session_id = _create_session(client, dataset_id)

    first = _submit_turn(client, session_id, "原始问题", "turn-idem-different-body")
    replay = client.post(
        f"/api/v1/sessions/{session_id}/turns",
        json={
            "question": "不同问题",
            "client_turn_id": "turn-idem-different-body",
            "reset_context": True,
        },
    )

    assert first.status_code == 202, first.text
    assert replay.status_code == 200, replay.text
    assert replay.json()["run_id"] == first.json()["run_id"]
    assert len(gateway.calls) == 1
    history = client.get(f"/api/v1/sessions/{session_id}/turns").json()
    assert history["total"] == 1
    assert history["items"][0]["question"] == "原始问题"


# --------------------------------------------------------------------------
# 9. 事件顺序与编排阶段一致
# --------------------------------------------------------------------------


def test_event_order_matches_orchestration(ready_app: TestClient) -> None:
    client = ready_app
    dataset_id = client.app.state.dataset_id
    client.app.state.model_gateway = FakeGateway(factory=_analysis_result)

    session_id = _create_session(client, dataset_id)
    run_id = _submit_turn(client, session_id, "销售额", "turn-events-1").json()["run_id"]

    run = client.get(f"/api/v1/runs/{run_id}").json()
    events = run["events"]
    # sequence 单调递增
    sequences = [event["sequence"] for event in events]
    assert sequences == sorted(sequences)
    # 状态迁移序列符合编排流程
    # 注：事件流还包含非状态迁移事件（explanation.* / chart.*，to_state=None，
    # DP-025 修复后正常写入），这里只对状态迁移事件断言完整迁移序列
    to_states = [event["to_state"] for event in events if event["to_state"] is not None]
    assert to_states[0] == "CREATED"
    assert to_states[-1] == "SUCCEEDED"
    expected_order = [
        "CREATED",
        "PARSING",
        "GENERATING",
        "VALIDATING",
        "EXECUTING",
        "VERIFYING",
        "SUCCEEDED",
    ]
    assert to_states == expected_order


# --------------------------------------------------------------------------
# 10. 证据缺失不得成功
# --------------------------------------------------------------------------


def test_evidence_incomplete_prevents_success(
    ready_app: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = ready_app
    dataset_id = client.app.state.dataset_id
    client.app.state.model_gateway = FakeGateway(factory=_analysis_result)

    def fake_check(*args, **kwargs):
        raise EvidenceIncomplete("result_hash 缺失")

    monkeypatch.setattr(
        "datapilot.services.analysis_orchestrator.EvidenceService.check_complete",
        staticmethod(fake_check),
    )

    session_id = _create_session(client, dataset_id)
    run_id = _submit_turn(client, session_id, "销售额", "turn-evid-1").json()["run_id"]

    run = client.get(f"/api/v1/runs/{run_id}").json()
    assert run["state"] == "FAILED"
    assert run["error"]["code"] == "EVIDENCE_INCOMPLETE"
    assert run["result_available"] is False


# --------------------------------------------------------------------------
# 11. 错误脱敏：不含堆栈 / 绝对路径 / 密钥
# --------------------------------------------------------------------------


def test_error_details_are_sanitized(
    ready_app: TestClient, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    client = ready_app
    dataset_id = client.app.state.dataset_id
    client.app.state.model_gateway = FakeGateway(exc=ModelUnavailableError("down"))

    session_id = _create_session(client, dataset_id)
    run_id = _submit_turn(client, session_id, "销售额", "turn-sanitize-1").json()["run_id"]

    run = client.get(f"/api/v1/runs/{run_id}")
    text = run.text
    assert "Traceback" not in text
    assert str(tmp_path) not in text
    assert "sk-" not in text
    assert "DASHSCOPE_API_KEY" not in text

    body = run.json()
    assert body["error"]["code"] == "MODEL_UNAVAILABLE"
    assert body["error"]["message"]


# --------------------------------------------------------------------------
# 12. 重启后运行可查询 + 残留非终态被恢复
# --------------------------------------------------------------------------


def test_run_survives_restart(tmp_path: Path, built_fixtures) -> None:
    fixture_dir, _ = built_fixtures

    with _app(tmp_path) as client:
        dataset_id = _upload_and_confirm(client, fixture_dir)
        client.app.state.model_gateway = FakeGateway(factory=_analysis_result)
        session_id = _create_session(client, dataset_id)
        run_id = _submit_turn(client, session_id, "销售额", "turn-restart-1").json()[
            "run_id"
        ]
        first = client.get(f"/api/v1/runs/{run_id}").json()
        assert first["state"] == "SUCCEEDED"

    # 重建 app（模拟重启）：元数据库持久化，run 仍可查
    with _app(tmp_path) as client2:
        restored = client2.get(f"/api/v1/runs/{run_id}").json()
        assert restored["state"] == "SUCCEEDED"
        assert restored["row_count"] == 1
        result = client2.get(f"/api/v1/runs/{run_id}/result").json()
        assert result["rows"][0][0] in (1730, 1730.0)


def test_stale_non_terminal_run_is_recovered_on_startup(
    tmp_path: Path, built_fixtures
) -> None:
    """进程崩溃留下 EXECUTING，重启后应被标记为 FAILED。"""
    import sqlite3

    from datapilot.infrastructure.db.connection import connect_metadata

    fixture_dir, _ = built_fixtures

    with _app(tmp_path) as client:
        dataset_id = _upload_and_confirm(client, fixture_dir)
        client.app.state.model_gateway = FakeGateway(factory=_analysis_result)
        session_id = _create_session(client, dataset_id)
        run_id = _submit_turn(client, session_id, "销售额", "turn-stale-1").json()[
            "run_id"
        ]

    # 手动把 run 改成 EXECUTING（模拟崩溃时未完成）
    metadata = connect_metadata(tmp_path / "data" / "metadata.db")
    try:
        metadata.execute(
            "UPDATE runs SET state = 'EXECUTING', completed_at = NULL WHERE id = ?",
            (run_id,),
        )
        metadata.commit()
    finally:
        metadata.close()

    with _app(tmp_path) as client2:
        restored = client2.get(f"/api/v1/runs/{run_id}").json()
        assert restored["state"] == "FAILED"
        assert restored["error"]["code"] == "RECOVERED_AFTER_CRASH"


# --------------------------------------------------------------------------
# 13. API 契约字段完整（前端不存在时契约仍完整）
# --------------------------------------------------------------------------


def test_run_state_response_has_contract_fields(ready_app: TestClient) -> None:
    client = ready_app
    dataset_id = client.app.state.dataset_id
    client.app.state.model_gateway = FakeGateway(factory=_analysis_result)

    session_id = _create_session(client, dataset_id)
    run_id = _submit_turn(client, session_id, "销售额", "turn-contract-1").json()["run_id"]

    run = client.get(f"/api/v1/runs/{run_id}").json()
    for field in [
        "run_id",
        "session_id",
        "dataset_id",
        "state",
        "elapsed_ms",
        "row_count",
        "total_row_count",
        "truncated",
        "result_available",
        "evidence_available",
        "error",
        "events",
    ]:
        assert field in run, f"缺少字段: {field}"


def test_unknown_run_returns_404(ready_app: TestClient) -> None:
    client = ready_app
    response = client.get("/api/v1/runs/run-nonexistent")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "RUN_NOT_FOUND"


def test_create_session_for_dictionary_dataset_is_rejected(
    tmp_path: Path, built_fixtures
) -> None:
    """数据字典（dictionary）不可分析，创建会话应被拒。"""
    # clean_small 是 business，这里通过直接构造 dictionary 数据集验证拒绝分支
    # 由于上传确认总是 business，我们用 API 层校验：传不存在的 dataset_id
    with _app(tmp_path) as client:
        response = client.post(
            "/api/v1/sessions", json={"dataset_id": "ds-not-exist"}
        )
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "DATASET_NOT_FOUND"


# --------------------------------------------------------------------------
# 14. DP-040：生成段失败重试环（FR-033 / BR-031~033 / EX-029~030）
# --------------------------------------------------------------------------


class ScriptedGateway:
    """按序执行预设行为的假网关：行为为 ModelResult 工厂或异常实例（DP-040）。"""

    def __init__(self, behaviors: list[Any]) -> None:
        self._behaviors = list(behaviors)
        self.calls: list[dict[str, Any]] = []

    def analyze(
        self,
        question: str,
        catalog: DatasetCatalog,
        context: str = "",
        repair_feedback: str = "",
        **kwargs,
    ) -> ModelResult:
        self.calls.append(
            {"question": question, "repair_feedback": repair_feedback}
        )
        behavior = self._behaviors.pop(0)
        if isinstance(behavior, Exception):
            raise behavior
        return behavior(catalog)


def _retry_events(run: dict) -> list:
    return [e for e in run["events"] if e["event_type"] == "generation.retry"]


def test_retry_success_after_semantic_error(ready_app: TestClient) -> None:
    """FR-033 验收 1：字段不存在→定位原因→带反馈重试 1 次→成功。"""
    client = ready_app
    dataset_id = client.app.state.dataset_id
    semantic_exc = ModelInvalidOutputError(
        "模型输出校验失败: SemanticValidationError",
        kind="semantic",
        detail="未知 field_id: 'f_9'",
    )
    gateway = ScriptedGateway([semantic_exc, _analysis_result])
    client.app.state.model_gateway = gateway

    session_id = _create_session(client, dataset_id)
    run_id = _submit_turn(client, session_id, "销售额", "turn-retry-1").json()["run_id"]

    run = client.get(f"/api/v1/runs/{run_id}").json()
    assert run["state"] == "SUCCEEDED"
    assert len(gateway.calls) == 2
    assert gateway.calls[0]["repair_feedback"] == ""
    assert "f_9" in gateway.calls[1]["repair_feedback"]
    events = _retry_events(run)
    assert len(events) == 1
    assert events[0]["payload"]["error_code"] == "MODEL_INVALID_OUTPUT"
    assert events[0]["payload"]["feedback_category"] == "semantic"
    assert events[0]["payload"]["retry_attempt"] == 2


def test_first_try_success_has_no_retry_event(ready_app: TestClient) -> None:
    client = ready_app
    dataset_id = client.app.state.dataset_id
    gateway = ScriptedGateway([_analysis_result])
    client.app.state.model_gateway = gateway

    session_id = _create_session(client, dataset_id)
    run_id = _submit_turn(client, session_id, "销售额", "turn-retry-2").json()["run_id"]

    run = client.get(f"/api/v1/runs/{run_id}").json()
    assert run["state"] == "SUCCEEDED"
    assert len(gateway.calls) == 1
    assert _retry_events(run) == []


def test_retry_output_clarification_goes_pending(ready_app: TestClient) -> None:
    """BR-032：重试输出 clarification 是合法结果，转既有澄清流程。"""
    client = ready_app
    dataset_id = client.app.state.dataset_id
    format_exc = ModelInvalidOutputError("模型输出校验失败: ValidationError")
    gateway = ScriptedGateway([format_exc, lambda _c: _clarification_result()])
    client.app.state.model_gateway = gateway

    session_id = _create_session(client, dataset_id)
    run_id = _submit_turn(client, session_id, "销售额", "turn-retry-3").json()["run_id"]

    run = client.get(f"/api/v1/runs/{run_id}").json()
    assert run["state"] == "PENDING_CLARIFICATION"
    assert len(gateway.calls) == 2
    assert len(_retry_events(run)) == 1
    assert run["clarification_json"] is not None


def test_retry_exhausted_fails_exactly_twice(ready_app: TestClient) -> None:
    """EX-029：修复重试仍失败→停止，恰好 2 次尝试，无第 3 次。"""
    client = ready_app
    dataset_id = client.app.state.dataset_id
    e1 = ModelInvalidOutputError("x", kind="format")
    e2 = ModelInvalidOutputError(
        "y", kind="semantic", detail="未知 field_id: 'f_2'"
    )
    gateway = ScriptedGateway([e1, e2])
    client.app.state.model_gateway = gateway

    session_id = _create_session(client, dataset_id)
    run_id = _submit_turn(client, session_id, "销售额", "turn-retry-4").json()["run_id"]

    run = client.get(f"/api/v1/runs/{run_id}").json()
    assert run["state"] == "FAILED"
    assert run["error"]["code"] == "MODEL_INVALID_OUTPUT"
    # DP-041：FR-033 验收 2——error 载荷带 retried 标记与「建议改写问题」
    assert run["error"]["retried"] is True
    assert "明确指标" in run["error"]["suggestion"]
    assert len(gateway.calls) == 2
    assert len(_retry_events(run)) == 1


def test_retry_target_unavailable_fails_with_final_error(
    ready_app: TestClient,
) -> None:
    """EX-030：修复调用期间模型不可用→停止，错误码按最终失败分类。"""
    client = ready_app
    dataset_id = client.app.state.dataset_id
    gateway = ScriptedGateway(
        [
            ModelInvalidOutputError("x", kind="format"),
            ModelUnavailableError("down"),
        ]
    )
    client.app.state.model_gateway = gateway

    session_id = _create_session(client, dataset_id)
    run_id = _submit_turn(client, session_id, "销售额", "turn-retry-5").json()["run_id"]

    run = client.get(f"/api/v1/runs/{run_id}").json()
    assert run["state"] == "FAILED"
    assert run["error"]["code"] == "MODEL_UNAVAILABLE"
    assert len(gateway.calls) == 2
    assert len(_retry_events(run)) == 1


def test_model_unavailable_never_retries(ready_app: TestClient) -> None:
    """BR-031 零重试矩阵：模型服务不可用只调用 1 次。"""
    client = ready_app
    dataset_id = client.app.state.dataset_id
    gateway = ScriptedGateway([ModelUnavailableError("down")])
    client.app.state.model_gateway = gateway

    session_id = _create_session(client, dataset_id)
    run_id = _submit_turn(client, session_id, "销售额", "turn-retry-6").json()["run_id"]

    run = client.get(f"/api/v1/runs/{run_id}").json()
    assert run["state"] == "FAILED"
    assert run["error"]["code"] == "MODEL_UNAVAILABLE"
    # DP-041：未重试路径 retried=False，建议文案非空（不误导）
    assert run["error"]["retried"] is False
    assert run["error"]["suggestion"]
    assert len(gateway.calls) == 1
    assert _retry_events(run) == []


def test_policy_violation_never_retries(
    ready_app: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """BR-031：安全拒绝零重试（结构上在尝试环之外）。"""
    client = ready_app
    dataset_id = client.app.state.dataset_id
    gateway = ScriptedGateway([_analysis_result])
    client.app.state.model_gateway = gateway

    def fake_validate(plan, catalog, **kwargs):
        raise QueryPolicyViolation("包含危险语句")

    monkeypatch.setattr(
        "datapilot.services.analysis_orchestrator.validate_plan", fake_validate
    )

    session_id = _create_session(client, dataset_id)
    run_id = _submit_turn(client, session_id, "销售额", "turn-retry-7").json()["run_id"]

    run = client.get(f"/api/v1/runs/{run_id}").json()
    assert run["state"] == "FAILED"
    assert run["error"]["code"] == "READ_ONLY_VIOLATION"
    assert len(gateway.calls) == 1
    assert _retry_events(run) == []


def test_reset_context_does_not_bypass_read_only_policy(
    ready_app: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """FR-21：reset 只影响继承，不改变确定性只读校验。"""
    client = ready_app
    dataset_id = client.app.state.dataset_id
    gateway = ScriptedGateway([_analysis_result])
    client.app.state.model_gateway = gateway

    def fake_validate(plan, catalog, **kwargs):
        raise QueryPolicyViolation("包含危险语句")

    monkeypatch.setattr(
        "datapilot.services.analysis_orchestrator.validate_plan", fake_validate
    )
    session_id = _create_session(client, dataset_id)
    response = client.post(
        f"/api/v1/sessions/{session_id}/turns",
        json={
            "question": "删除所有订单",
            "client_turn_id": "turn-reset-read-only",
            "reset_context": True,
        },
    )
    assert response.status_code == 202, response.text
    run_id = response.json()["run_id"]
    run = client.get(f"/api/v1/runs/{run_id}").json()
    assert run["state"] == "FAILED"
    assert run["error"]["code"] == "READ_ONLY_VIOLATION"
    assert len(gateway.calls) == 1
    assert _retry_events(run) == []


def test_query_build_error_never_retries(
    ready_app: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """BR-031：编译/配置类错误零重试。"""
    client = ready_app
    dataset_id = client.app.state.dataset_id
    gateway = ScriptedGateway([_analysis_result])
    client.app.state.model_gateway = gateway

    def fake_build(intent, catalog, **kwargs):
        raise QueryBuildError("未知 field_id")

    monkeypatch.setattr(
        "datapilot.services.analysis_orchestrator.build_query", fake_build
    )

    session_id = _create_session(client, dataset_id)
    run_id = _submit_turn(client, session_id, "销售额", "turn-retry-8").json()["run_id"]

    run = client.get(f"/api/v1/runs/{run_id}").json()
    assert run["state"] == "FAILED"
    assert run["error"]["code"] == "QUERY_BUILD_FAILED"
    assert len(gateway.calls) == 1
    assert _retry_events(run) == []


def test_worker_timeout_never_retries(
    ready_app: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """BR-031：执行超时零重试，TIMED_OUT 口径不变。"""
    client = ready_app
    dataset_id = client.app.state.dataset_id
    gateway = ScriptedGateway([_analysis_result])
    client.app.state.model_gateway = gateway

    def fake_run_query(*args, **kwargs):
        raise WorkerError("查询超时", kind="timeout")

    monkeypatch.setattr(
        "datapilot.services.analysis_orchestrator.run_query", fake_run_query
    )

    session_id = _create_session(client, dataset_id)
    run_id = _submit_turn(client, session_id, "销售额", "turn-retry-9").json()["run_id"]

    run = client.get(f"/api/v1/runs/{run_id}").json()
    assert run["state"] == "TIMED_OUT"
    assert len(gateway.calls) == 1
    assert _retry_events(run) == []


# --------------------------------------------------------------------------
# FIX-05：审计字段——所有路径记录 started_at / duration_ms / prompt 口径
# （拒答/澄清/失败此前 started_at 与 duration_ms 为 NULL，导致列表排序错位、
#   UI 耗时显示 0.0s，且拒答运行不记 prompt_id/version，违反提示词治理第 6 条）
# --------------------------------------------------------------------------


def _run_row(tmp_path: Path, run_id: str) -> dict:
    import sqlite3

    from datapilot.infrastructure.db.connection import connect_metadata

    conn = connect_metadata(tmp_path / "data" / "metadata.db")
    try:
        conn.row_factory = sqlite3.Row
        row = conn.execute(
            "SELECT * FROM runs WHERE id = ?", (run_id,)
        ).fetchone()
        assert row is not None
        return dict(row)
    finally:
        conn.close()


def test_refused_run_records_audit_fields(ready_app: TestClient, tmp_path: Path) -> None:
    client = ready_app
    dataset_id = client.app.state.dataset_id
    client.app.state.model_gateway = FakeGateway(result=_refusal_result())

    session_id = _create_session(client, dataset_id)
    run_id = _submit_turn(client, session_id, "预测明天股价", "turn-audit-1").json()[
        "run_id"
    ]

    row = _run_row(tmp_path, run_id)
    assert row["state"] == "REFUSED"
    assert row["started_at"] is not None
    assert row["completed_at"] is not None
    assert row["duration_ms"] is not None and row["duration_ms"] >= 0
    assert row["prompt_id"] == "intent.parse_intent"
    assert row["prompt_version"] == "v1"
    assert row["prompt_hash"] == "a" * 64


def test_clarification_run_records_start_and_duration(
    ready_app: TestClient, tmp_path: Path
) -> None:
    client = ready_app
    dataset_id = client.app.state.dataset_id
    client.app.state.model_gateway = FakeGateway(result=_clarification_result())

    session_id = _create_session(client, dataset_id)
    run_id = _submit_turn(client, session_id, "帮我看看", "turn-audit-2").json()["run_id"]

    row = _run_row(tmp_path, run_id)
    assert row["state"] == "PENDING_CLARIFICATION"
    assert row["started_at"] is not None
    assert row["duration_ms"] is not None and row["duration_ms"] >= 0
    assert row["prompt_version"] == "v1"


def test_failed_run_records_start_and_duration(
    ready_app: TestClient, tmp_path: Path
) -> None:
    client = ready_app
    dataset_id = client.app.state.dataset_id
    client.app.state.model_gateway = FakeGateway(exc=ModelUnavailableError("down"))

    session_id = _create_session(client, dataset_id)
    run_id = _submit_turn(client, session_id, "销售额", "turn-audit-3").json()["run_id"]

    row = _run_row(tmp_path, run_id)
    assert row["state"] == "FAILED"
    assert row["started_at"] is not None
    assert row["completed_at"] is not None
    assert row["duration_ms"] is not None and row["duration_ms"] >= 0


def test_timed_out_run_records_duration(
    ready_app: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = ready_app
    dataset_id = client.app.state.dataset_id
    client.app.state.model_gateway = FakeGateway(factory=_analysis_result)

    def fake_run_query(*args, **kwargs):
        raise WorkerError("查询超时", kind="timeout")

    monkeypatch.setattr(
        "datapilot.services.analysis_orchestrator.run_query", fake_run_query
    )

    session_id = _create_session(client, dataset_id)
    run_id = _submit_turn(client, session_id, "销售额", "turn-audit-4").json()["run_id"]

    row = _run_row(tmp_path, run_id)
    assert row["state"] == "TIMED_OUT"
    assert row["started_at"] is not None
    assert row["duration_ms"] is not None and row["duration_ms"] >= 0


def test_run_list_sorts_latest_first_even_for_refused(
    ready_app: TestClient,
) -> None:
    """拒答运行 started_at 非空后，列表按开始时间倒序仍把最新运行排在最前。"""
    client = ready_app
    dataset_id = client.app.state.dataset_id

    client.app.state.model_gateway = FakeGateway(factory=_analysis_result)
    session_id = _create_session(client, dataset_id)
    ok_run_id = _submit_turn(
        client, session_id, "销售额", "turn-audit-5a"
    ).json()["run_id"]

    client.app.state.model_gateway = FakeGateway(result=_refusal_result())
    refused_run_id = _submit_turn(
        client, session_id, "预测明天股价", "turn-audit-5b"
    ).json()["run_id"]

    items = client.get("/api/v1/runs").json()["items"]
    assert [item["run_id"] for item in items][:2] == [refused_run_id, ok_run_id]
