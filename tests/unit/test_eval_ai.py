"""eval_ai 端到端评测脚本单测（DP-125，TDD 先红后绿）。

覆盖：登录拿 Cookie 并在后续请求透传、登录失败报错、check_table
TOP-N 前缀匹配、可达性走 /healthz、凭证从环境变量读取。

用 httpx2.MockTransport（模拟传输层）隔离，不打真实后端、不消耗
模型额度，纯确定性验证参数管线与比对逻辑。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import httpx2
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "evals" / "runners"))
sys.path.insert(0, str(ROOT / "scripts"))

import eval_ai as ev  # noqa: E402
import perf_slow_requests as perf  # noqa: E402


def _mock_client(handler):
    """构造一个挂 MockTransport 的 httpx2.Client（Client 层会自动管理 Cookie）。"""
    return httpx2.Client(transport=httpx2.MockTransport(handler))


# ──────────────────────────────────────────────────────────
# 登录与 Cookie 透传（TC-125-01 / TC-125-02）
# ──────────────────────────────────────────────────────────


def test_login_stores_cookie_and_carries_on_subsequent_calls():
    seen: dict = {}

    def handler(request: httpx2.Request) -> httpx2.Response:
        if request.url.path == "/api/v1/auth/login":
            return httpx2.Response(
                200, headers={"set-cookie": "datapilot_session=tok123; Path=/"}
            )
        if request.url.path == "/api/v1/sessions":
            seen["cookie"] = request.headers.get("cookie", "")
            return httpx2.Response(200, json={"session_id": "sess-1"})
        return httpx2.Response(404)

    client = ev.EvalClient("http://test", client=_mock_client(handler))
    client.login("eva", "secret")
    assert client.is_authenticated() is True
    assert client.create_session("ds-1") == "sess-1"
    # 后续请求必须自动带上登录下发的 Cookie，否则 V2.0 鉴权会 401
    assert "datapilot_session=tok123" in seen["cookie"]


def test_login_failure_raises_auth_error_and_not_authenticated():
    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(401, json={"detail": "bad credentials"})

    client = ev.EvalClient("http://test", client=_mock_client(handler))
    with pytest.raises(ev.AuthError):
        client.login("eva", "wrong")
    assert client.is_authenticated() is False


# ──────────────────────────────────────────────────────────
# check_table 前缀匹配（TC-125-03）
# ──────────────────────────────────────────────────────────


def test_check_table_prefix_match_when_actual_has_more_rows():
    """TOP-N 场景：实际返回 3 行，期望只比前 2 行 → 应 PASS（V2.0 前严格相等会误 FAIL）。"""
    result = {
        "columns": [{"name": "a"}, {"name": "b"}],
        "rows": [[1, 10], [2, 20], [3, 30]],
    }
    expected = {"expected_columns": ["a", "b"], "expected_rows": [[1, 10], [2, 20]]}
    ok, reason = ev.check_table(result, expected)
    assert ok is True, reason


def test_check_table_fails_when_actual_fewer_than_expected():
    """实际行数少于期望 → FAIL（防止前缀匹配把缺行当通过）。"""
    result = {"columns": [{"name": "a"}], "rows": [[1]]}
    expected = {"expected_columns": ["a"], "expected_rows": [[1], [2]]}
    ok, reason = ev.check_table(result, expected)
    assert ok is False
    assert "行数" in reason


def test_check_table_exact_match_still_works():
    """行数相等时仍做全量逐行比对（不削弱原精确匹配语义）。"""
    result = {"columns": [{"name": "a"}], "rows": [[1], [2]]}
    expected = {"expected_columns": ["a"], "expected_rows": [[1], [2]]}
    ok, reason = ev.check_table(result, expected)
    assert ok is True, reason


def test_check_table_mismatch_in_prefix_still_fails():
    """前缀行内容不匹配 → FAIL（前缀匹配不是放水）。"""
    result = {"columns": [{"name": "a"}], "rows": [[1], [9], [3]]}
    expected = {"expected_columns": ["a"], "expected_rows": [[1], [2]]}
    ok, reason = ev.check_table(result, expected)
    assert ok is False


# ──────────────────────────────────────────────────────────
# 可达性 / healthz（TC-125-04）
# ──────────────────────────────────────────────────────────


def test_check_backend_reachable_uses_healthz():
    seen: dict = {}

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen["path"] = request.url.path
        return httpx2.Response(200)

    assert ev.check_backend_reachable("http://test", client=_mock_client(handler)) is True
    # 必须打免鉴权的 /healthz，不能打 /api/v1/datasets（V2.0 下会 401 误判不可达）
    assert seen["path"] == "/healthz"


def test_check_backend_unreachable_returns_false():
    def handler(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("connection refused")

    assert ev.check_backend_reachable("http://test", client=_mock_client(handler)) is False


# ──────────────────────────────────────────────────────────
# 凭证从环境变量读取（TC-125-05）
# ──────────────────────────────────────────────────────────


def test_build_eval_client_reads_env_and_logs_in(monkeypatch):
    monkeypatch.setenv("DATAPILOT_EVAL_USERNAME", "eva")
    monkeypatch.setenv("DATAPILOT_EVAL_PASSWORD", "secret")
    calls: list = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        if request.url.path == "/api/v1/auth/login":
            body = json.loads(request.content)
            calls.append((body.get("username"), body.get("password")))
            return httpx2.Response(
                200, headers={"set-cookie": "datapilot_session=t; Path=/"}
            )
        return httpx2.Response(200)

    client = ev.build_eval_client("http://test", client=_mock_client(handler))
    assert client.is_authenticated() is True
    assert calls == [("eva", "secret")]


def test_build_eval_client_missing_credentials_raises(monkeypatch):
    monkeypatch.delenv("DATAPILOT_EVAL_USERNAME", raising=False)
    monkeypatch.delenv("DATAPILOT_EVAL_PASSWORD", raising=False)
    with pytest.raises(RuntimeError) as ei:
        ev.build_eval_client("http://test")
    msg = str(ei.value)
    assert "DATAPILOT_EVAL_USERNAME" in msg
    assert "DATAPILOT_EVAL_PASSWORD" in msg


# ──────────────────────────────────────────────────────────
# DP-128 首查收尾口径：解释按需生成，非成功终态不等待图表
# ──────────────────────────────────────────────────────────


@pytest.mark.parametrize("state", ["REFUSED", "PENDING_CLARIFICATION", "FAILED"])
def test_perf_postprocess_done_immediately_for_non_success_terminal(state):
    run = {"state": state, "events": []}
    assert perf._is_query_terminal(state) is True
    assert perf._postprocess_done(run) is True


@pytest.mark.parametrize("state", ["QUEUED", "PARSING", "RUNNING"])
def test_perf_non_terminal_is_not_postprocess_done(state):
    assert perf._postprocess_done({"state": state, "events": []}) is False


def test_perf_succeeded_waits_for_chart_but_not_explanation():
    no_events = {"state": "SUCCEEDED", "events": []}
    explanation_only = {
        "state": "SUCCEEDED",
        "events": [
            {
                "event_type": "explanation.generated",
                "created_at": "2026-12-11T00:00:00+00:00",
            }
        ],
    }
    chart_done = {
        "state": "SUCCEEDED",
        "events": [
            {
                "event_type": "chart.skipped",
                "created_at": "2026-12-11T00:00:00+00:00",
            }
        ],
    }
    assert perf._postprocess_done(no_events) is False
    assert perf._postprocess_done(explanation_only) is False
    assert perf._postprocess_done(chart_done) is True


def test_perf_measure_timeout_keeps_terminal_timings_none(monkeypatch):
    run = {
        "state": "RUNNING",
        "events": [],
        "result_available": False,
        "elapsed_ms": None,
    }
    clock = iter([100.0, 100.0, 100.0, 100.0, 102.0, 102.0])
    monkeypatch.setattr(perf.time, "perf_counter", lambda: next(clock, 102.0))
    monkeypatch.setattr(perf, "_create_session", lambda *args: "sess-1")
    monkeypatch.setattr(perf, "_get_run", lambda *args: run)
    monkeypatch.setattr(perf.time, "sleep", lambda _seconds: None)

    class Client:
        def post(self, *args, **kwargs):
            request = httpx2.Request("POST", "http://test/api/v1/turns")
            return httpx2.Response(
                202, json={"run_id": "run-1"}, request=request
            )

    record = perf.measure_one(
        Client(),
        base_url="http://test",
        dataset_id="ds-1",
        case_id="TC-TIMEOUT",
        question="q",
        expected_state="SUCCEEDED",
        check={},
        timeout_seconds=1,
        poll_interval=0.01,
    )
    assert record["actual_state"] == "RUNNING"
    assert record["query_terminal_observed_ms"] is None
    assert record["postprocess_done_observed_ms"] is None
