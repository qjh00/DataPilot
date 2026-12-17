"""DP-115：鉴权横切 FastAPI 依赖（RbacGuard / OwnershipGuard 接线，SEC-016）。

身份只来自 AuthMiddleware 注入的服务端会话上下文（request.state.actor），
请求参数中的 user_id/role 不参与判定（不可伪造）；任何判定异常一律拒绝（fail-closed）。
"""

from __future__ import annotations

from fastapi import Request

from datapilot.api.errors import ApiError
from datapilot.services.ownership_guard import OwnershipGuard
from datapilot.services.rbac_guard import OperationCategory, role_allowed
from datapilot.services.session_service import SessionContext


def get_actor(request: Request) -> SessionContext:
    """取会话身份；缺失即拒绝（fail-closed，SEC-016）。"""
    actor = getattr(request.state, "actor", None)
    if actor is None:
        raise ApiError(401, "AUTH_REQUIRED", "请先登录")
    return actor


def require_role(category: OperationCategory):
    """RbacGuard 依赖工厂：操作类别×角色校验，越权 403（EX-048）。"""

    def dependency(request: Request) -> SessionContext:
        actor = get_actor(request)
        if not role_allowed(category, actor.role):
            raise ApiError(
                403,
                "PERMISSION_DENIED",
                "无权限执行该操作，如需权限请联系管理员",
                {"category": category.value},
            )
        return actor

    return dependency


def require_access(*, write: bool):
    """OwnershipGuard 依赖工厂：目标归属判定（Q-D115-A 选 A，DP-116 扩展）。

    目标解析（DP-116）：路径参数 dataset_id 直取；run_id/report_id/artifact_id/
    metric_id/session_id 经 OwnershipGuard.resolve_target_dataset 解析到归属数据集
    （artifact 二跳）；创建类请求回退 query 参数 dataset_id。
    不可见 → 404（统一"不存在"口径防存在性探测，错误码沿用目标族契约）；
    可见但不可写 → 403（可见 ≠ 可改）。
    """

    def dependency(request: Request) -> SessionContext:
        actor = get_actor(request)
        guard = OwnershipGuard(request.app.state.metadata_db_path)
        dataset_id, not_found = _resolve_target_dataset_id(request, guard)
        try:
            if dataset_id is None or not guard.check_visible(actor, dataset_id):
                raise ApiError(404, not_found[0], not_found[1])
            if write and not guard.check_writable(actor, dataset_id):
                raise ApiError(
                    403, "PERMISSION_DENIED", "仅数据集归属人或管理员可修改"
                )
        except ApiError:
            raise
        except Exception as exc:  # noqa: BLE001 - 判定异常 fail-closed
            raise ApiError(403, "PERMISSION_DENIED", "权限判定失败，已拒绝访问") from exc
        return actor

    return dependency


# DP-116：路径参数 → 目标类型映射（05 §20.4 目标→dataset 归属解析）
_TARGET_PARAM_TYPES: dict[str, str] = {
    "run_id": "run",
    "report_id": "report",
    "artifact_id": "artifact",
    "metric_id": "metric",
    "session_id": "session",
}

# 404 错误码按目标族区分（沿用既有接口契约），但同族内"不存在"与"不可见"同码，
# 无法据此探测存在性（Q-D115-A 防探测口径不变）
_NOT_FOUND_BY_TARGET: dict[str, tuple[str, str]] = {
    "run": ("RUN_NOT_FOUND", "运行不存在"),
    "report": ("REPORT_NOT_FOUND", "报告不存在"),
    "artifact": ("ARTIFACT_NOT_FOUND", "产物不存在"),
    "metric": ("METRIC_NOT_FOUND", "指标不存在"),
    "session": ("SESSION_NOT_FOUND", "会话不存在"),
}
_DEFAULT_NOT_FOUND = ("DATASET_NOT_FOUND", "数据集不存在")


def _resolve_target_dataset_id(
    request: Request, guard: OwnershipGuard
) -> tuple[str | None, tuple[str, str]]:
    """返回（归属 dataset_id 或 None, 404 错误码与文案）。"""
    params = request.path_params
    if "dataset_id" in params:
        return params["dataset_id"], _DEFAULT_NOT_FOUND
    for param, target_type in _TARGET_PARAM_TYPES.items():
        if param in params:
            dataset_id = guard.resolve_target_dataset(target_type, params[param])
            return dataset_id, _NOT_FOUND_BY_TARGET[target_type]
    return request.query_params.get("dataset_id"), _DEFAULT_NOT_FOUND


def require_session_owner(request: Request) -> SessionContext:
    """REM-05：在数据集可见性之外，再校验会话创建人。"""
    actor = require_access(write=False)(request)
    session_id = request.path_params.get("session_id")
    guard = OwnershipGuard(request.app.state.metadata_db_path)
    try:
        if not session_id or not guard.check_session_access(actor, session_id):
            raise ApiError(404, "SESSION_NOT_FOUND", "会话不存在")
    except ApiError:
        raise
    except Exception as exc:  # noqa: BLE001 - fail-closed
        raise ApiError(403, "PERMISSION_DENIED", "权限判定失败，已拒绝访问") from exc
    return actor


def ensure_dataset_access(
    request: Request,
    actor: SessionContext,
    dataset_id: str,
    *,
    write: bool = False,
) -> None:
    """DP-116：body 携带 dataset_id 的创建类请求按同口径判定（POST /reports、/sessions 等）。"""
    guard = OwnershipGuard(request.app.state.metadata_db_path)
    try:
        if not guard.check_visible(actor, dataset_id):
            raise ApiError(404, "DATASET_NOT_FOUND", "数据集不存在")
        if write and not guard.check_writable(actor, dataset_id):
            raise ApiError(403, "PERMISSION_DENIED", "仅数据集归属人或管理员可修改")
    except ApiError:
        raise
    except Exception as exc:  # noqa: BLE001 - 判定异常 fail-closed
        raise ApiError(403, "PERMISSION_DENIED", "权限判定失败，已拒绝访问") from exc
