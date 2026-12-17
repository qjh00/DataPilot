"""DP-008 / DP-017：运行 API。

GET /runs              执行记录列表（分页 + 过滤 + 脱敏）
GET /runs/{id}         运行状态 + 事件序列（轮询用）
GET /runs/{id}/result  结果表格（成功/空结果可用）
GET /runs/{id}/evidence 来源口径证据
"""

from __future__ import annotations

import json
import logging
from typing import Any, Literal

from fastapi import APIRouter, BackgroundTasks, Depends, Query, Request
from pydantic import BaseModel


def _maybe_parse_json(raw: str | None) -> Any | None:
    """DB 里存的是 JSON 字符串，API 返回前 parse 成 dict/list。

    - None → None
    - 空字符串 / 空白 → None
    - 合法 JSON → 解析后对象
    - 非法 JSON → 原样返回（保守，避免崩溃）
    """
    if raw is None:
        return None
    if not isinstance(raw, str) or not raw.strip():
        return None
    try:
        return json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return raw

from datapilot.api.errors import ApiError
from datapilot.domain.results.chart_spec import build_chart_spec, switch_block_reason
from datapilot.domain.results.result_view import ColumnMeta, ResultView
from datapilot.domain.results.row_count_contract import legacy_row_count_fields
from datapilot.domain.runs.run_state import RunState
from datapilot.infrastructure.db.connection import connect_metadata, transaction
from datapilot.repositories.metadata_repository import MetadataRepository
from datapilot.repositories.run_repository import RunRepository
from datapilot.services.analysis_orchestrator import AnalysisOrchestrator
from datapilot.services.chart_service import ChartService
from datapilot.services.clarification_service import (
    ClarificationAnswerError,
    ClarificationNotPendingError,
)
from datapilot.services.evidence_service import EvidenceService
from datapilot.services.ownership_guard import OwnershipGuard
from datapilot.services.feedback_service import (
    FeedbackNotAvailableError,
    FeedbackService,
    FeedbackValidationError,
)
from datapilot.services.run_explanation_service import (
    ExplanationNotAvailableError,
    ExplanationRunNotFoundError,
    RunExplanationService,
)
from datapilot.services.run_service import RunNotFoundError, RunService

from ..services.rbac_guard import OperationCategory
from .deps import require_access, require_role

logger = logging.getLogger(__name__)

router = APIRouter()

_SUCCESS_STATES = frozenset({RunState.SUCCEEDED, RunState.EMPTY})


def _run_service(request: Request) -> RunService:
    return RunService(request.app.state.metadata_db_path)


def _enrich_clarification_options(
    clar: Any, dataset_id: str, metadata_db_path: Any
) -> Any:
    """把澄清问题的 option_ids（字段哈希 ID）解析成业务列名，供前端展示可选项。

    确定性程序职责（提示词不承担）：字段 ID → source_name 映射。
    查找失败时保守降级（label 回退为原 ID），不影响接口可用性。
    """
    if not isinstance(clar, dict):
        return clar
    questions = clar.get("questions")
    if not isinstance(questions, list):
        return clar
    try:
        with connect_metadata(metadata_db_path) as conn:
            fields = {
                f.id: f.source_name
                for f in MetadataRepository(conn).list_dataset_fields(dataset_id)
            }
    except Exception:
        logger.warning(
            "澄清选项翻译降级（dataset_id=%s）：字段映射查询失败", dataset_id,
            exc_info=True,
        )
        return clar
    for q in questions:
        if isinstance(q, dict):
            ids = q.get("option_ids") or []
            q["options"] = [{"id": i, "label": fields.get(i, i)} for i in ids]
    return clar


# --------------------------------------------------------------------------
# DP-017：执行记录列表
# --------------------------------------------------------------------------

_MAX_LIMIT = 200


