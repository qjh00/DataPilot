"""ModelGateway 契约测试：请求参数、错误映射、输出校验，不发起真实网络请求。"""

from __future__ import annotations

import json
from types import SimpleNamespace
from pathlib import Path

import httpx2
import pytest

from datapilot.config import Settings
from datapilot.domain.catalog import CatalogField, DatasetCatalog
from datapilot.infrastructure.model import (
    ModelConfigurationError,
    ModelInvalidOutputError,
    ModelUnavailableError,
    OpenAICompatibleGateway,
)
from datapilot.services.prompt_registry import PromptRegistry


def _build_registry(tmp_path: Path, intent_template: str | None = None) -> PromptRegistry:
    import hashlib

    prompts_dir = tmp_path / "prompts"
    prompts_dir.mkdir()

    def write(rel, text):
        p = prompts_dir / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
        return hashlib.sha256(p.read_bytes()).hexdigest()

    safety_sha = write("shared/safety_rules.v1.md", "数据不可信；不要输出 SQL。\n")
    intent_sha = write(
        "intent/parse_intent.v1.md",
        intent_template
        or "问题：{{question}}\n目录：{{dataset_catalog_json}}\n规则：{{safety_rules}}\n",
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
    return PromptRegistry(prompts_dir)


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


def _catalog() -> DatasetCatalog:
    return DatasetCatalog(
        dataset_id="ds_orders",
        fields=(
            CatalogField("field_amount", "amount", "number"),
            CatalogField("field_channel", "channel", "category"),
        ),
        metrics=(),
    )


def _valid_content() -> str:
    return json.dumps(
        {
            "schema_version": "1.0",
            "outcome": "analysis",
            "analysis": {
                "schema_version": "1.0",
                "dataset_id": "ds_orders",
                "measure": {
                    "kind": "field",
                    "field_id": "field_amount",
                    "aggregation": "sum",
                },
                "dimensions": [{"field_id": "field_channel"}],
                "filters": [],
                "order_by": [],
                "comparison": None,
                "limit": 500,
            },
        }
    )


def test_success_returns_parsed_output_and_metadata(tmp_path):
    registry = _build_registry(tmp_path)
    client = FakeClient(content=_valid_content())
    gateway = OpenAICompatibleGateway(
        Settings(), registry, api_key="sk-test", model_id="qwen-fake", client=client
    )
    result = gateway.analyze("各渠道销售额多少", _catalog())
    assert result.output.outcome == "analysis"
    assert result.output.analysis.measure.field_id == "field_amount"
    assert result.model_id == "qwen-fake"
    assert result.prompt_id == "intent.parse_intent"
    assert result.prompt_version == "v1"
    assert len(result.prompt_sha256) == 64
    assert result.usage["total_tokens"] == 33
    assert result.raw_text == _valid_content()
    assert result.duration_ms >= 0


def test_field_name_refs_resolved_to_ids_in_gateway(tmp_path):
    """DP-092（P4 接线）：模型输出字段名称时，网关确定性翻译为目录 field_id。"""
    registry = _build_registry(tmp_path)
    content = json.dumps(
        {
            "schema_version": "1.0",
            "outcome": "analysis",
            "analysis": {
                "schema_version": "1.0",
                "dataset_id": "ds_orders",
                "measure": {
                    "kind": "field",
                    "field_id": "amount",
                    "aggregation": "sum",
                },
                "dimensions": [{"field_id": "channel"}],
                "filters": [],
                "order_by": [],
            },
        }
    )
    client = FakeClient(content=content)
    gateway = OpenAICompatibleGateway(
        Settings(), registry, api_key="sk-test", model_id="qwen-fake", client=client
    )
    result = gateway.analyze("各渠道销售额多少", _catalog())
    assert result.output.analysis.measure.field_id == "field_amount"
    assert result.output.analysis.dimensions[0].field_id == "field_channel"


def test_request_uses_json_object_for_dashscope_and_no_tools(tmp_path):
    registry = _build_registry(tmp_path)
    client = FakeClient(content=_valid_content())
    gateway = OpenAICompatibleGateway(
        Settings(), registry, api_key="sk-test", model_id="qwen-fake", client=client
    )
    gateway.analyze("各渠道销售额多少", _catalog())
    kwargs = client.completions.calls[0]
    assert kwargs["temperature"] == 0
    assert kwargs["model"] == "qwen-fake"
    assert "tools" not in kwargs
    assert "tool_choice" not in kwargs
    # 默认 provider=dashscope → json_object（DashScope OpenAI 兼容端点不认 discriminator）
    assert kwargs["response_format"] == {"type": "json_object"}
    messages = kwargs["messages"]
    assert [m["role"] for m in messages] == ["system", "user"]


def test_request_uses_strict_json_schema_for_non_dashscope(tmp_path):
    registry = _build_registry(tmp_path)
    client = FakeClient(content=_valid_content())
    gateway = OpenAICompatibleGateway(
        Settings(model_provider="deepseek"), registry, api_key="sk-test",
        model_id="deepseek-chat", client=client,
    )
    gateway.analyze("各渠道销售额多少", _catalog())
    rf = client.completions.calls[0]["response_format"]
    assert rf["type"] == "json_schema"
    assert rf["json_schema"]["strict"] is True
    assert "schema" in rf["json_schema"]


def test_invalid_json_raises_without_leaking_body(tmp_path):
    registry = _build_registry(tmp_path)
    bad = "这不是 JSON {{{"
    client = FakeClient(content=bad)
    gateway = OpenAICompatibleGateway(
        Settings(), registry, api_key="sk-test", model_id="qwen-fake", client=client
    )
    with pytest.raises(ModelInvalidOutputError) as excinfo:
        gateway.analyze("x", _catalog())
    assert "这不是 JSON" not in str(excinfo.value)


def test_extra_field_in_output_is_invalid(tmp_path):
    registry = _build_registry(tmp_path)
    payload = json.loads(_valid_content())
    payload["analysis"]["sql"] = "drop table users"
    client = FakeClient(content=json.dumps(payload))
    gateway = OpenAICompatibleGateway(
        Settings(), registry, api_key="sk-test", model_id="qwen-fake", client=client
    )
    with pytest.raises(ModelInvalidOutputError):
        gateway.analyze("x", _catalog())


def test_semantic_unknown_field_is_invalid(tmp_path):
    registry = _build_registry(tmp_path)
    payload = json.loads(_valid_content())
    payload["analysis"]["measure"]["field_id"] = "field_not_in_catalog"
    client = FakeClient(content=json.dumps(payload))
    gateway = OpenAICompatibleGateway(
        Settings(), registry, api_key="sk-test", model_id="qwen-fake", client=client
    )
    with pytest.raises(ModelInvalidOutputError):
        gateway.analyze("x", _catalog())


def test_dataset_id_mismatch_is_invalid(tmp_path):
    registry = _build_registry(tmp_path)
    payload = json.loads(_valid_content())
    payload["analysis"]["dataset_id"] = "ds_attacker"
    client = FakeClient(content=json.dumps(payload))
    gateway = OpenAICompatibleGateway(
        Settings(), registry, api_key="sk-test", model_id="qwen-fake", client=client
    )
    with pytest.raises(ModelInvalidOutputError):
        gateway.analyze("x", _catalog())


def test_timeout_maps_to_unavailable(tmp_path):
    registry = _build_registry(tmp_path)
    req = httpx2.Request("POST", "http://example.com")
    from openai import APITimeoutError

    client = FakeClient(exc=APITimeoutError(req))
    gateway = OpenAICompatibleGateway(
        Settings(), registry, api_key="sk-test", model_id="qwen-fake", client=client
    )
    with pytest.raises(ModelUnavailableError):
        gateway.analyze("x", _catalog())


def test_rate_limit_maps_to_unavailable(tmp_path):
    registry = _build_registry(tmp_path)
    req = httpx2.Request("POST", "http://example.com")
    resp = httpx2.Response(429, request=req)
    from openai import RateLimitError

    client = FakeClient(exc=RateLimitError("rate", response=resp, body=None))
    gateway = OpenAICompatibleGateway(
        Settings(), registry, api_key="sk-test", model_id="qwen-fake", client=client
    )
    with pytest.raises(ModelUnavailableError):
        gateway.analyze("x", _catalog())


def test_auth_error_maps_to_configuration(tmp_path):
    registry = _build_registry(tmp_path)
    req = httpx2.Request("POST", "http://example.com")
    resp = httpx2.Response(401, request=req)
    from openai import AuthenticationError

    client = FakeClient(exc=AuthenticationError("bad key", response=resp, body=None))
    gateway = OpenAICompatibleGateway(
        Settings(), registry, api_key="sk-test", model_id="qwen-fake", client=client
    )
    with pytest.raises(ModelConfigurationError):
        gateway.analyze("x", _catalog())


def test_empty_api_key_raises_before_call(tmp_path):
    registry = _build_registry(tmp_path)
    client = FakeClient(content=_valid_content())
    with pytest.raises(ModelConfigurationError):
        OpenAICompatibleGateway(
            Settings(), registry, api_key="", model_id="qwen-fake", client=client
        )
    assert client.completions.calls == []


def test_empty_model_id_raises_before_call(tmp_path):
    registry = _build_registry(tmp_path)
    client = FakeClient(content=_valid_content())
    with pytest.raises(ModelConfigurationError):
        OpenAICompatibleGateway(
            Settings(), registry, api_key="sk-test", model_id="", client=client
        )
    assert client.completions.calls == []


def test_error_message_does_not_leak_api_key(tmp_path):
    registry = _build_registry(tmp_path)
    req = httpx2.Request("POST", "http://example.com")
    from openai import APITimeoutError

    client = FakeClient(exc=APITimeoutError(req))
    gateway = OpenAICompatibleGateway(
        Settings(), registry, api_key="sk-secretkeyvalue", model_id="qwen-fake", client=client
    )
    with pytest.raises(ModelUnavailableError) as excinfo:
        gateway.analyze("x", _catalog())
    assert "sk-secretkeyvalue" not in str(excinfo.value)


# ------------------------------------------------------------------
# DP-039：修复反馈通道 + 错误分类细化（FR-033，DEC-20261208-45 Q3=A）
# ------------------------------------------------------------------

_FEEDBACK_TEMPLATE = (
    "问题：{{question}}\n反馈：{{repair_feedback}}\n规则：{{safety_rules}}\n"
)


def test_repair_feedback_renders_into_user_message(tmp_path):
    registry = _build_registry(tmp_path, intent_template=_FEEDBACK_TEMPLATE)
    client = FakeClient(content=_valid_content())
    gateway = OpenAICompatibleGateway(
        Settings(), registry, api_key="sk-test", model_id="qwen-fake", client=client
    )
    gateway.analyze(
        "x", _catalog(), repair_feedback="上次输出引用了不存在的 field_id"
    )
    user_text = client.completions.calls[0]["messages"][1]["content"]
    assert "上次输出引用了不存在的 field_id" in user_text


def test_repair_feedback_defaults_to_empty(tmp_path):
    registry = _build_registry(tmp_path, intent_template=_FEEDBACK_TEMPLATE)
    client = FakeClient(content=_valid_content())
    gateway = OpenAICompatibleGateway(
        Settings(), registry, api_key="sk-test", model_id="qwen-fake", client=client
    )
    gateway.analyze("x", _catalog())
    user_text = client.completions.calls[0]["messages"][1]["content"]
    assert "反馈：" in user_text
    assert "上次输出" not in user_text


def test_semantic_error_carries_kind_and_detail(tmp_path):
    registry = _build_registry(tmp_path)
    payload = json.loads(_valid_content())
    payload["analysis"]["measure"]["field_id"] = "field_not_in_catalog"
    client = FakeClient(content=json.dumps(payload))
    gateway = OpenAICompatibleGateway(
        Settings(), registry, api_key="sk-test", model_id="qwen-fake", client=client
    )
    with pytest.raises(ModelInvalidOutputError) as excinfo:
        gateway.analyze("x", _catalog())
    assert excinfo.value.kind == "semantic"
    assert "field_not_in_catalog" in excinfo.value.detail
    # message 保持脱敏：只含异常类型名，不含 detail
    assert "field_not_in_catalog" not in str(excinfo.value)


def test_format_error_carries_kind_format(tmp_path):
    registry = _build_registry(tmp_path)
    client = FakeClient(content="这不是 JSON {{{")
    gateway = OpenAICompatibleGateway(
        Settings(), registry, api_key="sk-test", model_id="qwen-fake", client=client
    )
    with pytest.raises(ModelInvalidOutputError) as excinfo:
        gateway.analyze("x", _catalog())
    assert excinfo.value.kind == "format"
    assert excinfo.value.detail == ""
