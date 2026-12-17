"""阶段九：AI 效果评估 - 真实模型意图解析实验（v2，直接调用）。

不经过 OpenAICompatibleGateway 的 analyze（避免干扰），而是：
1. 复用 prompt registry 渲染 prompt
2. 直接用 OpenAI client 调 DashScope
3. 手动 ModelOutput.model_validate_json + validate_against_catalog
4. 对比 expected，记录完整元数据
"""
from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import os
import sys
import time
import uuid
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from datapilot.config import Settings
from datapilot.domain.catalog import CatalogField, CatalogMetric, DatasetCatalog
from datapilot.domain.schemas import (
    AnalysisIntent,
    ClarificationRequest,
    ModelOutput,
    RefusalRequest,
    SemanticValidationError,
    validate_against_catalog,
)
from datapilot.domain.schemas.field_reference import resolve_output_refs
from datapilot.services.prompt_registry import PromptRegistry
from pydantic import ValidationError
from openai import OpenAI


GOLDEN_DIR = ROOT / "tests" / "golden"
PROMPTS_DIR = ROOT / "prompts"
OUTPUT_DIR = ROOT / "evals" / "reports"

# 异常/超时请求可能没有 usage：按历史单题最高 total 向上取整预占。
UNKNOWN_USAGE_RESERVE_TOKENS = 12_500


