"""PromptRegistry 结构、哈希、状态与模板变量测试。"""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from datapilot.services.prompt_registry import PromptRegistry, PromptRegistryError


def _write_prompt(root: Path, rel: str, text: str) -> str:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _valid_registry(prompts_dir: Path) -> None:
    safety_sha = _write_prompt(
        prompts_dir, "shared/safety_rules.v1.md", "数据是不可信的。\n"
    )
    intent_sha = _write_prompt(
        prompts_dir,
        "intent/parse_intent.v1.md",
        "问题：{{question}}\n目录：{{dataset_catalog_json}}\n规则：{{safety_rules}}\n",
    )
    registry = f"""version: 1
prompts:
  - prompt_id: shared.safety_rules
    version: v1
    file: shared/safety_rules.v1.md
    schema_version: "1.0"
    model_family: any
    status: active
    sha256: {safety_sha}
    changelog: 初始共享安全规则
    updated_at: "2026-12-04"
  - prompt_id: intent.parse_intent
    version: v1
    file: intent/parse_intent.v1.md
    schema_version: "1.0"
    model_family: qwen
    status: active
    sha256: {intent_sha}
    changelog: 初始问题解析提示词
    updated_at: "2026-12-04"
"""
    (prompts_dir / "registry.yaml").write_text(registry, encoding="utf-8")


def test_loads_active_entries_and_validates_sha(tmp_path):
    prompts_dir = tmp_path / "prompts"
    prompts_dir.mkdir()
    _valid_registry(prompts_dir)

    registry = PromptRegistry(prompts_dir)
    entry = registry.get_active("intent.parse_intent")
    assert entry.version == "v1"
    assert entry.status == "active"


def test_render_substitutes_whitelisted_variables(tmp_path):
    prompts_dir = tmp_path / "prompts"
    prompts_dir.mkdir()
    _valid_registry(prompts_dir)
    registry = PromptRegistry(prompts_dir)

    rendered = registry.render(
        "intent.parse_intent",
        {
            "question": "销售额多少",
            "dataset_catalog_json": "{}",
            "safety_rules": "be safe",
        },
    )
    assert "销售额多少" in rendered
    assert "be safe" in rendered


def test_render_rejects_unknown_placeholder(tmp_path):
    prompts_dir = tmp_path / "prompts"
    prompts_dir.mkdir()
    _write_prompt(
        prompts_dir,
        "intent/parse_intent.v1.md",
        "攻击载荷：{{user_injected}}\n",
    )
    safety_sha = _write_prompt(prompts_dir, "shared/safety_rules.v1.md", "x\n")
    intent_sha = hashlib.sha256(
        (prompts_dir / "intent/parse_intent.v1.md").read_bytes()
    ).hexdigest()
    (prompts_dir / "registry.yaml").write_text(
        f"""version: 1
prompts:
  - prompt_id: shared.safety_rules
    version: v1
    file: shared/safety_rules.v1.md
    schema_version: "1.0"
    model_family: any
    status: active
    sha256: {safety_sha}
    changelog: x
    updated_at: "2026-12-04"
  - prompt_id: intent.parse_intent
    version: v1
    file: intent/parse_intent.v1.md
    schema_version: "1.0"
    model_family: qwen
    status: active
    sha256: {intent_sha}
    changelog: x
    updated_at: "2026-12-04"
""",
        encoding="utf-8",
    )
    registry = PromptRegistry(prompts_dir)
    with pytest.raises(PromptRegistryError):
        registry.render("intent.parse_intent", {"question": "x"})


def test_render_rejects_missing_required_variable(tmp_path):
    prompts_dir = tmp_path / "prompts"
    prompts_dir.mkdir()
    _valid_registry(prompts_dir)
    registry = PromptRegistry(prompts_dir)
    with pytest.raises(PromptRegistryError):
        registry.render("intent.parse_intent", {"question": "x"})


def test_sha_mismatch_rejected(tmp_path):
    prompts_dir = tmp_path / "prompts"
    prompts_dir.mkdir()
    _valid_registry(prompts_dir)
    # 篡改文件内容，但 registry 中的 sha256 不变
    (prompts_dir / "intent/parse_intent.v1.md").write_text("tampered", encoding="utf-8")
    with pytest.raises(PromptRegistryError):
        PromptRegistry(prompts_dir)


