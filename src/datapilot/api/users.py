"""DP-118 账号管理接口（FR-070，仅管理员）。

全部接口挂 require_role(ADMIN)：分析师/查看者 403（FR-070 GWT3，垂直越权 100% 拒绝）；
账号不提供删除（BR-129，保审计链，DELETE 走 405）；身份只来自服务端会话（SEC-016）。
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from ..services.account_service import AccountService
from ..services.rbac_guard import OperationCategory
from .deps import require_role

router = APIRouter()


class CreateUserBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    username: str = Field(pattern=r"^[A-Za-z0-9_.\-]{3,32}$")
    password: str
    role: Literal["admin", "analyst", "viewer"]


class UpdateRoleBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: Literal["admin", "analyst", "viewer"]


class ResetPasswordBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    new_password: str


def _service(request: Request) -> AccountService:
    return AccountService(request.app.state.metadata_db_path)


def _now() -> datetime:
    return datetime.now(timezone.utc)


@router.get("/users")
def list_users(
    request: Request,
    actor=Depends(require_role(OperationCategory.ADMIN)),
) -> dict[str, object]:
    return {"users": _service(request).list_users(actor)}


@router.post("/users", status_code=201)
def create_user(
    body: CreateUserBody,
    request: Request,
    actor=Depends(require_role(OperationCategory.ADMIN)),
) -> dict[str, object]:
    return _service(request).create_user(
        actor,
        username=body.username,
        password=body.password,
        role=body.role,
        now=_now(),
    )


@router.patch("/users/{user_id}")
def update_role(
    user_id: str,
    body: UpdateRoleBody,
    request: Request,
    actor=Depends(require_role(OperationCategory.ADMIN)),
) -> dict[str, object]:
    return _service(request).update_role(
        actor, user_id=user_id, role=body.role, now=_now()
    )


@router.post("/users/{user_id}/disable")
def disable_user(
    user_id: str,
    request: Request,
    actor=Depends(require_role(OperationCategory.ADMIN)),
) -> dict[str, object]:
    return _service(request).disable_user(actor, user_id=user_id, now=_now())


@router.post("/users/{user_id}/enable")
def enable_user(
    user_id: str,
    request: Request,
    actor=Depends(require_role(OperationCategory.ADMIN)),
) -> dict[str, object]:
    return _service(request).enable_user(actor, user_id=user_id, now=_now())


@router.post("/users/{user_id}/reset-password", status_code=204)
def reset_password(
    user_id: str,
    body: ResetPasswordBody,
    request: Request,
    actor=Depends(require_role(OperationCategory.ADMIN)),
) -> Response:
    _service(request).reset_password(
        actor, user_id=user_id, new_password=body.new_password, now=_now()
    )
    return Response(status_code=204)
