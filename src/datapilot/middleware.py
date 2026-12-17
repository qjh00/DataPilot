from __future__ import annotations

import logging
import time
import uuid
from datetime import datetime, timezone
from typing import Callable

from starlette.datastructures import Headers, MutableHeaders
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from .config import DEFAULT_TRUSTED_ORIGINS, OriginKey, parse_origin

logger = logging.getLogger("datapilot.http")

# DP-115：会话 Cookie 名（DEC-20261210-98 Q-T2 HttpOnly Cookie；DP-118 下发复用）
SESSION_COOKIE_NAME = "datapilot_session"
_API_PREFIX = "/api/v1"
# 完全免鉴权的业务路径（仅登录；DP-118 实现）
_AUTH_EXEMPT = {"/api/v1/auth/login"}
# 首登强制改密期间仍放行的路径（需已登录；Q-D115-B 选 A）
_PASSWORD_CHANGE_ALLOWED = {
    "/api/v1/auth/me",
    "/api/v1/auth/change-password",
    "/api/v1/auth/logout",
}
_AUTH_ERROR_MESSAGES = {
    "SESSION_INVALID": "登录状态无效，请重新登录",
    "SESSION_EXPIRED": "登录已过期，请重新登录",
    "AUTH_DISABLED": "账号已停用",
}


