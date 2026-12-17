"""REM-03：解释超时配置、异常分类与安全诊断的离线测试。"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from datapilot.config import Settings
from datapilot.infrastructure.model.errors import (
    ModelConfigurationError,
    ModelUnavailableError,
)
from datapilot.infrastructure.model.gateway import ModelResult
from datapilot.services.explanation_service import ExplanationService
from datapilot.services.report_summary_service import ReportSummaryService


def test_timeout_defaults_and_independent_report_setting(tmp_path: Path) -> None:
    settings = Settings(workspace_root=tmp_path)
    assert settings.explanation_timeout_seconds == 90
    assert settings.report_summary_timeout_seconds == 10

    changed = Settings(
        workspace_root=tmp_path,
        explanation_timeout_seconds=45,
        report_summary_timeout_seconds=20,
    )
    assert changed.explanation_timeout_seconds == 45
    assert changed.report_summary_timeout_seconds == 20


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("explanation_timeout_seconds", 2),
        ("explanation_timeout_seconds", 91),
        ("report_summary_timeout_seconds", 2),
        ("report_summary_timeout_seconds", 31),
    ],
)
def test_timeout_hard_limits(tmp_path: Path, field: str, value: int) -> None:
    with pytest.raises(ValidationError):
        Settings(workspace_root=tmp_path, **{field: value})


def _unavailable(kind: str) -> ModelUnavailableError:
    exc = ModelUnavailableError(kind)
    exc.kind = kind
    return exc


class _Gateway:
    def __init__(self, exc: Exception):
        self.exc = exc

    def explain(self, *_args, **_kwargs):
        raise self.exc

    def summarize_report(self, *_args, **_kwargs):
        raise self.exc


@pytest.mark.parametrize(
    ("exc", "expected_reason"),
    [
        (_unavailable("timeout"), "model_timeout"),
        (_unavailable("connection"), "model_unavailable"),
        (_unavailable("rate_limit"), "model_rate_limited"),
        (ModelConfigurationError("auth"), "model_config_error"),
        (RuntimeError("unexpected"), "model_error"),
    ],
)
def test_explanation_exception_maps_to_safe_stable_reason(
    exc: Exception, expected_reason: str
) -> None:
    service = ExplanationService(gateway=_Gateway(exc), timeout_seconds=90)
    explanation, reason = service.generate_and_validate(
        run_id="r1",
        user_question="金额多少",
        summary={"row_count": 1, "numeric_values": [1]},
    )
    assert explanation is None
    assert reason == expected_reason


class _ScriptedExplainGateway:
    def __init__(self, raw_text: str):
        self.raw_text = raw_text
        self.calls = []

    def explain(self, question, summary, *, timeout_seconds=90):
        self.calls.append((question, summary, timeout_seconds))
        return ModelResult(
            output=None,
            model_id="fake-model",
            prompt_id="explanation.explain",
            prompt_version="v1",
            prompt_sha256="b" * 64,
            duration_ms=1,
            usage={},
            raw_text=self.raw_text,
        )


def _explanation_json(summary: str, observations: list[str]) -> str:
    import json

    return json.dumps(
        {
            "schema_version": "1.0",
            "summary": summary,
            "observations": observations,
            "numeric_citations": [],
        },
        ensure_ascii=False,
    )


def _grouped_summary() -> dict:
    return {
        "row_count": 3,
        "numeric_values": [3, 100, 200, 300, 600],
        "coverage": {"mode": "all_rows", "total_rows": 3, "provided_rows": 3},
        "primary_dimension": "shop",
        "primary_numeric_column": "amount",
        "dimension_facts": [
            {"label": "JD", "value": 100},
            {"label": "TM", "value": 200},
            {"label": "PDD", "value": 300},
        ],
        "key_facts": {
            "row_count": 3,
            "sum": 600,
            "max": {"label": "PDD", "value": 300},
            "min": {"label": "JD", "value": 100},
        },
    }


def test_wrong_channel_amount_pair_degrades_without_model_retry() -> None:
    gateway = _ScriptedExplainGateway(
        _explanation_json("渠道金额如下", ["JD 的金额为 300。"])
    )
    service = ExplanationService(gateway=gateway)

    explanation, reason = service.generate_and_validate(
        run_id="r1",
        user_question="各渠道金额",
        summary=_grouped_summary(),
    )

    assert explanation is None
    assert reason == "validation_failed"
    assert len(gateway.calls) == 1


def test_total_only_sentence_passes_and_server_adds_coverage_notice() -> None:
    gateway = _ScriptedExplainGateway(
        _explanation_json("本次全部 3 行，金额合计 600。", [])
    )
    service = ExplanationService(gateway=gateway)

    explanation, reason = service.generate_and_validate(
        run_id="r1",
        user_question="各渠道金额",
        summary=_grouped_summary(),
    )

    assert reason is None
    assert explanation is not None
    assert any("全部 3 行" in item for item in explanation.observations)


def test_sample_coverage_notice_is_deterministic_even_if_model_omits_it() -> None:
    gateway = _ScriptedExplainGateway(
        _explanation_json("基于前三项", ["JD 的金额为 100。"])
    )
    service = ExplanationService(gateway=gateway)
    summary = _grouped_summary()
    summary.update(
        coverage={
            "mode": "sample_rows",
            "total_rows": 21,
            "provided_rows": 3,
            "omitted_rows": 18,
        }
    )

    explanation, reason = service.generate_and_validate(
        run_id="r1",
        user_question="各渠道金额",
        summary=summary,
    )

    assert reason is None
    assert explanation is not None
    assert any(
        "仅依据前 3 行样例，其余行未逐行解读" in item
        and "不可推断" in item
        for item in explanation.observations
    )


def test_report_exception_maps_to_safe_stable_reason() -> None:
    service = ReportSummaryService(
        gateway=_Gateway(_unavailable("rate_limit")),
        timeout_seconds=10,
    )
    summary, reason, _meta = service.generate_and_validate(
        report_id="report1",
        slot_results=[
            {"slot_id": "T-01", "name": "销售额", "current": 1.0, "previous": None, "change": None}
        ],
    )
    assert summary is None
    assert reason == "model_rate_limited"


class _Completions:
    def __init__(self, response):
        self._response = response
        self.kwargs = None

    def create(self, **kwargs):
        self.kwargs = kwargs
        return self._response


class _Client:
    def __init__(self, response):
        self.chat = SimpleNamespace(completions=_Completions(response))


def test_explain_passes_timeout_to_each_model_request(tmp_path: Path) -> None:
    from datapilot.infrastructure.model.openai_compatible_gateway import (
        OpenAICompatibleGateway,
    )
    from datapilot.services.prompt_registry import PromptRegistry

    response = SimpleNamespace(
        choices=[
            SimpleNamespace(
                message=SimpleNamespace(
                    content='{"schema_version":"1.0","summary":"金额 1","observations":[]}',
                    refusal=None,
                )
            )
        ],
        usage=None,
    )
    client = _Client(response)
    prompts = Path(__file__).resolve().parents[2] / "prompts"
    gateway = OpenAICompatibleGateway(
        Settings(workspace_root=tmp_path, model_provider="deepseek"),
        PromptRegistry(prompts),
        api_key="test-key",
        model_id="test-model",
        client=client,
    )

    result = gateway.explain("金额多少", {"numeric_values": [1]}, timeout_seconds=77)

    assert result.raw_text.startswith("{")
    assert client.chat.completions.kwargs["timeout"] == 77.0
