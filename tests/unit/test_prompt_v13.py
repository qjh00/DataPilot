"""DP-092：提示词 v13（P3/P4 修复）契约测试。

覆盖：注册表登记、sha256 指纹、新增规则块在场、v12 全部规则区保留、
模板变量契约、以及"黄金回归攒批未跑不切 active"门禁（active 仍是 v12）。
"""
from __future__ import annotations

import hashlib
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
PROMPTS = ROOT / "prompts"
V13 = PROMPTS / "intent" / "parse_intent.v13.md"


def _entry(version: str):
    reg = yaml.safe_load((PROMPTS / "registry.yaml").read_text(encoding="utf-8"))
    for e in reg["prompts"]:
        if e["prompt_id"] == "intent.parse_intent" and e["version"] == version:
            return e
    raise AssertionError(f"registry 未登记 intent.parse_intent@{version}")


def test_v13_registered_with_fingerprint():
    e = _entry("v13")
    assert e["file"] == "intent/parse_intent.v13.md"
    digest = hashlib.sha256(V13.read_bytes()).hexdigest()
    assert e["sha256"] == digest


def test_v13_new_rule_markers_present():
    text = V13.read_text(encoding="utf-8")
    # P4：字段引用名称规则
    assert "【字段引用填写规则】" in text
    assert "值一律填该字段的 name" in text
    assert "禁止抄写目录里的 field_id 编号" in text
    assert "<dataset_id>.<name>" in text
    # P3-a：明细显示列规则（X-003）
    assert "【规则五：明细显示列】" in text
    assert "按用户**表述的顺序**排列" in text
    # P3-b：多轮过滤限定强化（T-004）
    assert "必须生成对应的 filters 过滤条件" in text


def test_v13_keeps_v12_rules():
    text = V13.read_text(encoding="utf-8")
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
        "澄清问题硬性要求",
        '禁止输出 "text"',
    ):
        assert marker in text


def test_v13_template_contract():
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
    text = registry.render_version("intent.parse_intent", "v13", variables)
    assert "测试问题" in text


def test_v13_not_active_superseded_by_v14():
    """v13/v14 均已只读退役；REM-01/02 后 active 由 v18 承接，历史版本保留回滚。"""
    assert _entry("v13")["status"] == "deprecated"
    assert _entry("v14")["status"] == "deprecated"
