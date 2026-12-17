"""DP-008：会话与轮次 API。

POST /sessions                  创建分析会话
GET  /sessions/{id}             查询会话
POST /sessions/{id}/turns       提交一轮提问（带 client_turn_id 幂等），同步执行编排
GET  /sessions/{id}/turns       会话历史轮次（DP-087，脱敏）
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, BackgroundTasks, Depends, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, model_validator

from datapilot.api.errors import ApiError
from datapilot.infrastructure.db.connection import connect_metadata
from datapilot.repositories.metadata_repository import MetadataRepository
from datapilot.repositories.run_repository import RunRepository
from datapilot.services.analysis_orchestrator import AnalysisOrchestrator
from datapilot.services.conversation_service import (
    ConversationService,
    DatasetNotFoundError,
    DatasetNotQueryableError,
    DatasetNotReadyError,
    SessionNotFoundError,
)
from datapilot.services.relation_service import RelationService

from ..services.rbac_guard import OperationCategory
from .deps import ensure_dataset_access, require_role, require_session_owner

router = APIRouter()


class CreateSessionRequest(BaseModel):
    dataset_id: str


class SubmitTurnRequest(BaseModel):
    # 新 turn 的一次性控制；未知字段不得被静默忽略。
    # UI11：默认独立提问；inherit_context=true 才读取上一成功 run。
    # reset_context 保留给旧客户端；两个字段同时出现时不得互相矛盾。
    model_config = ConfigDict(extra="forbid")

    question: str
    client_turn_id: str
    inherit_context: bool | None = Field(default=None, strict=True)
    reset_context: bool | None = Field(default=None, strict=True)

    @model_validator(mode="before")
    @classmethod
    def _reject_explicit_null_controls(cls, data: object) -> object:
        # None 只表示“字段未提供”；旧契约不允许显式传 null。
        if isinstance(data, dict):
            for key in ("inherit_context", "reset_context"):
                if key in data and data[key] is None:
                    raise ValueError(f"{key} 必须是布尔值")
        return data

    @model_validator(mode="after")
    def _validate_context_controls(self) -> "SubmitTurnRequest":
        if (
            self.inherit_context is not None
            and self.reset_context is not None
            and self.inherit_context == self.reset_context
        ):
            raise ValueError("inherit_context 与 reset_context 的含义冲突")
        return self

    @property
    def effective_reset_context(self) -> bool:
        if self.reset_context is not None:
            return self.reset_context
        if self.inherit_context is not None:
            return not self.inherit_context
        return True


class ScopeJoinedItem(BaseModel):
    """DP-056：范围登记的关联数据集项（未知字段拒绝）。"""

    model_config = ConfigDict(extra="forbid")

    dataset_id: str
    relation_id: str


class PutScopeRequest(BaseModel):
    """DP-056：会话数据集范围登记（整单替换）。"""

    model_config = ConfigDict(extra="forbid")

    primary_dataset_id: str
    joined: list[ScopeJoinedItem] = Field(default_factory=list)


def _conversation_service(request: Request) -> ConversationService:
    return ConversationService(request.app.state.metadata_db_path)


def _orchestrator(request: Request) -> AnalysisOrchestrator:
    return AnalysisOrchestrator(
        metadata_db_path=request.app.state.metadata_db_path,
        analytics_db_path=request.app.state.analytics_db_path,
        gateway=request.app.state.model_gateway,
        settings=request.app.state.settings,
    )


@router.post("/sessions", status_code=201)
def create_session(
    payload: CreateSessionRequest, request: Request,
    actor=Depends(require_role(OperationCategory.READ)),
) -> dict:
    # DP-116：会话绑定数据集按可见性口径判定（05 §20.4）
    ensure_dataset_access(request, actor, payload.dataset_id)
    service = _conversation_service(request)
    try:
        session_id = service.create_session(payload.dataset_id, created_by=actor.user_id)
    except DatasetNotFoundError:
        raise ApiError(404, "DATASET_NOT_FOUND", "数据集不存在")
    except DatasetNotReadyError:
        raise ApiError(409, "DATASET_NOT_READY", "数据集未就绪")
    except DatasetNotQueryableError:
        raise ApiError(409, "DATASET_NOT_QUERYABLE", "数据字典不可分析")
    return {"session_id": session_id, "dataset_id": payload.dataset_id, "status": "ACTIVE"}


@router.get("/sessions")
def list_sessions(
    request: Request,
    dataset_id: str | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    actor=Depends(require_role(OperationCategory.READ)),
) -> dict:
    """REM-05：当前账号的个人历史；不返回他人或无归属的存量会话。"""
    if dataset_id:
        ensure_dataset_access(request, actor, dataset_id)
    with connect_metadata(request.app.state.metadata_db_path) as conn:
        rows, total = RunRepository(conn).list_sessions_for_user(
            user_id=actor.user_id, limit=limit, offset=offset, dataset_id=dataset_id
        )
    items = []
    for row in rows:
        first_question = (row.get("first_question") or "")[:100]
        items.append({
            "session_id": row["id"],
            "dataset_id": row["dataset_id"],
            "dataset_name": row.get("dataset_name") or "",
            "status": row["status"],
            "first_question": first_question,
            "turn_count": int(row.get("turn_count") or 0),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        })
    return {"total": total, "limit": limit, "offset": offset, "items": items}


@router.get("/sessions/{session_id}")
def get_session(
    session_id: str, request: Request,
    actor=Depends(require_role(OperationCategory.READ)),
    guard_actor=Depends(require_session_owner),
) -> dict:
    session = _conversation_service(request).get_session(session_id)
    if session is None:
        raise ApiError(404, "SESSION_NOT_FOUND", "会话不存在")
    return {
        "session_id": session["id"],
        "dataset_id": session["dataset_id"],
        "status": session["status"],
        "created_at": session["created_at"],
    }


# DP-087：会话历史（FR-066 子能力 B，BR-078 脱敏 / EX-066 产物缺失）
_SUCCESS_STATES = ("SUCCEEDED", "EMPTY")


@router.get("/sessions/{session_id}/turns")
def list_turns(
    session_id: str,
    request: Request,
    limit: int = Query(50, ge=0, description="每页条数，默认 50，最大 200"),
    offset: int = Query(0, ge=0, description="偏移量，默认 0"),
    actor=Depends(require_role(OperationCategory.READ)),
    guard_actor=Depends(require_session_owner),
) -> dict:
    """返回会话历史轮次（脱敏：无 SQL/意图/错误明细，问题截断 100 字）。"""
    with connect_metadata(request.app.state.metadata_db_path) as conn:
        repo = RunRepository(conn)
        if repo.get_session(session_id) is None:
            raise ApiError(404, "SESSION_NOT_FOUND", "会话不存在")
        rows = repo.list_turns_with_runs(session_id, limit=limit, offset=offset)
        total = repo.count_turns(session_id)

    items = []
    for row in rows:
        state = row["state"]
        success = state in _SUCCESS_STATES
        run_payload = None
        if row["run_id"] is not None:
            run_payload = {
                "run_id": row["run_id"],
                "state": state,
                "row_count": row["row_count"],
                "total_row_count": row["total_row_count"],
                "truncated": bool(row["truncated"]) if row["truncated"] is not None else None,
                # EX-066：结果产物缺失 → 不可用；证据在 run 行上，随成功态可用
                "result_available": bool(success and row["has_result"]),
                "evidence_available": success,
                "error_code": row["error_code"],
            }
        items.append(
            {
                "turn_id": row["turn_id"],
                "sequence": row["sequence"],
                "question": row["question"],
                "created_at": row["created_at"],
                "run": run_payload,
            }
        )
    return {
        "session_id": session_id,
        "total": total,
        "limit": min(limit, 200),
        "offset": offset,
        "items": items,
    }


@router.post("/sessions/{session_id}/turns")
def submit_turn(
    session_id: str, payload: SubmitTurnRequest, request: Request,
    background_tasks: BackgroundTasks,
    actor=Depends(require_role(OperationCategory.READ)),
    guard_actor=Depends(require_session_owner),
) -> dict:
    service = _conversation_service(request)
    try:
        run_id, is_new = service.submit_turn(
            session_id,
            payload.question,
            payload.client_turn_id,
            reset_context=payload.effective_reset_context,
        )
    except SessionNotFoundError:
        raise ApiError(404, "SESSION_NOT_FOUND", "会话不存在")
    except DatasetNotReadyError:
        raise ApiError(409, "DATASET_NOT_READY", "数据集未就绪")

    if is_new:
        # 响应发送后再执行模型/查询：真实客户端立即拿到 run_id 并开始轮询。
        # TestClient 会等待后台任务完成，但线上响应不等待（由 Starlette 语义保证）。
        orchestrator = _orchestrator(request)
        dispatcher = request.app.state.analysis_dispatcher
        background_tasks.add_task(
            dispatcher.run_and_wait, orchestrator.execute_run, run_id
        )
        return JSONResponse(status_code=202, content={"run_id": run_id})
    # 幂等命中：返回原运行，不重复执行
    return {"run_id": run_id}


class SwitchDatasetRequest(BaseModel):
    dataset_id: str


@router.post("/sessions/{session_id}/switch")
def switch_dataset(
    session_id: str, payload: SwitchDatasetRequest, request: Request,
    actor=Depends(require_role(OperationCategory.READ)),
    guard_actor=Depends(require_session_owner),
) -> dict:
    """DP-011：切换会话到另一个数据集。执行中禁止切换。"""
    # DP-116：目标数据集按可见性口径判定
    ensure_dataset_access(request, actor, payload.dataset_id)
    return _conversation_service(request).switch_dataset(
        session_id, payload.dataset_id
    )


# ---------- DP-056：会话数据集范围（FR-063）----------


def _scope_payload(session_id: str, rows: list[dict[str, Any]]) -> dict[str, Any]:
    primary = next((r for r in rows if r["role"] == "primary"), None)
    joined = [r for r in rows if r["role"] == "joined"]
    primary_id = primary["dataset_id"] if primary else ""
    return {
        "session_id": session_id,
        "primary_dataset_id": primary_id,
        "joined": [
            {"dataset_id": r["dataset_id"], "relation_id": r["relation_id"]}
            for r in joined
        ],
        "dataset_ids": [primary_id] + [r["dataset_id"] for r in joined]
        if primary
        else [],
    }


def _require_session(request: Request, session_id: str) -> dict[str, Any]:
    session = _conversation_service(request).get_session(session_id)
    if session is None:
        raise ApiError(404, "SESSION_NOT_FOUND", "会话不存在")
    return session


@router.put("/sessions/{session_id}/scope")
def put_scope(
    session_id: str, payload: PutScopeRequest, request: Request,
    actor=Depends(require_role(OperationCategory.READ)),
    guard_actor=Depends(require_session_owner),
) -> dict:
    """DP-056：登记会话数据集范围（整单替换）。执行中禁改（FR-006）。"""
    session = _require_session(request, session_id)
    # DP-116：scope 引用的全部数据集必须对 actor 可见（404 口径防探测）
    ensure_dataset_access(request, actor, payload.primary_dataset_id)
    for item in payload.joined:
        ensure_dataset_access(request, actor, item.dataset_id)
    with connect_metadata(request.app.state.metadata_db_path) as conn:
        if MetadataRepository(conn).get_dataset(payload.primary_dataset_id) is None:
            raise ApiError(404, "DATASET_NOT_FOUND", "数据集不存在")
    if payload.primary_dataset_id != session["dataset_id"]:
        raise ApiError(
            422, "SCOPE_INVALID",
            "主数据集与当前会话数据集不一致，请先切换数据集再登记范围",
            {"primary_dataset_id": payload.primary_dataset_id},
        )
    with connect_metadata(request.app.state.metadata_db_path) as conn:
        if RunRepository(conn).has_running_run(session_id):
            raise ApiError(
                409, "SCOPE_LOCKED",
                "当前有运行中的查询，修改数据范围需等待执行完成",
            )

    rel_service = RelationService(request.app.state.metadata_db_path)
    try:
        rows = rel_service.register_session_scope(
            session_id,
            payload.primary_dataset_id,
            [(j.dataset_id, j.relation_id) for j in payload.joined],
        )
    except ApiError as exc:
        # 内核统一 NOT_FOUND → 会话/数据集分别报（契约对齐既有 sessions 路由）
        if exc.code == "NOT_FOUND":
            if "session_id" in exc.details:
                raise ApiError(404, "SESSION_NOT_FOUND", "会话不存在") from exc
            if "dataset_id" in exc.details:
                raise ApiError(404, "DATASET_NOT_FOUND", "数据集不存在") from exc
        raise
    return _scope_payload(session_id, rows)


@router.get("/sessions/{session_id}/scope")
def get_scope(
    session_id: str, request: Request,
    actor=Depends(require_role(OperationCategory.READ)),
    guard_actor=Depends(require_session_owner),
) -> dict:
    """DP-056：查询会话数据集范围；无登记时默认单数据集（零迁移承诺）。"""
    session = _require_session(request, session_id)
    rows = RelationService(request.app.state.metadata_db_path).list_session_scope(
        session_id
    )
    if not rows:
        return {
            "session_id": session_id,
            "primary_dataset_id": session["dataset_id"],
            "joined": [],
            "dataset_ids": [session["dataset_id"]],
        }
    return _scope_payload(session_id, rows)
