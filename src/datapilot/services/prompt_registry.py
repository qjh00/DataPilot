"""提示词注册表：集中登记、SHA-256 校验、版本切换与白名单变量渲染。"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

ALLOWED_TEMPLATE_VARS = frozenset(
    {
        "question",
        "dataset_catalog_json",
        "context_json",
        "safety_rules",
        "current_date",
        "repair_feedback",  # DP-039：FR-033 修复反馈（parse_intent v7）
        "relations",  # DP-054：V1.2 关联清单（parse_intent v9）
        # DP-108（DEC-20261210-87 既有缺陷修复）：受限解释/报告解读模板变量
        "user_question",
        "result_summary_json",
        "report_summary_json",
    }
)
VALID_STATUSES = {"active", "deprecated"}
PLACEHOLDER_RE = re.compile(r"\{\{\s*([a-zA-Z_][a-zA-Z0-9_]*)\s*\}\}")
REQUIRED_ENTRY_KEYS = (
    "prompt_id",
    "version",
    "file",
    "schema_version",
    "model_family",
    "status",
    "sha256",
    "changelog",
    "updated_at",
)


class PromptRegistryError(Exception):
    """提示词注册表结构、哈希或模板变量非法。"""


@dataclass(frozen=True, slots=True)
class PromptEntry:
    prompt_id: str
    version: str
    file: str
    schema_version: str
    model_family: str
    status: str
    sha256: str
    changelog: str
    updated_at: str


class PromptRegistry:
    """只读加载 prompts/registry.yaml；业务代码不得内联提示词。"""

    def __init__(self, prompts_dir: Path) -> None:
        self._prompts_dir = Path(prompts_dir).resolve()
        self._entries: dict[tuple[str, str], PromptEntry] = {}
        self._active: dict[str, PromptEntry] = {}
        self._load()

    @property
    def prompts_dir(self) -> Path:
        return self._prompts_dir

    def entries(self) -> list[PromptEntry]:
        return list(self._entries.values())

    def get_active(self, prompt_id: str) -> PromptEntry:
        if prompt_id not in self._active:
            raise PromptRegistryError(f"没有启用版本: {prompt_id!r}")
        return self._active[prompt_id]

    def render(self, prompt_id: str, variables: dict[str, str]) -> str:
        return self._render_entry(self.get_active(prompt_id), variables)

    def render_version(
        self, prompt_id: str, version: str, variables: dict[str, str]
    ) -> str:
        """按指定版本渲染（而非 active 版），用于历史基线复现。"""
        return self._render_entry(self.get_entry(prompt_id, version), variables)

    def get_entry(self, prompt_id: str, version: str) -> PromptEntry:
        entry = self._entries.get((prompt_id, version))
        if entry is None:
            raise PromptRegistryError(f"找不到提示词版本: {prompt_id}@{version}")
        return entry

    def _render_entry(self, entry: PromptEntry, variables: dict[str, str]) -> str:
        unknown_vars = set(variables) - ALLOWED_TEMPLATE_VARS
        if unknown_vars:
            raise PromptRegistryError(
                f"模板变量不在白名单: {sorted(unknown_vars)}"
            )

        text = self._read_text(entry)
        placeholders = PLACEHOLDER_RE.findall(text)
        missing = [name for name in placeholders if name not in variables]
        if missing:
            raise PromptRegistryError(
                f"缺少模板变量值: {sorted(set(missing))}"
            )

        def _replace(match: re.Match[str]) -> str:
            name = match.group(1)
            if name not in ALLOWED_TEMPLATE_VARS:
                raise PromptRegistryError(
                    f"模板占位符不在白名单: {name!r}"
                )
            return str(variables[name])

        return PLACEHOLDER_RE.sub(_replace, text)

    def render_safety_rules(self) -> str:
        return self.render("shared.safety_rules", {})

    def _read_text(self, entry: PromptEntry) -> str:
        return (self._prompts_dir / entry.file).read_text(encoding="utf-8")

    def _load(self) -> None:
        registry_path = self._prompts_dir / "registry.yaml"
        if not registry_path.is_file():
            raise PromptRegistryError(f"找不到注册表: {registry_path}")

        try:
            data = yaml.safe_load(registry_path.read_text(encoding="utf-8"))
        except yaml.YAMLError as exc:  # pragma: no cover - 解析错误路径
            raise PromptRegistryError(f"注册表 YAML 解析失败: {exc}") from exc

        if not isinstance(data, dict) or data.get("version") != 1:
            raise PromptRegistryError("注册表 version 必须为 1")
        raw_entries = data.get("prompts")
        if not isinstance(raw_entries, list) or not raw_entries:
            raise PromptRegistryError("注册表 prompts 必须是非空列表")

        active_counts: dict[str, int] = {}
        for raw in raw_entries:
            entry = self._parse_entry(raw)
            key = (entry.prompt_id, entry.version)
            if key in self._entries:
                raise PromptRegistryError(
                    f"重复的 (prompt_id, version): {key}"
                )
            self._entries[key] = entry
            if entry.status == "active":
                active_counts[entry.prompt_id] = active_counts.get(entry.prompt_id, 0) + 1
                self._active[entry.prompt_id] = entry

        for prompt_id, count in active_counts.items():
            if count > 1:
                raise PromptRegistryError(
                    f"{prompt_id!r} 存在多个 active 版本，只能有一个"
                )

        # 每条记录都必须存在 active 版本（否则无法回退/复现基线）
        all_ids = {pid for (pid, _v) in self._entries}
        missing_active = all_ids - set(self._active)
        if missing_active:
            raise PromptRegistryError(
                f"以下提示词缺少 active 版本: {sorted(missing_active)}"
            )

    def _parse_entry(self, raw: Any) -> PromptEntry:
        if not isinstance(raw, dict):
            raise PromptRegistryError("注册表条目必须是映射")
        missing = [k for k in REQUIRED_ENTRY_KEYS if k not in raw]
        if missing:
            raise PromptRegistryError(f"注册表条目缺少字段: {missing}")

        status = str(raw["status"])
        if status not in VALID_STATUSES:
            raise PromptRegistryError(
                f"非法 status: {status!r}，允许: {sorted(VALID_STATUSES)}"
            )

        file_rel = str(raw["file"])
        file_path = (self._prompts_dir / file_rel).resolve()
        try:
            file_path.relative_to(self._prompts_dir)
        except ValueError as exc:
            raise PromptRegistryError(
                f"提示词文件路径越界: {file_rel!r}"
            ) from exc

        if not file_path.is_file():
            raise PromptRegistryError(f"提示词文件不存在: {file_rel!r}")

        actual_sha = hashlib.sha256(file_path.read_bytes()).hexdigest()
        expected_sha = str(raw["sha256"]).lower()
        if actual_sha != expected_sha:
            raise PromptRegistryError(
                f"SHA-256 不匹配: {raw['prompt_id']}@{raw['version']}"
            )

        return PromptEntry(
            prompt_id=str(raw["prompt_id"]),
            version=str(raw["version"]),
            file=file_rel,
            schema_version=str(raw["schema_version"]),
            model_family=str(raw["model_family"]),
            status=status,
            sha256=expected_sha,
            changelog=str(raw["changelog"]),
            updated_at=str(raw["updated_at"]),
        )