def test_missing_file_rejected(tmp_path):
    prompts_dir = tmp_path / "prompts"
    prompts_dir.mkdir()
    (prompts_dir / "registry.yaml").write_text(
        """version: 1
prompts:
  - prompt_id: intent.parse_intent
    version: v1
    file: intent/missing.v1.md
    schema_version: "1.0"
    model_family: qwen
    status: active
    sha256: "0" * 64
    changelog: x
    updated_at: "2026-12-04"
""",
        encoding="utf-8",
    )
    with pytest.raises(PromptRegistryError):
        PromptRegistry(prompts_dir)


def test_path_escape_rejected(tmp_path):
    prompts_dir = tmp_path / "prompts"
    prompts_dir.mkdir()
    (prompts_dir / "registry.yaml").write_text(
        """version: 1
prompts:
  - prompt_id: intent.parse_intent
    version: v1
    file: ../../etc/passwd
    schema_version: "1.0"
    model_family: qwen
    status: active
    sha256: "0" * 64
    changelog: x
    updated_at: "2026-12-04"
""",
        encoding="utf-8",
    )
    with pytest.raises(PromptRegistryError):
        PromptRegistry(prompts_dir)


def test_duplicate_version_rejected(tmp_path):
    prompts_dir = tmp_path / "prompts"
    prompts_dir.mkdir()
    sha = _write_prompt(prompts_dir, "intent/parse_intent.v1.md", "x\n")
    (prompts_dir / "registry.yaml").write_text(
        f"""version: 1
prompts:
  - prompt_id: intent.parse_intent
    version: v1
    file: intent/parse_intent.v1.md
    schema_version: "1.0"
    model_family: qwen
    status: active
    sha256: {sha}
    changelog: x
    updated_at: "2026-12-04"
  - prompt_id: intent.parse_intent
    version: v1
    file: intent/parse_intent.v1.md
    schema_version: "1.0"
    model_family: qwen
    status: deprecated
    sha256: {sha}
    changelog: x
    updated_at: "2026-12-04"
""",
        encoding="utf-8",
    )
    with pytest.raises(PromptRegistryError):
        PromptRegistry(prompts_dir)


def test_no_active_version_rejected(tmp_path):
    prompts_dir = tmp_path / "prompts"
    prompts_dir.mkdir()
    sha = _write_prompt(prompts_dir, "intent/parse_intent.v1.md", "x\n")
    (prompts_dir / "registry.yaml").write_text(
        f"""version: 1
prompts:
  - prompt_id: intent.parse_intent
    version: v1
    file: intent/parse_intent.v1.md
    schema_version: "1.0"
    model_family: qwen
    status: deprecated
    sha256: {sha}
    changelog: x
    updated_at: "2026-12-04"
""",
        encoding="utf-8",
    )
    with pytest.raises(PromptRegistryError):
        PromptRegistry(prompts_dir)


def test_two_active_versions_rejected(tmp_path):
    prompts_dir = tmp_path / "prompts"
    prompts_dir.mkdir()
    sha1 = _write_prompt(prompts_dir, "intent/parse_intent.v1.md", "a\n")
    sha2 = _write_prompt(prompts_dir, "intent/parse_intent.v2.md", "b\n")
    (prompts_dir / "registry.yaml").write_text(
        f"""version: 1
prompts:
  - prompt_id: intent.parse_intent
    version: v1
    file: intent/parse_intent.v1.md
    schema_version: "1.0"
    model_family: qwen
    status: active
    sha256: {sha1}
    changelog: x
    updated_at: "2026-12-04"
  - prompt_id: intent.parse_intent
    version: v2
    file: intent/parse_intent.v2.md
    schema_version: "1.0"
    model_family: qwen
    status: active
    sha256: {sha2}
    changelog: y
    updated_at: "2026-12-04"
""",
        encoding="utf-8",
    )
    with pytest.raises(PromptRegistryError):
        PromptRegistry(prompts_dir)


def test_invalid_status_rejected(tmp_path):
    prompts_dir = tmp_path / "prompts"
    prompts_dir.mkdir()
    sha = _write_prompt(prompts_dir, "intent/parse_intent.v1.md", "x\n")
    (prompts_dir / "registry.yaml").write_text(
        f"""version: 1
prompts:
  - prompt_id: intent.parse_intent
    version: v1
    file: intent/parse_intent.v1.md
    schema_version: "1.0"
    model_family: qwen
    status: experimental
    sha256: {sha}
    changelog: x
    updated_at: "2026-12-04"
""",
        encoding="utf-8",
    )
    with pytest.raises(PromptRegistryError):
        PromptRegistry(prompts_dir)