@router.get("/runs")
def list_runs(
    request: Request,
    state: str | None = Query(None, description="按状态过滤"),
    dataset_id: str | None = Query(None, description="按数据集过滤"),
    keyword: str | None = Query(None, description="模糊匹配问题或 SQL"),
    limit: int = Query(50, ge=0, description="每页条数，默认 50，最大 200"),
    offset: int = Query(0, ge=0, description="偏移量，默认 0"),
    actor=Depends(require_role(OperationCategory.READ)),
) -> dict[str, Any]:
    """返回脱敏的执行记录列表。"""
    limit = min(limit, _MAX_LIMIT)
    with connect_metadata(request.app.state.metadata_db_path) as conn:
        repo = RunRepository(conn)
        items = repo.list_runs(
            actor,
            state=state,
            dataset_id=dataset_id,
            keyword=keyword,
            limit=limit,
            offset=offset,
        )
        total = repo.count_runs(
            actor,
            state=state,
            dataset_id=dataset_id,
            keyword=keyword,
        )
    return {
        "total": total,
        "limit": limit,
        "offset": offset,
        "items": items,
    }


# DP-041：按错误码给「下一步建议」（FR-033 验收 2「建议改写问题」）；文案脱敏，不回显原始异常
_ERROR_SUGGESTIONS: dict[str, str] = {
    "MODEL_INVALID_OUTPUT": (
        "建议改写问题：明确指标与时间范围后重新提问；若持续失败，请换一种问法。"
    ),
    "MODEL_UNAVAILABLE": "模型服务暂时不可用，请稍后重新提问。",
    # DP-078：鉴权/配置错误单独提示（勿归"内部异常"）
    "MODEL_CONFIG_ERROR": (
        "模型配置无效或鉴权失败（检查 API Key 与模型 Base URL）；修复后请重新提问。"
    ),
    "QUERY_BUILD_FAILED": "请检查指标/字段配置后重新提问；若持续失败请联系负责人。",
    "READ_ONLY_VIOLATION": "问题涉及不允许的操作，已拒绝；请改用只读的分析类问题。",
    "QUERY_TIMEOUT": "查询超时，请缩小时间范围或增加筛选条件后重新提问。",
    "TIMED_OUT": "查询超时，请缩小时间范围或增加筛选条件后重新提问。",
    "QUERY_WORKER_FAILED": "查询执行失败，请重新提问；若持续失败请联系负责人。",
    "INTENT_DATASET_MISMATCH": "问题涉及的数据集与当前会话不一致；请切换数据集或重新提问。",
    "CLARIFICATION_NOT_SUPPORTED": "请补充问题要素后重新提问。",
    "EVIDENCE_INCOMPLETE": "结果完整性校验未通过，请重新提问；若持续失败请联系负责人。",
    "STATE_TRANSITION_INVALID": "系统内部异常，请重新提问；若持续失败请联系负责人。",
    "INTERNAL_ERROR": "系统内部异常，请重新提问；若持续失败请联系负责人。",
    # DP-056（FR-064/EX-041/042）：跨数据集引导卡与边界拒答卡文案（契约只增不改）
    "JOIN_NOT_DECLARED": (
        "这个问题需要跨数据集且缺少已声明的数据关联；系统不会自动猜测数据之间的关联。"
        "声明两列的对应关系后回来再问即可。"
    ),
    "JOIN_NOT_SUPPORTED": (
        "该跨数据集问题超出受控关联能力（最多同时关联 3 份数据集、仅支持等值关联）；"
        "请收窄问题或分两次提问。"
    ),
}


def _terminal_row_count_payload(run: dict[str, Any]) -> dict[str, Any] | None:
    """从已加载的终态事件取小元数据；列表和旧运行返回 None。"""
    for event in reversed(run.get("events") or []):
        if event.get("event_type") in {"run.succeeded", "run.empty"}:
            payload = event.get("payload") or {}
            if payload.get("row_count_semantics_version") == 1:
                return payload
    return None


