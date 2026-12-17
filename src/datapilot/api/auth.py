"""DP-118 登录/登出/自助改密/会话身份接口（FR-069、SEC-012/013）。

- 登录下发 HttpOnly + SameSite=Lax Cookie（DEC-20261210-98 Q-T2），
  明文令牌只在 Set-Cookie 出现一次，不进响应体/URL/日志（SEC-013）。
- 登录失败防账号枚举（Q-D114-A）：统一 AUTH_INVALID_CREDENTIALS 文案。
- Q-D118-B A：改密吊销全部旧会话后为当前用户签发新会话，无缝继续。
- auth.* 审计走普通档（DEC-20261211-110 Q-D118-A）：写失败放行记错（EX-051）。
"""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, ConfigDict

from ..infrastructure.db.connection import connect_metadata
from ..middleware import SESSION_COOKIE_NAME
from ..services.audit_service import (
    ACTION_AUTH_LOGIN,
    ACTION_AUTH_LOGOUT,
    ACTION_AUTH_PASSWORD_CHANGE,
    AuditService,
)
from ..services.auth_service import (
    AUTH_INVALID_CREDENTIALS,
    PASSWORD_POLICY,
    AuthService,
)
from ..services.session_service import SessionService
from .deps import get_actor
from .errors import ApiError

router = APIRouter()

# 8 小时对齐会话 TTL（Q-A2）；无 Secure 属性：内网 HTTP 设不了（SEC-017 明示）
SESSION_COOKIE_MAX_AGE = 8 * 60 * 60


class LoginBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    username: str
    password: str


class ChangePasswordBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # 仅首登 must_change_password=1 的服务端会话允许省略；普通会话仍校验。
    old_password: str | None = None
    new_password: str


def _auth_service(request: Request) -> AuthService:
    """AuthService 按应用缓存：构造时会算一次防计时侧信道的假哈希（scrypt 较慢）。"""
    state = request.app.state
    if getattr(state, "auth_service", None) is None:
        state.auth_service = AuthService(state.metadata_db_path)
    return state.auth_service


def _audit(request: Request) -> AuditService:
    return AuditService(request.app.state.metadata_db_path)


def _set_session_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        SESSION_COOKIE_NAME,
        token,
        max_age=SESSION_COOKIE_MAX_AGE,
        httponly=True,
        samesite="lax",
        path="/",
    )


@router.post("/auth/login")
def login(body: LoginBody, request: Request, response: Response) -> dict[str, object]:
    now = datetime.now(timezone.utc)
    outcome = _auth_service(request).login(body.username, body.password, now)
    audit = _audit(request)
    detail = (outcome.audit_event or {}).get("detail", {})
    # 失败路径 user_id 在 audit_event 内（LoginOutcome.user_id 仅成功时有值）
    actor_user_id = (outcome.audit_event or {}).get("actor_user_id")
    if not outcome.ok:
        # 登录失败 actor 可空（账号不存在时为 None，0012/TC-117-11 语义）
        audit.record(
            None,
            actor_user_id=actor_user_id,
            action=ACTION_AUTH_LOGIN,
            result="fail",
            target_type="user",
            target_id=actor_user_id,
            detail=detail,
        )
        details = {}
        if outcome.locked_remaining_seconds is not None:
            details["retry_after_seconds"] = outcome.locked_remaining_seconds
        raise ApiError(
            401,
            outcome.error_code or AUTH_INVALID_CREDENTIALS,
            outcome.error_message or "登录失败",
            details,
        )
    audit.record(
        None,
        actor_user_id=actor_user_id,
        action=ACTION_AUTH_LOGIN,
        result="success",
        target_type="user",
        target_id=actor_user_id,
        detail=detail,
    )
    _set_session_cookie(response, outcome.token or "")
    return {
        "user_id": outcome.user_id,
        "username": body.username,
        "role": outcome.role,
        "must_change_password": outcome.must_change_password,
    }


@router.post("/auth/logout", status_code=204)
def logout(request: Request, actor=Depends(get_actor)) -> Response:
    now = datetime.now(timezone.utc)
    token = request.cookies.get(SESSION_COOKIE_NAME)
    SessionService(request.app.state.metadata_db_path).revoke_by_token(
        token or "", now
    )
    _audit(request).record(
        actor,
        action=ACTION_AUTH_LOGOUT,
        result="success",
        target_type="user",
        target_id=actor.user_id,
    )
    response = Response(status_code=204)
    response.delete_cookie(SESSION_COOKIE_NAME, path="/")
    return response


@router.post("/auth/change-password", status_code=204)
def change_password(
    body: ChangePasswordBody, request: Request, actor=Depends(get_actor)
) -> Response:
    now = datetime.now(timezone.utc)
    outcome = _auth_service(request).change_password(
        actor.user_id,
        body.old_password or "",
        body.new_password,
        now,
        allow_must_change_without_old=actor.must_change_password,
    )
    _audit(request).record(
        actor,
        action=ACTION_AUTH_PASSWORD_CHANGE,
        result="success" if outcome.ok else "fail",
        target_type="user",
        target_id=actor.user_id,
        detail=(outcome.audit_event or {}).get("detail", {}),
    )
    if not outcome.ok:
        status = 400 if outcome.error_code == PASSWORD_POLICY else 401
        raise ApiError(
            status,
            outcome.error_code or AUTH_INVALID_CREDENTIALS,
            outcome.error_message or "改密失败",
        )
    # Q-D118-B A：旧会话已全部吊销（SEC-013），签发新会话无缝继续
    token, _ = SessionService(request.app.state.metadata_db_path).issue(
        actor.user_id, now
    )
    response = Response(status_code=204)
    _set_session_cookie(response, token)
    return response


@router.get("/auth/me")
def me(request: Request, actor=Depends(get_actor)) -> dict[str, object]:
    conn = connect_metadata(request.app.state.metadata_db_path)
    try:
        row = conn.execute(
            "SELECT username FROM users WHERE id = ?", (actor.user_id,)
        ).fetchone()
    finally:
        conn.close()
    return {
        "user_id": actor.user_id,
        "username": row["username"] if row else "",
        "role": actor.role,
        "must_change_password": actor.must_change_password,
    }
