"""DP-128 / FR-074：AI 解读按需生成的 API、权限、幂等与故障隔离测试。

全部使用 FakeGateway 与真实 SQLite/结果产物，不发起真实模型请求。
"""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from datapilot.config import Settings
from datapilot.domain.schemas import Filter
from datapilot.domain.schemas.common import SCHEMA_VERSION
from datapilot.infrastructure.model.gateway import ModelResult
from tests.conftest import make_test_client
from tests.integration.test_analysis_run import (
    FakeGateway,
    _analysis_result,
    _app,
    _create_session,
    _find_field,
    _submit_turn,
    _upload_and_confirm,
)


class ExplanationGateway(FakeGateway):
    """在意图模型之外记录 explain 调用，可控制阻塞与非法输出。"""

    def __init__(self, *, raw_text: str | None = None, exc: Exception | None = None):
        super().__init__(factory=_analysis_result, exc=exc)
        self.explain_calls = 0
        self._raw_text = raw_text or json.dumps(
            {
                "schema_version": SCHEMA_VERSION,
                "summary": "销售金额合计为 1730",
                "observations": ["请核对表格数据与证据口径"],
                "numeric_citations": [],
            },
            ensure_ascii=False,
        )
        self._lock = threading.Lock()

    def explain(self, user_question, result_summary, *, timeout_seconds=10):
        with self._lock:
            self.explain_calls += 1
        if self._exc is not None:
            raise self._exc
        return ModelResult(
            output=None,
            model_id="fake-model",
            prompt_id="explanation.explain",
            prompt_version="v1",
            prompt_sha256="b" * 64,
            duration_ms=5,
            usage={"prompt_tokens": 100, "completion_tokens": 20, "total_tokens": 120},
            raw_text=self._raw_text,
        )


def _ready_run(client, fixture_dir: Path, *, client_turn_id: str) -> str:
    dataset_id = _upload_and_confirm(client, fixture_dir)
    session_id = _create_session(client, dataset_id)
    response = _submit_turn(client, session_id, "销售额总和是多少", client_turn_id)
    assert response.status_code == 202, response.text
    run_id = response.json()["run_id"]
    assert client.get(f"/api/v1/runs/{run_id}").json()["state"] == "SUCCEEDED"
    return run_id


def test_success_does_not_call_explanation_until_post(tmp_path, built_fixtures) -> None:
    fixture_dir, _ = built_fixtures
    with _app(tmp_path) as client:
        gateway = ExplanationGateway()
        client.app.state.model_gateway = gateway
        run_id = _ready_run(client, fixture_dir, client_turn_id="on-demand-auto-1")
        assert gateway.explain_calls == 0

        initial = client.get(f"/api/v1/runs/{run_id}/explanation")
        assert initial.status_code == 200, initial.text
        body = initial.json()
        assert body["status"] == "not_generated"
        assert body["explanation"] is None
        assert body["programmatic_summary"]
        assert "结果共 1 行" in body["programmatic_summary"]
        assert "条原始记录" not in body["programmatic_summary"]

        generated = client.post(f"/api/v1/runs/{run_id}/explanation")
        assert generated.status_code == 200, generated.text
        body = generated.json()
        assert body["status"] == "ready"
        assert body["explanation"]["summary"] == "销售金额合计为 1730"
        assert gateway.explain_calls == 1

        again = client.post(f"/api/v1/runs/{run_id}/explanation")
        assert again.status_code == 200
        assert again.json()["status"] == "ready"
        assert gateway.explain_calls == 1, "成功解释必须复用，不得重复调用模型"

        fetched = client.get(f"/api/v1/runs/{run_id}/explanation")
        assert fetched.json()["status"] == "ready"
        assert fetched.json()["explanation"]["summary"] == "销售金额合计为 1730"


def test_explanation_failure_is_retryable_and_does_not_change_result(
    tmp_path, built_fixtures
) -> None:
    fixture_dir, _ = built_fixtures
    with _app(tmp_path) as client:
        gateway = ExplanationGateway(raw_text='{"schema_version":"1.0","summary":"金额 999999"}')
        client.app.state.model_gateway = gateway
        run_id = _ready_run(client, fixture_dir, client_turn_id="on-demand-fail-1")
        before = client.get(f"/api/v1/runs/{run_id}/result").json()

        failed = client.post(f"/api/v1/runs/{run_id}/explanation")
        assert failed.status_code == 200, failed.text
        body = failed.json()
        assert body["status"] == "unavailable"
        assert body["explanation"] is None
        assert body["reason_code"] == "validation_failed"
        assert body["programmatic_summary"]

        after = client.get(f"/api/v1/runs/{run_id}/result").json()
        assert after["result_hash"] == before["result_hash"]
        assert after["rows"] == before["rows"]
        assert client.get(f"/api/v1/runs/{run_id}").json()["state"] == "SUCCEEDED"

        gateway._raw_text = json.dumps(
            {
                "schema_version": SCHEMA_VERSION,
                "summary": "销售金额合计为 1730",
                "observations": [],
            },
            ensure_ascii=False,
        )
        retried = client.post(f"/api/v1/runs/{run_id}/explanation")
        assert retried.status_code == 200
        assert retried.json()["status"] == "ready"
        assert gateway.explain_calls == 2


