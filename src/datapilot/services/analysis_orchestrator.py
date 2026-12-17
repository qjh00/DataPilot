"""DP-008：分析编排器。

同步执行模式：POST turn 创建 run(CREATED) 后，调用 execute_run 串行完成
意图解析 -> 查询编译 -> 安全校验 -> 只读执行 -> 证据校验 -> 终态。每次状态
迁移独立事务并写事件；未预期异常由 _fail 兜底脱敏为 FAILED。
"""

from __future__ import annotations

import json
import logging
import time
from pathlib import Path
from typing import Any

from datapilot.config import Settings
from datapilot.domain.catalog import (
    CatalogField,
    CatalogMetric,
    DatasetCatalog,
    QueryScope,
    RelationScope,
)
from datapilot.domain.models import utc_now_iso
from datapilot.domain.results.result_view import (
    ColumnMeta,
    compute_result_hash,
    compute_result_hash_v2,
)
from datapilot.domain.results.row_count_contract import (
    build_row_count_contract,
    row_count_summary_fields,
)
from datapilot.domain.query.query_plan import (
    JOIN_NOT_DECLARED,
    JOIN_NOT_SUPPORTED,
    ExecutionCatalog,
    ExecutionField,
    QueryBuildError,
    QueryPlan,
    QueryPolicyViolation,
)
from datapilot.domain.runs.run_state import (
    InvalidTransition,
    RunState,
)
from datapilot.domain.schemas import ModelOutput
from datapilot.domain.schemas.catalog_validation import (
    SemanticValidationError,
    validate_intent_scope,
)
from datapilot.infrastructure.db.connection import connect_metadata, transaction
from datapilot.infrastructure.model.errors import (
    ModelConfigurationError,
    ModelInvalidOutputError,
    ModelUnavailableError,
)
from datapilot.infrastructure.model.gateway import ModelGateway, ModelResult
from datapilot.repositories.metadata_repository import MetadataRepository
from datapilot.repositories.relation_repository import RelationRepository
from datapilot.repositories.run_repository import RunRepository
from datapilot.services.chart_service import ChartService
from datapilot.services.clarification_service import (
    ClarificationNotPendingError,
    assemble_clarifications_block,
    validate_and_build_answers,
)
from datapilot.services.context_builder import build_parse_context
from datapilot.services.join_resolver import resolve_execution_joins
from datapilot.services.evidence_service import EvidenceIncomplete, EvidenceService
from datapilot.services.query_builder import build_query
from datapilot.services.query_complexity import evaluate_fast_path
from datapilot.services.query_policy import validate_plan
from datapilot.services.retry_policy import build_repair_feedback, classify_retryable
from datapilot.services.run_service import RunNotFoundError, RunService
from datapilot.worker.worker_client import WorkerError, run_query

logger = logging.getLogger(__name__)


class ClarificationNotSupported(Exception):
    """MVP 不支持澄清，模型返回 clarification 时标记失败。"""


class IntentDatasetMismatch(Exception):
    """模型返回意图的 dataset_id 与会话数据集不一致。"""


def _classify_failure(exc: Exception) -> tuple[str, str]:
    """把异常映射为稳定错误码 + 脱敏消息（不含原始异常文本/路径/堆栈）。"""
    if isinstance(exc, ModelUnavailableError):
        return "MODEL_UNAVAILABLE", "模型服务暂不可用"
    if isinstance(exc, ModelConfigurationError):
        # DP-078：鉴权/配置问题单独成码，不再混入"内部错误"误导排查
        return "MODEL_CONFIG_ERROR", "模型配置无效或鉴权失败（检查 API Key 与模型 Base URL）"
    if isinstance(exc, ModelInvalidOutputError):
        return "MODEL_INVALID_OUTPUT", "模型输出无法解析"
    if isinstance(exc, ClarificationNotSupported):
        return "CLARIFICATION_NOT_SUPPORTED", "当前版本不支持澄清，请明确问题后重试"
    if isinstance(exc, IntentDatasetMismatch):
        return "INTENT_DATASET_MISMATCH", "问题与当前数据集不匹配"
    if isinstance(exc, QueryBuildError):
        return "QUERY_BUILD_FAILED", "无法生成查询"
    if isinstance(exc, QueryPolicyViolation):
        # DP-057：JOIN 范围/能力错误码优先分流（前端引导卡/拒答卡绑定）
        if exc.code in (JOIN_NOT_DECLARED, JOIN_NOT_SUPPORTED):
            return (
                exc.code,
                "缺少已声明的数据关联，未执行查询"
                if exc.code == JOIN_NOT_DECLARED
                else "超出受控关联能力，未执行查询",
            )
        return "READ_ONLY_VIOLATION", "查询未通过安全校验"
    if isinstance(exc, WorkerError):
        return "QUERY_WORKER_FAILED", "查询执行失败"
    if isinstance(exc, EvidenceIncomplete):
        return "EVIDENCE_INCOMPLETE", "证据不完整"
    if isinstance(exc, InvalidTransition):
        return "STATE_TRANSITION_INVALID", "运行状态异常"
    if isinstance(exc, RunNotFoundError):
        return "RUN_NOT_FOUND", "运行不存在"
    return "INTERNAL_ERROR", "内部错误"