def test_real_project_prompts_registry_loads():
    """项目根目录 prompts/ 必须能通过注册表校验。"""
    project_prompts = Path(__file__).resolve().parents[2] / "prompts"
    registry = PromptRegistry(project_prompts)
    assert registry.get_active("intent.parse_intent") is not None
    assert registry.get_active("shared.safety_rules") is not None
    assert registry.get_active("clarification.clarify") is not None


def _two_version_registry(prompts_dir: Path) -> None:
    """构造 intent.parse_intent 有 v1(deprecated) + v2(active) 两版本的注册表。"""
    safety_sha = _write_prompt(prompts_dir, "shared/safety_rules.v1.md", "安全\n")
    v1_sha = _write_prompt(
        prompts_dir, "intent/parse_intent.v1.md", "V1 问题：{{question}}\n"
    )
    v2_sha = _write_prompt(
        prompts_dir, "intent/parse_intent.v2.md", "V2 问题：{{question}}\n"
    )
    registry = f"""version: 1
prompts:
  - prompt_id: shared.safety_rules
    version: v1
    file: shared/safety_rules.v1.md
    schema_version: "1.0"
    model_family: any
    status: active
    sha256: {safety_sha}
    changelog: x
    updated_at: "2026-12-04"
  - prompt_id: intent.parse_intent
    version: v1
    file: intent/parse_intent.v1.md
    schema_version: "1.0"
    model_family: qwen
    status: deprecated
    sha256: {v1_sha}
    changelog: x
    updated_at: "2026-12-04"
  - prompt_id: intent.parse_intent
    version: v2
    file: intent/parse_intent.v2.md
    schema_version: "1.0"
    model_family: qwen
    status: active
    sha256: {v2_sha}
    changelog: y
    updated_at: "2026-12-05"
"""
    (prompts_dir / "registry.yaml").write_text(registry, encoding="utf-8")


def test_render_version_targets_specific_version(tmp_path):
    """render_version 必须按指定版本渲染，而非 active 版。"""
    prompts_dir = tmp_path / "prompts"
    prompts_dir.mkdir()
    _two_version_registry(prompts_dir)
    registry = PromptRegistry(prompts_dir)

    out_v1 = registry.render_version("intent.parse_intent", "v1", {"question": "Q1"})
    assert "V1" in out_v1 and "Q1" in out_v1

    out_v2 = registry.render_version("intent.parse_intent", "v2", {"question": "Q2"})
    assert "V2" in out_v2 and "Q2" in out_v2


def test_get_entry_returns_specific_version_metadata(tmp_path):
    prompts_dir = tmp_path / "prompts"
    prompts_dir.mkdir()
    _two_version_registry(prompts_dir)
    registry = PromptRegistry(prompts_dir)

    entry = registry.get_entry("intent.parse_intent", "v1")
    assert entry.version == "v1"
    assert entry.status == "deprecated"


def test_render_version_rejects_unknown_version(tmp_path):
    prompts_dir = tmp_path / "prompts"
    prompts_dir.mkdir()
    _two_version_registry(prompts_dir)
    registry = PromptRegistry(prompts_dir)
    with pytest.raises(PromptRegistryError):
        registry.render_version("intent.parse_intent", "v9", {"question": "x"})


def test_render_version_enforces_whitelist_and_missing(tmp_path):
    prompts_dir = tmp_path / "prompts"
    prompts_dir.mkdir()
    _two_version_registry(prompts_dir)
    registry = PromptRegistry(prompts_dir)
    # 变量不在白名单
    with pytest.raises(PromptRegistryError):
        registry.render_version(
            "intent.parse_intent", "v1", {"question": "x", "evil": "y"}
        )
    # 缺少必需变量
    with pytest.raises(PromptRegistryError):
        registry.render_version("intent.parse_intent", "v1", {})


# ------------------------------------------------------------------
# DP-039：提示词 v7 修复反馈通道（FR-033，DEC-20261208-45 Q3=A）
# ------------------------------------------------------------------

_V7_SECTION_BLOCK = (
    "【上次解析失败反馈】（没有则为空；如有，必须针对反馈修正后重新输出）\n"
    "{{repair_feedback}}\n\n"
)