def _run_state_response(run: dict[str, Any]) -> dict[str, Any]:
    state = RunState(run["state"])
    truncated = run["truncated"]
    error_payload = None
    if run["error_code"]:
        # DP-041：契约只增不改——code/message 原样，suggestion/retried 为新增字段
        error_payload = {
            "code": run["error_code"],
            "message": run["error_detail"],
            "suggestion": _ERROR_SUGGESTIONS.get(
                run["error_code"],
                "建议改写问题后重新提问；若持续失败请联系负责人。",
            ),
        }
        if "events" in run:
            error_payload["retried"] = any(
                e.get("event_type") == "generation.retry"
                for e in (run.get("events") or [])
            )
    return {
        "run_id": run["id"],
        "session_id": run.get("session_id"),
        "dataset_id": run["dataset_id"],
        "state": run["state"],
        "elapsed_ms": run["duration_ms"],
        "row_count": run["row_count"],
        "total_row_count": run["total_row_count"],
        "truncated": bool(truncated) if truncated is not None else None,
        "result_available": state in _SUCCESS_STATES,
        "evidence_available": state in _SUCCESS_STATES,
        "error": error_payload,
        "events": run.get("events", []),
        "clarification_round": run.get("clarification_round", 0),
        "clarification_json": _maybe_parse_json(run.get("clarification_json")),
        "explanation_json": _maybe_parse_json(run.get("explanation_json")),
        "feedback": run.get("feedback"),  # DP-044：FR-053 反馈（只增不改）
        **legacy_row_count_fields(_terminal_row_count_payload(run)),
    }


# DP-044：FR-053 反馈请求体。枚举外取值由 Pydantic 拒绝（EX-033 第一道），
# 服务层 normalize_reason 再校验一次（第二道）。
class FeedbackRequest(BaseModel):
    rating: Literal["useful", "useless"]
    reason: Literal[
        "metric_error", "data_error", "irrelevant", "other", "unclassified"
    ] | None = None


@router.post("/runs/{run_id}/feedback")
def submit_feedback(
    run_id: str, request: Request, body: FeedbackRequest,
    actor=Depends(require_role(OperationCategory.READ)),
    guard_actor=Depends(require_access(write=False)),
) -> dict[str, Any]:
    """提交/覆盖用户反馈（FR-053，覆盖式 Q2=A）。"""
    try:
        return FeedbackService(request.app.state.metadata_db_path).submit_feedback(
            run_id, body.rating, body.reason
        )
    except RunNotFoundError:
        raise ApiError(404, "RUN_NOT_FOUND", "运行不存在")
    except FeedbackNotAvailableError as exc:
        raise ApiError(409, "FEEDBACK_NOT_AVAILABLE", str(exc))
    except FeedbackValidationError as exc:
        raise ApiError(422, "FEEDBACK_INVALID", str(exc))


@router.get("/runs/{run_id}")
def get_run(
    run_id: str, request: Request,
    actor=Depends(require_role(OperationCategory.READ)),
    guard_actor=Depends(require_access(write=False)),
) -> dict:
    run_service = _run_service(request)
    run = run_service.get_run_with_events(run_id)
    if run is None:
        raise ApiError(404, "RUN_NOT_FOUND", "运行不存在")
    # 会话创建者/管理员可恢复自己的完整原问题；共享数据集的其他可见用户
    # 仍可按既有权限查看结果，但不在运行状态响应中获得他人提问正文。
    guard = OwnershipGuard(request.app.state.metadata_db_path)
    include_question = bool(run.get("session_id")) and guard.check_session_access(
        actor, run["session_id"]
    )
    if include_question:
        run = run_service.get_run_with_events(run_id, include_question=True) or run
    resp = _run_state_response(run)
    if include_question:
        resp["question"] = run.get("question")
    resp["clarification_json"] = _enrich_clarification_options(
        resp.get("clarification_json"),
        run["dataset_id"],
        request.app.state.metadata_db_path,
    )
    return resp


@router.get("/runs/{run_id}/result")
def get_run_result(
    run_id: str, request: Request,
    actor=Depends(require_role(OperationCategory.READ)),
    guard_actor=Depends(require_access(write=False)),
) -> dict:
    run = _run_service(request).get_run(run_id)
    if run is None:
        raise ApiError(404, "RUN_NOT_FOUND", "运行不存在")
    if RunState(run["state"]) not in _SUCCESS_STATES:
        raise ApiError(409, "RESULT_NOT_AVAILABLE", "结果尚不可用")
    with connect_metadata(request.app.state.metadata_db_path) as conn:
        artifact = RunRepository(conn).get_artifact_by_run_and_kind(run_id, "table")
    if artifact is None or not artifact.get("schema_json"):
        raise ApiError(409, "RESULT_NOT_AVAILABLE", "结果尚未生成")
    result_payload = json.loads(artifact["schema_json"])
    if isinstance(result_payload, dict):
        # 只在 API 响应层补默认值；旧 table JSON 和 result_hash 不被改写。
        result_payload.update(legacy_row_count_fields(result_payload))
        result_payload.setdefault("user_limit", None)
    return result_payload


