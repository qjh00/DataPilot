"""百炼 OpenAI 兼容适配器：不传工具、严格 JSON Schema + 服务端双重校验。"""

from __future__ import annotations

import json
import logging
import time
import uuid
from datetime import date
from typing import Any

import openai
from pydantic import ValidationError

from datapilot.config import Settings
from datapilot.domain.catalog import DatasetCatalog
from datapilot.domain.schemas import (
    ModelOutput,
    SemanticValidationError,
    resolve_output_refs,
    validate_against_catalog,
)
from datapilot.services.prompt_registry import PromptRegistry

from .errors import (
    ModelConfigurationError,
    ModelInvalidOutputError,
    ModelUnavailableError,
)
from .gateway import ModelResult


def _auxiliary_error_kind(exc: Exception) -> str:
    """按 SDK 异常类型分类，不读取可能含敏感信息的响应正文。"""
    if isinstance(exc, openai.APITimeoutError):
        return "timeout"
    if isinstance(exc, openai.APIConnectionError):
        return "connection"
    if isinstance(exc, openai.RateLimitError):
        return "rate_limit"
    if isinstance(exc, openai.AuthenticationError):
        return "authentication"
    return "provider"


DEFAULT_BASE_URLS = {
    "dashscope": "https://dashscope.aliyuncs.com/compatible-mode/v1",
    "deepseek": "https://api.deepseek.com",
}

_LOGGER = logging.getLogger("datapilot.model")