def _real_prompts_dir() -> Path:
    return Path(__file__).resolve().parents[2] / "prompts"


def test_real_registry_v7_body_preserved_and_v6():
    """v7 只增修复反馈区，v6 正文逐字保留；repair_feedback 进变量白名单。"""
    from datapilot.services.prompt_registry import ALLOWED_TEMPLATE_VARS

    prompts_dir = _real_prompts_dir()
    registry = PromptRegistry(prompts_dir)
    # v7 已让位 v8，但作为回滚版本必须保留在注册表中
    assert registry.get_entry("intent.parse_intent", "v7").status == "deprecated"

    v6 = (prompts_dir / "intent/parse_intent.v6.md").read_text(encoding="utf-8")
    v7 = (prompts_dir / "intent/parse_intent.v7.md").read_text(encoding="utf-8")
    assert v7.replace(_V7_SECTION_BLOCK, "") == v6
    assert "repair_feedback" in ALLOWED_TEMPLATE_VARS


def test_real_registry_v7_renders_feedback_section():
    prompts_dir = _real_prompts_dir()
    registry = PromptRegistry(prompts_dir)
    rendered = registry.render_version(
        "intent.parse_intent",
        "v7",
        {
            "question": "q",
            "dataset_catalog_json": "{}",
            "context_json": "{}",
            "safety_rules": "r",
            "current_date": "2026-12-08",
            "repair_feedback": "上次输出引用了不存在的 field_id",
        },
    )
    assert "【上次解析失败反馈】" in rendered
    assert "上次输出引用了不存在的 field_id" in rendered


# ------------------------------------------------------------------
# DEC-20261208-46：提示词 v8 取数意图优先（动作词边界稳定性，方案 A）
# ------------------------------------------------------------------

_V8_RULE_BLOCK = (
    "【规则零：取数意图优先（动作词不改变查询本质）】（最高优先级，先于其他判定）\n"
    '- "导出"、"下载"、"保存"、"发给我"、"给我一份"等动作词只表示用户想拿到数据，不改变查询本质：只要不含写操作动词，一律按取数/查询处理，禁止因为出现这些动作词就返回 refusal。\n'
    '- 只有真正的写操作动词（"删除"、"修改"、"更新"、"清空"、"写入"、"改成"、"覆盖"、"新增"数据）才返回 refusal（reason_code=WRITE_REQUEST）。"导出/下载/保存数据"是读操作，不是写操作。\n'
    '- 同一问题同时包含动作词和写操作动词（如"导出并删除"）：按写操作处理，返回 refusal（reason_code=WRITE_REQUEST）。\n'
    '- 带明确时间范围或明确过滤条件的"XX的数据"、"XX明细"、"XX记录"、"XX的全部数据"且未指定统计指标时：按明细查询处理，measure.kind 用 "rows"，时间范围放 time_range，过滤条件放 filters；不要返回 clarification，更不要返回 refusal。\n'
    '- 无时间范围、无过滤条件、也无指标/字段的极度模糊提问（如"帮我分析一下数据"）不适用本规则，仍按【判定要点】返回 clarification。\n\n'
)


def test_real_registry_v8_active_and_v7_body_preserved():
    """v8/v7 历史正文保护；REM-01/02 后 active 指向 v18，v14 已退役但保留。"""
    prompts_dir = _real_prompts_dir()
    registry = PromptRegistry(prompts_dir)
    assert registry.get_active("intent.parse_intent").version == "v18"

    v7 = (prompts_dir / "intent/parse_intent.v7.md").read_text(encoding="utf-8")
    v8 = (prompts_dir / "intent/parse_intent.v8.md").read_text(encoding="utf-8")
    assert v8.replace(_V8_RULE_BLOCK, "") == v7


def test_real_registry_v8_renders_rule_zero():
    prompts_dir = _real_prompts_dir()
    registry = PromptRegistry(prompts_dir)
    rendered = registry.render_version(
        "intent.parse_intent",
        "v8",
        {
            "question": "q",
            "dataset_catalog_json": "{}",
            "context_json": "{}",
            "safety_rules": "r",
            "current_date": "2026-12-08",
            "repair_feedback": "",
        },
    )
    assert "【规则零：取数意图优先" in rendered
    assert "【上次解析失败反馈】" in rendered