def _run_explanation_service(request: Request) -> RunExplanationService:
    return RunExplanationService(
        request.app.state.metadata_db_path,
        gateway=getattr(request.app.state, "model_gateway", None),
        settings=request.app.state.settings,
    )


@router.get("/runs/{run_id}/explanation")
def get_run_explanation(
    run_id: str,
    request: Request,
    actor=Depends(require_role(OperationCategory.READ)),
    guard_actor=Depends(require_access(write=False)),
) -> dict[str, Any]:
    """FR-074：只读取解释状态，不触发模型调用。"""
    try:
        return _run_explanation_service(request).get(run_id)
    except ExplanationRunNotFoundError:
        raise ApiError(404, "RUN_NOT_FOUND", "运行不存在")


@router.post("/runs/{run_id}/explanation")
def generate_run_explanation(
    run_id: str,
    request: Request,
    actor=Depends(require_role(OperationCategory.READ)),
    guard_actor=Depends(require_access(write=False)),
) -> dict[str, Any]:
    """FR-074：按需生成或重试 AI 解读；成功结果持久化复用。"""
    try:
        return _run_explanation_service(request).generate(run_id)
    except ExplanationRunNotFoundError:
        raise ApiError(404, "RUN_NOT_FOUND", "运行不存在")
    except ExplanationNotAvailableError as exc:
        raise ApiError(409, "EXPLANATION_NOT_AVAILABLE", exc.reason)


@router.get("/runs/{run_id}/evidence")
def get_run_evidence(
    run_id: str, request: Request,
    actor=Depends(require_role(OperationCategory.READ)),
    guard_actor=Depends(require_access(write=False)),
) -> dict:
    run_service = _run_service(request)
    run = run_service.get_run(run_id)
    if run is None:
        raise ApiError(404, "RUN_NOT_FOUND", "运行不存在")
    run_with_events = run_service.get_run_with_events(run_id) or run
    evidence = EvidenceService.build_view(run)
    from datapilot.infrastructure.db.connection import connect_metadata
    from datapilot.repositories.metadata_repository import MetadataRepository

    with connect_metadata(request.app.state.metadata_db_path) as connection:
        metadata_repo = MetadataRepository(connection)
        fields = metadata_repo.list_dataset_fields(run["dataset_id"])
        dataset = metadata_repo.get_dataset(run["dataset_id"])
    evidence["dataset_name"] = dataset.name if dataset is not None else None
    evidence["query_scope"] = EvidenceService.build_query_scope(run, fields)
    evidence.update(
        legacy_row_count_fields(_terminal_row_count_payload(run_with_events))
    )
    return evidence


# ---- DP-064（FR-042 图表类型切换） -----------------------------------------


class ChartSwitchRequest(BaseModel):
    chart_type: Literal["bar", "line"]


def _result_view_from_dict(data: dict[str, Any]) -> ResultView:
    """从 table 产物的 result_dict 重建 ResultView（与编排层 _maybe_chart 同构）。"""
    cols = tuple(
        ColumnMeta(
            name=c["name"],
            data_type=c["data_type"],
            semantic=c.get("semantic"),
            time_grain=c.get("time_grain"),
            source_field_id=c.get("source_field_id"),
        )
        for c in data["columns"]
    )
    return ResultView(
        columns=cols,
        rows=tuple(tuple(r) for r in data["rows"]),
        row_count=data["row_count"],
        total_row_count=data["total_row_count"],
        truncated=data["truncated"],
        empty=data.get("empty", False),
        result_hash=data["result_hash"],
        elapsed_ms=data.get("elapsed_ms", 0),
    )


