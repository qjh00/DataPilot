"""DP-128 / FR-074：成功结果的 AI 解读按需生成与读取。

与查询主链路解耦：
- GET 只读，不调用模型；
- POST 在进程内按 run_id 单飞，成功结果持久化后复用；
- 不创建持久化 RUNNING 状态，失败或重启后始终可重试；
- 模型/校验失败返回稳定原因，不修改 run 主状态或结果产物。
"""

from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any

from datapilot.domain.results.result_view import ColumnMeta, ResultView
from datapilot.infrastructure.db.connection import connect_metadata, transaction
from datapilot.repositories.run_repository import RunRepository
from datapilot.services.explanation_service import (
    _template_summary,
    ExplanationService,
)
from datapilot.services.result_summary_service import build_result_summary


class ExplanationRunNotFoundError(Exception):
    """run 不存在（权限不可见由 API 依赖先行按 404 处理）。"""


class ExplanationNotAvailableError(Exception):
    """run 状态或结果产物不允许生成解释。"""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class RunExplanationService:
    # 同一 Python 进程内的 run 级锁。多 worker 部署不承诺跨进程单飞；
    # 成功结果仍会复用，重复失败调用只可能产生有限的额外模型请求。
    _locks_guard = threading.Lock()
    _locks: dict[str, threading.Lock] = {}

    def __init__(
        self,
        metadata_db_path: Path,
        *,
        gateway: Any,
        settings: Any,
    ) -> None:
        self._db_path = Path(metadata_db_path)
        self._gateway = gateway
        self._settings = settings

    @classmethod
    def _lock_for(cls, run_id: str) -> threading.Lock:
        with cls._locks_guard:
            lock = cls._locks.get(run_id)
            if lock is None:
                lock = threading.Lock()
                cls._locks[run_id] = lock
            return lock

    def get(self, run_id: str) -> dict[str, Any]:
        with connect_metadata(self._db_path) as conn:
            repo = RunRepository(conn)
            run = repo.get_run(run_id)
            if run is None:
                raise ExplanationRunNotFoundError(run_id)
            return self._response(run)

    def generate(self, run_id: str) -> dict[str, Any]:
        lock = self._lock_for(run_id)
        with lock:
            with connect_metadata(self._db_path) as conn:
                repo = RunRepository(conn)
                run = repo.get_run(run_id)
                if run is None:
                    raise ExplanationRunNotFoundError(run_id)
                cached = self._successful_explanation(run.get("explanation_json"))
                if cached is not None:
                    return self._response(run, explanation=cached)

            self._validate_generatable(run_id)
            result_dict = self._load_table_result(run_id)
            question = self._load_question(run_id)
            row_count = int(run.get("row_count") or result_dict.get("row_count") or 0)
            total = int(run.get("total_row_count") or result_dict.get("total_row_count") or 0)
            truncated = bool(run.get("truncated") or result_dict.get("truncated"))
            summary = self._build_summary(
                result_dict,
                row_count=row_count,
                total=total,
                truncated=truncated,
            )

            service = ExplanationService(
                gateway=self._gateway,
                timeout_seconds=int(
                    getattr(self._settings, "explanation_timeout_seconds", 90)
                ),
            )
            explanation, reason = service.generate_and_validate(
                run_id=run_id,
                user_question=question,
                summary=summary,
                on_model_call=lambda **metric: self._record_model_call(run_id, **metric),
            )

            event_type = "explanation.generated" if explanation is not None else (
                "explanation.skipped" if reason == "no_model" else "explanation.degraded"
            )
            payload: dict[str, Any] = {"reason": reason or "unknown", "on_demand": True}
            if explanation is not None:
                payload = {
                    "prompt_id": "explanation.explain",
                    "prompt_version": "v1",
                    "on_demand": True,
                }
                raw_json = explanation.model_dump_json()
            else:
                # 失败不覆盖历史成功解释；只有成功结果才写入 explanation_json。
                # 历史 degraded JSON 保留用于审计，但 GET 不会把它当作 ready。
                raw_json = None

            with connect_metadata(self._db_path) as conn:
                repo = RunRepository(conn)
                with transaction(conn):
                    if raw_json is not None:
                        repo.update_run_fields(run_id, explanation_json=raw_json)
                    repo.append_event(
                        run_id=run_id,
                        sequence=repo.next_event_sequence(run_id),
                        event_type=event_type,
                        from_state=None,
                        to_state=None,
                        message_code=None,
                        payload=payload,
                    )
                    latest = repo.get_run(run_id) or run

            return self._response(
                latest,
                explanation=explanation.model_dump() if explanation is not None else None,
                unavailable_reason=None if explanation is not None else reason,
            )

    def _record_model_call(
        self,
        run_id: str,
        *,
        duration_ms: int,
        usage: dict[str, Any] | None = None,
        prompt_id: str | None = None,
        prompt_version: str | None = None,
        prompt_sha256: str | None = None,
        error_code: str | None = None,
    ) -> None:
        """复用 DP-126 的脱敏 model.call 事件结构；观测失败不影响解释。"""
        usage = usage or {}
        payload = {
            "stage": "explanation",
            "attempt": 1,
            "duration_ms": max(0, int(duration_ms)),
            "prompt_tokens": usage.get("prompt_tokens"),
            "completion_tokens": usage.get("completion_tokens"),
            "total_tokens": usage.get("total_tokens"),
            "cached_tokens": usage.get("cached_tokens"),
            "prompt_id": prompt_id,
            "prompt_version": prompt_version,
            "prompt_sha256": prompt_sha256,
            "error_code": error_code,
            "on_demand": True,
        }
        try:
            with connect_metadata(self._db_path) as conn:
                repo = RunRepository(conn)
                with transaction(conn):
                    repo.append_event(
                        run_id=run_id,
                        sequence=repo.next_event_sequence(run_id),
                        event_type="model.call",
                        from_state=None,
                        to_state=None,
                        message_code=None,
                        payload=payload,
                    )
        except Exception:  # noqa: BLE001 - 用量记录不能阻断业务
            pass

    def _validate_generatable(self, run_id: str) -> None:
        with connect_metadata(self._db_path) as conn:
            run = RunRepository(conn).get_run(run_id)
        if run is None:
            raise ExplanationRunNotFoundError(run_id)
        if run.get("state") != "SUCCEEDED":
            raise ExplanationNotAvailableError("RESULT_NOT_AVAILABLE")
        if int(run.get("row_count") or 0) <= 0:
            raise ExplanationNotAvailableError("EMPTY_RESULT")

    def _load_table_result(self, run_id: str) -> dict[str, Any]:
        with connect_metadata(self._db_path) as conn:
            artifact = RunRepository(conn).get_artifact_by_run_and_kind(run_id, "table")
        if artifact is None or not artifact.get("schema_json"):
            raise ExplanationNotAvailableError("RESULT_NOT_AVAILABLE")
        try:
            data = json.loads(artifact["schema_json"])
        except (TypeError, json.JSONDecodeError) as exc:
            raise ExplanationNotAvailableError("RESULT_NOT_AVAILABLE") from exc
        if not data.get("columns") or not isinstance(data.get("rows"), list):
            raise ExplanationNotAvailableError("RESULT_NOT_AVAILABLE")
        return data

    def _load_question(self, run_id: str) -> str:
        with connect_metadata(self._db_path) as conn:
            repo = RunRepository(conn)
            run = repo.get_run(run_id)
            if run is None:
                raise ExplanationRunNotFoundError(run_id)
            turn = repo.get_turn(run["turn_id"])
        return str(turn.get("user_question") or "") if turn else ""

    @staticmethod
    def _build_summary(
        result_dict: dict[str, Any],
        *,
        row_count: int,
        total: int,
        truncated: bool,
    ) -> dict[str, Any]:
        columns = tuple(
            ColumnMeta(
                name=c["name"],
                data_type=c["data_type"],
                semantic=c.get("semantic"),
                time_grain=c.get("time_grain"),
                source_field_id=c.get("source_field_id"),
            )
            for c in result_dict["columns"]
        )
        view = ResultView(
            columns=columns,
            rows=tuple(tuple(row) for row in result_dict["rows"]),
            row_count=row_count,
            total_row_count=total,
            truncated=truncated,
            empty=False,
            result_hash=result_dict["result_hash"],
            elapsed_ms=result_dict.get("elapsed_ms", 0),
        )
        return build_result_summary(view).to_prompt_context()

    @staticmethod
    def _successful_explanation(raw: Any) -> dict[str, Any] | None:
        parsed = RunExplanationService._parse_json(raw)
        if not isinstance(parsed, dict) or parsed.get("degraded") is True:
            return None
        if not parsed.get("summary"):
            return None
        return parsed

    @staticmethod
    def _parse_json(raw: Any) -> Any:
        if raw is None:
            return None
        if isinstance(raw, (dict, list)):
            return raw
        try:
            return json.loads(raw)
        except (TypeError, json.JSONDecodeError):
            return None

    def _response(
        self,
        run: dict[str, Any],
        *,
        explanation: dict[str, Any] | None = None,
        unavailable_reason: str | None = None,
    ) -> dict[str, Any]:
        cached = self._successful_explanation(run.get("explanation_json"))
        if explanation is None and unavailable_reason is None:
            explanation = cached
        if explanation is not None:
            status = "ready"
        elif unavailable_reason is not None:
            status = "unavailable"
        else:
            status = "not_generated"
        row_count = int(run.get("row_count") or 0)
        total = int(run.get("total_row_count") or row_count)
        metadata: dict[str, Any] = {}
        try:
            with connect_metadata(self._db_path) as conn:
                events = RunRepository(conn).list_events(run["id"])
            for event in reversed(events):
                if event.get("event_type") in {"run.succeeded", "run.empty"}:
                    payload = event.get("payload") or {}
                    if payload.get("row_count_semantics_version") == 1:
                        metadata = payload
                    break
        except Exception:  # noqa: BLE001 - 摘要降级不得影响解读读取
            metadata = {}
        return {
            "run_id": run["id"],
            "status": status,
            "explanation": explanation,
            "programmatic_summary": _template_summary(
                row_count, total, bool(run.get("truncated")), metadata
            ),
            "reason_code": unavailable_reason,
        }