class AnalysisOrchestrator:
    def __init__(
        self,
        *,
        metadata_db_path: Path,
        analytics_db_path: Path,
        gateway: ModelGateway | None,
        settings: Settings,
    ) -> None:
        self._metadata_db = metadata_db_path
        self._analytics_db = analytics_db_path
        self._gateway = gateway
        self._settings = settings
        self._run_service = RunService(metadata_db_path)

    # ------------------------------------------------------------------
    # 公共入口
    # ------------------------------------------------------------------

    def execute_run(self, run_id: str) -> None:
        """执行一次运行：成功置终态，任何异常兜底脱敏为 FAILED。"""
        started = time.monotonic()
        try:
            self._execute(run_id, started)
        except Exception as exc:  # noqa: BLE001 - 统一兜底，保证不残留中间态
            self._fail(run_id, exc, started)

    def resume_clarification(
        self,
        run_id: str,
        answers: list[dict[str, str]],
        *,
        prepare_only: bool = False,
    ) -> None:
        """DP-089/BR-080：结构化澄清应答 → 同 run 恢复重解析（路线乙 DEC-20261209-70）。

        流程：校验答案（BR-079/EX-068）→ run.clarification_answered 事件（BR-077）
        → PENDING_CLARIFICATION→PARSING（状态机既有合法迁移）→ 带澄清问答上下文重解析。
        clarification_round 在同一 run 上累计，>2 轮 REFUSED(NEED_MORE_INFO)。

        prepare_only=True 供 HTTP 层在返回 202 前完成校验和状态迁移，随后由
        响应后后台任务调用 execute_prepared_clarification；默认仍同步执行。
        """
        started = time.monotonic()
        with connect_metadata(self._metadata_db) as conn:
            repo = RunRepository(conn)
            run = repo.get_run(run_id)
            if run is None:
                raise RunNotFoundError(run_id)
            if run["state"] != RunState.PENDING_CLARIFICATION.value:
                raise ClarificationNotPendingError(run_id)
            clarification: dict[str, Any] = {}
            raw = run.get("clarification_json")
            if raw:
                try:
                    parsed = json.loads(raw)
                    if isinstance(parsed, dict):
                        clarification = parsed
                except (TypeError, ValueError):
                    clarification = {}
            dataset_id = run["dataset_id"]
            current_round = int(run.get("clarification_round") or 0)

        labels = self._option_labels(dataset_id)
        qa_items = validate_and_build_answers(clarification, answers, labels)

        with connect_metadata(self._metadata_db) as conn:
            repo = RunRepository(conn)
            with transaction(conn):
                repo.append_event(
                    run_id=run_id,
                    sequence=repo.next_event_sequence(run_id),
                    event_type="run.clarification_answered",
                    from_state=None,
                    to_state=None,
                    message_code=None,
                    # 脱敏（BR-077）：question_id/option_id + 模型问题原文 + 目录标签，
                    # 无用户自由文本、无 SQL
                    payload={"round": current_round, "answers": qa_items},
                )

        self._run_service.transition(
            run_id,
            RunState.PARSING,
            event_type="clarification.resumed",
            payload={"answer_count": len(qa_items), "clarification_round": current_round},
        )
        if prepare_only:
            return
        self.execute_prepared_clarification(run_id)

    def execute_prepared_clarification(self, run_id: str) -> None:
        """执行已由 resume_clarification(prepare_only=True) 校验并恢复的 run。"""
        started = time.monotonic()
        try:
            self._execute(run_id, started, resumed=True)
        except Exception as exc:  # noqa: BLE001 - 与 execute_run 同口径收口为 FAILED
            self._fail(run_id, exc, started)

    def _option_labels(self, dataset_id: str) -> dict[str, str]:
        """BR-079 label 推导：option_id（字段 ID）→ source_name（与展示口径一致）。"""
        try:
            with connect_metadata(self._metadata_db) as conn:
                fields = MetadataRepository(conn).list_dataset_fields(dataset_id)
            return {f.id: f.source_name for f in fields}
        except Exception:  # noqa: BLE001 - 查找失败保守降级为 option_id 本身
            return {}

    def _load_clarifications(self, run_id: str) -> list[dict[str, str]]:
        """DP-089/BR-080：读本 run 历轮澄清问答（多轮累计）→ 模型上下文块。"""
        with connect_metadata(self._metadata_db) as conn:
            events = RunRepository(conn).list_events(run_id)
        payloads = [
            e["payload"] for e in events if e["event_type"] == "run.clarification_answered"
        ]
        return assemble_clarifications_block(payloads)

    # ------------------------------------------------------------------
    # 编排主流程
    # ------------------------------------------------------------------

    def _execute(self, run_id: str, started: float, *, resumed: bool = False) -> None:
        with connect_metadata(self._metadata_db) as conn:
            repo = RunRepository(conn)
            run = repo.get_run(run_id)
            if run is None:
                raise RunNotFoundError(run_id)
            turn = repo.get_turn(run["turn_id"])
            if turn is None:
                raise RunNotFoundError(run_id)
        question = turn["user_question"]
        reset_context = self._reset_context_from_turn(turn)

        # DP-085：多轮上下文组装（FR-066 子能力 A，BR-074/076；EX-065 降级不阻塞）
        # UI10 FR-20：reset 仅跳过 previous；同 run 澄清答案在下方独立合并。
        parse_context = build_parse_context(
            self._metadata_db,
            session_id=turn["session_id"],
            run_id=run_id,
            reset_context=reset_context,
        )
        # DP-089：本 run 历轮澄清问答并入上下文（BR-080，多轮累计）
        context_payload = dict(parse_context.payload)
        clar_block = self._load_clarifications(run_id)
        if clar_block:
            context_payload["clarifications"] = clar_block
        context_json = json.dumps(context_payload, ensure_ascii=False)
        # reset 是审计/排查标记，不是模型指令：只进入 turn 快照，不进入 prompt context。
        snapshot_payload = dict(context_payload)
        snapshot_payload["reset_context"] = reset_context
        snapshot_json = json.dumps(snapshot_payload, ensure_ascii=False)
        self._record_context(
            run_id,
            turn_id=run["turn_id"],
            context_json=snapshot_json,
            degraded=parse_context.degraded,
        )

        _, dataset_catalog, exec_catalog = self._load_catalogs(run["dataset_id"])
        # DP-057：run 范围快照装载（BR-044；无快照行 = 单数据集，零回归）
        scope, extra_catalogs, extra_exec = self._load_run_scope(
            run_id, run["dataset_id"]
        )
        exec_catalogs = (exec_catalog, *extra_exec)
        relations_text = self._relations_text(run_id) if scope.relations else "（无）"
        snapshot = self._semantic_snapshot(dataset_catalog, extra_catalogs)

        # 1. CREATED -> PARSING（FIX-05：started_at 统一在运行开始时记录，
        #    与 duration_ms 计时起点一致；此前仅执行段记录，拒答/澄清/失败为 NULL）
        if not resumed:
            # 澄清恢复（resumed=True）时 PARSING 迁移已由 resume_clarification 完成
            self._run_service.transition(
                run_id,
                RunState.PARSING,
                event_type="parsing.started",
                fields={"started_at": utc_now_iso()},
            )

        # 2. 模型解析（FR-033 尝试环：生成段可修复错误带脱敏反馈重试，BR-031~033）
        if self._gateway is None:
            raise ModelUnavailableError("未配置模型网关")
        fast_path = evaluate_fast_path(
            question,
            context_json=context_payload,
            relations_text=relations_text,
            extra_catalogs=extra_catalogs,
            resumed=resumed,
            clarification_round=int(run.get("clarification_round") or 0),
            enabled=bool(getattr(self._settings, "intent_fast_path_enabled", False)),
        )
        self._record_fast_path_decision(run_id, fast_path.reason_code)
        model_result, output = self._parse_with_retry(
            run_id=run_id,
            question=question,
            dataset_catalog=dataset_catalog,
            dataset_id=run["dataset_id"],
            relations_text=relations_text,
            extra_catalogs=extra_catalogs,
            context=context_json,
            fast_path_allowed=fast_path.allowed,
        )

        duration_ms = int((time.monotonic() - started) * 1000)

        # 3. 按 outcome 分支
        if output.outcome == "refusal":
            self._run_service.transition(
                run_id,
                RunState.REFUSED,
                event_type="run.refused",
                payload={
                    "reason_code": output.refusal.reason_code,
                    "message": output.refusal.message,
                },
                fields={
                    "completed_at": utc_now_iso(),
                    "duration_ms": duration_ms,
                    "prompt_id": model_result.prompt_id,
                    "prompt_version": model_result.prompt_version,
                    "prompt_hash": model_result.prompt_sha256,
                },
            )
            return
        if output.outcome == "clarification":
            current_round = int(run.get("clarification_round") or 0)
            max_rounds = getattr(self._settings, "max_clarification_rounds", 2)
            new_round = current_round + 1
            if new_round > max_rounds:
                # 超过最大轮次 → 强制拒答
                self._run_service.transition(
                    run_id,
                    RunState.REFUSED,
                    event_type="run.max_clarification_exceeded",
                    payload={
                        "reason_code": "NEED_MORE_INFO",
                        "message": (
                            f"已连续 {max_rounds} 次追问仍无法明确意图，"
                            "请换个方式描述你的问题，或联系人工确认"
                        ),
                        "clarification_round": current_round,
                    },
                    fields={
                        "completed_at": utc_now_iso(),
                        "duration_ms": duration_ms,
                        "prompt_id": model_result.prompt_id,
                        "prompt_version": model_result.prompt_version,
                        "prompt_hash": model_result.prompt_sha256,
                        # FR-022/BR-080：超限拒答口径 = NEED_MORE_INFO
                        "error_code": "NEED_MORE_INFO",
                        "error_detail": (
                            f"已连续 {max_rounds} 轮澄清仍无法明确意图，"
                            "请补充关键信息后重新提问。"
                        ),
                    },
                )
                return
            # BR-040：澄清问题数程序级截断（max_questions_per_round，不靠提示词自觉）
            max_questions = getattr(self._settings, "max_questions_per_round", 5)
            clarification = output.clarification
            if len(clarification.questions) > max_questions:
                clarification = clarification.model_copy(
                    update={"questions": clarification.questions[:max_questions]}
                )
            # 挂起等待用户回答
            clar_json = clarification.model_dump_json()
            self._run_service.transition(
                run_id,
                RunState.PENDING_CLARIFICATION,
                event_type="run.clarification_needed",
                fields={
                    "clarification_round": new_round,
                    "clarification_json": clar_json,
                    "intent_json": None,  # 这轮 intent 无效，等下一轮回答后重新合并
                    "semantic_snapshot_json": snapshot,
                    "prompt_id": model_result.prompt_id,
                    "prompt_version": model_result.prompt_version,
                    "prompt_hash": model_result.prompt_sha256,
                    "duration_ms": duration_ms,
                },
                payload={
                    "question_count": len(clarification.questions),
                    "missing": output.clarification.missing,
                },
            )
            return

        intent = output.analysis
        # dataset 一致性校验已移入 _parse_with_retry（含修复重试路径）

        # DP-057：范围校验（确定性事实，不进修复重试；违规 → 引导卡错误码）
        try:
            validate_intent_scope(intent, scope)
        except SemanticValidationError as exc:
            raise QueryPolicyViolation(str(exc), code=JOIN_NOT_DECLARED) from exc
        if intent.dataset_refs and not intent.relation_refs:
            raise QueryPolicyViolation(
                "跨数据集问题未点名已声明关联", code=JOIN_NOT_DECLARED
            )
        connected = {scope.primary_dataset_id} | {
            d for rel in scope.relations for d in rel.endpoints()
        }
        for ds_id in intent.dataset_refs:
            if ds_id not in connected:
                raise QueryPolicyViolation(
                    "数据集缺少已声明关联", code=JOIN_NOT_DECLARED
                )

        # 4. CREATED...-> GENERATING：固化意图 + 语义快照 + 提示词口径
        self._run_service.transition(
            run_id,
            RunState.GENERATING,
            event_type="intent.resolved",
            payload={"model_id": model_result.model_id},
            fields={
                "intent_json": intent.model_dump_json(),
                "semantic_snapshot_json": snapshot,
                "prompt_id": model_result.prompt_id,
                "prompt_version": model_result.prompt_version,
                "prompt_hash": model_result.prompt_sha256,
            },
        )

        # 5. 关联解析 + 编译查询 -> VALIDATING
        declared_joins = resolve_execution_joins(
            scope, exec_catalogs, intent.relation_refs
        )
        plan: QueryPlan = build_query(
            intent,
            exec_catalog,
            catalogs=exec_catalogs,
            declared_joins=declared_joins,
        )
        self._run_service.transition(
            run_id,
            RunState.VALIDATING,
            event_type="query.generated",
            fields={"executed_sql": plan.data_sql},
        )

        # 6. 安全校验 -> EXECUTING
        validate_plan(
            plan,
            exec_catalog,
            catalogs=exec_catalogs,
            declared_joins=declared_joins,
        )
        self._run_service.transition(
            run_id,
            RunState.EXECUTING,
            event_type="execution.started",
        )

        # 7. 只读执行（超时单独处理为 TIMED_OUT）
        try:
            result = run_query(
                self._analytics_db,
                plan,
                timeout_seconds=self._settings.query_timeout_seconds,
                max_result_rows=self._settings.max_result_rows,
                user_limit=getattr(intent, "limit", None),
            )
        except WorkerError as exc:
            if exc.kind == "timeout":
                self._run_service.transition(
                    run_id,
                    RunState.TIMED_OUT,
                    event_type="run.timed_out",
                    message_code="QUERY_TIMEOUT",
                    fields={
                        "completed_at": utc_now_iso(),
                        "duration_ms": int((time.monotonic() - started) * 1000),
                        "error_code": "QUERY_TIMEOUT",
                        "error_detail": "查询执行超时",
                    },
                )
                return
            raise

        # 8. -> VERIFYING
        self._run_service.transition(
            run_id, RunState.VERIFYING, event_type="execution.finished"
        )

        # 9. 结果规范化 + 证据完整性 + 结果产物 + 终态
        # DP-057：列名反译用范围并集目录（field_id 全局唯一；单数据集零回归）
        translation_catalog = dataset_catalog
        if extra_catalogs:
            translation_catalog = DatasetCatalog(
                dataset_id=dataset_catalog.dataset_id,
                fields=tuple(
                    f for c in (dataset_catalog, *extra_catalogs) for f in c.fields
                ),
                metrics=dataset_catalog.metrics or (),
            )
        target, eff_row_count, eff_total, eff_truncated, result_dict = (
            self._normalize_result(
                intent, result, catalog=translation_catalog, plan=plan
            )
        )
        EvidenceService.check_complete(
            target,
            executed_sql=plan.data_sql,
            prompt_id=model_result.prompt_id,
            prompt_version=model_result.prompt_version,
            prompt_hash=model_result.prompt_sha256,
            result_hash=result_dict["result_hash"],
            row_count=eff_row_count,
            total_row_count=eff_total,
            semantic_snapshot_json=snapshot,
        )
        self._write_table_artifact(run_id, result_dict)
        completed_at = utc_now_iso()
        duration_ms = int((time.monotonic() - started) * 1000)
        self._run_service.transition(
            run_id,
            target,
            event_type="run.succeeded"
            if target == RunState.SUCCEEDED
            else "run.empty",
            fields={
                "row_count": eff_row_count,
                "total_row_count": eff_total,
                "truncated": eff_truncated,
                "completed_at": completed_at,
                "duration_ms": duration_ms,
            },
            payload=row_count_summary_fields(result_dict),
        )

        # 10. 图表是结果证据的一部分，在查询终态后自动生成。
        # DP-128/FR-074：AI 文字解读改为用户按需触发，不再阻塞查询收尾或自动计费。
        if target == RunState.SUCCEEDED:
            try:
                self._maybe_chart(
                    run_id=run_id,
                    result_dict=result_dict,
                    eff_row_count=eff_row_count,
                    eff_total=eff_total,
                    eff_truncated=eff_truncated,
                )
            except Exception as exc:  # noqa: BLE001 - 图表任何失败都不影响主流程
                logger.warning(
                    "chart_unexpected_failure",
                    extra={"run_id": run_id, "error_type": type(exc).__name__},
                )
                self._record_chart_failure(run_id, type(exc).__name__)

    # ------------------------------------------------------------------
    # 辅助
    # ------------------------------------------------------------------

    def _parse_with_retry(
        self,
        *,
        run_id: str,
        question: str,
        dataset_catalog: DatasetCatalog,
        dataset_id: str,
        relations_text: str = "",
        extra_catalogs: tuple[DatasetCatalog, ...] = (),
        context: str = "",
        fast_path_allowed: bool = False,
    ) -> tuple[ModelResult, ModelOutput]:
        """FR-033：生成段可修复错误带脱敏修复反馈重试（BR-031~033）。

        - 尝试环覆盖「模型解析 → 输出校验 → 语义校验 → dataset 一致性」；
          clarification/refusal 是合法结果直接返回（BR-032）。
        - 重试判定与反馈构造是确定性程序（retry_policy）；每次重试前记
          generation.retry 事件（BR-033，脱敏：只记类别与错误码）。
        - 不可重试错误（安全拒绝/超时/模型不可用/编译配置类）原样抛出，
          由 _fail 兜底；结构上不会进入重试。
        """
        repair_feedback = ""
        max_retries = self._settings.max_generation_retries
        attempt = 0
        while True:
            attempt += 1
            call_started = time.perf_counter()
            try:
                analyze_kwargs: dict[str, Any] = {
                    "context": context,
                    "repair_feedback": repair_feedback,
                    "relations": relations_text,
                    "extra_catalogs": extra_catalogs,
                }
                # 默认路径不新增关键字，保持既有 ModelGateway 实现/测试替身兼容。
                # 只有首次尝试可走低思考；任何修复反馈都回默认思考路径。
                if fast_path_allowed and attempt == 1:
                    analyze_kwargs["disable_thinking"] = True
                model_result: ModelResult = self._gateway.analyze(
                    question,
                    dataset_catalog,
                    **analyze_kwargs,
                )
            except Exception as exc:
                self._record_model_call(
                    run_id=run_id,
                    stage="intent",
                    attempt=attempt,
                    duration_ms=int((time.perf_counter() - call_started) * 1000),
                    error_code=getattr(exc, "code", "MODEL_CALL_FAILED"),
                )
                # 埋点不得改变 FR-033：网关输出格式/语义异常仍可修复重试；
                # 模型不可用、安全拒绝等由 classify_retryable 判定为不重试。
                if attempt > max_retries or not classify_retryable(exc):
                    raise
                repair_feedback = build_repair_feedback(exc)
                self._append_retry_event(run_id, failed_attempt=attempt, exc=exc)
                continue
            self._record_model_call(
                run_id=run_id,
                stage="intent",
                attempt=attempt,
                duration_ms=model_result.duration_ms,
                usage=model_result.usage,
                prompt_id=model_result.prompt_id,
                prompt_version=model_result.prompt_version,
                prompt_sha256=model_result.prompt_sha256,
            )
            try:
                output: ModelOutput = model_result.output
                if (
                    output.outcome == "analysis"
                    and output.analysis.dataset_id != dataset_id
                ):
                    raise IntentDatasetMismatch()
                return model_result, output
            except Exception as exc:  # noqa: BLE001 - 由 retry_policy 判定可重试性
                if attempt > max_retries or not classify_retryable(exc):
                    raise
                repair_feedback = build_repair_feedback(exc)
                self._append_retry_event(run_id, failed_attempt=attempt, exc=exc)

    def _record_model_call(
        self,
        *,
        run_id: str,
        stage: str,
        attempt: int,
        duration_ms: int,
        usage: dict[str, Any] | None = None,
        prompt_id: str | None = None,
        prompt_version: str | None = None,
        prompt_sha256: str | None = None,
        error_code: str | None = None,
    ) -> None:
        """记录模型调用的可比较用量；只允许数字、版本和稳定错误码。

        观测失败不得影响查询主链路。cached_tokens=None 表示服务商未提供明细，
        与明确返回 0 严格区分。
        """
        usage = usage or {}
        payload = {
            "stage": stage,
            "attempt": attempt,
            "duration_ms": max(0, int(duration_ms)),
            "prompt_tokens": usage.get("prompt_tokens"),
            "completion_tokens": usage.get("completion_tokens"),
            "total_tokens": usage.get("total_tokens"),
            "cached_tokens": usage.get("cached_tokens"),
            "prompt_id": prompt_id,
            "prompt_version": prompt_version,
            "prompt_sha256": prompt_sha256,
            "error_code": error_code,
        }
        try:
            with connect_metadata(self._metadata_db) as conn:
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
            logger.warning(
                "model_call_metric_write_failed",
                extra={"run_id": run_id, "model_stage": stage},
            )

    def _record_fast_path_decision(self, run_id: str, reason_code: str) -> None:
        """只记录稳定原因码，不记录问题原文或模型输出。"""
        try:
            with connect_metadata(self._metadata_db) as conn:
                repo = RunRepository(conn)
                with transaction(conn):
                    repo.append_event(
                        run_id=run_id,
                        sequence=repo.next_event_sequence(run_id),
                        event_type="intent.fast_path_decision",
                        from_state=None,
                        to_state=None,
                        message_code=None,
                        payload={"reason_code": reason_code},
                    )
        except Exception:  # noqa: BLE001 - 观测失败不影响主流程
            pass

    @staticmethod
    def _reset_context_from_turn(turn: dict[str, Any]) -> bool:
        """读取本次 turn 的一次性继承开关；旧记录/损坏快照按默认继承处理。"""
        raw = turn.get("context_snapshot_json")
        if not raw:
            return False
        try:
            snapshot = json.loads(raw)
        except (TypeError, ValueError):
            return False
        return (
            isinstance(snapshot, dict)
            and snapshot.get("reset_context") is True
        )

    def _record_context(
        self, run_id: str, *, turn_id: str, context_json: str, degraded: bool
    ) -> None:
        """BR-077：上下文快照落 turn；EX-065 降级记 context.degraded 事件（脱敏）。"""
        with connect_metadata(self._metadata_db) as conn:
            repo = RunRepository(conn)
            with transaction(conn):
                repo.update_turn_context(turn_id, context_json)
                if degraded:
                    repo.append_event(
                        run_id=run_id,
                        sequence=repo.next_event_sequence(run_id),
                        event_type="context.degraded",
                        from_state=None,
                        to_state=None,
                        message_code="CONTEXT_BUILD_DEGRADED",
                        payload={},
                    )

    def _append_retry_event(
        self, run_id: str, *, failed_attempt: int, exc: Exception
    ) -> None:
        """BR-033：重试前记录 generation.retry 事件（脱敏：只记类别与错误码）。"""
        code, _message = _classify_failure(exc)
        category = getattr(exc, "kind", None) or type(exc).__name__
        with connect_metadata(self._metadata_db) as conn:
            repo = RunRepository(conn)
            with transaction(conn):
                repo.append_event(
                    run_id=run_id,
                    sequence=repo.next_event_sequence(run_id),
                    event_type="generation.retry",
                    from_state=None,
                    to_state=None,
                    message_code=code,
                    payload={
                        "failed_attempt": failed_attempt,
                        "retry_attempt": failed_attempt + 1,
                        "error_code": code,
                        "feedback_category": category,
                    },
                )

    def _load_run_scope(
        self, run_id: str, primary_dataset_id: str
    ) -> tuple[QueryScope, tuple[DatasetCatalog, ...], tuple[ExecutionCatalog, ...]]:
        """DP-057：读 run 范围快照 → QueryScope + 关联数据集目录。

        无快煄行 = 单数据集（零回归）；关联被删（快煄 relation_id 置 NULL）
        的 joined 数据集不在关联端点里，由范围校验报 JOIN_NOT_DECLARED。
        """
        with connect_metadata(self._metadata_db) as conn:
            repo = RelationRepository(conn)
            rows = repo.list_run_scope(run_id)
            rels: list[RelationScope] = []
            joined_ids: list[str] = []
            for r in rows:
                if r["role"] != "joined":
                    continue
                joined_ids.append(r["dataset_id"])
                rid = r["relation_id"]
                if rid is None:
                    continue
                rel_row = repo.get_relation(rid)
                if rel_row is None:
                    continue
                rels.append(
                    RelationScope(
                        id=rid,
                        left_dataset_id=rel_row["left_dataset_id"],
                        right_dataset_id=rel_row["right_dataset_id"],
                        left_field_id=rel_row["left_field_id"],
                        right_field_id=rel_row["right_field_id"],
                        join_type=rel_row["join_type"],
                    )
                )
        scope = QueryScope(
            primary_dataset_id=primary_dataset_id,
            dataset_ids=frozenset({primary_dataset_id, *joined_ids}),
            relations=tuple(rels),
        )
        extra_catalogs: list[DatasetCatalog] = []
        extra_exec: list[ExecutionCatalog] = []
        for ds_id in joined_ids:
            _ds, cat, ex = self._load_catalogs(ds_id)
            extra_catalogs.append(cat)
            extra_exec.append(ex)
        return scope, tuple(extra_catalogs), tuple(extra_exec)

    def _relations_text(self, run_id: str) -> str:
        """DP-057：渲染 {{relations}} 关联清单（业务语言 + ID，禁 internal）。"""
        with connect_metadata(self._metadata_db) as conn:
            repo = RelationRepository(conn)
            rows = repo.list_run_scope(run_id)
            lines: list[str] = []
            for r in rows:
                rid = r["relation_id"]
                if not rid:
                    continue
                rel = repo.get_relation(rid)
                if rel is None:
                    continue
                lines.append(
                    f'- relation_id={rid}：数据集 {rel["left_dataset_id"]}'
                    f'（{rel["left_dataset_name"]}）的"{rel["left_field_label"]}"'
                    f' 与 数据集 {rel["right_dataset_id"]}'
                    f'（{rel["right_dataset_name"]}）的"{rel["right_field_label"]}"'
                    f' 按 {rel["join_type"]} 关联'
                )
        return "\n".join(lines) if lines else "（无）"

    def _load_catalogs(
        self, dataset_id: str
    ) -> tuple[Any, DatasetCatalog, ExecutionCatalog]:
        with connect_metadata(self._metadata_db) as conn:
            meta = MetadataRepository(conn)
            dataset = meta.get_dataset(dataset_id)
            fields = meta.list_dataset_fields(dataset_id)
            metrics_list = meta.list_metrics_for_dataset(dataset_id, active_only=True)
            # DP-073（Q4=A / BR-061）：取各指标当前版本号，固化进 run 语义快照
            metric_revisions = meta.list_metric_current_revisions(dataset_id)
        if dataset is None:
            raise RunNotFoundError(dataset_id)
        # 模型可见的最小指标目录（只给 metric_id + name，不给内部 field_id）
        model_metrics = tuple(
            CatalogMetric(
                m.metric_id, m.name, revision=metric_revisions.get(m.metric_id)
            )
            for m in metrics_list
        )
        # 执行层指标目录（完整 MetricDefinition，QueryBuilder 展开时用）
        metrics_dict = {m.metric_id: m for m in metrics_list}
        # 查日期字段的 min/max，让模型知道数据覆盖范围
        date_ranges = self._query_date_ranges(dataset.internal_table_name, fields)  # type: ignore[arg-type]
        dataset_catalog = DatasetCatalog(
            dataset_id=dataset.id,
            fields=tuple(
                CatalogField(
                    f.id,
                    f.source_name,
                    f.effective_type,
                    date_min=date_ranges.get(f.id, (None, None))[0],
                    date_max=date_ranges.get(f.id, (None, None))[1],
                )
                for f in fields
            ),
            metrics=model_metrics,
        )
        exec_catalog = ExecutionCatalog(
            dataset_id=dataset.id,
            internal_table_name=dataset.internal_table_name,  # type: ignore[arg-type]
            fields=tuple(
                ExecutionField(f.id, f.internal_name, f.effective_type, f.ordinal)
                for f in fields
            ),
            metrics=metrics_dict,  # type: ignore[arg-type]
        )
        return dataset, dataset_catalog, exec_catalog

    def _query_date_ranges(
        self, internal_table_name: str, fields: list[Any]
    ) -> dict[str, tuple[str | None, str | None]]:
        """查日期字段的 min/max，让模型知道数据覆盖范围。

        返回 {field_id: (min_date, max_date)}。查询失败时返回空 dict（不阻塞主流程）。
        """
        date_fields = [f for f in fields if f.effective_type == "date" and f.internal_name]
        if not date_fields or not internal_table_name:
            return {}
        result: dict[str, tuple[str | None, str | None]] = {}
        try:
            import sqlite3

            conn = sqlite3.connect(str(self._analytics_db))
            conn.row_factory = sqlite3.Row
            try:
                for f in date_fields:
                    row = conn.execute(
                        f'SELECT MIN("{f.internal_name}") AS mn, MAX("{f.internal_name}") AS mx FROM "{internal_table_name}"'
                    ).fetchone()
                    if row:
                        result[f.id] = (row["mn"], row["mx"])
            finally:
                conn.close()
        except Exception:
            pass  # 查询失败不影响主流程
        return result

    @staticmethod
    def _semantic_snapshot(
        catalog: DatasetCatalog, extra_catalogs: tuple[DatasetCatalog, ...] = ()
    ) -> str:
        payload: dict[str, Any] = {
            "fields": [
                {
                    "field_id": f.field_id,
                    "name": f.name,
                    "effective_type": f.effective_type,
                }
                for f in catalog.fields
            ],
        }
        if extra_catalogs:
            # DP-057：联合查询快照覆盖关联数据集字段（标注所属数据集）
            payload["fields"] += [
                {
                    "field_id": f.field_id,
                    "name": f.name,
                    "effective_type": f.effective_type,
                    "dataset_id": c.dataset_id,
                }
                for c in extra_catalogs
                for f in c.fields
            ]
        if catalog.metrics:
            payload["metrics"] = [
                {
                    "metric_id": m.metric_id,
                    "name": m.name,
                    # DP-073（Q4=A）：固化建立时刻的指标版本号
                    "revision": m.revision,
                }
                for m in catalog.metrics
            ]
        return json.dumps(payload, ensure_ascii=False)

    @staticmethod
    def _result_columns(result: Any) -> tuple[ColumnMeta, ...]:
        return tuple(
            ColumnMeta(
                name=c.name,
                data_type=c.data_type,
                semantic=getattr(c, "semantic", None),
                time_grain=getattr(c, "time_grain", None),
                source_field_id=getattr(c, "source_field_id", None),
            )
            for c in result.columns
        )

    @classmethod
    def _empty_result_dict(
        cls, result: Any, catalog: Any | None = None
    ) -> dict[str, Any]:
        """空结果：输出空表，不暴露聚合查询返回的 NULL 行。"""
        cols = cls._result_columns(result)
        col_names = [cls._translate_column_meta_name(c.name, catalog) for c in cols]
        return {
            "columns": [
                {
                    **c.to_dict(),
                    "name": col_names[i],
                }
                for i, c in enumerate(cols)
            ],
            "rows": [],
            "row_count": 0,
            "total_row_count": 0,
            "truncated": False,
            "empty": True,
            "result_hash": compute_result_hash(cols, (), 0, False),
            "elapsed_ms": result.elapsed_ms,
        }

    @classmethod
    def _patched_result_dict(
        cls,
        result: Any,
        total: int,
        truncated: bool,
        catalog: Any | None = None,
        *,
        compute_hash: bool = True,
    ) -> dict[str, Any]:
        """非空结果：覆盖 total/truncated；默认保留 v1 哈希兼容测试。"""
        data = result.to_dict()
        data["total_row_count"] = total
        data["truncated"] = truncated
        data["empty"] = total == 0
        if compute_hash:
            data["result_hash"] = compute_result_hash(
                cls._result_columns(result), result.rows, total, truncated
            )
        # 翻译列名
        col_names = [
            cls._translate_column_meta_name(c["name"], catalog)
            for c in data["columns"]
        ]
        for i, c in enumerate(data["columns"]):
            c["name"] = col_names[i]
        return data

    @staticmethod
    def _translate_column_meta_name(name: str, catalog: Any | None) -> str:
        """把 ColumnMeta.name（可能是 field_id alias）翻译成业务可读名。

        优先用 catalog（DatasetCatalog）的 field_id → name 映射；
        catalog 为 None 时直接返回原名（向后兼容测试）。
        """
        if catalog is None:
            return name
        # catalog.fields 是 CatalogField(field_id, name, inferred_type) 元组
        field_map = {f.field_id: f.name for f in catalog.fields}

        lower = name.lower()
        # 聚合列：sum_xxx / avg_xxx / min_xxx / max_xxx / count_distinct_xxx / count_xxx
        # 注意：count_distinct_ 必须排在 count_ 之前，否则会被截成 distinct_xxx 导致翻译失败
        agg_prefixes = ("sum_", "avg_", "min_", "max_", "count_distinct_", "count_")
        for prefix in agg_prefixes:
            if lower.startswith(prefix):
                fid = name[len(prefix):]
                src = field_map.get(fid)
                if src is None:
                    return name
                agg_cn = {"sum_": "合计", "avg_": "平均", "min_": "最小", "max_": "最大", "count_distinct_": "去重数量", "count_": "数量"}[prefix]
                return f"{src}{agg_cn}"

        # 维度列：name 就是 field_id
        src = field_map.get(name)
        if src is not None:
            return src
        # DP-057：联合查询 rows 列的冲突别名 "<dataset_id>.<field_id>" → 按后缀翻译
        if "." in name:
            src = field_map.get(name.rsplit(".", 1)[-1])
            if src is not None:
                return src
        return name

    @staticmethod
    def _translate_column_name(
        name: str, source_field_id: str | None, catalog: Any
    ) -> str:
        """把 OutputColumn.name（field_id alias）翻译成业务可读名。

        - 维度列：name == source_field_id → 直接查 catalog.fields[field_id].source_name
        - 聚合列：name 是 "sum_xxx" / "avg_xxx" / "count_xxx" → 提取 field_id 查 source_name，加聚合后缀
        - 明细列（rows kind）：同维度列
        - 找不到映射：返回原名（保守）
        """
        if source_field_id is None:
            return name

        # 先尝试直接查
        field_map = {f.field_id: f.source_name for f in catalog.fields}
        src = field_map.get(source_field_id)
        if src is None:
            return name

        # 判断是聚合还是维度
        lower = name.lower()
        if lower.startswith("sum_"):
            return f"{src}合计"
        if lower.startswith("avg_"):
            return f"{src}平均"
        if lower.startswith("min_"):
            return f"{src}最小"
        if lower.startswith("max_"):
            return f"{src}最大"
        if lower.startswith("count_"):
            return f"{src}数量"
        # 维度列或明细列 → 直接用 source_name
        return src

    def _normalize_result(
        self,
        intent: Any,
        result: Any,
        catalog: Any | None = None,
        plan: Any | None = None,
    ) -> tuple[RunState, int, int, bool, dict[str, Any]]:
        """把工作进程结果规范化为终态口径。

        - count_sql（result.total_row_count）对聚合查询返回的是「过滤后原始
          行数」而非结果集行数；聚合非空时 total 应取结果集行数 len(rows)。
        - 聚合空集的 data_sql 恒返回 1 行 NULL（无 GROUP BY 的聚合总返回一行），
          业务上应判为 EMPTY 并输出空结果，不能让 NULL 行进入产物。
        - 明细查询维持原语义：row_count==0 → EMPTY，total 取 count_sql。
        - 可选 catalog：提供后把 field_id alias 列名翻译成业务 source_name。
        """
        measure_kind = getattr(intent.measure, "kind", None)
        is_aggregate = measure_kind in {"field", "metric"}
        raw_total = int(result.total_row_count or 0)
        rows = int(result.row_count or 0)
        user_limit = getattr(intent, "limit", None)
        has_joins = bool(getattr(plan, "joins", ()))

        if (is_aggregate and raw_total == 0) or rows == 0:
            data = self._empty_result_dict(result, catalog)
            metadata = build_row_count_contract(
                measure_kind=measure_kind,
                has_joins=has_joins,
                raw_total=raw_total,
                row_count=0,
                truncated=False,
                user_limit=user_limit,
            )
            data.update(metadata.to_dict())
            data["user_limit"] = user_limit
            data["hash_version"] = 2
            data["result_hash"] = compute_result_hash_v2(
                data["columns"], (), 0, False, data
            )
            return RunState.EMPTY, 0, 0, False, data

        eff_total = rows if is_aggregate else raw_total
        eff_truncated = bool(result.truncated)
        data = self._patched_result_dict(
            result, eff_total, eff_truncated, catalog, compute_hash=False
        )
        metadata = build_row_count_contract(
            measure_kind=measure_kind,
            has_joins=has_joins,
            raw_total=raw_total,
            row_count=rows,
            truncated=eff_truncated,
            user_limit=user_limit,
        )
        data.update(metadata.to_dict())
        # 标注用户指定的 limit，区分"用户 Top N 截断"与"系统 500 行截断"
        if user_limit is not None:
            data["user_limit"] = user_limit
        else:
            data["user_limit"] = None
        data["hash_version"] = 2
        data["result_hash"] = compute_result_hash_v2(
            data["columns"], data["rows"], eff_total, eff_truncated, data
        )
        return (
            RunState.SUCCEEDED,
            rows,
            eff_total,
            eff_truncated,
            data,
        )

    def _write_table_artifact(self, run_id: str, result_dict: dict[str, Any]) -> None:
        # MVP 无独立结果表：把完整结果（含 rows）序列化存入 artifact.schema_json，
        # 保证重启后 GET /result 仍可返回。result_hash 单独列存以支持同源校验。
        schema_json = json.dumps(result_dict, ensure_ascii=False)
        with connect_metadata(self._metadata_db) as conn:
            with transaction(conn):
                RunRepository(conn).create_result_artifact(
                    run_id=run_id,
                    kind="table",
                    relative_path="table://result",
                    result_hash=result_dict["result_hash"],
                    row_count=result_dict["row_count"],
                    total_row_count=result_dict["total_row_count"],
                    truncated=result_dict["truncated"],
                    schema_json=schema_json,
                )

    def _maybe_chart(
        self,
        *,
        run_id: str,
        result_dict: dict[str, Any],
        eff_row_count: int,
        eff_total: int,
        eff_truncated: bool,
    ) -> None:
        """在 SUCCEEDED 之后尝试生成图表。任何失败都降级，不影响主流程。"""
        from datapilot.domain.results.result_view import ColumnMeta, ResultView

        cols = tuple(
            ColumnMeta(
                name=c["name"],
                data_type=c["data_type"],
                semantic=c.get("semantic"),
                time_grain=c.get("time_grain"),
                source_field_id=c.get("source_field_id"),
            )
            for c in result_dict["columns"]
        )
        rv = ResultView(
            columns=cols,
            rows=tuple(tuple(r) for r in result_dict["rows"]),
            row_count=eff_row_count,
            total_row_count=eff_total,
            truncated=eff_truncated,
            empty=False,
            result_hash=result_dict["result_hash"],
            elapsed_ms=result_dict.get("elapsed_ms", 0),
        )

        chart_service = ChartService(
            workspace_root=self._settings.workspace_root
        )
        kind_or_none, reason_or_none = chart_service.generate_chart(
            run_id=run_id,
            result_view=rv,
        )

        with connect_metadata(self._metadata_db) as conn:
            repo = RunRepository(conn)
            with transaction(conn):
                if kind_or_none is not None:
                    # 成功路径
                    repo.create_result_artifact(
                        run_id=run_id,
                        kind=kind_or_none,
                        relative_path=f"exports/{run_id}/chart.png",
                        result_hash=result_dict["result_hash"],
                        row_count=eff_row_count,
                        total_row_count=eff_total,
                        truncated=eff_truncated,
                        schema_json=reason_or_none,  # 这里 reason_or_none 实际是 metadata JSON
                    )
                    repo.append_event(
                        run_id=run_id,
                        sequence=repo.next_event_sequence(run_id),
                        event_type="chart.generated",
                        from_state=None,
                        to_state=None,
                        message_code=None,
                        payload={
                            "chart_type": "auto",
                            "result_hash": result_dict["result_hash"],
                        },
                    )
                else:
                    # 降级路径
                    reason = reason_or_none or "unknown"
                    event_type = (
                        "chart.skipped" if reason == "skipped" else "CHART_RENDER_FAILED"
                    )
                    repo.append_event(
                        run_id=run_id,
                        sequence=repo.next_event_sequence(run_id),
                        event_type=event_type,
                        from_state=None,
                        to_state=None,
                        message_code=None,
                        payload={"reason": reason},
                    )

    def _record_chart_failure(self, run_id: str, reason: str) -> None:
        """图表异常也必须留下终态事件，避免前端无限等待“生成中”。"""
        try:
            with connect_metadata(self._metadata_db) as conn:
                repo = RunRepository(conn)
                with transaction(conn):
                    repo.append_event(
                        run_id=run_id,
                        sequence=repo.next_event_sequence(run_id),
                        event_type="CHART_RENDER_FAILED",
                        from_state=None,
                        to_state=None,
                        message_code=None,
                        payload={"reason": "render_exception"},
                    )
        except Exception:  # noqa: BLE001 - 不能因记录失败影响查询结果
            logger.warning("chart_failure_event_write_failed", extra={"run_id": run_id})

    # ------------------------------------------------------------------
    # 失败兜底（脱敏）
    # ------------------------------------------------------------------

    def _fail(self, run_id: str, exc: Exception, started: float | None = None) -> None:
        code, message = _classify_failure(exc)
        with connect_metadata(self._metadata_db) as conn:
            run = RunRepository(conn).get_run(run_id)
        if run is None:
            logger.error("失败兜底时运行不存在: %s (%s)", run_id, code)
            return
        current = RunState(run["state"])
        if current.is_terminal():
            # 已是终态（如 TIMED_OUT），不覆盖
            logger.info("运行 %s 已终态 %s，跳过失败兜底", run_id, current.value)
            return
        fields = {
            "error_code": code,
            "error_detail": message,
            "completed_at": utc_now_iso(),
        }
        if started is not None:
            fields["duration_ms"] = int((time.monotonic() - started) * 1000)
        try:
            self._run_service.transition(
                run_id,
                RunState.FAILED,
                event_type="run.failed",
                message_code=code,
                fields=fields,
            )
        except InvalidTransition:
            logger.warning("运行 %s 失败兜底状态迁移被拒: %s", run_id, code)
        # 原始异常只入本地日志，不入库不返回（脱敏）
        logger.exception("运行 %s 失败 [%s]: %s", run_id, code, type(exc).__name__)
