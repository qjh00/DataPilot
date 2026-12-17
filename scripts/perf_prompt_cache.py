#!/usr/bin/env python3
"""DP-126：同一真实目录下比较 v14/v15 的在线延迟与隐式缓存。

只读元数据目录并直接调用意图网关；不执行 SQL、不生成解释/图表。
按 v14/v15 交错顺序执行，避免把冷启动全部算到某一版本。
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
import time
from datetime import date
from pathlib import Path
from typing import Any

from openai import OpenAI

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from datapilot.config import Settings
from datapilot.domain.catalog import CatalogField, CatalogMetric, DatasetCatalog
from datapilot.infrastructure.db.connection import connect_metadata
from datapilot.repositories.metadata_repository import MetadataRepository
from datapilot.services.prompt_registry import PromptRegistry


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dataset-id", required=True)
    parser.add_argument("--question", default="所有订单的商品净销售额合计是多少？")
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if not 1 <= args.repeats <= 3:
        raise SystemExit("为控制预算，repeats 仅允许 1~3")

    settings = Settings()
    registry = PromptRegistry(ROOT / "prompts")
    with connect_metadata(ROOT / "data" / "metadata.db") as conn:
        repo = MetadataRepository(conn)
        dataset = repo.get_dataset(args.dataset_id)
        if dataset is None:
            raise SystemExit("数据集不存在")
        fields = repo.list_dataset_fields(args.dataset_id)
        metrics = repo.list_metrics_for_dataset(args.dataset_id, active_only=True)

    # 日期范围只影响提示词，不执行 SQL；与生产目录相同，从已有质量元数据无法取得时留空。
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

    def catalog_json() -> str:
        return json.dumps(
            {
                "dataset_id": catalog.dataset_id,
                "fields": [
                    {
                        "field_id": f.field_id,
                        "name": f.name,
                        "type": f.effective_type,
                        **(
                            {"date_min": f.date_min, "date_max": f.date_max}
                            if f.date_min and f.date_max
                            else {}
                        ),
                    }
                    for f in catalog.fields
                ],
                "metrics": [
                    {"metric_id": m.metric_id, "name": m.name} for m in catalog.metrics
                ],
            },
            ensure_ascii=False,
        )

    base_url = settings.model_base_url
    client = OpenAI(
        api_key=os.environ["DASHSCOPE_API_KEY"],
        base_url=base_url,
        timeout=float(settings.model_timeout_seconds),
        max_retries=0,
    )
    safety = registry.render_safety_rules()
    records: list[dict[str, Any]] = []
    for iteration in range(1, args.repeats + 1):
        for version in ("v14", "v15"):
            user_text = registry.render_version(
                "intent.parse_intent",
                version,
                {
                    "question": args.question,
                    "dataset_catalog_json": catalog_json(),
                    "context_json": "{}",
                    "safety_rules": safety,
                    "current_date": date.today().isoformat(),
                    "repair_feedback": "",
                    "relations": "（无）",
                },
            )
            started = time.perf_counter()
            response = client.chat.completions.create(
                model=settings.model_id,
                messages=[
                    {"role": "system", "content": safety},
                    {"role": "user", "content": user_text},
                ],
                temperature=0,
                max_tokens=settings.model_max_output_tokens,
                response_format={"type": "json_object"},
            )
            elapsed_ms = round((time.perf_counter() - started) * 1000, 1)
            usage = response.usage
            cached = getattr(usage.prompt_tokens_details, "cached_tokens", None)
            record = {
                "iteration": iteration,
                "version": version,
                "elapsed_ms": elapsed_ms,
                "prompt_tokens": usage.prompt_tokens,
                "completion_tokens": usage.completion_tokens,
                "total_tokens": usage.total_tokens,
                "cached_tokens": cached,
                "content_length": len(response.choices[0].message.content or ""),
            }
            records.append(record)
            print(json.dumps(record, ensure_ascii=False), flush=True)

    summary: dict[str, Any] = {}
    for version in ("v14", "v15"):
        rows = [r for r in records if r["version"] == version]
        summary[version] = {
            "n": len(rows),
            "elapsed_median_ms": statistics.median(r["elapsed_ms"] for r in rows),
            "elapsed_mean_ms": round(
                statistics.mean(r["elapsed_ms"] for r in rows), 1
            ),
            "prompt_tokens_sum": sum(r["prompt_tokens"] for r in rows),
            "completion_tokens_sum": sum(r["completion_tokens"] for r in rows),
            "cached_tokens_sum": sum(
                r["cached_tokens"] or 0 for r in rows if r["cached_tokens"] is not None
            ),
            "cached_observed": all(r["cached_tokens"] is not None for r in rows),
        }
    report = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "dataset_id": args.dataset_id,
        "question": args.question,
        "model": settings.model_id,
        "mode": "realtime; interleaved v14/v15; no SQL/explanation/chart",
        "note": "小样本仅作收益筛查；缓存受公共前缀、TTL和负载影响，不代表账单承诺。",
        "summary": summary,
        "records": records,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    print(f"REPORT={args.output.resolve()}")


if __name__ == "__main__":
    main()