def test_period_label_explanation_passes_service_validation() -> None:
    """UI11：期间标签和真实指标简称经过完整 ExplanationService 校验。"""
    from types import SimpleNamespace

    from datapilot.services.explanation_service import ExplanationService
    from datapilot.services.result_summary_service import build_result_summary

    result_view = SimpleNamespace(
        columns=[
            SimpleNamespace(name="交易日期·按月汇总", data_type="date"),
            SimpleNamespace(name="商品净销售额(元)合计", data_type="real"),
        ],
        rows=[("2026-07", 100.0), ("2026-08", 200.0), ("2026-09", 300.0)],
        row_count=3,
        total_row_count=3,
        truncated=False,
        empty=False,
    )
    summary = build_result_summary(result_view).to_prompt_context()
    gateway = ExplanationGateway(
        raw_text=json.dumps(
            {
                "schema_version": SCHEMA_VERSION,
                "summary": "2026-07 的商品净销售额为 100。",
                "observations": ["2026年8月的商品净销售额为200元。"],
                "numeric_citations": [],
            },
            ensure_ascii=False,
        )
    )

    explanation, reason = ExplanationService(gateway=gateway).generate_and_validate(
        run_id="period-label-ui11",
        user_question="按月统计商品净销售额",
        summary=summary,
    )

    assert reason is None
    assert explanation is not None
    assert explanation.summary == "2026-07 的商品净销售额为 100。"


def test_empty_result_rejects_generation_without_model_call(
    tmp_path, built_fixtures
) -> None:
    fixture_dir, _ = built_fixtures
    with _app(tmp_path) as client:
        gateway = ExplanationGateway()

        def empty_factory(catalog):
            status = _find_field(catalog, "status")
            return _analysis_result(
                catalog,
                filters=[Filter(field_id=status.field_id, op="eq", value="__none__")],
            )

        gateway._factory = empty_factory
        client.app.state.model_gateway = gateway
        dataset_id = _upload_and_confirm(client, fixture_dir)
        session_id = _create_session(client, dataset_id)
        response = _submit_turn(client, session_id, "不存在的状态", "on-demand-empty-1")
        run_id = response.json()["run_id"]
        assert client.get(f"/api/v1/runs/{run_id}").json()["state"] == "EMPTY"

        rejected = client.post(f"/api/v1/runs/{run_id}/explanation")
        assert rejected.status_code == 409, rejected.text
        assert gateway.explain_calls == 0


def test_missing_run_returns_404_without_model_call(tmp_path, built_fixtures) -> None:
    fixture_dir, _ = built_fixtures
    with _app(tmp_path) as client:
        gateway = ExplanationGateway()
        client.app.state.model_gateway = gateway
        response = client.post("/api/v1/runs/not-exist/explanation")
        assert response.status_code == 404
        assert gateway.explain_calls == 0


def test_concurrent_posts_share_one_model_call(tmp_path, built_fixtures) -> None:
    fixture_dir, _ = built_fixtures
    with _app(tmp_path) as client:
        gateway = ExplanationGateway()
        entered = threading.Event()
        release = threading.Event()

        original_explain = gateway.explain

        def blocking_explain(*args, **kwargs):
            entered.set()
            assert release.wait(timeout=10)
            return original_explain(*args, **kwargs)

        gateway.explain = blocking_explain
        client.app.state.model_gateway = gateway
        run_id = _ready_run(client, fixture_dir, client_turn_id="on-demand-concurrent-1")

        with ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(client.post, f"/api/v1/runs/{run_id}/explanation")
            assert entered.wait(timeout=10)
            second = pool.submit(client.post, f"/api/v1/runs/{run_id}/explanation")
            time.sleep(0.3)
            release.set()
            responses = [first.result(timeout=20), second.result(timeout=20)]

        assert [r.status_code for r in responses] == [200, 200]
        assert all(r.json()["status"] == "ready" for r in responses)
        assert gateway.explain_calls == 1


def test_invisible_run_404_and_shared_viewer_can_generate(tmp_path) -> None:
    from tests.security.test_horizontal_authz_e2e import _clients

    stack, _owner, other, settings = _clients(tmp_path)
    with stack:
        viewer = make_test_client(settings, role="viewer")
        viewer.__enter__()
        stack.callback(viewer.__exit__, None, None, None)
        for actor in (other,):
            response = actor.get("/api/v1/runs/run-priv/explanation")
            assert response.status_code == 404
            assert response.json()["error"]["code"] == "RUN_NOT_FOUND"
            response = actor.post("/api/v1/runs/run-priv/explanation")
            assert response.status_code == 404

        # run-team 是可见团队数据，但其表产物只有 text 列和一行；接口权限先于
        # 模型/摘要执行，这里用合法结果补齐，避免把 409 误当权限失败。
        db = settings.workspace_root / "data" / "metadata.db"
        conn = sqlite3.connect(db)
        try:
            schema = {
                "columns": [
                    {"name": "amount", "data_type": "real"},
                ],
                "rows": [[1730]],
                "row_count": 1,
                "total_row_count": 1,
                "truncated": False,
                "result_hash": "h-team",
            }
            conn.execute(
                "UPDATE result_artifacts SET schema_json=? WHERE run_id='run-team'"
                " AND kind='table'",
                (json.dumps(schema),),
            )
            conn.execute(
                "UPDATE runs SET row_count=1,total_row_count=1 WHERE id='run-team'"
            )
            conn.commit()
        finally:
            conn.close()

        denied = viewer.post("/api/v1/runs/run-team/explanation")
        # viewer 具有 READ，不应因 write=False 被 403；未配置 key 时返回 no_model。
        assert denied.status_code == 200, denied.text
        assert denied.json()["status"] == "unavailable"
        assert denied.json()["reason_code"] == "no_model"


def test_explanation_requires_authentication(tmp_path) -> None:
    settings = Settings(workspace_root=tmp_path, _env_file=None)
    with make_test_client(settings, role=None) as client:
        response = client.get("/api/v1/runs/any-run/explanation")
        assert response.status_code == 401
        assert response.json()["error"]["code"] == "AUTH_REQUIRED"
