"""DP-128：意图快速路径与编排层的参数隔离测试。"""

from __future__ import annotations

from datapilot.config import Settings
from tests.integration.test_analysis_run import (
    FakeGateway,
    _analysis_result,
    _app,
    _create_session,
    _submit_turn,
    _upload_and_confirm,
)


class ThinkingFlagGateway(FakeGateway):
    def __init__(self):
        super().__init__(factory=_analysis_result)
        self.disable_thinking_calls: list[bool] = []

    def analyze(self, question, catalog, context="", repair_feedback="", **kwargs):
        self.disable_thinking_calls.append(bool(kwargs.get("disable_thinking", False)))
        return super().analyze(
            question,
            catalog,
            context=context,
            repair_feedback=repair_feedback,
            **kwargs,
        )


def _prepare(client, fixture_dir):
    dataset_id = _upload_and_confirm(client, fixture_dir)
    return _create_session(client, dataset_id)


def test_simple_question_uses_fast_path_only_when_enabled(tmp_path, built_fixtures):
    fixture_dir, _ = built_fixtures
    settings = Settings(
        workspace_root=tmp_path, _env_file=None, intent_fast_path_enabled=True
    )
    from tests.conftest import make_test_client

    with make_test_client(settings) as client:
        gateway = ThinkingFlagGateway()
        client.app.state.model_gateway = gateway
        session_id = _prepare(client, fixture_dir)
        response = _submit_turn(
            client, session_id, "销售金额合计是多少？", "fast-path-simple-1"
        )
        run_id = response.json()["run_id"]
        assert client.get(f"/api/v1/runs/{run_id}").json()["state"] == "SUCCEEDED"
        assert gateway.disable_thinking_calls == [True]
        events = client.get(f"/api/v1/runs/{run_id}").json()["events"]
        decision = [e for e in events if e["event_type"] == "intent.fast_path_decision"]
        assert decision[-1]["payload"]["reason_code"] == "SINGLE_AGGREGATE_NO_CONTEXT"


def test_complex_question_keeps_default_thinking(tmp_path, built_fixtures):
    fixture_dir, _ = built_fixtures
    settings = Settings(
        workspace_root=tmp_path, _env_file=None, intent_fast_path_enabled=True
    )
    from tests.conftest import make_test_client

    with make_test_client(settings) as client:
        gateway = ThinkingFlagGateway()
        client.app.state.model_gateway = gateway
        session_id = _prepare(client, fixture_dir)
        run_id = _submit_turn(
            client, session_id, "各渠道的销售金额合计", "fast-path-complex-1"
        ).json()["run_id"]
        assert client.get(f"/api/v1/runs/{run_id}").json()["state"] == "SUCCEEDED"
        assert gateway.disable_thinking_calls == [False]


def test_default_configuration_does_not_disable_thinking(tmp_path, built_fixtures):
    fixture_dir, _ = built_fixtures
    with _app(tmp_path) as client:
        gateway = ThinkingFlagGateway()
        client.app.state.model_gateway = gateway
        session_id = _prepare(client, fixture_dir)
        run_id = _submit_turn(
            client, session_id, "销售金额合计是多少？", "fast-path-default-1"
        ).json()["run_id"]
        assert client.get(f"/api/v1/runs/{run_id}").json()["state"] == "SUCCEEDED"
        assert gateway.disable_thinking_calls == [False]
