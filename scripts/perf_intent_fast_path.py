#!/usr/bin/env python3
"""DP-128：默认思考 vs 准入简单意图低思考的真实模型交错探针。

只读数据目录并调用生产网关的 analyze（含同一套输出解析/目录校验），
不执行 SQL、不生成图表/解释。保存结构哈希而非完整模型原文。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import statistics
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from datapilot.config import Settings
from datapilot.domain.catalog import CatalogField, CatalogMetric, DatasetCatalog
from datapilot.infrastructure.db.connection import connect_metadata
from datapilot.infrastructure.model.openai_compatible_gateway import (
    OpenAICompatibleGateway,
)
from datapilot.repositories.metadata_repository import MetadataRepository
from datapilot.services.prompt_registry import PromptRegistry
from datapilot.services.query_complexity import evaluate_fast_path


def _stats(rows: list[dict[str, Any]], key: str) -> dict[str, Any]:
    values = [r[key] for r in rows if isinstance(r.get(key), (int, float))]
    if not values:
        return {"n": 0}
    return {
        "n": len(values),
        "median_ms": round(statistics.median(values), 1),
        "mean_ms": round(statistics.mean(values), 1),
        "min_ms": round(min(values), 1),
        "max_ms": round(max(values), 1),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dataset-id", required=True)
    parser.add_argument("--questions", nargs="+", required=True)
    parser.add_argument("--repeats", type=int, default=2)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if not 1 <= args.repeats <= 3:
        raise SystemExit("为控制预算，repeats 仅允许 1~3")

    settings = Settings()
    if not (settings.model_key.get_secret_value() if hasattr(settings, "model_key") else os.environ.get("DASHSCOPE_API_KEY")):
        raise SystemExit("缺少模型 Key 环境变量")
    api_key = os.environ.get("DASHSCOPE_API_KEY", "")
    registry = PromptRegistry(ROOT / "prompts")

    with connect_metadata(ROOT / "data" / "metadata.db") as conn:
        repo = MetadataRepository(conn)
        dataset = repo.get_dataset(args.dataset_id)
        if dataset is None:
            raise SystemExit("数据集不存在")
        fields = repo.list_dataset_fields(args.dataset_id)
        metrics = repo.list_metrics_for_dataset(args.dataset_id, active_only=True)

    catalog = DatasetCatalog(
        dataset_id=dataset.id,
        fields=tuple(
            CatalogField(
                f.id,
                f.source_name,
                f.effective_type,
                getattr(f, "date_min", None),
                getattr(f, "date_max", None),
            )
            for f in fields
        ),
        metrics=tuple(CatalogMetric(m.id, m.name) for m in metrics),
    )
    gateway = OpenAICompatibleGateway(
        settings, registry, api_key=api_key, model_id=settings.model_id
    )
    records: list[dict[str, Any]] = []

    for iteration in range(1, args.repeats + 1):
        modes = ("default", "fast") if iteration % 2 else ("fast", "default")
        for question_index, question in enumerate(args.questions):
            decision = evaluate_fast_path(question, enabled=True)
            if not decision.allowed:
                raise SystemExit(f"问题未通过保守准入: {decision.reason_code}")
            for mode in modes:
                started = time.perf_counter()
                error_code = None
                result = None
                try:
                    result = gateway.analyze(
                        question,
                        catalog,
                        context="{}",
                        relations="（无）",
                        disable_thinking=(mode == "fast"),
                    )
                except Exception as exc:  # noqa: BLE001 - 探针保留失败证据
                    error_code = type(exc).__name__
                elapsed_ms = round((time.perf_counter() - started) * 1000, 1)
                intent_hash = None
                outcome = None
                if result is not None:
                    outcome = result.output.outcome
                    payload = result.output.model_dump(mode="json")
                    canonical = json.dumps(
                        payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
                    )
                    intent_hash = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
                usage = result.usage if result is not None else {}
                record = {
                    "iteration": iteration,
                    "question_index": question_index,
                    "mode": mode,
                    "reason_code": decision.reason_code,
                    "elapsed_ms": elapsed_ms,
                    "outcome": outcome,
                    "intent_hash": intent_hash,
                    "prompt_tokens": usage.get("prompt_tokens"),
                    "completion_tokens": usage.get("completion_tokens"),
                    "total_tokens": usage.get("total_tokens"),
                    "cached_tokens": usage.get("cached_tokens"),
                    "prompt_version": result.prompt_version if result else None,
                    "error_code": error_code,
                }
                records.append(record)
                print(json.dumps(record, ensure_ascii=False), flush=True)

    summary: dict[str, Any] = {}
    for mode in ("default", "fast"):
        rows = [r for r in records if r["mode"] == mode]
        summary[mode] = {
            **_stats(rows, "elapsed_ms"),
            "errors": sum(bool(r["error_code"]) for r in rows),
            "token_total": sum(r["total_tokens"] or 0 for r in rows),
            "completion_tokens_total": sum(
                r["completion_tokens"] or 0 for r in rows
            ),
        }
    comparisons = []
    for qidx in range(len(args.questions)):
        baseline_hashes = {
            r["intent_hash"]
            for r in records
            if r["question_index"] == qidx
            and r["mode"] == "default"
            and r["intent_hash"]
        }
        fast_rows = [
            r
            for r in records
            if r["question_index"] == qidx and r["mode"] == "fast"
        ]
        comparisons.append(
            {
                "question_index": qidx,
                "default_hash_variants": len(baseline_hashes),
                "fast_n": len(fast_rows),
                "fast_error_n": sum(bool(r["error_code"]) for r in fast_rows),
                "fast_hash_matches_default": all(
                    r["intent_hash"] in baseline_hashes
                    for r in fast_rows
                    if r["intent_hash"]
                )
                and all(r["intent_hash"] for r in fast_rows),
            }
        )
    report = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "dataset_id": args.dataset_id,
        "questions": args.questions,
        "model": settings.model_id,
        "prompt_version": "v14",
        "mode": "realtime; interleaved default/fast; no SQL/explanation/chart",
        "summary": summary,
        "comparisons": comparisons,
        "records": records,
        "note": "小样本仅用于收益与结构一致性筛查；哈希一致不等于全部业务质量证明。",
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    print(json.dumps(comparisons, ensure_ascii=False, indent=2))
    print(f"REPORT={args.output.resolve()}")


if __name__ == "__main__":
    main()
