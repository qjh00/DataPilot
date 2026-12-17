"""DP-086：提示词 v11（多轮继承 + 澄清问答规则）契约测试。

覆盖：注册表登记、sha256 指纹、模板变量契约、两处新增规则在场、
v10 正文全部判定规则保留；v12 切 active 后 v11 转 deprecated 只读保留。
"""
from __future__ import annotations

import hashlib
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
PROMPTS = ROOT / "prompts"
V11 = PROMPTS / "intent" / "parse_intent.v11.md"


def _entry():
    reg = yaml.safe_load((PROMPTS / "registry.yaml").read_text(encoding="utf-8"))
    for e in reg["prompts"]:
        if e["prompt_id"] == "intent.parse_intent" and e["version"] == "v11":
            return e
    raise AssertionError("registry 未登记 intent.parse_intent@v11")


def test_v11_registered_with_fingerprint():
    e = _entry()
    assert e["file"] == "intent/parse_intent.v11.md"
    # v12 切 active 后（DEC-20261209-72）v11 转 deprecated，只读保留可回滚
    assert e["status"] == "deprecated"
    digest = hashlib.sha256(V11.read_bytes()).hexdigest()
    assert e["sha256"] == digest


def test_v11_single_active_version():
    """intent.parse_intent 有且只有一个 active 版本（REM-01/02 后 = v18）。"""
    reg = yaml.safe_load((PROMPTS / "registry.yaml").read_text(encoding="utf-8"))
    actives = [
        e["version"]
        for e in reg["prompts"]
        if e["prompt_id"] == "intent.parse_intent" and e["status"] == "active"
    ]
    assert actives == ["v18"]


def test_v11_multiturn_rule_markers_present():
    text = V11.read_text(encoding="utf-8")
    # v11 新增两节
    assert "【多轮继承规则】" in text
    assert "【澄清问答使用规则】" in text
    assert "previous" in text
    assert "clarifications" in text
    # 上下文占位说明指向新增规则
    assert "结构与使用方法见【多轮继承规则】与【澄清问答使用规则】" in text


def test_v10_body_rules_preserved():
    """v10 判定规则零~四、格式硬化、关联引用全部保留（只增不改）。"""
    text = V11.read_text(encoding="utf-8")
    for marker in (
        "【规则零：取数意图优先",
        "【规则一：计数意图识别】",
        "【规则二：字段精确匹配】",
        "【规则三：Top N 排名识别】",
        "【规则四：最高级业务短语的默认指标推断】",
        "【关联引用】",
        "格式硬性要求",
        "禁止放到顶层",
        "禁止输出 null",
        "Top N 无时间范围口径",
    ):
        assert marker in text


def test_v11_template_contract():
    """模板变量契约与 v10 一致（render 全变量成功）。"""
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
    text = registry.render_version("intent.parse_intent", "v11", variables)
    assert "测试问题" in text
