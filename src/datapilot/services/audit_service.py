"""DP-117：审计写入链路（FR-073/BR-126/EX-051/AR-T22/AR-T23）。

- 普通档 `AuditService.record`：先执行业务 → 后写审计（终态单行）；
  写失败放行 + 错误日志（EX-051），永不阻断业务。
- 敏感档 `AuditService.record_in_transaction`：审计插入与业务元数据写
  **同一事务原子提交**，写失败抛 AuditWriteError → 整体回滚、拒绝操作
  （fail-closed，AR-T22 无副作用残留）。
- 成败均留痕：成功记 result='success'，失败（含越权 403/404）记 result='fail'。
- 脱敏（BR-126）：detail 禁口令/密钥/令牌/数据行/绝对路径，
  代码白名单组装 + sanitize_detail 防御清洗双保险。
- 只增不删不改（AR-T23）：全程零 UPDATE/DELETE（0014 触发器 DB 层硬拒）。
"""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from typing import Any

from ..api.errors import ApiError
from ..infrastructure.db.connection import connect_metadata
from ..repositories.audit_repository import AuditRepository
from .session_service import SessionContext

logger = logging.getLogger("datapilot.audit")

# ---- action 稳定命名目录（供 DP-119 筛选与前端文案）--------------------
ACTION_DATASET_CREATE = "dataset.create"
ACTION_DATASET_DELETE = "dataset.delete"
ACTION_DATASET_REPLACE = "dataset.replace"
ACTION_DATASET_NAME_UPDATE = "dataset.name.update"
ACTION_FIELD_TYPE_UPDATE = "dataset.field_type.update"
# DP-123（specdd L513 预留名；DEC-20261211-120 Q-D123-B 选 A：普通档，不加入 SENSITIVE_ACTIONS）
ACTION_DATASET_SHARE_UPDATE = "dataset.share.update"
ACTION_METRIC_CREATE = "metric.create"
ACTION_METRIC_CREATE_FROM_TEMPLATE = "metric.create_from_template"
ACTION_METRIC_UPDATE = "metric.update"
ACTION_METRIC_DELETE = "metric.delete"
ACTION_REPORT_GENERATE = "report.generate"
ACTION_EXPORT_CREATE = "export.create"
# DP-118 挂点（DEC-20261211-110 Q-D118-A）：auth.* 普通档 / user.* 敏感档
ACTION_AUTH_LOGIN = "auth.login"  # 成败以 result 区分（不另立 auth.login_failed）
ACTION_AUTH_LOGOUT = "auth.logout"
ACTION_AUTH_PASSWORD_CHANGE = "auth.password_change"
ACTION_USER_CREATE = "user.create"
ACTION_USER_DISABLE = "user.disable"
ACTION_USER_ENABLE = "user.enable"
ACTION_USER_ROLE_UPDATE = "user.role.update"
ACTION_USER_PASSWORD_RESET = "user.password.reset"

# 敏感操作集合（BR-126/Q-A4 + Q-D117-A 选 A：口径变更同族全含；
# DEC-20261211-110 Q-D118-A：账号管理 user.* 五类同属敏感档）
SENSITIVE_ACTIONS = frozenset(
    {
        ACTION_DATASET_DELETE,
        ACTION_METRIC_CREATE,
        ACTION_METRIC_CREATE_FROM_TEMPLATE,
        ACTION_METRIC_UPDATE,
        ACTION_METRIC_DELETE,
        ACTION_USER_CREATE,
        ACTION_USER_DISABLE,
        ACTION_USER_ENABLE,
        ACTION_USER_ROLE_UPDATE,
        ACTION_USER_PASSWORD_RESET,
    }
)

