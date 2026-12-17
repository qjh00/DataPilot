"""DP-135：v16 趋势候选离线契约；不调用模型、不改变 active。"""

from __future__ import annotations

import hashlib
from pathlib import Path

import yaml

from datapilot.services.prompt_registry import PromptRegistry

ROOT = Path(__file__).resolve().parents[2]
PROMPTS = ROOT / "prompts"
V16 = PROMPTS / "intent" / "parse_intent.v16.md"
V14 = PROMPTS / "intent" / "parse_intent.v14.md"


def _entry(version: str) -> dict:
    data = yaml.safe_load((PROMPTS / "registry.yaml").read_text(encoding="utf-8"))
    return next(
        entry for entry in data["prompts"]
        if entry["prompt_id"] == "intent.parse_intent" and entry["version"] == version
    )


def test_v16_hash_registration_and_v18_active():
    entry = _entry("v16")
    assert entry["status"] == "deprecated"
    assert entry["schema_version"] == "1.0"
    assert entry["model_family"] == "qwen"
    assert entry["sha256"] == hashlib.sha256(V16.read_bytes()).hexdigest()
    assert _entry("v14")["status"] == "deprecated"
    assert _entry("v14")["sha256"] == hashlib.sha256(V14.read_bytes()).hexdigest()
    assert hashlib.sha256(V14.read_bytes()).hexdigest() == (
        "05e5ec8a036ecff0307d82631d9175404b0a32b655c4a845038b838ed9ebb993"
    )
    # v15 已属于 DP-126，不得被 DP-135 覆盖。
    assert _entry("v15")["sha256"] == (
        "18473ea6545b5ecdc1411dcb17f8f155839f0340d22dd35b81f956491b5b1fb0"
    )


def test_v16_contains_grain_contract_and_preserves_v14_rules():
    text = V16.read_text(encoding="utf-8")
    for marker in (
        "【时间趋势分组规则】",
        '"grain":"month"',
        '"value":30,"unit":"day"',
        "禁止把 time_range.unit 改成 month 来代替 grain",
        "不支持“各渠道按月”",
        "趋势中禁止输出 order_by 和 limit",
        "未返回",
        "【规则五：明细显示列】",
        "【多轮继承规则】",
        "【澄清问答使用规则】",
        "【关联引用】",
    ):
        assert marker in text


def test_v16_renders_only_with_explicit_version():
    registry = PromptRegistry(PROMPTS)
    variables = {
        "question": "最近30天按月销售额",
        "dataset_catalog_json": "{}",
        "context_json": "{}",
        "safety_rules": "rules",
        "current_date": "2026-12-14",
        "repair_feedback": "",
        "relations": "（无）",
    }
    text = registry.render_version("intent.parse_intent", "v16", variables)
    assert "最近30天按月销售额" in text
    assert "【时间趋势分组规则】" in text
    active = registry.get_active("intent.parse_intent")
    assert active.version == "v18"
    assert "【时间趋势分组规则】" in registry.render(
        "intent.parse_intent", variables
    )
