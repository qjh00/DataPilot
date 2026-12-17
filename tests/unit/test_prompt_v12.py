"""DEC-20261209-72：提示词 v12（澄清问题硬化）契约测试。

覆盖：注册表登记、sha256 指纹、模板变量契约、澄清硬性要求在场、
v11 全部规则区保留（多轮继承/澄清问答/格式硬化/判定规则零~四/关联引用）、
黄金回归达标后 active 指针切到 v12（门禁断言）。
"""
from __future__ import annotations

import hashlib
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
PROMPTS = ROOT / "prompts"
V12 = PROMPTS / "intent" / "parse_intent.v12.md"


def _entry():
    reg = yaml.safe_load((PROMPTS / "registry.yaml").read_text(encoding="utf-8"))
    for e in reg["prompts"]:
        if e["prompt_id"] == "intent.parse_intent" and e["version"] == "v12":
            return e
    raise AssertionError("registry 未登记 intent.parse_intent@v12")


def test_v12_registered_with_fingerprint():
    e = _entry()
    assert e["file"] == "intent/parse_intent.v12.md"
    digest = hashlib.sha256(V12.read_bytes()).hexdigest()
    assert e["sha256"] == digest


def test_v12_clarification_hardening_markers_present():
    text = V12.read_text(encoding="utf-8")
    # 澄清问题硬化四件套
    assert "澄清问题硬性要求" in text
    assert '禁止输出 "text"' in text
    assert "option_ids 必须给出 1~10 个" in text
    assert "仅凭选项回答" in text
    assert '"kind": "single_choice", "option_ids"' in text


def test_v12_keeps_v11_and_v10_rules():
    text = V12.read_text(encoding="utf-8")
    for marker in (
        "【多轮继承规则】",
        "【澄清问答使用规则】",
        "格式硬性要求",
        "禁止放到顶层",
        "禁止输出 null",
        "Top N 无时间范围口径",
        "禁止因缺少时间范围而澄清",
        "【规则零：取数意图优先",
        "【规则一：计数意图识别】",
        "【规则二：字段精确匹配】",
        "【规则三：Top N 排名识别】",
        "【规则四：最高级业务短语的默认指标推断】",
        "【关联引用】",
    ):
        assert marker in text


def test_v12_template_contract():
    """模板变量契约与 v8~v11 一致（render 全变量成功）。"""
    from datapilot.services.prompt_registry import PromptRegistry

    registry = PromptRegistry(PROMPTS)
    variables = {
        "question": "测试问题",
        "dataset_catalog_json": "{}",
        "context_json": "{}",
        "safety_rules": "rules",
        "current_date": "2026-12-10",
        "repair_feedback": "",
        "relations": "（无）",
    }
    text = registry.render_version("intent.parse_intent", "v12", variables)
    assert "测试问题" in text


def test_v12_single_active_version():
    """发布门禁：active 有且只有一个版本（REM-01/02 起由 v18 承接）。"""
    from datapilot.services.prompt_registry import PromptRegistry

    registry = PromptRegistry(PROMPTS)
    entry = registry.get_active("intent.parse_intent")
    assert entry.version == "v18"