class RequestIdMiddleware:
    """为每个 HTTP 请求生成唯一追踪编号，并写入响应头与日志。"""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(
        self, scope: Scope, receive: Receive, send: Send
    ) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request_id = str(uuid.uuid4())
        scope.setdefault("state", {})["request_id"] = request_id
        started = time.perf_counter()

        async def send_with_request_id(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers["X-Request-ID"] = request_id
            await send(message)

        try:
            await self.app(scope, receive, send_with_request_id)
        finally:
            duration_ms = round((time.perf_counter() - started) * 1000, 2)
            logger.info(
                "http.request.completed",
                extra={
                    "event": "http.request.completed",
                    "request_id": request_id,
                    "duration_ms": duration_ms,
                },
            )


class AuthMiddleware:
    """DP-115：会话鉴权横切（EX-047 401 / Q-D115-B 选 A 首登改密强拦）。

    解析 Cookie 令牌 → SessionService 校验 → 会话上下文注入 request.state.actor；
    未登录/过期/撤销/停用一律 401，不进入任何业务代码；非 /api/v1 路径（静态前端、
    /docs、/healthz）豁免。身份只来自服务端会话（SEC-016），请求参数不参与判定。
    """

    def __init__(self, app: ASGIApp, get_session_service: Callable) -> None:
        self.app = app
        self._get_session_service = get_session_service

    async def __call__(
        self, scope: Scope, receive: Receive, send: Send
    ) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        path = scope.get("path", "")
        # 401 强制范围：/api/v1/*（豁免 login）；非 API 路径（静态前端、/docs、/healthz）
        # 不强制鉴权，但带有效令牌时同样注入 actor（依赖链对任意挂载路径可用）
        enforce_auth = path.startswith(_API_PREFIX) and path not in _AUTH_EXEMPT

        token = Request(scope).cookies.get(SESSION_COOKIE_NAME)
        if not token:
            if enforce_auth:
                await self._deny(scope, send, 401, "AUTH_REQUIRED", "请先登录")
            else:
                await self.app(scope, receive, send)
            return

        try:
            actor = self._get_session_service().validate(
                token, datetime.now(timezone.utc)
            )
        except Exception as exc:  # noqa: BLE001 - 含 SessionError，一律 fail-closed
            code = getattr(exc, "code", "AUTH_REQUIRED")
            if enforce_auth:
                message = _AUTH_ERROR_MESSAGES.get(code, "请先登录")
                logger.warning("auth_rejected: code=%s path=%s", code, path)
                await self._deny(scope, send, 401, code, message)
            else:
                await self.app(scope, receive, send)
            return

        if (
            actor.must_change_password
            and path.startswith(_API_PREFIX)
            and path not in _PASSWORD_CHANGE_ALLOWED
        ):
            await self._deny(
                scope,
                send,
                403,
                "PASSWORD_CHANGE_REQUIRED",
                "首次登录请先修改密码",
            )
            return

        scope.setdefault("state", {})["actor"] = actor
        await self.app(scope, receive, send)

    async def _deny(
        self, scope: Scope, send: Send, status: int, code: str, message: str
    ) -> None:
        request_id = scope.get("state", {}).get("request_id", "")
        response = JSONResponse(
            status_code=status,
            content={
                "error": {
                    "code": code,
                    "message": message,
                    "details": {},
                    "request_id": request_id,
                }
            },
        )
        await response(scope, receive=None, send=send)


def _direct_target_origin(scope: Scope) -> OriginKey | None:
    """由 ASGI 直接连接的 scheme 与 Host 构造 target source。

    刻意不读取 X-Forwarded-Host/X-Forwarded-Proto/Forwarded。Host 缺失或
    非法时返回 None；写请求若携带 Origin，将因无法证明同源而被拒绝。
    """
    headers = Headers(scope=scope)
    host_header = headers.get("host", "")
    if not host_header or any(char.isspace() for char in host_header):
        return None
    scheme = scope.get("scheme", "http")
    # parse_origin 负责端口、userinfo、路径等严格校验；Host 不是完整 URL，
    # 这里补上当前直接请求 scheme。
    try:
        return parse_origin(f"{scheme}://{host_header}")
    except ValueError:
        return None


def _origin_allowed(
    origin: str,
    scope: Scope,
    trusted_origin_keys: frozenset[OriginKey],
) -> bool:
    try:
        origin_key = parse_origin(origin)
    except ValueError:
        return False
    if origin_key in trusted_origin_keys:
        return True
    return origin_key == _direct_target_origin(scope)


class CsrfGuardMiddleware:
    """DP-118：写请求 Origin/Sec-Fetch-Site 双保险（DEC-20261210-98 Q-T2，TV-17）。

    SameSite=Lax 是浏览器第一道防线（跨站 POST 不带 Cookie）；本校验是纵深防御
    （defense in depth）第二道：不安全方法（POST/PUT/PATCH/DELETE）且路径 /api/v1/* 时，
    Origin 异源或 Sec-Fetch-Site: cross-site 一律 403 CSRF_REJECTED（含登录接口，
    防登录 CSRF）；无这两个请求头（非浏览器客户端）放行。GET/HEAD 不拦。
    """

    _UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}

    def __init__(
        self,
        app: ASGIApp,
        trusted_origins: frozenset[OriginKey] | set[OriginKey] | None = None,
    ) -> None:
        self.app = app
        # 默认值仅供独立中间件测试/嵌入使用；create_app 始终显式传入
        # Settings 已校验集合。非法配置不会在这里被捕获或忽略。
        self._trusted_origin_keys = (
            frozenset(trusted_origins)
            if trusted_origins is not None
            else frozenset(
                parse_origin(item)
                for item in DEFAULT_TRUSTED_ORIGINS.split(",")
            )
        )

    async def __call__(
        self, scope: Scope, receive: Receive, send: Send
    ) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        method = scope.get("method", "")
        path = scope.get("path", "")
        if method in self._UNSAFE_METHODS and path.startswith(_API_PREFIX):
            headers = Request(scope).headers
            origin = headers.get("origin")
            fetch_site = headers.get("sec-fetch-site")
            cross_origin = origin is not None and not _origin_allowed(
                origin, scope, self._trusted_origin_keys
            )
            if fetch_site == "cross-site" or cross_origin:
                request_id = scope.get("state", {}).get("request_id", "")
                response = JSONResponse(
                    status_code=403,
                    content={
                        "error": {
                            "code": "CSRF_REJECTED",
                            "message": "跨站请求已拒绝",
                            "details": {},
                            "request_id": request_id,
                        }
                    },
                )
                await response(scope, receive=None, send=send)
                return

        await self.app(scope, receive, send)
