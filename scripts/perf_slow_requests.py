#!/usr/bin/env python3
"""慢请求前后对照测量：真实 HTTP 提交 + 轮询 + 结果校验。

只输出测量证据，不改变模型提示词或查询行为。认证优先使用评测账号；
本地无口令时可通过 DATAPILOT_EVAL_SESSION_TOKEN 注入已有会话 Cookie。
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx2

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "evals" / "runners"))

from eval_ai import TERMINAL_STATES, check_result  # noqa: E402

DEFAULT_CASES = ("TC002", "TC012", "TC009")
SUCCESS_STATES = {"SUCCEEDED", "EMPTY"}
POST_EVENTS = {
    "explanation": ("explanation.generated", "explanation.degraded", "explanation.skipped"),
    "chart": ("chart.generated", "chart.skipped", "CHART_RENDER_FAILED"),
}


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _event_times(run: dict[str, Any]) -> dict[str, str]:
    return {
        event["event_type"]: event["created_at"]
        for event in run.get("events", [])
        if event.get("created_at")
    }


def _is_query_terminal(state: str) -> bool:
    return state in TERMINAL_STATES


def _postprocess_done(run: dict[str, Any]) -> bool:
    state = run["state"]
    if not _is_query_terminal(state):
        return False
    # EMPTY/REFUSED/CLARIFICATION/FAILED/TIMED_OUT 等没有图表或解释后处理；
    # SUCCEEDED 只需等待图表终态。DP-128 起 AI 解释按需生成，不再属于首查收尾。
    if state != "SUCCEEDED":
        return True
    names = set(_event_times(run))
    return bool(names.intersection(POST_EVENTS["chart"]))


def _auth_client(base_url: str, timeout: float) -> httpx2.Client:
    client = httpx2.Client(timeout=timeout)
    token = os.environ.get("DATAPILOT_EVAL_SESSION_TOKEN", "")
    if token:
        client.cookies.set("datapilot_session", token)
        return client
    username = os.environ.get("DATAPILOT_EVAL_USERNAME", "")
    password = os.environ.get("DATAPILOT_EVAL_PASSWORD", "")
    if not username or not password:
        raise RuntimeError(
            "需要 DATAPILOT_EVAL_SESSION_TOKEN，或 DATAPILOT_EVAL_USERNAME/PASSWORD"
        )
    response = client.post(
        f"{base_url}/api/v1/auth/login",
        json={"username": username, "password": password},
        timeout=10,
    )
    if response.status_code != 200:
        raise RuntimeError(f"登录失败：HTTP {response.status_code}")
    return client


def _create_session(client: httpx2.Client, base_url: str, dataset_id: str) -> str:
    response = client.post(
        f"{base_url}/api/v1/sessions", json={"dataset_id": dataset_id}, timeout=10
    )
    response.raise_for_status()
    return response.json()["session_id"]


def _get_run(client: httpx2.Client, base_url: str, run_id: str) -> dict[str, Any]:
    response = client.get(f"{base_url}/api/v1/runs/{run_id}", timeout=10)
    response.raise_for_status()
    return response.json()


def _get_result(client: httpx2.Client, base_url: str, run_id: str) -> dict[str, Any] | None:
    response = client.get(f"{base_url}/api/v1/runs/{run_id}/result", timeout=10)
    if response.status_code == 200:
        return response.json()
    return None


def _model_calls(run: dict[str, Any]) -> list[dict[str, Any]]:
    calls = []
    for event in run.get("events", []):
        if event.get("event_type") != "model.call":
            continue
        payload = event.get("payload") or {}
        calls.append(
            {
                "stage": payload.get("stage"),
                "attempt": payload.get("attempt"),
                "duration_ms": payload.get("duration_ms"),
                "prompt_tokens": payload.get("prompt_tokens"),
                "completion_tokens": payload.get("completion_tokens"),
                "total_tokens": payload.get("total_tokens"),
                "cached_tokens": payload.get("cached_tokens"),
                "prompt_version": payload.get("prompt_version"),
            }
        )
    return calls


def measure_one(
    client: httpx2.Client,
    *,
    base_url: str,
    dataset_id: str,
    case_id: str,
    question: str,
    expected_state: str,
    check: dict[str, Any],
    timeout_seconds: float,
    poll_interval: float,
) -> dict[str, Any]:
    session_id = _create_session(client, base_url, dataset_id)
    started = time.perf_counter()
    response = client.post(
        f"{base_url}/api/v1/sessions/{session_id}/turns",
        json={"question": question, "client_turn_id": uuid.uuid4().hex},
        timeout=timeout_seconds,
    )
    submit_ms = round((time.perf_counter() - started) * 1000, 1)
    response.raise_for_status()
    run_id = response.json()["run_id"]
    after_submit = time.perf_counter()

    query_observed_ms: float | None = None
    table_observed_ms: float | None = None
    postprocess_observed_ms: float | None = None
    final_run: dict[str, Any] | None = None
    result: dict[str, Any] | None = None
    deadline = started + timeout_seconds

    while time.perf_counter() < deadline:
        final_run = _get_run(client, base_url, run_id)
        if query_observed_ms is None and _is_query_terminal(final_run["state"]):
            query_observed_ms = round((time.perf_counter() - started) * 1000, 1)
            # 无后处理的终态在首次观察到查询完成时即为 done，不能沿用最后轮询时间。
            if postprocess_observed_ms is None and final_run["state"] != "SUCCEEDED":
                postprocess_observed_ms = query_observed_ms
        if (
            table_observed_ms is None
            and final_run["state"] in SUCCESS_STATES
            and final_run.get("result_available")
        ):
            result = _get_result(client, base_url, run_id)
            if result is not None:
                table_observed_ms = round((time.perf_counter() - started) * 1000, 1)
        if _is_query_terminal(final_run["state"]) and _postprocess_done(final_run):
            postprocess_observed_ms = round((time.perf_counter() - started) * 1000, 1)
            break
        time.sleep(poll_interval)

    if final_run is None:
        raise TimeoutError(f"无法读取运行 {run_id}")
    # 超时仍未到查询终态时保留 None；不能用 deadline 伪造“终态/后处理完成”耗时。
    if (
        postprocess_observed_ms is None
        and _is_query_terminal(final_run["state"])
        and _postprocess_done(final_run)
    ):
        postprocess_observed_ms = round((time.perf_counter() - started) * 1000, 1)

    state_ok = final_run["state"] == expected_state
    check_ok, check_error = check_result(result, check) if state_ok else (False, "状态不符合预期")
    events = _event_times(final_run)
    succeeded_at = events.get("run.succeeded") or events.get("run.empty")
    query_started_at = events.get("parsing.started")
    explain_at = next(
        (events[name] for name in POST_EVENTS["explanation"] if name in events), None
    )
    chart_at = next((events[name] for name in POST_EVENTS["chart"] if name in events), None)
    calls = _model_calls(final_run)
    return {
        "case_id": case_id,
        "question": question,
        "expected_state": expected_state,
        "actual_state": final_run["state"],
        "state_ok": state_ok,
        "result_ok": check_ok if expected_state in SUCCESS_STATES else state_ok,
        "check_error": check_error or None,
        "run_id": run_id,
        "result_hash": result.get("result_hash") if result else None,
        "row_count": result.get("row_count") if result else final_run.get("row_count"),
        "total_row_count": result.get("total_row_count")
        if result
        else final_run.get("total_row_count"),
        "truncated": result.get("truncated") if result else final_run.get("truncated"),
        "submit_ms": submit_ms,
        "submit_to_poll_ms": round((time.perf_counter() - after_submit) * 1000, 1),
        "query_terminal_observed_ms": query_observed_ms,
        "table_ready_observed_ms": table_observed_ms,
        "postprocess_done_observed_ms": postprocess_observed_ms,
        "server_duration_ms": final_run.get("elapsed_ms"),
        "server_event_times": {
            "parsing_started": query_started_at,
            "query_succeeded": succeeded_at,
            "explanation_done": explain_at,
            "chart_done": chart_at,
        },
        "explanation_mode": "on_demand_not_in_first_query",
        "model_calls": calls,
        "model_call_count": len(calls),
    }


def _percentile(values: list[float], fraction: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    index = min(len(ordered) - 1, round(fraction * (len(ordered) - 1)))
    return ordered[index]


def summarize(records: list[dict[str, Any]]) -> dict[str, Any]:
    def stats(key: str) -> dict[str, Any] | None:
        values = [float(r[key]) for r in records if r.get(key) is not None]
        if not values:
            return None
        return {
            "n": len(values),
            "mean_ms": round(statistics.mean(values), 1),
            "median_ms": round(statistics.median(values), 1),
            "p95_ms": round(_percentile(values, 0.95), 1),
            "max_ms": round(max(values), 1),
        }

    token_keys = ("prompt_tokens", "completion_tokens", "total_tokens", "cached_tokens")
    token_totals: dict[str, int | None] = {}
    for key in token_keys:
        vals = [
            call.get(key)
            for record in records
            for call in record["model_calls"]
            if call.get(key) is not None
        ]
        token_totals[key] = sum(vals) if vals else None
    return {
        "runs": len(records),
        "state_ok": sum(1 for r in records if r["state_ok"]),
        "result_ok": sum(1 for r in records if r["result_ok"]),
        "submit": stats("submit_ms"),
        "query_terminal_observed": stats("query_terminal_observed_ms"),
        "table_ready_observed": stats("table_ready_observed_ms"),
        "postprocess_done_observed": stats("postprocess_done_observed_ms"),
        "server_duration": stats("server_duration_ms"),
        "model_call_count": sum(r["model_call_count"] for r in records),
        "token_totals": token_totals,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--dataset-id", required=True)
    parser.add_argument("--cases-file", type=Path, default=ROOT / "evals" / "cases" / "eval_cases.json")
    parser.add_argument("--case-ids", nargs="+", default=list(DEFAULT_CASES))
    parser.add_argument("--repeat", type=int, default=3)
    parser.add_argument("--timeout", type=float, default=150)
    parser.add_argument("--poll-interval", type=float, default=0.25)
    parser.add_argument("--label", required=True, help="baseline_sync / optimized_async 等")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()

    if args.repeat < 1 or args.repeat > 10:
        raise SystemExit("repeat 必须在 1~10 之间")
    data = json.loads(args.cases_file.read_text(encoding="utf-8"))
    cases = {case["id"]: case for case in data["cases"]}
    missing = [case_id for case_id in args.case_ids if case_id not in cases]
    if missing:
        raise SystemExit(f"未知用例: {missing}")

    records = []
    with _auth_client(args.base_url, args.timeout) as client:
        health = client.get(f"{args.base_url}/healthz", timeout=5)
        health.raise_for_status()
        for case_id in args.case_ids:
            case = cases[case_id]
            turn = case["turns"][0]
            for iteration in range(1, args.repeat + 1):
                print(f"[{case_id} #{iteration}] {turn['question']}", flush=True)
                record = measure_one(
                    client,
                    base_url=args.base_url,
                    dataset_id=args.dataset_id,
                    case_id=case_id,
                    question=turn["question"],
                    expected_state=turn.get("expected_state", "SUCCEEDED"),
                    check=turn.get("check", {"type": "state_only"}),
                    timeout_seconds=args.timeout,
                    poll_interval=args.poll_interval,
                )
                record["iteration"] = iteration
                records.append(record)
                print(
                    f"  state={record['actual_state']} submit={record['submit_ms']}ms "
                    f"table={record['table_ready_observed_ms']}ms "
                    f"done={record['postprocess_done_observed_ms']}ms "
                    f"ok={record['result_ok']}",
                    flush=True,
                )

    report = {
        "generated_at": _now_iso(),
        "label": args.label,
        "measurement": {
            "base_url": args.base_url,
            "health": health.json(),
            "dataset_id": args.dataset_id,
            "case_ids": args.case_ids,
            "repeat": args.repeat,
            "serial": True,
            "poll_interval_seconds": args.poll_interval,
            "client": "httpx2; same process; wall clock perf_counter",
            "event_timestamp_precision": "server UTC ISO strings, typically second precision",
            "token_note": "仅当运行事件包含 model.call 时统计；缺失表示当前版本未记录，不是 0。",
        },
        "summary": summarize(records),
        "records": records,
    }
    output = args.output or (
        ROOT / "evals" / "reports" / f"perf_{args.label}_{int(time.time())}.json"
    )
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report["summary"], ensure_ascii=False, indent=2))
    print(f"REPORT={output}")


if __name__ == "__main__":
    main()
