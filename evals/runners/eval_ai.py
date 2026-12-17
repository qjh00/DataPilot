#!/usr/bin/env python3
"""DataPilot AI 效果自动化评测脚本。

轻量级评测工具：读取 JSON 测试题 → 调用真实 API → 比对结果 → 生成 CSV 报告。

用法:
    python evals/runners/eval_ai.py evals/cases/eval_cases.json
    python evals/runners/eval_ai.py evals/cases/eval_cases.json --output report.csv

JSON 测试题格式见 evals/cases/eval_cases.json。
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import sys
import time
import uuid
from datetime import datetime
from pathlib import Path

# 用项目 dev 依赖已有的 httpx2（.venv 中已安装），零新增依赖；
# httpx2.Client 会自动管理 Cookie，登录下发的 datapilot_session 后续请求自动带上。
import httpx2

# 运行终态（含 PENDING_CLARIFICATION，前端到此停止轮询）
TERMINAL_STATES = frozenset(
    {"SUCCEEDED", "EMPTY", "REFUSED", "TIMED_OUT", "FAILED", "PENDING_CLARIFICATION"}
)

# 金额比较默认容差（元）
DEFAULT_TOLERANCE = 0.01
ROOT = Path(__file__).resolve().parents[2]


# ──────────────────────────────────────────────────────────
# API 客户端
# ──────────────────────────────────────────────────────────


class AuthError(RuntimeError):
    """登录鉴权失败（账号口令错误 / 未拿到会话 Cookie）。"""


class EvalClient:
    """DataPilot HTTP API 封装。V2.0 后所有 /api/v1/* 接口需带 datapilot_session Cookie。"""

    def __init__(
        self,
        base_url: str,
        timeout: int = 120,
        client: "httpx2.Client | None" = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        # 复用同一个 httpx2.Client：登录下发的 Set-Cookie 被 Client 自动保存，
        # 后续请求自动带上 Cookie（V2.0 鉴权所必需）。client 入参供测试注入 MockTransport。
        self.client = client or httpx2.Client(timeout=timeout)

    def login(self, username: str, password: str) -> None:
        """登录拿会话 Cookie。失败抛 AuthError，不静默降级。"""
        r = self.client.post(
            f"{self.base_url}/api/v1/auth/login",
            json={"username": username, "password": password},
            timeout=10,
        )
        if r.status_code != 200:
            raise AuthError(f"登录失败：HTTP {r.status_code} {r.text[:200]}")
        if not self.is_authenticated():
            raise AuthError("登录响应成功但未获取到 datapilot_session Cookie")

    def is_authenticated(self) -> bool:
        return "datapilot_session" in self.client.cookies

    def create_session(self, dataset_id: str) -> str:
        r = self.client.post(
            f"{self.base_url}/api/v1/sessions",
            json={"dataset_id": dataset_id},
            timeout=10,
        )
        r.raise_for_status()
        return r.json()["session_id"]

    def submit_question(self, session_id: str, question: str) -> tuple[str, int]:
        """提交问题，返回 (run_id, 服务端耗时ms)。同步端点，返回即编排完成。"""
        t0 = time.monotonic()
        r = self.client.post(
            f"{self.base_url}/api/v1/sessions/{session_id}/turns",
            json={"question": question, "client_turn_id": str(uuid.uuid4())},
            timeout=self.timeout,
        )
        elapsed = int((time.monotonic() - t0) * 1000)
        r.raise_for_status()
        return r.json()["run_id"], elapsed

    def get_run(self, run_id: str) -> dict:
        r = self.client.get(f"{self.base_url}/api/v1/runs/{run_id}", timeout=10)
        r.raise_for_status()
        return r.json()

    def wait_for_run(self, run_id: str, timeout: int = 120) -> dict:
        """轮询直到终态或超时。"""
        t0 = time.monotonic()
        while time.monotonic() - t0 < timeout:
            data = self.get_run(run_id)
            if data["state"] in TERMINAL_STATES:
                return data
            time.sleep(2)
        raise TimeoutError(f"运行 {run_id} 超时 ({timeout}s)")

    def get_result(self, run_id: str) -> dict | None:
        r = self.client.get(f"{self.base_url}/api/v1/runs/{run_id}/result", timeout=10)
        return r.json() if r.status_code == 200 else None


def check_backend_reachable(base_url: str, client: "httpx2.Client | None" = None) -> bool:
    """打免鉴权的 /healthz 探测后端可达性（不打 /api/v1/datasets，V2.0 下会 401 误判）。"""
    http = client or httpx2.Client(timeout=5)
    try:
        r = http.get(f"{base_url.rstrip('/')}/healthz", timeout=5)
        return r.status_code < 400
    except Exception:
        return False


def build_eval_client(
    base_url: str,
    timeout: int = 120,
    username: str | None = None,
    password: str | None = None,
    client: "httpx2.Client | None" = None,
) -> EvalClient:
    """从环境变量读取凭证（也可显式传参覆盖），登录后返回带会话 Cookie 的 EvalClient。"""
    username = username or os.environ.get("DATAPILOT_EVAL_USERNAME")
    password = password or os.environ.get("DATAPILOT_EVAL_PASSWORD")
    if not username or not password:
        raise RuntimeError(
            "缺少评测账号凭证：请设置环境变量 DATAPILOT_EVAL_USERNAME 与 DATAPILOT_EVAL_PASSWORD"
        )
    eval_client = EvalClient(base_url, timeout, client=client)
    eval_client.login(username, password)
    return eval_client


# ──────────────────────────────────────────────────────────
# 结果比对
# ──────────────────────────────────────────────────────────


def _num_equal(a: object, b: object, tol: float) -> bool:
    """数值比较，容差 tol；非数值退化为字符串精确比较。"""
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return abs(a - b) <= tol
    return str(a).strip() == str(b).strip()


def _fmt(v: object, max_len: int = 80) -> str:
    s = json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else str(v)
    return s if len(s) <= max_len else s[:max_len] + "..."


def check_value(result: dict | None, expected: dict) -> tuple[bool, str]:
    """比较单个单元格：result.rows[row][col] 与 expected.value。"""
    if result is None or not result.get("rows"):
        return False, "结果为空或不可用"
    row, col = expected.get("row", 0), expected.get("col", 0)
    rows = result["rows"]
    if row >= len(rows):
        return False, f"行索引 {row} 超出范围（共 {len(rows)} 行）"
    actual = rows[row][col]
    tol = expected.get("tolerance", DEFAULT_TOLERANCE)
    exp_v = expected.get("value")
    if _num_equal(actual, exp_v, tol):
        return True, ""
    return False, f"数值不匹配：期望={_fmt(exp_v)}, 实际={_fmt(actual)}"


def check_table(result: dict | None, expected: dict) -> tuple[bool, str]:
    """比较表格：列名 + 所有行。"""
    if result is None:
        return False, "结果不可用"
    tol = expected.get("tolerance", DEFAULT_TOLERANCE)

    exp_cols = expected.get("expected_columns", [])
    act_cols = [c["name"] for c in result.get("columns", [])]
    if exp_cols and exp_cols != act_cols:
        return False, f"列名不匹配：期望={exp_cols}, 实际={act_cols}"

    exp_rows = expected.get("expected_rows", [])
    act_rows = result.get("rows", [])
    # 前缀匹配：实际行数 ≥ 期望时，只逐行比对前 len(exp_rows) 行。
    # 修复 V2.0 前 TOP-N 题误 FAIL（实际返回 30 行、期望只比前 3 行却因行数不等判失败）。
    if len(act_rows) < len(exp_rows):
        return False, f"行数不足：期望至少{len(exp_rows)}行，实际={len(act_rows)}行"

    for i, exp_row in enumerate(exp_rows):
        act_row = act_rows[i]
        if len(exp_row) != len(act_row):
            return False, f"第{i+1}行列数不匹配：期望={len(exp_row)}, 实际={len(act_row)}"
        for j, (exp_val, act_val) in enumerate(zip(exp_row, act_row)):
            if not _num_equal(act_val, exp_val, tol):
                return False, (
                    f"第{i+1}行第{j+1}列不匹配：期望={_fmt(exp_val)}, 实际={_fmt(act_val)}"
                )
    return True, ""


def check_order(result: dict | None, expected: dict) -> tuple[bool, str]:
    """检查某列的排序。expected_order 为空列表时只检查非降序/非升序。"""
    if result is None or not result.get("rows"):
        return False, "结果为空或不可用"
    col = expected.get("col", 0)
    exp_order = expected.get("expected_order", [])
    actual_vals = [row[col] for row in result["rows"]]

    if exp_order:
        # 精确顺序比较（字符串比较）
        act_str = [str(v) for v in actual_vals]
        exp_str = [str(v) for v in exp_order]
        if act_str == exp_str:
            return True, ""
        return False, f"排序不匹配：期望={exp_str}, 实际={act_str}"

    # 无 expected_order 时检查数值非递增或非递减
    nums = [v for v in actual_vals if isinstance(v, (int, float))]
    if len(nums) < 2:
        return True, ""
    ascending = all(nums[i] <= nums[i + 1] for i in range(len(nums) - 1))
    descending = all(nums[i] >= nums[i + 1] for i in range(len(nums) - 1))
    if ascending or descending:
        return True, ""
    return False, f"排序无序：数值列={nums}"


def check_result(result: dict | None, check: dict) -> tuple[bool, str]:
    """按 check.type 分发比对。"""
    ctype = check.get("type", "state_only")
    if ctype == "value":
        return check_value(result, check)
    if ctype == "table":
        return check_table(result, check)
    if ctype == "order":
        return check_order(result, check)
    return True, ""  # state_only


# ──────────────────────────────────────────────────────────
# 评测主流程
# ──────────────────────────────────────────────────────────


def run_case(
    client: EvalClient,
    case: dict,
    dataset_id: str,
    timeout: int,
) -> list[dict]:
    """执行单个测试用例（可能含多轮）。返回每轮一行记录。"""
    records: list[dict] = []
    # 独立测试题用独立会话；同一 case 的多轮共享会话（保留上下文）
    try:
        session_id = client.create_session(dataset_id)
    except Exception as e:
        # 会话创建失败，所有轮次标记失败
        for i, turn in enumerate(case.get("turns", []), 1):
            records.append(
                _make_record(case, i, turn, "ERROR", "ERROR", None, 0, False, f"创建会话失败: {e}")
            )
        return records

    for turn_num, turn in enumerate(case.get("turns", []), 1):
        question = turn.get("question", "")
        expected_state = turn.get("expected_state", "SUCCEEDED")
        check = turn.get("check", {"type": "state_only"})

        try:
            run_id, elapsed_ms = client.submit_question(session_id, question)
            run_data = client.wait_for_run(run_id, timeout)
            actual_state = run_data["state"]

            result = None
            if actual_state in ("SUCCEEDED", "EMPTY"):
                result = client.get_result(run_id)

            passed, reason = True, ""
            if actual_state != expected_state:
                passed = False
                reason = f"状态不匹配：期望={expected_state}, 实际={actual_state}"
            elif check.get("type", "state_only") != "state_only":
                ok, r = check_result(result, check)
                if not ok:
                    passed = False
                    reason = r

            records.append(
                _make_record(
                    case, turn_num, turn,
                    expected_state, actual_state, result,
                    elapsed_ms, passed, reason,
                )
            )

        except TimeoutError as e:
            records.append(
                _make_record(case, turn_num, turn, expected_state, "TIMEOUT", None, 0, False, str(e))
            )
        except Exception as e:
            records.append(
                _make_record(case, turn_num, turn, expected_state, "ERROR", None, 0, False, f"{type(e).__name__}: {e}")
            )

    return records


def _make_record(
    case: dict, turn_num: int, turn: dict,
    expected_state: str, actual_state: str,
    result: dict | None, elapsed_ms: int,
    passed: bool, reason: str,
) -> dict:
    check = turn.get("check", {"type": "state_only"})
    actual_answer = ""
    if result and result.get("rows"):
        actual_answer = json.dumps(result["rows"][:3], ensure_ascii=False)
        if len(result.get("rows", [])) > 3:
            actual_answer += f" ...(共{len(result['rows'])}行)"
    elif result is not None:
        actual_answer = "(空结果)"

    return {
        "case_id": case.get("id", "?"),
        "description": case.get("description", ""),
        "turn": turn_num,
        "question": turn.get("question", ""),
        "expected_state": expected_state,
        "actual_state": actual_state,
        "check_type": check.get("type", "state_only"),
        "expected_answer": json.dumps(check, ensure_ascii=False),
        "actual_answer": actual_answer,
        "response_ms": elapsed_ms,
        "passed": "PASS" if passed else "FAIL",
        "failure_reason": reason,
    }


# ──────────────────────────────────────────────────────────
# CSV 报告
# ──────────────────────────────────────────────────────────

CSV_COLUMNS = [
    "case_id", "description", "turn", "question",
    "expected_state", "actual_state", "check_type",
    "expected_answer", "actual_answer",
    "response_ms", "passed", "failure_reason",
]


def write_csv(records: list[dict], output_path: Path) -> None:
    with open(output_path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=CSV_COLUMNS)
        writer.writeheader()
        writer.writerows(records)


def print_summary(records: list[dict]) -> None:
    total = len(records)
    passed = sum(1 for r in records if r["passed"] == "PASS")
    failed = total - passed
    rate = (passed / total * 100) if total else 0
    durations = [r["response_ms"] for r in records if r["response_ms"] > 0]
    avg_ms = sum(durations) / len(durations) if durations else 0

    print()
    print("=" * 56)
    print("  评测总结")
    print("=" * 56)
    print(f"  总轮次数:    {total}")
    print(f"  通过:        {passed}")
    print(f"  失败:        {failed}")
    print(f"  通过率:      {rate:.1f}%")
    print(f"  平均响应耗时: {avg_ms:.0f} ms")

    if failed:
        print()
        print("  失败用例:")
        for r in records:
            if r["passed"] == "FAIL":
                print(f"    [{r['case_id']}/turn{r['turn']}] {r['question'][:30]}")
                print(f"      原因: {r['failure_reason']}")
    print("=" * 56)


# ──────────────────────────────────────────────────────────
# 入口
# ──────────────────────────────────────────────────────────


def main() -> None:
    parser = argparse.ArgumentParser(description="DataPilot AI 效果自动化评测")
    parser.add_argument("config", help="测试题 JSON 文件路径")
    parser.add_argument("--output", "-o", default=None, help="CSV 报告输出路径")
    args = parser.parse_args()

    config_path = Path(args.config)
    if not config_path.exists():
        print(f"测试题文件不存在: {config_path}")
        sys.exit(1)

    with open(config_path, encoding="utf-8") as f:
        config = json.load(f)

    base_url = config.get("base_url", "http://127.0.0.1:8000")
    dataset_id = config.get("dataset_id", "")
    timeout = config.get("timeout_per_turn", 120)
    cases = config.get("cases", [])

    if not dataset_id:
        print("JSON 配置缺少 dataset_id")
        sys.exit(1)
    if not cases:
        print("JSON 配置缺少 cases")
        sys.exit(1)

    # 检查后端可达：打免鉴权的 /healthz（V2.0 下 /api/v1/datasets 会 401 误判不可达）
    if not check_backend_reachable(base_url):
        print(f"无法连接后端 {base_url}，请先启动 DataPilot")
        sys.exit(1)

    # 登录拿会话 Cookie：凭证从环境变量 DATAPILOT_EVAL_USERNAME/PASSWORD 读取，不写死、不进 git
    try:
        client = build_eval_client(base_url, timeout)
    except (RuntimeError, AuthError) as e:
        print(f"评测登录失败：{e}")
        sys.exit(1)

    print(f"DataPilot AI 效果评测")
    print(f"  后端:   {base_url}")
    print(f"  数据集: {dataset_id}")
    print(f"  用例数: {len(cases)}")
    print()

    all_records: list[dict] = []
    for i, case in enumerate(cases, 1):
        cid = case.get("id", f"#{i}")
        desc = case.get("description", "")
        n_turns = len(case.get("turns", []))
        print(f"[{i}/{len(cases)}] {cid} {desc} ({n_turns}轮) ...", end=" ", flush=True)

        records = run_case(client, case, dataset_id, timeout)
        all_records.extend(records)

        case_pass = all(r["passed"] == "PASS" for r in records)
        case_ms = sum(r["response_ms"] for r in records)
        status = "PASS" if case_pass else "FAIL"
        print(f"{status} ({case_ms}ms)")

    # 输出 CSV
    output_path = Path(args.output) if args.output else ROOT / "evals" / "reports" / f"eval_report_{datetime.now():%Y%m%d_%H%M%S}.csv"
    output_path.parent.mkdir(parents=True, exist_ok=True)
    write_csv(all_records, output_path)

    print_summary(all_records)
    print(f"\n报告已保存: {output_path}")


if __name__ == "__main__":
    main()