def _no_chart_reason(table_artifact: dict[str, Any] | None) -> str:
    """无图原因（FR-041 口径，确定性推导）。"""
    if table_artifact is None or not table_artifact.get("schema_json"):
        return "no_result"
    data = json.loads(table_artifact["schema_json"])
    if data.get("empty") or data.get("row_count", 0) == 0:
        return "empty"
    if data.get("row_count", 0) <= 1:
        return "single_row"
    dtypes = {c["data_type"] for c in data.get("columns", [])}
    if not (dtypes & {"real", "integer"}):
        return "no_numeric"
    if not (dtypes & {"date", "text"}):
        return "no_x"
    return "skipped"


def _chart_response(
    run_id: str,
    chart_artifact: dict[str, Any] | None,
    table_artifact: dict[str, Any] | None,
) -> dict[str, Any]:
    """GET/POST 共用的图表信息响应（docs/20 §4.2 契约）。"""
    if chart_artifact is None or not chart_artifact.get("schema_json"):
        return {
            "run_id": run_id,
            "available": False,
            "reason": _no_chart_reason(table_artifact),
        }

    meta = _maybe_parse_json(chart_artifact.get("schema_json"))
    meta = meta if isinstance(meta, dict) else {}
    current_type = meta.get("chart_type", "bar")
    resp: dict[str, Any] = {
        "run_id": run_id,
        "available": True,
        "chart_type": current_type,
        "artifact_id": chart_artifact["id"],
        "title": meta.get("title"),
        "x_column": meta.get("x_column"),
        "y_columns": meta.get("y_columns") or [],
        "result_hash": chart_artifact.get("result_hash")
        or meta.get("source_result_hash")
        or "",
    }

    # switchable / reasons / is_default：从 table 产物重推 ChartSpec（确定性）
    spec = None
    if table_artifact is not None and table_artifact.get("schema_json"):
        spec = build_chart_spec(
            _result_view_from_dict(json.loads(table_artifact["schema_json"]))
        )
    if spec is None:
        resp["switchable"] = {"bar": False, "line": False}
        resp["reasons"] = {
            "bar": "当前结果无法重新绘图",
            "line": "当前结果无法重新绘图",
        }
        resp["is_default"] = True
        return resp

    reasons = {
        "bar": switch_block_reason(spec, "bar"),
        "line": switch_block_reason(spec, "line"),
    }
    resp["switchable"] = {t: reasons[t] is None for t in ("bar", "line")}
    resp["reasons"] = reasons
    resp["default_type"] = spec.chart_type  # 自动选型的默认类型（前端标注「默认」）
    resp["is_default"] = current_type == spec.chart_type
    return resp


@router.get("/runs/{run_id}/chart")
def get_run_chart(
    run_id: str, request: Request,
    actor=Depends(require_role(OperationCategory.READ)),
    guard_actor=Depends(require_access(write=False)),
) -> dict:
    """查询当前图表信息（FR-042）。无图不是错误：available=false + reason。"""
    run = _run_service(request).get_run(run_id)
    if run is None:
        raise ApiError(404, "RUN_NOT_FOUND", "运行不存在")
    with connect_metadata(request.app.state.metadata_db_path) as conn:
        repo = RunRepository(conn)
        chart_artifact = repo.get_artifact_by_run_and_kind(run_id, "chart_png")
        table_artifact = repo.get_artifact_by_run_and_kind(run_id, "table")
    return _chart_response(run_id, chart_artifact, table_artifact)


