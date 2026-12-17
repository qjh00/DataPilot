"""DP-079：评估看板聚合查询内核（FR-065 / BR-067~072）。

职责：对 runs / feedback 做只读聚合查询，产出运行质量与反馈统计。
只读派生统计（BR-067）：本仓储不提供任何写方法，不回写业务表。

口径（BR-068/069，23 号增量规格）：
- 分组与终态以 domain/runs/run_state.py 状态机为唯一权威；
  终态 = TERMINAL_STATES（SUCCEEDED/EMPTY/REFUSED/TIMED_OUT/FAILED）。
- 成功率 = 成功组 ÷ 终态；PENDING_CLARIFICATION（澄清挂起，非终态）与
  进行中不入分母；未知状态兜底 other，计入 total 不入成功率。
- 覆盖率 = 有评价的终态 run 数 ÷ 终态 run 数；分母为 0 返回 None（页面显示「—」）。
- 时间范围按 started_at 闭区间；任一范围参数存在时 started_at 为空的 run
  不落入统计（与审计导出口径一致）。
脱敏（BR-071）：聚合结果只含计数、比率与枚举取值，不返回任何明文内容。
"""

from __future__ import annotations

import sqlite3
from typing import Any, Mapping

from datapilot.domain.runs.run_state import TERMINAL_STATES, RunState

# 结果分组（BR-069）
GROUP_SUCCEEDED = "succeeded"
GROUP_REFUSED = "refused"
GROUP_PENDING = "pending_clarification"
GROUP_FAILED = "failed"
GROUP_IN_PROGRESS = "in_progress"
GROUP_OTHER = "other"

GROUP_KEYS: tuple[str, ...] = (
    GROUP_SUCCEEDED,
    GROUP_REFUSED,
    GROUP_PENDING,
    GROUP_FAILED,
    GROUP_IN_PROGRESS,
    GROUP_OTHER,
)

_STATE_GROUP: dict[str, str] = {
    RunState.SUCCEEDED.value: GROUP_SUCCEEDED,
    RunState.EMPTY.value: GROUP_SUCCEEDED,
    RunState.REFUSED.value: GROUP_REFUSED,
    RunState.FAILED.value: GROUP_FAILED,
    RunState.TIMED_OUT.value: GROUP_FAILED,
    RunState.PENDING_CLARIFICATION.value: GROUP_PENDING,
    RunState.CREATED.value: GROUP_IN_PROGRESS,
    RunState.PARSING.value: GROUP_IN_PROGRESS,
    RunState.GENERATING.value: GROUP_IN_PROGRESS,
    RunState.VALIDATING.value: GROUP_IN_PROGRESS,
    RunState.EXECUTING.value: GROUP_IN_PROGRESS,
    RunState.VERIFYING.value: GROUP_IN_PROGRESS,
}

_RATE_DECIMALS = 4


def group_for_state(state: str) -> str:
    """状态 → 结果分组；未知状态兜底 other（不崩溃）。"""
    return _STATE_GROUP.get(state, GROUP_OTHER)


# 终态分组：从状态机 TERMINAL_STATES 推导，保持单一权威来源
_TERMINAL_GROUPS: frozenset[str] = frozenset(
    group_for_state(state.value) for state in TERMINAL_STATES
)


def compute_rate(numerator: int, denominator: int) -> float | None:
    """率值（保留 4 位小数）；分母为 0 返回 None（BR-068，不返回 0% 误导）。"""
    if denominator == 0:
        return None
    return round(numerator / denominator, _RATE_DECIMALS)


def feedback_reason_bucket(reason: str | None) -> str:
    """差评原因归桶；NULL 归 unclassified（未分类）。"""
    return reason if reason else "unclassified"


def summarize_states(state_counts: Mapping[str, int]) -> dict[str, Any]:
    """由 state→count 汇总出分组、总数、终态数与成功率（BR-069 口径）。"""
    groups = {key: 0 for key in GROUP_KEYS}
    total = 0
    for state, count in state_counts.items():
        groups[group_for_state(state)] += count
        total += count
    terminal = sum(groups[key] for key in _TERMINAL_GROUPS)
    return {
        "groups": groups,
        "total": total,
        "terminal": terminal,
        "success_rate": compute_rate(groups[GROUP_SUCCEEDED], terminal),
    }


def _where(conditions: list[str]) -> str:
    return f" WHERE {' AND '.join(conditions)}" if conditions else ""


def _range_conditions(
    start: str | None, end: str | None, *, alias: str = ""
) -> tuple[list[str], list[Any]]:
    """时间范围条件（started_at 闭区间，字符串比较 = 时间比较，ISO 格式）。"""
    if start is None and end is None:
        return [], []
    prefix = f"{alias}." if alias else ""
    conditions = [f"{prefix}started_at IS NOT NULL"]
    params: list[Any] = []
    if start is not None:
        conditions.append(f"{prefix}started_at >= ?")
        params.append(start)
    if end is not None:
        conditions.append(f"{prefix}started_at <= ?")
        params.append(end)
    return conditions, params


