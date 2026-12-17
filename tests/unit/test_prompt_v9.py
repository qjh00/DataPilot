"""DP-054 提示词 v9 契约测试（TC-054-08/09）。

SpecDD 规格：specs/18-v1.2-specdd.md DP-054 节。
v9 = v8 全文 + 关联引用规则区块；登记表字段齐全 + sha256 一致。
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import yaml

PROMPTS_DIR = Path(__file__).resolve().parents[2] / "prompts"
REGISTRY = PROMPTS_DIR / "registry.yaml"


def _registry_entries() -> list[dict]:
    with REGISTRY.open(encoding="utf-8") as fh:
        data = yaml.safe_load(fh)
    return data["prompts"]


def _entry(prompt_id: str, version: str) -> dict | None:
    for item in _registry_entries():
        if item["prompt_id"] == prompt_id and item["version"] == version:
            return item
    return None


# TC-054-08 registry 登记 v9


def test_v9_registered_with_valid_fields():
    entry = _entry("intent.parse_intent", "v9")
    assert entry is not None, "registry 未登记 intent.parse_intent v9"
    for key in ("file", "schema_version", "model_family", "status", "sha256",
                "changelog", "updated_at"):
        assert entry.get(key), f"v9 登记缺少 {key}"
    assert entry["status"] in ("active", "deprecated")


def test_v9_sha256_matches_file():
    entry = _entry("intent.parse_intent", "v9")
    assert entry is not None
    prompt_file = PROMPTS_DIR / entry["file"]
    assert prompt_file.exists(), f"提示词文件不存在: {prompt_file}"
    digest = hashlib.sha256(prompt_file.read_bytes()).hexdigest()
    assert digest == entry["sha256"], "v9 文件内容与登记哈希不一致"


# TC-054-09 模板契约：关联清单变量存在


def test_v9_template_has_relation_block():
    entry = _entry("intent.parse_intent", "v9")
    assert entry is not None
    body = (PROMPTS_DIR / entry["file"]).read_text(encoding="utf-8")

    assert "relation_refs" in body, "v9 缺少 relation_refs 说明"
    assert "dataset_refs" in body, "v9 缺少 dataset_refs 说明"
    assert "{{relations}}" in body, "v9 缺少关联清单模板变量"
    # 与 v8 的结构一致性：核心区块仍在
    for marker in ("outcome", "analysis", "clarification", "refusal"):
        assert marker in body, f"v9 缺少核心区块: {marker}"