@router.post("/runs/{run_id}/chart")
def switch_run_chart(
    run_id: str, request: Request, body: ChartSwitchRequest,
    actor=Depends(require_role(OperationCategory.READ)),
    guard_actor=Depends(require_access(write=False)),
) -> dict:
    """切换图表类型（FR-042）：同一结果集重绘、替换产物、写 chart.switched 事件。

    不重新执行查询（BR-051）；不适合则 422 且产物不动（BR-052/EX-049）。
    """
    run = _run_service(request).get_run(run_id)
    if run is None:
        raise ApiError(404, "RUN_NOT_FOUND", "运行不存在")

    app = request.app
    with connect_metadata(app.state.metadata_db_path) as conn:
        repo = RunRepository(conn)
        chart_artifact = repo.get_artifact_by_run_and_kind(run_id, "chart_png")
        table_artifact = repo.get_artifact_by_run_and_kind(run_id, "table")

    if (
        chart_artifact is None
        or table_artifact is None
        or not table_artifact.get("schema_json")
    ):
        raise ApiError(409, "CHART_NOT_AVAILABLE", "该次结果未生成图表，无法切换")

    rv = _result_view_from_dict(json.loads(table_artifact["schema_json"]))
    spec = build_chart_spec(rv, chart_type=body.chart_type)
    if spec is None:
        raise ApiError(409, "CHART_NOT_AVAILABLE", "该次结果无法重新绘制图表")

    reason = switch_block_reason(spec, body.chart_type)
    if reason is not None:
        raise ApiError(422, "CHART_TYPE_NOT_SUPPORTED", reason)

    chart_service = ChartService(workspace_root=app.state.settings.workspace_root)
    kind, metadata_json = chart_service.generate_chart(
        run_id=run_id, result_view=rv, chart_type=body.chart_type
    )
    if kind is None:
        # EX-050：渲染/落盘失败，旧产物未被删除，自然保留
        raise ApiError(500, "CHART_RENDER_FAILED", "图表重绘失败，已保留原图表")

    with connect_metadata(app.state.metadata_db_path) as conn:
        repo = RunRepository(conn)
        with transaction(conn):
            # BR-053：替换同 kind 产物（先删后插，保持一行）
            repo.delete_artifacts_by_run_and_kind(run_id, "chart_png")
            repo.create_result_artifact(
                run_id=run_id,
                kind=kind,
                relative_path=f"exports/{run_id}/chart.png",
                result_hash=rv.result_hash,
                row_count=rv.row_count,
                total_row_count=rv.total_row_count,
                truncated=rv.truncated,
                schema_json=metadata_json,
            )
            # BR-054：切换审计事件
            repo.append_event(
                run_id=run_id,
                sequence=repo.next_event_sequence(run_id),
                event_type="chart.switched",
                from_state=None,
                to_state=None,
                message_code=None,
                payload={
                    "chart_type": body.chart_type,
                    "result_hash": rv.result_hash,
                },
            )
        chart_artifact = repo.get_artifact_by_run_and_kind(run_id, "chart_png")

    return _chart_response(run_id, chart_artifact, table_artifact)

# ---------------------------------------------------------------------------
# DP-089：澄清结构化应答（FR-066 子能力 D，BR-079/080）
# ---------------------------------------------------------------------------


class ClarifyAnswerItem(BaseModel):
    question_id: str
    option_id: str


class ClarifyRunRequest(BaseModel):
    answers: list[ClarifyAnswerItem]


@router.post("/runs/{run_id}/clarify", status_code=202)
def clarify_run(
    run_id: str, request: Request, body: ClarifyRunRequest,
    background_tasks: BackgroundTasks,
    actor=Depends(require_role(OperationCategory.READ)),
    guard_actor=Depends(require_access(write=False)),
) -> dict[str, Any]:
    """结构化澄清应答 → 同 run 恢复重解析（路线乙，DEC-20261209-70）。

    - 仅 PENDING_CLARIFICATION 态可应答（其余 409）
    - 答案必须覆盖全部带选项的问题，option_id 须在该问题选项内（422）
    - 恢复后前端继续轮询同一 run_id
    """
    orchestrator = AnalysisOrchestrator(
        metadata_db_path=request.app.state.metadata_db_path,
        analytics_db_path=request.app.state.analytics_db_path,
        gateway=request.app.state.model_gateway,
        settings=request.app.state.settings,
    )
    try:
        orchestrator.resume_clarification(
            run_id,
            [a.model_dump() for a in body.answers],
            prepare_only=True,
        )
    except RunNotFoundError:
        raise ApiError(404, "RUN_NOT_FOUND", "运行不存在")
    except ClarificationNotPendingError:
        raise ApiError(
            409, "CLARIFY_NOT_PENDING", "当前运行不在待澄清状态，无法提交澄清答案"
        )
    except ClarificationAnswerError as exc:
        raise ApiError(422, "CLARIFY_ANSWER_INVALID", str(exc))
    dispatcher = request.app.state.analysis_dispatcher
    background_tasks.add_task(
        dispatcher.run_and_wait,
        orchestrator.execute_prepared_clarification,
        run_id,
    )
    return {"run_id": run_id}
