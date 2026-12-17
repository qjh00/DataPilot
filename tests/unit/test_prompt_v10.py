"""DEC-20261209-57：提示词 v10（格式硬化）契约测试。

覆盖：注册表登记、sha256 指纹、模板变量契约、三处硬化要求在场、
v9 正文其余判定规则保留（规则零~四/关联引用标记在场）。
"""
from __future__ import annotations

import hashlib
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
PROMPTS = ROOT / "prompts"
V10 = PROMPTS / "intent" / "parse_intent.v10.md"


def _entry():
    reg = yaml.safe_load((PROMPTS / "registry.yaml").read_text(encoding="utf-8"))
    for e in reg["prompts"]:
        if e["prompt_id"] == "intent.parse_intent" and e["version"] == "v10":
            return e
    raise AssertionError("registry 未登记 intent.parse_intent@v10")


def test_v10_registered_with_fingerprint():
    e = _entry()
    assert e["file"] == "intent/parse_intent.v10.md"
    # v11 切 active 后（DEC-20261209-69）v10 转 deprecated，只读保留可回滚
    assert e["status"] == "deprecated"
    digest = hashlib.sha256(V10.read_bytes()).hexdigest()
    assert e["sha256"] == digest


def test_v10_hardening_markers_present():
    text = V10.read_text(encoding="utf-8")
    # 格式硬化三件套
    assert "格式硬性要求" in text
    assert "禁止放到顶层" in text
    assert "禁止输出 null" in text
    assert '"dataset_refs": ["<本问题涉及的 dataset_id>"]' in text
    # TopN 口径
    assert "Top N 无时间范围口径" in text
    assert "禁止因缺少时间范围而澄清" in text
    # v9 判定规则保留（零~四 + 关联引用）
    for marker in (
        "【规则零：取数意图优先",
        "【规则一：计数意图识别】",
        "【规则二：字段精确匹配】",
        "【规则三：Top N 排名识别】",
        "【规则四：最高级业务短语的默认指标推断】",
        "【关联引用】",
    ):
        assert marker in text


def test_v10_template_contract():
    """模板变量契约与 v8/v9 一致（render 全变量成功）。"""
    from datapilot.services.prompt_registry import PromptRegistry

    registry = PromptRegistry(PROMPTS)
    variables = {
        "question": "测试问题",
        "dataset_catalog_json": "{}",
        "context_json": "{}",
        "safety_rules": "rules",
        "current_date": "2026-12-09",
        "repair_feedback": "",
        "relations": "（无）",
    }
    text = registry.render_version(
        "intent.parse_intent", "v10", variables
    )
    assert "测试问题" in text
