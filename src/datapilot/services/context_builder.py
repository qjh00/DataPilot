"""DP-085：多轮追问上下文组装器（FR-066 子能力 A）。

纯确定性程序，不调模型。职责仅是「取材与组装」：
- 按 BR-074 选取继承源 run（同会话最近一个带 intent 的 SUCCEEDED/EMPTY run）
- 按 BR-076 组装受限摘要：上一轮问题原文 + intent + 结果列名/行数/截断标志
  （绝不含数据行）
- 继承规则（要素合并）由模型按提示词 v11 执行（BR-075），本模块不猜

失败处理（EX-065）：intent_json 损坏 → 丢弃 previous 并置 degraded=True；
结果产物缺失/损坏 → 只丢列名，不整体降级。本模块自身不抛异常打断提问。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from datapilot.infrastructure.db.connection import connect_metadata
from datapilot.repositories.run_repository import RunRepository


@dataclass(frozen=True)
class ParseContext:
    """组装结果：payload 直接序列化为 context_json（{} = 无上下文）。"""

    payload: dict[str, Any] = field(default_factory=dict)
    source_run_id: str | None = None
    degraded: bool = False

    def to_json(self) -> str:
        return json.dumps(self.payload, ensure_ascii=False)


def build_parse_context(
    metadata_db_path: Path,
    *,
    session_id: str,
    run_id: str,
    reset_context: bool = False,
) -> ParseContext:
    """组装本轮解析用的多轮上下文。任何异常路径都收敛为「无上下文 + 降级」。

    reset_context=True 是当前 turn 的一次性控制：跳过 previous 的选取与读取，
    但不删除历史，也不影响调用方另行并入的本 run 澄清问答。
    """
    if reset_context:
        return ParseContext()
    try:
        with connect_metadata(metadata_db_path) as conn:
            repo = RunRepository(conn)
            source = repo.get_last_intent_run(session_id, exclude_run_id=run_id)
            if source is None:
                return ParseContext()  # EX-064：无继承源
            try:
                intent = json.loads(source["intent_json"])
                if not isinstance(intent, dict):
                    raise ValueError("intent 非对象")
            except (TypeError, ValueError):
                # EX-065：继承源损坏 → 整体降级
                return ParseContext(degraded=True)
            artifact = repo.get_artifact_by_run_and_kind(source["id"], "table")
            return ParseContext(
                payload={
                    "previous": {
                        "question": source["question"],
                        "intent": intent,
                        "result_summary": _result_summary(source, artifact),
                    }
                },
                source_run_id=source["id"],
                degraded=False,
            )
    except Exception:  # noqa: BLE001 - 上下文任何异常都不阻塞提问（EX-065）
        return ParseContext(degraded=True)


def _result_summary(run: dict[str, Any], artifact: dict[str, Any] | None) -> dict[str, Any]:
    """BR-076 白名单摘要：列名 + 行数 + 截断标志，无数据行。

    行数/截断取 runs 落库列（始终可用）；列名取结果产物 schema_json
    （缺失/损坏时退化为空列表，不整体降级）。
    """
    columns: list[str] = []
    if artifact and artifact.get("schema_json"):
        try:
            result_dict = json.loads(artifact["schema_json"])
            columns = [
                str(c["name"]) for c in result_dict.get("columns", []) if c.get("name")
            ]
        except (TypeError, ValueError, KeyError):
            columns = []
    return {
        "columns": columns,
        "row_count": int(run.get("row_count") or 0),
        "total_row_count": int(run.get("total_row_count") or 0),
        "truncated": bool(run.get("truncated")),
    }