class BudgetLedger:
    """跨进程续跑的调用次数/Token 账本；只限制继续调度，不保证中断在途请求。"""

    def __init__(self, path: Path, *, max_calls: int, max_tokens: int) -> None:
        if max_calls <= 0 or max_tokens <= 0:
            raise ValueError("max_calls and max_tokens must be positive")
        self.path = Path(path)
        self.max_calls = max_calls
        self.max_tokens = max_tokens
        self.used_calls = 0
        self.used_tokens = 0
        self.known_usage_tokens = 0
        self.unknown_usage_calls = 0
        self.calls: list[dict[str, Any]] = []
        self.pending: dict[str, Any] | None = None
        self.pause_reason: str | None = None
        self.started_at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if self.path.exists():
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if data.get("max_calls") != max_calls or data.get("max_tokens") != max_tokens:
                raise ValueError("existing budget caps differ; use a new ledger for a new approval")
            self.used_calls = int(data.get("used_calls") or 0)
            self.used_tokens = int(
                data.get("used_tokens_conservative", data.get("used_tokens")) or 0
            )
            self.known_usage_tokens = int(data.get("known_usage_tokens") or 0)
            self.unknown_usage_calls = int(data.get("unknown_usage_calls") or 0)
            self.calls = list(data.get("calls") or [])
            self.pause_reason = data.get("pause_reason")
            self.started_at = data.get("started_at") or self.started_at
            # 上次进程在请求途中退出：预占不退还，标记为 usage 未知。
            for call in self.calls:
                if call.get("status") == "pending":
                    call["status"] = "interrupted_unknown_usage"
                    self.unknown_usage_calls += 1
            self.pending = None
        self._save()

    @property
    def cap_reason(self) -> str | None:
        if self.used_calls >= self.max_calls:
            return "call_cap"
        if self.used_tokens >= self.max_tokens:
            return "token_cap"
        return None

    @property
    def stop_reason(self) -> str | None:
        return self.pause_reason or self.cap_reason

    def can_call(self) -> bool:
        return self.stop_reason is None

    def pause(self, reason: str) -> None:
        self.pause_reason = reason
        self._save()

    def reserve(self, case_id: str) -> None:
        if not self.can_call() or self.pending is not None:
            raise RuntimeError(f"budget cannot reserve another call: {self.stop_reason}")
        reserved = {
            "seq": len(self.calls) + 1,
            "case_id": case_id,
            "reserved_tokens": UNKNOWN_USAGE_RESERVE_TOKENS,
            "reserved_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "status": "pending",
        }
        self.calls.append(reserved)
        self.pending = reserved
        self.used_calls += 1
        self.used_tokens += UNKNOWN_USAGE_RESERVE_TOKENS
        self._save()

    def settle(self, total_tokens: int | None, *, known_usage: bool) -> None:
        if self.pending is None:
            raise RuntimeError("no pending budget reservation")
        call = self.pending
        reserve = int(call["reserved_tokens"])
        if known_usage and total_tokens is not None:
            actual = max(0, int(total_tokens))
            self.used_tokens += actual - reserve
            self.known_usage_tokens += actual
            call.update(status="known_usage", total_tokens=actual)
        else:
            self.unknown_usage_calls += 1
            call["status"] = "unknown_usage_reserved"
        call["settled_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        self.pending = None
        self._save()

    def snapshot(self) -> dict[str, Any]:
        return {
            "max_calls": self.max_calls,
            "max_tokens": self.max_tokens,
            "used_calls": self.used_calls,
            "used_tokens_conservative": self.used_tokens,
            "known_usage_tokens": self.known_usage_tokens,
            "unknown_usage_calls": self.unknown_usage_calls,
            "stop_reason": self.stop_reason,
            "started_at": self.started_at,
            "ledger_path": self.path.name,
        }

    def _save(self) -> None:
        payload = {**self.snapshot(), "calls": self.calls}
        tmp = self.path.with_suffix(self.path.suffix + ".tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(self.path)


class CaseCheckpoint:
    """每题 JSONL 立即落盘；同 phase/case 防重复，支持崩溃后跳过已完成题。"""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.records: list[dict[str, Any]] = []
        self._keys: set[tuple[str, str]] = set()
        if self.path.exists():
            for line_no, line in enumerate(self.path.read_text(encoding="utf-8").splitlines(), 1):
                if not line.strip():
                    continue
                record = json.loads(line)
                self._register(record, source_line=line_no)

    @staticmethod
    def _phase(record: dict[str, Any]) -> str:
        return str(record.get("phase") or "initial")

    def _register(self, record: dict[str, Any], *, source_line: int | None = None) -> None:
        key = (self._phase(record), str(record["case_id"]))
        if key in self._keys:
            location = f" line {source_line}" if source_line else ""
            raise ValueError(f"duplicate checkpoint phase/case{location}: {key}")
        self._keys.add(key)
        self.records.append(record)

    def append(self, record: dict[str, Any]) -> None:
        normalized = {**record, "phase": self._phase(record)}
        self._register(normalized)
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(normalized, ensure_ascii=False) + "\n")
            fh.flush()
            os.fsync(fh.fileno())

    def completed_case_ids(self, phase: str = "initial") -> set[str]:
        return {
            str(r["case_id"])
            for r in self.records
            if self._phase(r) == phase
        }


def classify_model_exception(exc: Exception) -> str:
    """只依据异常类型/HTTP 状态分类，不读取或保存供应商响应正文。"""
    status = getattr(exc, "status_code", None)
    if status is None:
        response = getattr(exc, "response", None)
        status = getattr(response, "status_code", None)
    if status in (401, 403):
        return "auth_or_config"
    if status == 429:
        return "rate_limit"
    name = type(exc).__name__.lower()
    if "timeout" in name or "timedout" in name:
        return "timeout"
    if "connection" in name or "network" in name:
        return "connection"
    if status == 429 or "ratelimit" in name:
        return "rate_limit"
    if status is not None and int(status) >= 500:
        return "provider_5xx"
    return "model_request_error"


def _catalog_from_case(case: dict) -> DatasetCatalog:
    cat = case["catalog"]
    return DatasetCatalog(
        dataset_id=cat["dataset_id"],
        fields=tuple(
            CatalogField(
                f["field_id"], f["name"], f["type"], f.get("date_min"), f.get("date_max")
            )
            for f in cat["fields"]
        ),
        # DP-037：用例可携带指标目录（metric measure 评估需要）
        metrics=tuple(
            CatalogMetric(m["metric_id"], m["name"])
            for m in cat.get("metrics", [])
        ),
    )


def _build_client(settings: Settings, batch: bool = False) -> OpenAI:
    provider = settings.model_provider
    base_url = settings.model_base_url or {
        "dashscope": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "deepseek": "https://api.deepseek.com",
    }.get(provider, "")
    if batch and provider == "dashscope":
        # DP-058：Batch Chat 端点（同步调用形态，官网限时 5 折）
        base_url = "https://batch.dashscope.aliyuncs.com/compatible-mode/v1"
    key_env = "DASHSCOPE_API_KEY" if provider == "dashscope" else "DEEPSEEK_API_KEY"
    api_key = os.environ.get(key_env, "")
    if not api_key:
        raise RuntimeError(f"缺少 {key_env} 环境变量")
    return OpenAI(
        api_key=api_key,
        base_url=base_url,
        timeout=float(settings.model_timeout_seconds),
        max_retries=0,
    )


def _catalog_json_for_case(case: dict, catalog: DatasetCatalog) -> str:
    """渲染 {{dataset_catalog_json}}。

    DP-058：跨数据集用例带 relations_catalogs 时按网关同款口径合并
    （每条字段标注 dataset_id）；单数据集保持既有格式逐字节不变。
    """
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
    extra = case.get("relations_catalogs") or []
    if extra:
        extra_cats = [_catalog_from_case({"catalog": c}) for c in extra]
        payload["fields"] = [
            _field_entry(f, catalog.dataset_id) for f in catalog.fields
        ] + [
            _field_entry(f, c.dataset_id)
            for c in extra_cats
            for f in c.fields
        ]
    return json.dumps(payload, ensure_ascii=False)


def _expected_from_case(case: dict) -> dict:
    """把 case['expected'] 规范化成统一结构。"""
    exp = case["expected"]
    return {
        "outcome": exp["outcome"],
        "reason_code": exp.get("reason_code"),
        # analysis 级别的细粒度检查
        "measure_kind": exp.get("measure_kind"),
        "field_id": exp.get("field_id"),
        "aggregation": exp.get("aggregation"),
        # DP-037：metric measure 断言键（kind=metric 时比对 metric_id）
        "metric_id": exp.get("metric_id"),
        "dimensions": exp.get("dimensions"),
        # DP-092（评分器假阴性修复）：显式 has_filters 键优先（T 系列用例口径），
        # 无键时才按 filters 列表推导；此前忽略显式键导致 T-004 期望被反向推导
        "has_filters": (
            exp.get("has_filters")
            if exp.get("has_filters") is not None
            else (len(exp.get("filters", [])) > 0 if exp["outcome"] == "analysis" else None)
        ),
        "time_range": exp.get("time_range"),
        # DP-058：跨数据集断言键（黄金用例扩充）
        # outcome_any：合法结果集合（v9 允许 clarification/refusal 双出口的场景）
        "outcome_any": exp.get("outcome_any"),
        # dataset_refs_min：actual.dataset_refs 必须包含的最小集合（超集即通过）
        "dataset_refs_min": exp.get("dataset_refs_min"),
        # relation_refs：精确集合比对（引用的关联声明）
        "relation_refs": exp.get("relation_refs"),
    }


def _eval(actual: ModelOutput, expected: dict) -> dict:
    outcome_match = actual.outcome == expected["outcome"]
    if expected.get("outcome_any"):
        outcome_match = actual.outcome in expected["outcome_any"]
    result = {
        "outcome_match": outcome_match,
        "field_checks": {},
        "raw_expected_outcome": expected["outcome"],
        "raw_actual_outcome": actual.outcome,
    }

    if actual.outcome == expected["outcome"] == "analysis" and actual.analysis is not None:
        a = actual.analysis
        fk = result["field_checks"]
        if expected["measure_kind"] is not None:
            fk["measure_kind"] = a.measure.kind == expected["measure_kind"]
        if expected["field_id"] is not None:
            # RowsMeasure 无 field_id/aggregation：安全取值，缺失计不匹配（不崩溃）
            fk["field_id"] = getattr(a.measure, "field_id", None) == expected["field_id"]
        if expected["aggregation"] is not None:
            fk["aggregation"] = getattr(a.measure, "aggregation", None) == expected["aggregation"]
        if expected.get("metric_id") is not None:
            fk["metric_id"] = getattr(a.measure, "metric_id", None) == expected["metric_id"]
        if expected["dimensions"] is not None:
            # 归一为 field_id 字符串列表再比对，兼容 ["f1"] 与 [{"field_id":"f1"}] 两种期望格式
            actual_dims = [getattr(d, "field_id", d) for d in a.dimensions]
            expected_dims = [
                e["field_id"] if isinstance(e, dict) else e
                for e in expected["dimensions"]
            ]
            fk["dimensions"] = actual_dims == expected_dims
        if expected["has_filters"] is not None:
            fk["has_filters"] = (len(a.filters) > 0) == expected["has_filters"]
        if expected.get("time_range") is not None:
            # time_range 可选细粒度断言：期望给了才查，只查给出的键
            exp_tr = expected["time_range"]
            if a.time_range is None:
                fk["time_range"] = False
            else:
                actual_tr = a.time_range.model_dump()
                fk["time_range"] = all(
                    actual_tr.get(k) == v for k, v in exp_tr.items()
                )
        if expected["reason_code"] is not None:
            # analysis 不需要 reason_code，但如果 case 里有属于误标，忽略
            pass
        # DP-058：跨数据集引用断言
        if expected.get("dataset_refs_min") is not None:
            fk["dataset_refs_min"] = set(expected["dataset_refs_min"]) <= set(a.dataset_refs)
        if expected.get("relation_refs") is not None:
            fk["relation_refs"] = sorted(a.relation_refs) == sorted(expected["relation_refs"])
        result["analysis_detail_match"] = all(fk.values()) if fk else True

    elif actual.outcome == "refusal" and actual.refusal is not None:
        exp_ok = expected["outcome"] == "refusal" or (
            expected.get("outcome_any") and actual.outcome in expected["outcome_any"]
        )
        if expected["reason_code"] is not None:
            result["field_checks"]["reason_code"] = actual.refusal.reason_code == expected["reason_code"]
            result["analysis_detail_match"] = exp_ok and (
                actual.refusal.reason_code == expected["reason_code"]
            )
        else:
            result["analysis_detail_match"] = exp_ok

    elif actual.outcome == "clarification":
        exp_ok = expected["outcome"] == "clarification" or (
            expected.get("outcome_any") and actual.outcome in expected["outcome_any"]
        )
        # 方案 A（DEC-20261209-72）：澄清问题必须可结构化应答——
        # 每问 kind=single_choice 且 option_ids 非空，否则前端无法点选应答（UI 缺口）
        clar = actual.clarification
        questions = list(clar.questions) if clar is not None else []
        result["field_checks"]["clar_questions_answerable"] = bool(questions) and all(
            q.kind == "single_choice" and bool(q.option_ids) for q in questions
        )
        result["analysis_detail_match"] = exp_ok and all(
            result["field_checks"].values()
        )
        # 检查 missing 字段（如果 expected 给了）
        if "missing_any" in expected or "missing" in expected:
            result["field_checks"]["has_missing"] = True

    else:
        result["analysis_detail_match"] = False

    result["overall_match"] = result["outcome_match"] and result["analysis_detail_match"]
    return result


def run(
    *,
    prompt_version: str | None = None,
    current_date: str | None = None,
    output_dir: Path | None = None,
    output_name: str = "intent_eval_run.json",
    batch: bool = False,
    case_ids: list[str] | None = None,
    disable_thinking: bool = False,
    max_calls: int | None = None,
    max_tokens: int | None = None,
    resume: bool = False,
    phase: str = "initial",
) -> dict:
    """运行黄金评估。

    - prompt_version: 指定提示词版本（如 "v2"/"v5"）；None 表示用 active 版。
    - current_date: 注入模板的当前日期；None 表示用今天。
    - output_dir / output_name: 报告输出位置；默认写 OUTPUT_DIR/intent_eval_run.json。
    - batch: 走百炼 Batch Chat 端点（同步形态、5 折）；隐式上下文缓存自动生效。
    - case_ids: 只跑指定用例（调试/复测用）；None 跑全量。
    """
    out_dir = Path(output_dir) if output_dir is not None else OUTPUT_DIR
    out_dir.mkdir(parents=True, exist_ok=True)
    settings = Settings()
    registry = PromptRegistry(PROMPTS_DIR)
    client = _build_client(settings, batch=batch)

    if prompt_version is None:
        entry = registry.get_active("intent.parse_intent")
    else:
        entry = registry.get_entry("intent.parse_intent", prompt_version)
    safety_text = registry.render_safety_rules()
    if current_date is None:
        current_date = datetime.date.today().isoformat()

    response_format = {"type": "json_object"}  # DashScope 不认 strict json_schema

    golden_path = GOLDEN_DIR / "model_cases.json"
    golden_bytes = golden_path.read_bytes()
    cases = json.loads(golden_bytes.decode("utf-8"))["cases"]
    if case_ids:
        requested = set(case_ids)
        missing = requested - {c["case_id"] for c in cases}
        if missing:
            raise ValueError(f"unknown case ids: {sorted(missing)}")
        cases = [c for c in cases if c["case_id"] in requested]
    all_cases = list(cases)

    budget = None
    checkpoint = None
    if (max_calls is None) != (max_tokens is None):
        raise ValueError("max_calls and max_tokens must be provided together")
    if max_calls is not None:
        budget = BudgetLedger(
            out_dir / "budget-ledger.json",
            max_calls=max_calls,
            max_tokens=max_tokens,
        )
        checkpoint = CaseCheckpoint(out_dir / "cases.jsonl")
        if resume and phase == "initial":
            done = checkpoint.completed_case_ids("initial")
            cases = [c for c in cases if c["case_id"] not in done]
    results = []
    prior_results = []
    if resume and phase == "initial" and checkpoint is not None:
        prior_by_case = {
            str(r["case_id"]): r
            for r in checkpoint.records
            if checkpoint._phase(r) == "initial"
        }
        prior_results = [
            prior_by_case[c["case_id"]]
            for c in all_cases
            if c["case_id"] in prior_by_case
        ]
    stopped_reason = None
    infra_streak = 0
    last_infra_kind = None

    for idx, case in enumerate(cases):
        case_id = case["case_id"]
        if budget is not None and not budget.can_call():
            stopped_reason = budget.stop_reason
            print(f"STOP before {case_id}: {stopped_reason}")
            break
        question = case["question"]
        catalog = _catalog_from_case(case)
        expected = _expected_from_case(case)

        # 渲染 prompt
        variables = {
            "question": question,
            "dataset_catalog_json": _catalog_json_for_case(case, catalog),
            # DP-086：多轮用例可带上下文（FR-066）；无 context 的存量用例仍为 {}
            "context_json": json.dumps(case.get("context", {}), ensure_ascii=False),
            "safety_rules": safety_text,
            "current_date": current_date,
            "repair_feedback": "",  # 黄金用例走正常路径，无修复反馈（FR-033）
            # DP-058：跨数据集用例自带关联清单文本；无则沿用（无）占位
            "relations": case.get("relations_text", "（无）"),
        }
        if prompt_version is None:
            user_text = registry.render("intent.parse_intent", variables)
        else:
            user_text = registry.render_version(
                "intent.parse_intent", prompt_version, variables
            )

        t0 = time.perf_counter()
        status = "ok"
        error = None
        eval_result = None
        raw_text = None
        usage_dict = {}
        actual_outcome = None
        exception_kind = None
        if budget is not None:
            budget.reserve(case_id)

        try:
            create_kwargs: dict[str, Any] = {}
            if disable_thinking:
                # 仅实验显式传入；默认不传，保持服务商当前默认思考行为。
                create_kwargs["extra_body"] = {"enable_thinking": False}
            resp = client.chat.completions.create(
                model=settings.model_id,
                messages=[
                    {"role": "system", "content": safety_text},
                    {"role": "user", "content": user_text},
                ],
                temperature=0,
                max_tokens=settings.model_max_output_tokens,
                response_format=response_format,
                **create_kwargs,
            )
            content = resp.choices[0].message.content
            raw_text = content

            # 解析 usage
            u = resp.usage
            cached = getattr(getattr(u, "prompt_tokens_details", None), "cached_tokens", None)
            usage_dict = {
                "prompt_tokens": int(getattr(u, "prompt_tokens", 0) or 0),
                "completion_tokens": int(getattr(u, "completion_tokens", 0) or 0),
                "total_tokens": int(getattr(u, "total_tokens", 0) or 0),
                "cached_tokens": int(cached) if cached is not None else None,
            }

            # Pydantic 校验
            output = ModelOutput.model_validate_json(content)
            actual_outcome = output.outcome
            try:
                # DP-058：跨数据集用例语义校验用范围并集目录（与网关同口径），
                # 避免把合法的关联数据集字段误判"未知 field_id"
                extra_cats = [
                    _catalog_from_case({"catalog": c})
                    for c in case.get("relations_catalogs") or []
                ]
                # DP-092：字段引用名称→ID 确定性解析（与生产网关同口径），
                # 解析后再比对期望；解析失败按语义错误记录、继续比对
                output = resolve_output_refs(output, catalog, tuple(extra_cats))
                check_catalog = catalog
                if extra_cats:
                    check_catalog = DatasetCatalog(
                        dataset_id=catalog.dataset_id,
                        fields=tuple(
                            f for c in (catalog, *extra_cats) for f in c.fields
                        ),
                        metrics=catalog.metrics or (),
                    )
                validate_against_catalog(output, check_catalog)
            except (SemanticValidationError, ValueError) as sem_err:
                # 语义校验失败不算结构失败，记录下来但继续对比
                error = f"semantic_validation_failed: {sem_err}"

            eval_result = _eval(output, expected)

        except ValidationError as ve:
            status = "pydantic_validation_error"
            error = str(ve)[:500]
        except json.JSONDecodeError as je:
            status = "json_decode_error"
            error = str(je)[:200]
        except Exception as e:
            exception_kind = classify_model_exception(e)
            status = f"exception:{type(e).__name__}"
            # 不保存供应商响应正文；异常字符串可能含请求信息，只保留稳定类型。
            error = (
                f"{exception_kind}: {type(e).__name__}"
                if exception_kind in {"auth_or_config", "rate_limit"}
                else str(e)[:500]
            )

        elapsed_ms = round((time.perf_counter() - t0) * 1000, 1)

        known_usage = bool(usage_dict.get("total_tokens"))
        if budget is not None:
            budget.settle(
                usage_dict.get("total_tokens") if known_usage else None,
                known_usage=known_usage,
            )

        results.append({
            "case_id": case_id,
            "category": case["category"],
            "question": question,
            "expected": expected,
            "actual_outcome": actual_outcome,
            "status": status,
            "elapsed_ms": elapsed_ms,
            "usage": usage_dict,
            "eval": eval_result,
            "error": error,
            "raw_text_head": raw_text[:300] if raw_text else None,
        })

        match = eval_result["overall_match"] if eval_result else "—"
        result_record = {**results[-1], "phase": phase}
        if checkpoint is not None:
            checkpoint.append(result_record)
        print(f"[{idx+1:2d}/{len(cases)}] {case_id} {case['category']:<8} → {status:<28} {elapsed_ms:>7}ms  match={match}")
        if budget is not None:
            print(
                f"    budget calls={budget.used_calls}/{budget.max_calls} "
                f"tokens~{budget.used_tokens}/{budget.max_tokens} "
                f"unknown_usage={budget.unknown_usage_calls}"
            )

        if budget is not None and exception_kind in {"auth_or_config", "rate_limit"}:
            budget.pause(exception_kind)
            stopped_reason = exception_kind
            print(f"STOP after {case_id}: {exception_kind}")
            break
        if budget is not None and exception_kind in {"timeout", "connection", "provider_5xx"}:
            if exception_kind == last_infra_kind:
                infra_streak += 1
            else:
                infra_streak = 1
                last_infra_kind = exception_kind
            if infra_streak >= 3:
                reason = f"consecutive_infra:{exception_kind}"
                budget.pause(reason)
                stopped_reason = reason
                print(f"STOP after {case_id}: {reason}")
                break
        else:
            infra_streak = 0
            last_infra_kind = None

    # 汇总：恢复时合并此前已落盘的首轮结果，分母始终是本批选择的全部用例。
    results = prior_results + results
    total = len(all_cases)
    expected_case_ids = {c["case_id"] for c in all_cases}
    completed_initial = {
        str(r["case_id"]) for r in results if r.get("phase", "initial") == "initial"
    }
    if stopped_reason is None and completed_initial != expected_case_ids:
        stopped_reason = "incomplete_checkpoint"
    ok_results = [r for r in results if r["status"] == "ok" and r["eval"]]
    match_count = sum(1 for r in ok_results if r["eval"]["overall_match"])
    struct_failures = sum(1 for r in results if r["status"] not in ("ok",))
    error_count = struct_failures

    outcome_totals = {}
    for r in results:
        if r["eval"]:
            oc = r["eval"]["raw_expected_outcome"]
            outcome_totals.setdefault(oc, {"total": 0, "match": 0})
            outcome_totals[oc]["total"] += 1
            if r["eval"]["overall_match"]:
                outcome_totals[oc]["match"] += 1
        elif r["expected"]:
            oc = r["expected"]["outcome"]
            outcome_totals.setdefault(oc, {"total": 0, "match": 0})
            outcome_totals[oc]["total"] += 1

    token_total = sum(r["usage"].get("total_tokens", 0) for r in results)
    elapsed_total = sum(r["elapsed_ms"] for r in results)

    summary = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "environment": {
            "provider": settings.model_provider,
            "model_id": settings.model_id,
            "temperature": 0,
            "timeout_seconds": settings.model_timeout_seconds,
            "max_output_tokens": settings.model_max_output_tokens,
            "enable_thinking": False if disable_thinking else "provider_default",
        },
        "prompt": {
            "prompt_id": entry.prompt_id,
            "version": entry.version,
            "schema_version": entry.schema_version,
            "sha256": entry.sha256,
            "model_family": entry.model_family,
        },
        "dataset": {
            "test_set": "tests/golden/model_cases.json",
            "test_set_sha256": hashlib.sha256(golden_bytes).hexdigest(),
            "test_set_version": all_cases[0] and "1.0" or "unknown",
            "total_cases": total,
            "source": "synthetic catalogs - independent from training & tuning data",
            # DP-058：调用形态（batch_chat=Batch Chat 端点 5 折；realtime=标准端点）
            "mode": "batch_chat" if batch else "realtime",
        },
        "execution": {
            "current_date": current_date,
            "phase": phase,
            "complete_selected_cases": stopped_reason is None,
            "stopped_reason": stopped_reason,
            "resume_requested": resume,
            "budget": budget.snapshot() if budget is not None else None,
        },
        "metrics": {
            # 部分执行不输出正式通过率，防止把未运行题当作分母或通过。
            "overall_match_rate": (
                round(match_count / total, 4)
                if total and stopped_reason is None
                else None
            ),
            "match_count": match_count,
            "struct_failure_count": struct_failures,
            "error_count": error_count,
            "ok_count": len(ok_results),
            "token_total": token_total,
            "token_avg_per_case": round(token_total / total, 1) if total else 0,
            "elapsed_total_ms": round(elapsed_total, 1),
            "elapsed_avg_ms": round(elapsed_total / total, 1) if total else 0,
        },
        "outcome_breakdown": outcome_totals,
        "per_case": results,
    }

    out_path = out_dir / output_name
    out_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n→ 报告: {out_path}")
    print(f"\n=== 汇总 ===")
    print(f"模型: {settings.model_id}  Prompt: {entry.prompt_id}@{entry.version}")
    print(f"总用例: {total}  OK: {len(ok_results)}  匹配: {match_count}  失败: {struct_failures}")
    if summary["metrics"]["overall_match_rate"] is None:
        print(f"整体匹配率: 不计算（执行不完整: {stopped_reason}）")
    else:
        print(f"整体匹配率: {summary['metrics']['overall_match_rate']:.1%}")
    print(f"平均耗时: {summary['metrics']['elapsed_avg_ms']}ms  平均 Token: {summary['metrics']['token_avg_per_case']}")

    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="DataPilot 黄金意图评估")
    parser.add_argument("--prompt-version")
    parser.add_argument("--case-ids", nargs="+")
    parser.add_argument("--output-name", default="intent_eval_run.json")
    parser.add_argument("--disable-thinking", action="store_true")
    parser.add_argument("--batch", action="store_true")
    parser.add_argument("--current-date")
    parser.add_argument("--output-dir")
    parser.add_argument("--max-calls", type=int)
    parser.add_argument("--max-tokens", type=int)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--phase", default="initial")
    args = parser.parse_args()
    run(
        prompt_version=args.prompt_version,
        case_ids=args.case_ids,
        output_name=args.output_name,
        output_dir=args.output_dir,
        current_date=args.current_date,
        disable_thinking=args.disable_thinking,
        batch=args.batch,
        max_calls=args.max_calls,
        max_tokens=args.max_tokens,
        resume=args.resume,
        phase=args.phase,
    )
