"""DP-080/081：评估看板与评估登记 API（FR-065 / BR-067~071 / EX-060~063）。

GET  /api/v1/evaluations/dashboard?start=&end=  只读聚合看板
POST /api/v1/evals/import                       评估结论登记（append-only，BR-070）
GET  /api/v1/evals                              登记列表（分页，只读）

脱敏（BR-071）：看板响应只含聚合数字与枚举分布，不含任何明文内容。
AI 链路零改动：本模块不调用模型、不读提示词。
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, Request

from datapilot.api.errors import ApiError
from datapilot.domain.models import utc_now_iso
from datapilot.infrastructure.db.connection import connect_metadata
from datapilot.repositories.eval_summary_repository import (
    EvalDuplicateError,
    EvalSummaryRepository,
)
from datapilot.repositories.evaluation_repository import EvaluationRepository

from ..services.rbac_guard import OperationCategory
from .deps import require_role

router = APIRouter()

# 发布门槛（09 号评估报告口径：结构合格率 100% / 拒答正确率 100% / 综合匹配率 ≥95%）
_THRESHOLDS: dict[str, float] = {"struct": 1.0, "refusal": 1.0, "overall": 0.95}


def _parse_ts(value: str) -> str:
    """解析并归一化 ISO 时间（无时区视为 UTC），字符串比较 = 时间比较。

    非法输入统一抛 INVALID_TIME_RANGE（EX-062，含注入形态）。
    """
    text = value.strip()
    if not text:
        raise ApiError(
            400, "INVALID_TIME_RANGE", "时间范围不合法：时间不能为空"
        )
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        raise ApiError(
            400, "INVALID_TIME_RANGE", f"时间范围不合法：无法解析时间 {value!r}"
        )
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat(timespec="seconds")


@router.get("/evaluations/dashboard")
def get_evaluation_dashboard(
    request: Request,
    start: str | None = None,
    end: str | None = None,
    actor=Depends(require_role(OperationCategory.ADMIN)),
) -> dict[str, Any]:
    """评估看板聚合查询（BR-067：只读派生统计）。

    时间范围可缺省（=全部历史）；start/end 均按 started_at 闭区间过滤。
    eval_summary 为全部历史口径（「最近一次登记」是全局事实，不随时间筛选隐藏）。
    """
    start_s = _parse_ts(start) if start is not None else None
    end_s = _parse_ts(end) if end is not None else None
    if start_s is not None and end_s is not None and start_s > end_s:
        raise ApiError(
            400,
            "INVALID_TIME_RANGE",
            "时间范围不合法：开始时间需早于结束时间",
        )

    with connect_metadata(request.app.state.metadata_db_path) as conn:
        repo = EvaluationRepository(conn)
        run_stats = repo.run_stats(start=start_s, end=end_s)
        feedback_stats = repo.feedback_stats(start=start_s, end=end_s)
        eval_repo = EvalSummaryRepository(conn)
        latest = eval_repo.latest()
        history_count = eval_repo.count()

    return {
        "range": {"start": start_s, "end": end_s},
        "generated_at": utc_now_iso(),
        "run_stats": run_stats,
        "feedback_stats": feedback_stats,
        "eval_summary": {
            "latest": _summary_view(latest) if latest else None,
            "history_count": history_count,
        },
    }


# ---------------------------------------------------------------------------
# DP-081 评估登记（BR-070 append-only / EX-061 schema 校验）
# ---------------------------------------------------------------------------

_REQUIRED_STR: tuple[str, ...] = (
    "prompt.prompt_id",
    "prompt.version",
    "prompt.sha256",
    "environment.model_id",
    "dataset.test_set",
)
_REQUIRED_INT: tuple[str, ...] = (
    "dataset.total_cases",
    "metrics.struct_failure_count",
    "metrics.match_count",
)
_REQUIRED_NUMBER: tuple[str, ...] = ("metrics.overall_match_rate",)


def _dig(payload: dict[str, Any], path: str) -> tuple[bool, Any]:
    """按点路径取嵌套字段；任何一层缺失/非对象 → (False, None)。"""
    node: Any = payload
    for part in path.split("."):
        if not isinstance(node, dict) or part not in node:
            return False, None
        node = node[part]
    return True, node


def validate_import_payload(payload: dict[str, Any]) -> dict[str, Any]:
    """校验评估产物 JSON 并归一化为登记记录（EX-061）。

    程序确定性校验（不靠模型）：必填字段缺失/类型非法一次性列全；
    generated_at 归一化 UTC；eval_run_id 缺省用 prompt_id@version@generated_at 合成。

    Raises:
        ApiError: 400 EVAL_IMPORT_INVALID，details.missing 列出全部缺失/非法项。
    """
    invalid: list[str] = []

    if not isinstance(payload, dict):
        raise ApiError(
            400,
            "EVAL_IMPORT_INVALID",
            "登记文件格式不完整：顶层必须是 JSON 对象",
            details={"missing": ["<root>"]},
        )

    values: dict[str, Any] = {}
    for path in _REQUIRED_STR:
        found, value = _dig(payload, path)
        if not found or not isinstance(value, str) or not value.strip():
            invalid.append(path)
        else:
            values[path] = value.strip()
    for path in _REQUIRED_INT:
        found, value = _dig(payload, path)
        if not found or isinstance(value, bool) or not isinstance(value, int):
            invalid.append(path)
        else:
            values[path] = value
    for path in _REQUIRED_NUMBER:
        found, value = _dig(payload, path)
        if (
            not found
            or isinstance(value, bool)
            or not isinstance(value, (int, float))
        ):
            invalid.append(path)
        else:
            values[path] = float(value)

    generated_at: str | None = None
    found, raw_ts = _dig(payload, "generated_at")
    if not found or not isinstance(raw_ts, str) or not raw_ts.strip():
        invalid.append("generated_at")
    else:
        try:
            generated_at = _parse_ts(raw_ts)
        except ApiError:
            invalid.append("generated_at")

    eval_run_id: str | None = None
    if "eval_run_id" in payload:
        found, raw_id = _dig(payload, "eval_run_id")
        if not found or not isinstance(raw_id, str) or not raw_id.strip():
            invalid.append("eval_run_id")
        else:
            eval_run_id = raw_id.strip()

    token_total: int | None = None
    metrics_node = payload.get("metrics")
    metrics_dict = metrics_node if isinstance(metrics_node, dict) else {}
    if "token_total" in metrics_dict:
        found, raw_token = _dig(payload, "metrics.token_total")
        if not found or isinstance(raw_token, bool) or not isinstance(
            raw_token, int
        ):
            invalid.append("metrics.token_total")
        else:
            token_total = raw_token

    elapsed_total_ms: float | None = None
    if "elapsed_total_ms" in metrics_dict:
        found, raw_elapsed = _dig(payload, "metrics.elapsed_total_ms")
        if (
            not found
            or isinstance(raw_elapsed, bool)
            or not isinstance(raw_elapsed, (int, float))
        ):
            invalid.append("metrics.elapsed_total_ms")
        else:
            elapsed_total_ms = float(raw_elapsed)

    outcome_breakdown: dict[str, Any] = {}
    if "outcome_breakdown" in payload:
        found, raw_breakdown = _dig(payload, "outcome_breakdown")
        if not found or not isinstance(raw_breakdown, dict):
            invalid.append("outcome_breakdown")
        else:
            outcome_breakdown = raw_breakdown

    if invalid:
        joined = "、".join(sorted(invalid))
        raise ApiError(
            400,
            "EVAL_IMPORT_INVALID",
            f"登记文件格式不完整：{len(invalid)} 项缺失或非法（{joined}）",
            details={"missing": sorted(invalid)},
        )

    prompt_id = values["prompt.prompt_id"]
    prompt_version = values["prompt.version"]
    return {
        "id": eval_run_id or f"{prompt_id}@{prompt_version}@{generated_at}",
        "generated_at": generated_at,
        "prompt_id": prompt_id,
        "prompt_version": prompt_version,
        "prompt_hash": values["prompt.sha256"],
        "model_id": values["environment.model_id"],
        "test_set": values["dataset.test_set"],
        "total_cases": values["dataset.total_cases"],
        "match_count": values["metrics.match_count"],
        "struct_failure_count": values["metrics.struct_failure_count"],
        "overall_match_rate": values["metrics.overall_match_rate"],
        "outcome_breakdown_json": json.dumps(
            outcome_breakdown, ensure_ascii=False, sort_keys=True
        ),
        "token_total": token_total,
        "elapsed_total_ms": elapsed_total_ms,
    }


def _summary_view(row: dict[str, Any]) -> dict[str, Any]:
    """登记记录 → 看板/列表视图（含发布门槛对比，BR-072 可追溯口径）。"""
    try:
        breakdown = json.loads(row["outcome_breakdown_json"] or "{}")
    except ValueError:
        breakdown = {}
    refusal = breakdown.get("refusal") or {}
    refusal_total = int(refusal.get("total", 0) or 0)
    refusal_match = int(refusal.get("match", 0) or 0)

    struct_pass = row["struct_failure_count"] == 0
    refusal_pass = refusal_match >= refusal_total
    overall_pass = row["overall_match_rate"] >= _THRESHOLDS["overall"]

    return {
        "eval_run_id": row["id"],
        "generated_at": row["generated_at"],
        "prompt": {
            "prompt_id": row["prompt_id"],
            "version": row["prompt_version"],
            "sha256_prefix": row["prompt_hash"][:8],
        },
        "model_id": row["model_id"],
        "test_set": row["test_set"],
        "total_cases": row["total_cases"],
        "match_count": row["match_count"],
        "overall_match_rate": row["overall_match_rate"],
        "struct_failure_count": row["struct_failure_count"],
        "refusal": {"total": refusal_total, "match": refusal_match},
        "token_total": row["token_total"],
        "elapsed_total_ms": row["elapsed_total_ms"],
        "imported_at": row["imported_at"],
        "thresholds": dict(_THRESHOLDS),
        "pass": struct_pass and refusal_pass and overall_pass,
    }


@router.post("/evals/import", status_code=201)
def import_eval_summary(
    request: Request, body: dict[str, Any],
    actor=Depends(require_role(OperationCategory.ADMIN)),
) -> dict[str, Any]:
    """导入评估结论登记（append-only，单事务；重复 eval_run_id 拒绝）。"""
    record = validate_import_payload(body)
    with connect_metadata(request.app.state.metadata_db_path) as conn:
        repo = EvalSummaryRepository(conn)
        try:
            row = repo.insert_summary(record)
        except EvalDuplicateError as exc:
            raise ApiError(
                409,
                "EVAL_ALREADY_EXISTS",
                f"评估记录 {exc.eval_run_id} 已存在，拒绝重复导入"
                "（append-only，保留历次可比性）",
            )
    return {"eval_run_id": row["id"], "imported_at": row["imported_at"]}


@router.get("/evals")
def list_eval_summaries(
    request: Request,
    limit: int = 20,
    offset: int = 0,
    actor=Depends(require_role(OperationCategory.ADMIN)),
) -> dict[str, Any]:
    """登记列表（只读分页，generated_at 倒序）。"""
    limit = max(1, min(limit, 100))
    offset = max(0, offset)
    with connect_metadata(request.app.state.metadata_db_path) as conn:
        repo = EvalSummaryRepository(conn)
        items = repo.list_summaries(limit=limit, offset=offset)
        total = repo.count()
    return {
        "items": [_summary_view(row) for row in items],
        "total": total,
        "limit": limit,
        "offset": offset,
    }