class OpenAICompatibleGateway:
    """通过 OpenAI 兼容接口调用模型；注入 client 可在测试中替换。"""

    def __init__(
        self,
        settings: Settings,
        prompt_registry: PromptRegistry,
        api_key: str,
        model_id: str,
        client: Any | None = None,
    ) -> None:
        if not api_key or not api_key.strip():
            raise ModelConfigurationError("缺少模型 API Key")
        if not model_id or not model_id.strip():
            raise ModelConfigurationError("缺少模型 ID")
        self._settings = settings
        self._registry = prompt_registry
        self._api_key = api_key
        self._model_id = model_id
        self._client = client or self._build_client()

    def _build_client(self) -> Any:
        base_url = self._settings.model_base_url or DEFAULT_BASE_URLS.get(
            self._settings.model_provider
        )
        if not base_url:
            raise ModelConfigurationError(
                f"未知模型供应商: {self._settings.model_provider!r}"
            )
        return openai.OpenAI(
            api_key=self._api_key,
            base_url=base_url,
            timeout=float(self._settings.model_timeout_seconds),
            max_retries=0,
        )

    def analyze(
        self,
        question: str,
        catalog: DatasetCatalog,
        context: str = "",
        repair_feedback: str = "",
        relations: str = "",
        extra_catalogs: tuple = (),
        disable_thinking: bool = False,
    ) -> ModelResult:
        entry = self._registry.get_active("intent.parse_intent")
        system_text = self._registry.render_safety_rules()
        user_text = self._registry.render(
            "intent.parse_intent",
            {
                "question": question,
                "dataset_catalog_json": self._catalog_json(catalog, extra_catalogs),
                "context_json": context or "{}",
                "safety_rules": system_text,
                "current_date": date.today().isoformat(),
                "repair_feedback": repair_feedback,
                # DP-054：关联清单（v9）；无关联时固定占位，保持单数据集行为不变
                "relations": relations or "（无）",
            },
        )
        messages = [
            {"role": "system", "content": system_text},
            {"role": "user", "content": user_text},
        ]
        # response_format 选择：百炼 DashScope 的 OpenAI 兼容端点不认 discriminator、
        # anyOf 等高级 JSON Schema 关键字，会返回 400 Invalid request parameters；
        # 降级为 json_object。其他 provider（如 DeepSeek）保留 strict json_schema。
        response_format = self._choose_response_format()

        model_call_id = uuid.uuid4().hex
        start = time.perf_counter()
        try:
            create_kwargs: dict[str, Any] = {}
            if disable_thinking:
                # 只用于经确定性准入的意图首次调用；explain/retry 不传此参数。
                create_kwargs["extra_body"] = {"enable_thinking": False}
            response = self._client.chat.completions.create(
                model=self._model_id,
                messages=messages,
                temperature=0,
                max_tokens=self._settings.model_max_output_tokens,
                response_format=response_format,
                **create_kwargs,
            )
        except openai.AuthenticationError as exc:
            raise ModelConfigurationError("模型鉴权失败") from exc
        except (
            openai.APITimeoutError,
            openai.APIConnectionError,
            openai.RateLimitError,
            openai.APIStatusError,
            openai.APIError,
        ) as exc:
            raise ModelUnavailableError(
                f"模型服务不可用: {type(exc).__name__}"
            ) from exc
        except Exception as exc:  # noqa: BLE001 - 兜底，避免原始异常泄漏
            raise ModelUnavailableError(
                f"模型调用失败: {type(exc).__name__}"
            ) from exc
        duration_ms = int((time.perf_counter() - start) * 1000)

        content = self._extract_content(response)
        try:
            output = ModelOutput.model_validate_json(content)
            # DP-092（P4）：字段引用名称→field_id 确定性解析——模型填字段名，
            # 程序翻译成 UUID，消灭抄写随机串选错条目；解析失败按语义错误走修复重试
            output = resolve_output_refs(output, catalog, tuple(extra_catalogs or ()))
            # DP-057：联合查询校验用范围并集目录（field_id 全局唯一），
            # dataset_id 仍校验主数据集；单数据集行为不变
            if extra_catalogs:
                merged = DatasetCatalog(
                    dataset_id=catalog.dataset_id,
                    fields=tuple(
                        f
                        for c in (catalog, *extra_catalogs)
                        for f in c.fields
                    ),
                    metrics=catalog.metrics or (),
                )
                validate_against_catalog(output, merged)
            else:
                validate_against_catalog(output, catalog)
        except (ValidationError, SemanticValidationError, ValueError) as exc:
            _LOGGER.warning(
                "model_output_invalid",
                extra={
                    "event": "model_output_invalid",
                    "model_call_id": model_call_id,
                },
            )
            # DP-039：错误分类细化——语义错误带脱敏 detail（供修复反馈），
            # message 保持脱敏（只含异常类型名，不吞原始输出、不泄 detail）
            is_semantic = isinstance(exc, SemanticValidationError)
            raise ModelInvalidOutputError(
                f"模型输出校验失败: {type(exc).__name__}",
                kind="semantic" if is_semantic else "format",
                detail=str(exc) if is_semantic else "",
            ) from exc

        usage = self._extract_usage(response)
        _LOGGER.info(
            "model_call_ok",
            extra={
                "event": "model_call_ok",
                "model_call_id": model_call_id,
            },
        )
        return ModelResult(
            output=output,
            model_id=self._model_id,
            prompt_id=entry.prompt_id,
            prompt_version=entry.version,
            prompt_sha256=entry.sha256,
            duration_ms=duration_ms,
            usage=usage,
            raw_text=content,
        )

    def explain(
        self,
        user_question: str,
        result_summary: dict[str, Any],
        *,
        timeout_seconds: int = 90,
    ) -> ModelResult:
        """调用解释提示词：受限结果摘要 → ExplanationResult。

        解释失败（超时、JSON 无效）由 ExplanationService 降级处理；这里
        只负责按 registry 加载 explain.v1、渲染 context、发送给模型。
        """
        import json as _json

        from datapilot.domain.evidence.explanation import ExplanationResult

        entry = self._registry.get_active("explanation.explain")
        system_text = self._registry.render_safety_rules()
        user_text = self._registry.render(
            "explanation.explain",
            {
                "user_question": user_question,
                "result_summary_json": _json.dumps(
                    result_summary, ensure_ascii=False
                ),
                "safety_rules": system_text,
            },
        )
        messages = [
            {"role": "system", "content": system_text},
            {"role": "user", "content": user_text},
        ]

        model_call_id = uuid.uuid4().hex
        start = time.perf_counter()
        try:
            response = self._client.chat.completions.create(
                model=self._model_id,
                messages=messages,
                temperature=0,
                max_tokens=min(
                    self._settings.model_max_output_tokens, 800
                ),
                response_format=self._choose_explain_format(),
                timeout=float(timeout_seconds),
            )
        except Exception as exc:  # noqa: BLE001 - 解释失败由上层降级
            raise ModelUnavailableError(
                f"解释模型调用失败: {type(exc).__name__}",
                kind=_auxiliary_error_kind(exc),
            ) from exc
        duration_ms = int((time.perf_counter() - start) * 1000)

        content = self._extract_content(response)
        try:
            ExplanationResult.model_validate_json(content)
            # 解释不走意图解析链路：output=None
            # （DEC-20261210-87 修复既有缺陷：空结果体 ModelOutput 必抛校验错，
            #   导致解释永远降级；消费方只用 raw_text + 提示词三元组）
            output = None
        except Exception as exc:  # noqa: BLE001
            _LOGGER.warning(
                "explanation_output_invalid",
                extra={
                    "event": "explanation_output_invalid",
                    "model_call_id": model_call_id,
                },
            )
            raise ModelInvalidOutputError(
                f"解释模型输出校验失败: {type(exc).__name__}"
            ) from exc

        usage = self._extract_usage(response)
        return ModelResult(
            output=output,
            model_id=self._model_id,
            prompt_id=entry.prompt_id,
            prompt_version=entry.version,
            prompt_sha256=entry.sha256,
            duration_ms=duration_ms,
            usage=usage,
            raw_text=content,
        )

    def summarize_report(
        self, report_summary_json: str, *, timeout_seconds: int = 90
    ) -> ModelResult:
        """调用报告解读提示词：受限数值摘要 → ReportSummary。

        FR-068（DP-108）：解读失败（超时、JSON 无效）由 ReportSummaryService
        降级处理；这里只按 registry 加载 report.summarize v1、渲染、发送给模型。
        提示词三元组（id/version/sha256）随 ModelResult 返回供留痕（BR-121）。
        """
        from datapilot.domain.reports.report_summary import ReportSummary

        entry = self._registry.get_active("report.summarize")
        system_text = self._registry.render_safety_rules()
        user_text = self._registry.render(
            "report.summarize",
            {
                "report_summary_json": report_summary_json,
                "safety_rules": system_text,
            },
        )
        messages = [
            {"role": "system", "content": system_text},
            {"role": "user", "content": user_text},
        ]

        model_call_id = uuid.uuid4().hex
        start = time.perf_counter()
        try:
            response = self._client.chat.completions.create(
                model=self._model_id,
                messages=messages,
                temperature=0,
                max_tokens=min(self._settings.model_max_output_tokens, 800),
                response_format=self._choose_report_format(),
                timeout=float(timeout_seconds),
            )
        except Exception as exc:  # noqa: BLE001 - 解读失败由上层降级
            raise ModelUnavailableError(
                f"报告解读模型调用失败: {type(exc).__name__}",
                kind=_auxiliary_error_kind(exc),
            ) from exc
        duration_ms = int((time.perf_counter() - start) * 1000)

        content = self._extract_content(response)
        try:
            ReportSummary.model_validate_json(content)
            output = None  # 报告解读走 raw_text（同 explain，DEC-20261210-87）
        except Exception as exc:  # noqa: BLE001
            _LOGGER.warning(
                "report_summary_output_invalid",
                extra={
                    "event": "report_summary_output_invalid",
                    "model_call_id": model_call_id,
                },
            )
            raise ModelInvalidOutputError(
                f"报告解读模型输出校验失败: {type(exc).__name__}"
            ) from exc

        usage = self._extract_usage(response)
        return ModelResult(
            output=output,
            model_id=self._model_id,
            prompt_id=entry.prompt_id,
            prompt_version=entry.version,
            prompt_sha256=entry.sha256,
            duration_ms=duration_ms,
            usage=usage,
            raw_text=content,
        )

    def _choose_report_format(self) -> dict[str, Any]:
        """报告解读响应格式：同 explain，provider 区分 json_object vs json_schema。"""
        if self._settings.model_provider == "dashscope":
            return {"type": "json_object"}
        return {
            "type": "json_schema",
            "json_schema": {
                "name": "report_summary",
                "strict": True,
                "schema": {
                    "type": "object",
                    "properties": {
                        "schema_version": {"type": "string"},
                        "sections": {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "properties": {
                                    "slot_id": {"type": "string"},
                                    "text": {"type": "string"},
                                },
                                "required": ["slot_id", "text"],
                            },
                        },
                    },
                    "required": ["sections"],
                },
            },
        }

    def _choose_explain_format(self) -> dict[str, Any]:
        """解释响应格式：同 analyze，provider 区分 json_object vs json_schema。"""
        if self._settings.model_provider == "dashscope":
            return {"type": "json_object"}
        return {
            "type": "json_schema",
            "json_schema": {
                "name": "explanation_result",
                "strict": True,
                "schema": {
                    "type": "object",
                    "properties": {
                        "summary": {"type": "string"},
                        "observations": {
                            "type": "array",
                            "items": {"type": "string"},
                        },
                        "numeric_citations": {
                            "type": "array",
                            "items": {"type": "object"},
                        },
                    },
                    "required": ["summary", "observations"],
                },
            },
        }

    @staticmethod
    def _catalog_json(catalog: DatasetCatalog, extra_catalogs: tuple = ()) -> str:
        def _field_entry(f, ds_id: str | None = None) -> dict:
            entry: dict = {
                "field_id": f.field_id,
                "name": f.name,
                "type": f.effective_type,
                **(
                    {"date_min": f.date_min, "date_max": f.date_max}
                    if f.date_min and f.date_max
                    else {}
                ),
            }
            if ds_id is not None:
                entry["dataset_id"] = ds_id
            return entry

        payload = {
            "dataset_id": catalog.dataset_id,
            "fields": [_field_entry(f) for f in catalog.fields],
            "metrics": [
                {"metric_id": m.metric_id, "name": m.name}
                for m in catalog.metrics
            ],
        }
        if extra_catalogs:
            # DP-057 联合查询：合并关联数据集字段，每条标注所属 dataset_id
            payload["fields"] = [
                _field_entry(f, catalog.dataset_id) for f in catalog.fields
            ] + [
                _field_entry(f, c.dataset_id)
                for c in extra_catalogs
                for f in c.fields
            ]
        return json.dumps(payload, ensure_ascii=False)

    @staticmethod
    def _extract_content(response: Any) -> str:
        try:
            content = response.choices[0].message.content
        except (AttributeError, IndexError, TypeError) as exc:
            raise ModelInvalidOutputError("模型响应缺少 content") from exc
        if not isinstance(content, str) or not content.strip():
            raise ModelInvalidOutputError("模型响应 content 为空")
        return content

    @staticmethod
    def _extract_usage(response: Any) -> dict[str, int | None]:
        usage = getattr(response, "usage", None)
        details = getattr(usage, "prompt_tokens_details", None)
        cached = getattr(details, "cached_tokens", None)
        return {
            "prompt_tokens": int(getattr(usage, "prompt_tokens", 0) or 0),
            "completion_tokens": int(getattr(usage, "completion_tokens", 0) or 0),
            "total_tokens": int(getattr(usage, "total_tokens", 0) or 0),
            # None 表示服务商未返回缓存明细，不能伪造成“缓存命中 0”。
            "cached_tokens": int(cached) if cached is not None else None,
        }

    def _choose_response_format(self) -> dict[str, Any]:
        """按 provider 选择 response_format。

        百炼 DashScope OpenAI 兼容端点（compatible-mode）不认 discriminator、anyOf、
        $ref 等高级 JSON Schema 关键字，会返回 400 Invalid request parameters，
        因此降级为 json_object。其他 provider 保留 strict json_schema 以获得更强约束。
        """
        if self._settings.model_provider == "dashscope":
            return {"type": "json_object"}
        return {
            "type": "json_schema",
            "json_schema": {
                "name": "model_output",
                "strict": True,
                "schema": ModelOutput.model_json_schema(),
            },
        }
