"""DP-119 审计查看接口（FR-073，仅管理员；本期无导出 D-UX3）。

GET /api/v1/audit/logs：列表 + 筛选 + 分页，挂 require_role(ADMIN)；
非管理员 403、匿名 401（FR-073 GWT4）；排序固定 created_at DESC；
出参字段白名单（detail 由写入侧 sanitize，读取侧仅解析透传，Q-D119-D）。
不提供写接口（只增不删不改，TC-COL-07/AR-T23）。
"""

from __future__ import annotations

import json
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, Query, Request

from ..infrastructure.db.connection import connect_metadata
from ..repositories.audit_repository import AuditRepository
from ..services.rbac_guard import OperationCategory
from .deps import require_role

router = APIRouter()

_RESULT_LITERAL = Literal["success", "fail", "pending"]


def _to_item(row: dict) -> dict:
    """行 → 出参白名单；detail_json 解析失败回退 None（不抛 500）。"""
    detail = None
    raw_detail = row.get("detail_json")
    if raw_detail:
        try:
            detail = json.loads(raw_detail)
        except (ValueError, TypeError):
            detail = None
    return {
        "id": row["id"],
        "created_at": row["created_at"],
        "actor_user_id": row["actor_user_id"],
        "actor_username": row.get("actor_username"),
        "action": row["action"],
        "target_type": row["target_type"],
        "target_id": row["target_id"],
        "result": row["result"],
        "detail": detail,
    }


@router.get("/audit/logs")
def list_audit_logs(
    request: Request,
    _actor=Depends(require_role(OperationCategory.ADMIN)),
    created_from: datetime | None = Query(default=None),
    created_to: datetime | None = Query(default=None),
    actor_user_id: str | None = Query(default=None),
    action: str | None = Query(default=None),
    result: _RESULT_LITERAL | None = Query(default=None),
    target_type: str | None = Query(default=None),
    target_id: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> dict[str, object]:
    filters = dict(
        actor_user_id=actor_user_id,
        action=action,
        target_type=target_type,
        target_id=target_id,
        result=result,
        created_from=created_from.isoformat() if created_from else None,
        created_to=created_to.isoformat() if created_to else None,
    )
    conn = connect_metadata(request.app.state.metadata_db_path)
    try:
        repo = AuditRepository(conn)
        rows = repo.list(limit=limit, offset=offset, **filters)
        total = repo.count(**filters)
    finally:
        conn.close()
    return {
        "items": [_to_item(row) for row in rows],
        "total": total,
        "limit": limit,
        "offset": offset,
    }