# 失败留痕路由映射：(method, 路由模板) → (action, target_type, 路径参数名)
AUDIT_ROUTE_MAP: dict[tuple[str, str], tuple[str, str, str | None]] = {
    ("DELETE", "/api/v1/datasets/{dataset_id}"): (
        ACTION_DATASET_DELETE, "dataset", "dataset_id"),
    ("POST", "/api/v1/datasets/{dataset_id}/metrics"): (
        ACTION_METRIC_CREATE, "dataset", "dataset_id"),
    ("POST", "/api/v1/datasets/{dataset_id}/metrics/from-template"): (
        ACTION_METRIC_CREATE_FROM_TEMPLATE, "dataset", "dataset_id"),
    ("PUT", "/api/v1/metrics/{metric_id}"): (
        ACTION_METRIC_UPDATE, "metric", "metric_id"),
    ("DELETE", "/api/v1/metrics/{metric_id}"): (
        ACTION_METRIC_DELETE, "metric", "metric_id"),
    ("POST", "/api/v1/uploads/{upload_id}/confirm"): (
        ACTION_DATASET_CREATE, "upload", "upload_id"),
    ("POST", "/api/v1/datasets/{dataset_id}/replace"): (
        ACTION_DATASET_REPLACE, "dataset", "dataset_id"),
    ("POST", "/api/v1/datasets/{dataset_id}/mysql-refresh"): (
        ACTION_DATASET_REPLACE, "dataset", "dataset_id"),
    ("PATCH", "/api/v1/datasets/{dataset_id}/fields/{field_id}/type"): (
        ACTION_FIELD_TYPE_UPDATE, "dataset", "dataset_id"),
    ("PATCH", "/api/v1/datasets/{dataset_id}/visibility"): (
        ACTION_DATASET_SHARE_UPDATE, "dataset", "dataset_id"),
    ("PATCH", "/api/v1/datasets/{dataset_id}/name"): (
        ACTION_DATASET_NAME_UPDATE, "dataset", "dataset_id"),
    ("POST", "/api/v1/reports"): (ACTION_REPORT_GENERATE, None, None),
    ("POST", "/api/v1/runs/{run_id}/exports"): (
        ACTION_EXPORT_CREATE, "run", "run_id"),
    ("POST", "/api/v1/mysql/import"): (ACTION_DATASET_CREATE, None, None),
    # DP-118：账号管理失败留痕（403/404/409/400 拒绝均记 fail 行；成功行由
    # AccountService 同事务写入，2xx 不触发本映射）
    ("POST", "/api/v1/users"): (ACTION_USER_CREATE, None, None),
    ("PATCH", "/api/v1/users/{user_id}"): (
        ACTION_USER_ROLE_UPDATE, "user", "user_id"),
    ("POST", "/api/v1/users/{user_id}/disable"): (
        ACTION_USER_DISABLE, "user", "user_id"),
    ("POST", "/api/v1/users/{user_id}/enable"): (
        ACTION_USER_ENABLE, "user", "user_id"),
    ("POST", "/api/v1/users/{user_id}/reset-password"): (
        ACTION_USER_PASSWORD_RESET, "user", "user_id"),
}


def match_audit_route(method: str, path: str) -> tuple[str, str, str | None] | None:
    """按 (method, 路径) 匹配失败留痕路由映射，返回 (action, target_type, 路径参数名)。

    不依赖框架路由对象（starlette 不在 scope 放置 route）：
    模板 `{param}` 段视作通配段逐段比对。
    """
    segments = path.rstrip("/").strip("/").split("/")
    for (map_method, template), spec in AUDIT_ROUTE_MAP.items():
        if map_method != method:
            continue
        template_segments = template.strip("/").split("/")
        if len(template_segments) != len(segments):
            continue
        if all(
            (ts.startswith("{") and ts.endswith("}")) or ts == ps
            for ts, ps in zip(template_segments, segments)
        ):
            return spec
    return None


class AuditWriteError(ApiError):
    """审计写入失败（敏感操作 fail-closed，AR-T22）。"""

    def __init__(self, cause: Exception | None = None) -> None:
        super().__init__(
            503, "AUDIT_UNAVAILABLE", "审计记录暂不可用，请稍后重试"
        )
        self.__cause__ = cause


# ---- 脱敏（BR-126）------------------------------------------------------

_SENSITIVE_KEY_TOKENS = (
    "password", "passwd", "token", "secret", "credential",
    "authorization", "cookie", "api_key", "apikey",
)
_MAX_VALUE_CHARS = 200
_MAX_LIST_ITEMS = 20
_WINDOWS_PATH_RE = re.compile(r"[A-Za-z]:[\\/][^\s\"'，。;；]*")
_POSIX_PATH_RE = re.compile(r"(?<![\w/])/(?:[^/\s\"'，。;；]+/)+[^/\s\"'，。;；]*")


