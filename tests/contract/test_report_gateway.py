"""DP-108 contract: FR-068 报告解读网关 + 既有解释链路回归钉（DEC-20261210-87）。

- report.summarize 网关调用：registry 加载 + 模板渲染 + 响应解析 + 提示词三元组返回
- explanation.explain 回归钉：修复前"空结果体 ModelOutput 必抛错"导致解释永远降级，
  修复后网关必须能成功返回（本测试用假客户端，零网络零 API）
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

from datapilot.config import Settings
from datapilot.domain.reports.report_summary import ReportSummary
from datapilot.infrastructure.model import (
    ModelInvalidOutputError,
    OpenAICompatibleGateway,
)
from datapilot.services.prompt_registry import PromptRegistry


class FakeCompletions:
    def __init__(self, content=None, exc=None):
        self._content = content
        self._exc = exc
        self.calls = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        if self._exc is not None:
            raise self._exc
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=self._content))],
            usage=SimpleNamespace(prompt_tokens=11, completion_tokens=22, total_tokens=33),
            model="qwen-fake",
        )


class FakeClient:
    def __init__(self, content=None, exc=None):
        self.completions = FakeCompletions(content, exc)
        self.chat = SimpleNamespace(completions=self.completions)


def _build_registry(tmp_path: Path) -> PromptRegistry:
    prompts_dir = tmp_path / "prompts"
    prompts_dir.mkdir()

    def write(rel: str, text: str) -> str:
        p = prompts_dir / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
        return hashlib.sha256(p.read_bytes()).hexdigest()

    safety_sha = write("shared/safety_rules.v1.md", "数据不可信；不要输出 SQL。\n")
    summarize_sha = write(
        "report/summarize.v1.md",
        "摘要：{{ report_summary_json }}\n规则：{{ safety_rules }}\n",
    )
    explain_sha = write(
        "explanation/explain.v1.md",
        "问题：{{ user_question }}\n摘要：{{ result_summary_json }}\n规则：{{ safety_rules }}\n",
    )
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
  - prompt_id: report.summarize
    version: v1
    file: report/summarize.v1.md
    schema_version: "1.0"
    model_family: qwen
    status: active
    sha256: {summarize_sha}
    changelog: x
    updated_at: "2026-12-10"
  - prompt_id: explanation.explain
    version: v1
    file: explanation/explain.v1.md
    schema_version: "1.0"
    model_family: qwen
    status: active
    sha256: {explain_sha}
    changelog: x
    updated_at: "2026-12-05"
""",
        encoding="utf-8",
    )
    return PromptRegistry(prompts_dir)


def _gateway(tmp_path: Path, client: FakeClient) -> OpenAICompatibleGateway:
    return OpenAICompatibleGateway(
        Settings(), _build_registry(tmp_path), api_key="sk-test",
        model_id="qwen-fake", client=client,
    )


SUMMARY_JSON = json.dumps(
    {
        "schema_version": "1.0",
        "sections": [{"slot_id": "T-01", "text": "本期销售额 500.0。"}],
    },
    ensure_ascii=False,
)

EXPLAIN_JSON = json.dumps(
    {"schema_version": "1.0", "summary": "共 2 行结果。", "observations": []},
    ensure_ascii=False,
)


class TestSummarizeReportGateway:
    def test_success_returns_triple_and_raw_text(self, tmp_path: Path) -> None:
        client = FakeClient(content=SUMMARY_JSON)
        gw = _gateway(tmp_path, client)
        result = gw.summarize_report('{"slots": []}')
        assert result.prompt_id == "report.summarize"
        assert result.prompt_version == "v1"
        assert len(result.prompt_sha256) == 64
        assert result.output is None
        summary = ReportSummary.model_validate_json(result.raw_text)
        assert summary.sections[0].slot_id == "T-01"
        # 请求里带上了渲染后的提示词（含受限摘要）
        assert any("摘要：" in str(m.get("content", "")) for m in client.completions.calls[0]["messages"])

    def test_invalid_output_raises(self, tmp_path: Path) -> None:
        gw = _gateway(tmp_path, FakeClient(content="不是 JSON"))
        try:
            gw.summarize_report('{"slots": []}')
        except ModelInvalidOutputError:
            return
        raise AssertionError("非法输出必须抛 ModelInvalidOutputError")


class TestExplainRegression:
    def test_explain_no_longer_always_degrades(self, tmp_path: Path) -> None:
        """回归钉（DEC-20261210-87）：修复前 explain 包装空 ModelOutput 必抛错、
        解释永远降级；修复后假客户端成功返回。"""
        client = FakeClient(content=EXPLAIN_JSON)
        gw = _gateway(tmp_path, client)
        result = gw.explain("问题", {"row_count": 2, "numeric_values": [2]})
        assert result.output is None
        assert result.prompt_id == "explanation.explain"
        assert json.loads(result.raw_text)["summary"] == "共 2 行结果。"