class EvaluationRepository:
    """评估看板只读聚合查询（BR-067：不提供任何写方法）。"""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self._conn = connection

    def run_stats(
        self, *, start: str | None = None, end: str | None = None
    ) -> dict[str, Any]:
        """运行质量统计（BR-069）：分组/成功率/耗时/错误码/截断/Prompt 版本/重试。"""
        conditions, params = _range_conditions(start, end)

        rows = self._conn.execute(
            f"SELECT state, COUNT(*) AS n FROM runs{_where(conditions)}"
            " GROUP BY state",
            params,
        ).fetchall()
        stats = summarize_states({row["state"]: row["n"] for row in rows})

        retry_rows = self._conn.execute(
            f"SELECT COUNT(*) AS n FROM runs{_where(conditions + ['attempt_count > 0'])}",
            params,
        ).fetchone()
        with_retry = retry_rows["n"]

        dur_row = self._conn.execute(
            "SELECT AVG(duration_ms) AS avg_ms, MAX(duration_ms) AS max_ms"
            f" FROM runs{_where(conditions + ['duration_ms IS NOT NULL'])}",
            params,
        ).fetchone()
        avg_ms = dur_row["avg_ms"]
        duration = {
            "avg": round(avg_ms, 1) if avg_ms is not None else None,
            "max": dur_row["max_ms"],
        }

        err_rows = self._conn.execute(
            "SELECT error_code, COUNT(*) AS n"
            f" FROM runs{_where(conditions + ['error_code IS NOT NULL'])}"
            " GROUP BY error_code",
            params,
        ).fetchall()
        error_codes = {row["error_code"]: row["n"] for row in err_rows}

        # 截断率 = truncated=1 ÷ 成功组（SUCCEEDED ∪ EMPTY）
        succ_states = sorted(
            state.value
            for state in RunState
            if group_for_state(state.value) == GROUP_SUCCEEDED
        )
        placeholders = ", ".join("?" for _ in succ_states)
        trunc_row = self._conn.execute(
            "SELECT COUNT(*) AS n FROM runs"
            f"{_where(conditions + [f'state IN ({placeholders})', 'truncated = 1'])}",
            [*params, *succ_states],
        ).fetchone()
        stats["truncated_rate"] = compute_rate(
            trunc_row["n"], stats["groups"][GROUP_SUCCEEDED]
        )

        pv_rows = self._conn.execute(
            "SELECT prompt_id, prompt_version, COUNT(*) AS n"
            f" FROM runs{_where(conditions + ['prompt_id IS NOT NULL'])}"
            " GROUP BY prompt_id, prompt_version"
            " ORDER BY prompt_id, prompt_version",
            params,
        ).fetchall()
        stats["duration_ms"] = duration
        stats["error_codes"] = error_codes
        stats["prompt_versions"] = [
            {
                "prompt_id": row["prompt_id"],
                "version": row["prompt_version"],
                "count": row["n"],
            }
            for row in pv_rows
        ]
        stats["with_retry"] = with_retry
        return stats

    def feedback_stats(
        self, *, start: str | None = None, end: str | None = None
    ) -> dict[str, Any]:
        """反馈统计（BR-068）：覆盖率/有用率/差评原因分布。"""
        run_conditions, run_params = _range_conditions(start, end)
        join = " FROM feedback f JOIN runs r ON r.id = f.run_id"

        rating_rows = self._conn.execute(
            "SELECT f.rating, COUNT(*) AS n"
            f"{join}{_where(run_conditions)} GROUP BY f.rating",
            run_params,
        ).fetchall()
        rating_counts = {row["rating"]: row["n"] for row in rating_rows}
        useful = rating_counts.get("useful", 0)
        useless = rating_counts.get("useless", 0)

        useless_condition = "f.rating = 'useless'"
        reason_rows = self._conn.execute(
            "SELECT f.reason, COUNT(*) AS n"
            f"{join}{_where(run_conditions + [useless_condition])}"
            " GROUP BY f.reason",
            run_params,
        ).fetchall()
        reasons: dict[str, int] = {}
        for row in reason_rows:
            bucket = feedback_reason_bucket(row["reason"])
            reasons[bucket] = reasons.get(bucket, 0) + row["n"]

        # 覆盖率 = 有评价的终态 run ÷ 终态 run（评价 UNIQUE(run_id)，COUNT 即 run 数）
        terminal_states = sorted(state.value for state in TERMINAL_STATES)
        placeholders = ", ".join("?" for _ in terminal_states)
        terminal_conditions = run_conditions + [f"state IN ({placeholders})"]
        terminal_total = self._conn.execute(
            f"SELECT COUNT(*) AS n FROM runs{_where(terminal_conditions)}",
            [*run_params, *terminal_states],
        ).fetchone()["n"]
        covered = self._conn.execute(
            "SELECT COUNT(*) AS n"
            f"{join}{_where(run_conditions + [f'r.state IN ({placeholders})'])}",
            [*run_params, *terminal_states],
        ).fetchone()["n"]

        return {
            "coverage_rate": compute_rate(covered, terminal_total),
            "useful": useful,
            "useless": useless,
            "useful_rate": compute_rate(useful, useful + useless),
            "reasons": reasons,
        }
