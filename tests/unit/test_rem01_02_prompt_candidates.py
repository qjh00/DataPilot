"""REM-01/02：日期空范围与趋势提示词候选的离线契约。"""

from __future__ import annotations

import hashlib
from pathlib import Path

import yaml

from datapilot.services.prompt_registry import PromptRegistry

ROOT = Path(__file__).resolve().parents[2]
PROMPTS = ROOT / "prompts"


def _entry(version: str) -> dict:
    data = yaml.safe_load((PROMPTS / "registry.yaml").read_text(encoding="utf-8"))
    return next(
        entry for entry in data["prompts"]
        if entry["prompt_id"] == "intent.parse_intent" and entry["version"] == version
    )


def _render(version: str) -> str:
    registry = PromptRegistry(PROMPTS)
    return registry.render_version(
        "intent.parse_intent",
        version,
        {
            "question": "2020年1月各渠道商品净销售额",
            "dataset_catalog_json": "{}",
            "context_json": "{}",
            "safety_rules": "rules",
            "current_date": "2026-12-15",
            "repair_feedback": "",
            "relations": "（无）",
        },
    )


def test_v17_historical_before_minimum_is_analysis_candidate() -> None:
    entry = _entry("v17")
    path = PROMPTS / entry["file"]
    assert entry["status"] == "deprecated"
    assert entry["sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
    text = path.read_text(encoding="utf-8")
    assert "完全在 date_min 之前" in text
    assert "正常历史取数" in text
    assert "EMPTY" in text
    date_rules = text.split("【日期范围判定】", 1)[1].split("【规则四", 1)[0]
    assert "返回 refusal（reason_code=OUT_OF_SCOPE）" not in date_rules
    assert "不要以 OUT_OF_SCOPE 拒答" in date_rules
    assert "PREDICTION_REQUEST" in text
    assert _render("v17")


def test_v18_combines_historical_empty_and_trend_rules() -> None:
    entry = _entry("v18")
    path = PROMPTS / entry["file"]
    assert entry["status"] == "active"
    assert entry["sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
    text = path.read_text(encoding="utf-8")
    for marker in (
        "正常历史取数",
        "【时间趋势分组规则】",
        '"grain":"month"',
        "禁止把 time_range.unit 改成 month",
        "不支持“各渠道按月”",
    ):
        assert marker in text
    assert _render("v18")


def test_published_v14_and_v16_fingerprints_unchanged() -> None:
    for version, expected in (
        ("v14", "05e5ec8a036ecff0307d82631d9175404b0a32b655c4a845038b838ed9ebb993"),
        ("v16", "1c0ec1f41a91aa97b9318370a28874fd9a2508153bac3f47727ada2646359c7a"),
    ):
        entry = _entry(version)
        path = PROMPTS / entry["file"]
        assert entry["sha256"] == expected
        assert hashlib.sha256(path.read_bytes()).hexdigest() == expected


def test_v18_active_after_approved_limited_real_model_probe() -> None:
    # v17 3/3、v18 独立会话 12/12 趋势通过；完整 47 题已跑：45/47、拒答 8/9（旧标准）。
    # M-022 随后按批准的 REM-01 新口径更新，但未据此改写该次真实响应或宣称全量通过。
    assert _entry("v14")["status"] == "deprecated"
    assert _entry("v17")["status"] == "deprecated"
    assert _entry("v18")["status"] == "active"
