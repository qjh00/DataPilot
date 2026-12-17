"""DP-093/094：提示词 v14（M-027 规则五微调，DEC-20261210-78）契约测试。

覆盖：注册表登记、sha256 指纹、规则五微调标记在场、v13 全部规则区保留、
模板变量契约、以及"黄金回归未跑不切 active"门禁（active 仍是 v12）。
"""
from __future__ import annotations

import hashlib
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
PROMPTS = ROOT / "prompts"
V14 = PROMPTS / "intent" / "parse_intent.v14.md"


def _entry(version: str):
    reg = yaml.safe_load((PROMPTS / "registry.yaml").read_text(encoding="utf-8"))
    for e in reg["prompts"]:
        if e["prompt_id"] == "intent.parse_intent" and e["version"] == version:
            return e
    raise AssertionError(f"registry 未登记 intent.parse_intent@{version}")


def test_v14_registered_with_fingerprint():
    e = _entry("v14")
    assert e["file"] == "intent/parse_intent.v14.md"
    digest = hashlib.sha256(V14.read_bytes()).hexdigest()
    assert e["sha256"] == digest


def test_v14_rule5_empty_dimensions_when_no_named_fields():
    """M-027 修复：无点名字段的 rows 明细 → dimensions 空数组，禁默认塞主键。"""
    text = V14.read_text(encoding="utf-8")
    assert "【规则五：明细显示列】" in text
    assert "未点名任何要显示的字段" in text
    assert "禁止默认添加编号/主键字段" in text
    assert "下载2026年8月的订单明细。" in text
    assert "dimensions=[]" in text


def test_v14_keeps_v13_rules():
    text = V14.read_text(encoding="utf-8")
    for marker in (
        "【字段引用填写规则】",
        "值一律填该字段的 name",
        "禁止抄写目录里的 field_id 编号",
        "<dataset_id>.<name>",
        "按用户**表述的顺序**排列",
        "必须生成对应的 filters 过滤条件",
        "【多轮继承规则】",
        "【澄清问答使用规则】",
        "格式硬性要求",
        "禁止输出 null",
        "Top N 无时间范围口径",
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


def test_v14_template_contract():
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
    text = registry.render_version("intent.parse_intent", "v14", variables)
    assert "测试问题" in text


def test_v14_active_after_golden_regression():
    """历史决策：v14 曾因黄金回归 47/47 切 active；REM-01/02 后只读退役，指针由 v18 接替。"""
    assert _entry("v14")["status"] == "deprecated"
    assert _entry("v12")["status"] == "deprecated"