def _is_sensitive_key(key: Any) -> bool:
    lowered = str(key).lower()
    return any(token in lowered for token in _SENSITIVE_KEY_TOKENS)


def _redact_paths(text: str) -> str:
    def _basename(match: re.Match) -> str:
        return match.group(0).replace("\\", "/").rstrip("/").split("/")[-1]

    text = _WINDOWS_PATH_RE.sub(_basename, text)
    return _POSIX_PATH_RE.sub(_basename, text)


def _sanitize_value(value: Any) -> Any:
    if isinstance(value, str):
        text = _redact_paths(value)
        if len(text) > _MAX_VALUE_CHARS:
            return text[:_MAX_VALUE_CHARS] + "...(truncated)"
        return text
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, dict):
        return sanitize_detail(value)
    if isinstance(value, (list, tuple, set)):
        items = list(value)
        cleaned = [_sanitize_value(v) for v in items[:_MAX_LIST_ITEMS]]
        if len(items) > _MAX_LIST_ITEMS:
            cleaned = cleaned[: _MAX_LIST_ITEMS - 1] + ["...(truncated)"]
        return cleaned
    return _sanitize_value(str(value))


def sanitize_detail(detail: dict | None) -> dict:
    """防御性清洗：剔除敏感键、绝对路径相对化、长值/长列表截断。"""
    if not detail:
        return {}
    return {
        key: _sanitize_value(value)
        for key, value in detail.items()
        if not _is_sensitive_key(key)
    }


# ---- 写入 ---------------------------------------------------------------


def _insert(
    conn,
    actor: SessionContext | None,
    *,
    action: str,
    result: str,
    target_type: str | None,
    target_id: str | None,
    detail: dict | None,
    actor_user_id: str | None = None,
) -> None:
    if result not in ("success", "fail"):
        raise ValueError(f"非法审计 result: {result!r}")
    detail_json = (
        json.dumps(sanitize_detail(detail), ensure_ascii=False)
        if detail
        else None
    )
    # actor 只来自服务端会话身份（SEC-016）；DP-118 登录场景无会话上下文，
    # 以显式 actor_user_id 覆盖（登录失败可为 None，0012/TC-117-11 语义）
    if actor_user_id is None and actor is not None:
        actor_user_id = actor.user_id
    AuditRepository(conn).insert(
        actor_user_id=actor_user_id,
        action=action,
        target_type=target_type,
        target_id=target_id,
        result=result,
        detail_json=detail_json,
    )


class AuditService:
    """审计写入服务（DP-117）。actor 只接受服务端会话身份（SEC-016）。"""

    def __init__(self, db_path: Path) -> None:
        self._db_path = db_path

    def record(
        self,
        actor: SessionContext | None,
        *,
        action: str,
        result: str,
        target_type: str | None = None,
        target_id: str | None = None,
        detail: dict | None = None,
        actor_user_id: str | None = None,
    ) -> None:
        """普通档/失败补记：best-effort，写失败仅记错误日志，永不阻断业务。"""
        try:
            conn = connect_metadata(self._db_path)
            try:
                _insert(
                    conn,
                    actor,
                    action=action,
                    result=result,
                    target_type=target_type,
                    target_id=target_id,
                    detail=detail,
                    actor_user_id=actor_user_id,
                )
                conn.commit()
            finally:
                conn.close()
        except Exception:  # noqa: BLE001 - EX-051 放行记错，不二次冒泡
            logger.exception("audit_write_failed")

    @staticmethod
    def record_in_transaction(
        conn,
        actor: SessionContext | None,
        *,
        action: str,
        result: str = "success",
        target_type: str | None = None,
        target_id: str | None = None,
        detail: dict | None = None,
        actor_user_id: str | None = None,
    ) -> None:
        """敏感档：在调用方事务内插入；写失败抛 AuditWriteError（fail-closed）。"""
        try:
            _insert(
                conn,
                actor,
                action=action,
                result=result,
                target_type=target_type,
                target_id=target_id,
                detail=detail,
                actor_user_id=actor_user_id,
            )
        except Exception as exc:  # noqa: BLE001 - 统一转 fail-closed 错误
            logger.exception("audit_write_failed")
            raise AuditWriteError(exc) from exc
