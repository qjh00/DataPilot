"""DP-015/016：artifact 下载端点。

GET /api/v1/artifacts/{artifact_id} → 返回二进制文件。
content-type 按 kind 选择：chart_png=image/png, table=application/json, ...
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from starlette.responses import StreamingResponse

from datapilot.infrastructure.db.connection import connect_metadata
from datapilot.infrastructure.exports.markdown_evidence_exporter import (
    QUESTION_REDACTED,
    export as export_markdown,
)
from datapilot.repositories.metadata_repository import MetadataRepository
from datapilot.repositories.run_repository import RunRepository
from datapilot.services.export_service import load_export_reference_data
from datapilot.services.ownership_guard import OwnershipGuard

from ..services.rbac_guard import OperationCategory
from .deps import require_access, require_role

router = APIRouter(prefix="/artifacts", tags=["artifacts"])


_KIND_CONTENT_TYPE: dict[str, str] = {
    "table": "application/json",
    "chart_png": "image/png",
    "csv": "text/csv; charset=utf-8",
    "markdown": "text/markdown; charset=utf-8",
}


def _resolve_artifact_path(workspace_root: Path, relative_path: str) -> Path:
    """把 artifact 的 relative_path（如 exports/{run_id}/chart.png）转绝对路径。

    安全：必须在 workspace_root 内。
    """
    # relative_path 可能是 "table://result" 这种协议（table artifact 不存文件）
    if "://" in relative_path:
        raise HTTPException(400, "该 artifact 是内嵌内容，无独立文件")

    root = workspace_root.resolve()
    resolved = (root / relative_path).resolve()
    # 必须在 root 下
    try:
        resolved.relative_to(root)
    except ValueError:
        raise HTTPException(400, "artifact 路径越界")
    return resolved


@router.get("/{artifact_id}")
def get_artifact(
    artifact_id: str, request: Request,
    actor=Depends(require_role(OperationCategory.READ)),
    guard_actor=Depends(require_access(write=False)),
) -> Response:
    app = request.app
    with connect_metadata(app.state.metadata_db_path) as conn:
        # 当前 artifacts 表没有独立 id 索引，通过 run + kind 不够；
        # result_artifacts 有 id 列，用 id 直接查（需要先加一个 get 方法或写 SQL）
        row = conn.execute(
            "SELECT * FROM result_artifacts WHERE id = ?", (artifact_id,)
        ).fetchone()
        if row is None:
            raise HTTPException(404, "ARTIFACT_NOT_FOUND")
        artifact = dict(row)

    kind = artifact["kind"]

    # table artifact 内容存在 schema_json 里，直接返回
    if kind == "table":
        schema_json = artifact.get("schema_json") or "{}"
        return Response(
            content=schema_json.encode("utf-8"),
            media_type=_KIND_CONTENT_TYPE.get(kind, "application/json"),
        )

    # chart_png / csv / markdown → 从磁盘读
    workspace_root: Path = app.state.settings.workspace_root
    try:
        file_path = _resolve_artifact_path(workspace_root, artifact["relative_path"])
    except HTTPException:
        raise

    if not file_path.exists():
        raise HTTPException(404, "ARTIFACT_FILE_MISSING")

    content_type = _KIND_CONTENT_TYPE.get(kind, "application/octet-stream")
    if kind == "markdown":
        guard = OwnershipGuard(app.state.metadata_db_path)
        allowed = guard.check_run_question_access(actor, artifact["run_id"])
        if allowed:
            # 普通历史原件保留既有证据字节；若该文件已被共享用户覆盖成
            # 脱敏版，则 owner/admin 下载时从当前 turn 重建并恢复完整问题。
            try:
                existing_markdown = file_path.read_text(encoding="utf-8-sig")
            except (OSError, UnicodeError):
                existing_markdown = ""
            if QUESTION_REDACTED not in existing_markdown:
                return FileResponse(
                    file_path, media_type=content_type, filename=file_path.name
                )
            try:
                restored = _build_markdown_for_download(
                    app.state.metadata_db_path,
                    artifact["run_id"],
                    include_user_question=True,
                )
                return Response(
                    content=restored.encode("utf-8"),
                    media_type=content_type,
                    headers={
                        "Content-Disposition": (
                            f'attachment; filename="{file_path.name}"'
                        )
                    },
                )
            except Exception:
                # 该文件已确认是脱敏版，重建失败时可安全返回原脱敏字节。
                return FileResponse(
                    file_path, media_type=content_type, filename=file_path.name
                )

        # 共享用户不能直接读取可能含旧问题的历史文件。不要尝试用正则从
        # 不可信旧文本中“删掉问题”（问题可能伪造标题/列表），而是根据
        # 数据库中的同一 run/result 重新生成不含问题的 Markdown。
        try:
            safe_markdown = _build_markdown_for_download(
                app.state.metadata_db_path,
                artifact["run_id"],
                include_user_question=False,
            )
        except Exception:
            # 重建所需的旧结果缺失/损坏时，也绝不回退到原文件。
            safe_markdown = (
                "# DataPilot 分析结果口径与证据\n\n"
                f"- 用户问题：{QUESTION_REDACTED}\n"
                "- 详细历史证据暂时无法重建；请联系会话所有者查看。\n"
            )
        return Response(
            content=safe_markdown.encode("utf-8"),
            media_type=content_type,
            headers={"Content-Disposition": f'attachment; filename="{file_path.name}"'},
        )
    return FileResponse(file_path, media_type=content_type, filename=file_path.name)


def _build_markdown_for_download(
    metadata_db_path: Path, run_id: str, *, include_user_question: bool
) -> str:
    """从同一 run/result 重建 Markdown；不执行查询或模型。"""
    import dataclasses

    with connect_metadata(metadata_db_path) as conn:
        run_repo = RunRepository(conn)
        run = run_repo.get_run(run_id)
        table = run_repo.get_artifact_by_run_and_kind(run_id, "table")
        if run is None or table is None or not table.get("schema_json"):
            raise ValueError("run result unavailable")
        result = json.loads(table["schema_json"])
        metadata_repo = MetadataRepository(conn)
        dataset_obj = metadata_repo.get_dataset(run["dataset_id"])
        field_labels, metric_labels, metric_details = load_export_reference_data(
            metadata_repo, run
        )
        dataset = (
            dataclasses.asdict(dataset_obj)
            if dataset_obj is not None
            else {"name": f"（未记录的数据集 {run['dataset_id']}）"}
        )
        if include_user_question:
            turn = run_repo.get_turn(run["turn_id"])
            run["user_question"] = turn.get("user_question") if turn else None
        else:
            run["user_question"] = QUESTION_REDACTED
    return export_markdown(
        run, dataset, result,
        field_labels=field_labels,
        metric_labels=metric_labels,
        metric_details=metric_details,
    )
