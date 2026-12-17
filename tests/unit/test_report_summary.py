"""DP-108 unit: FR-068 受限报告解读（TC-RP-05，BR-115/116/121）。

规则：
- 模型只许写每槽位 1~2 句解读；文本中每个数字必须命中数值集合（±0.01 双校验）
- 任何编造数字 / 未知槽位 / 缺槽位 / JSON 非法 → 整体丢弃，降级原因返回
- 网关异常 → 降级；无网关/无槽位 → no_model；降级只返回原因，不抛异常
- 解读提示词走 PromptRegistry（report.summarize v1，注册表 + SHA-256 校验）
"""

from __future__ import annotations

import json

import pytest

from datapilot.infrastructure.model.gateway import ModelResult
from datapilot.services.report_summary_service import ReportSummaryService

SLOTS = [
    {"slot_id": "T-01", "name": "销售额", "current": 500.0, "previous": 150.0, "change": 233.3},
]


class FakeGateway:
    """假模型网关（测试替身，零 API）。"""

    def __init__(self, raw_text: str | None = None, exc: Exception | None = None):
        self.raw_text = raw_text
        self.exc = exc
        self.calls: list[str] = []

    def summarize_report(self, report_summary_json: str, *, timeout_seconds: int = 90):
        self.calls.append(report_summary_json)
        if self.exc is not None:
            raise self.exc
        return ModelResult(
            output=None,
            model_id="fake",
            prompt_id="report.summarize",
            prompt_version="v1",
            prompt_sha256="0" * 64,
            duration_ms=1,
            usage={},
            raw_text=self.raw_text or "",
        )


def _service(gateway) -> ReportSummaryService:
    return ReportSummaryService(gateway=gateway, timeout_seconds=5)


def _valid_raw() -> str:
    return (
        '{"schema_version": "1.0", "sections": '
        '[{"slot_id": "T-01", "text": "本期销售额 500.0，上期 150.0，环比上升 233.3%。"}]}'
    )


class TestAcceptance:
    def test_valid_summary_accepted(self) -> None:
        gw = FakeGateway(raw_text=_valid_raw())
        summary, reason, _meta =_service(gw).generate_and_validate(
            report_id="r1", slot_results=SLOTS
        )
        assert reason is None
        assert summary is not None
        assert summary.sections[0].slot_id == "T-01"
        assert "500.0" in summary.sections[0].text

    def test_display_rounded_number_grounded(self) -> None:
        # 原始值 42.857142857（展示口径 42.86）：文本引用 42.86 应判有据
        slots = [
            {"slot_id": "T-05", "name": "退货率", "current": 42.857142857, "previous": None, "change": None}
        ]
        raw = (
            '{"schema_version": "1.0", "sections": '
            '[{"slot_id": "T-05", "text": "本期退货率 42.86%。"}]}'
        )
        summary, reason, _meta =_service(FakeGateway(raw_text=raw)).generate_and_validate(
            report_id="r1", slot_results=slots
        )
        assert reason is None
        assert summary is not None


class TestSlotScopedValidation:
    def test_signed_change_allows_explicit_decline_magnitude(self) -> None:
        slots = [
            {"slot_id": "T-01", "name": "销售额", "current": 110100.63,
             "previous": 112006.28, "change": -1.7},
        ]
        raw = json.dumps({
            "schema_version": "1.0",
            "sections": [{"slot_id": "T-01", "text": "本期销售额 110100.63，环比下降 1.7%。"}],
        }, ensure_ascii=False)
        summary, reason, _meta = _service(FakeGateway(raw_text=raw)).generate_and_validate(
            report_id="r1", slot_results=slots
        )
        assert reason is None
        assert summary is not None

    def test_august_month_values_accept_direction_wording_per_slot(self) -> None:
        slots = [
            {"slot_id": "T-01", "name": "销售额", "current": 110100.63,
             "previous": 112006.28, "change": -1.7},
            {"slot_id": "T-02", "name": "订单数", "current": 636.0,
             "previous": 675.0, "change": -5.8},
            {"slot_id": "T-03", "name": "客单价", "current": 173.11419811320755,
             "previous": 165.93522962962962, "change": 4.3},
            {"slot_id": "T-05", "name": "退货率", "current": 10.80797481636936,
             "previous": 14.129353233830846, "change": -23.5},
        ]
        texts = {
            "T-01": "本期销售额 110100.63，环比下降 1.7%。",
            "T-02": "本期订单数 636.0，环比下降 5.8%。",
            "T-03": "本期客单价 173.11，环比上升 4.3%。",
            "T-05": "本期退货率 10.81，环比下降 23.5%。",
        }
        raw = json.dumps({
            "schema_version": "1.0",
            "sections": [{"slot_id": s["slot_id"], "text": texts[s["slot_id"]]} for s in slots],
        }, ensure_ascii=False)
        summary, reason, _meta = _service(FakeGateway(raw_text=raw)).generate_and_validate(
            report_id="month-2026-08", slot_results=slots
        )
        assert reason is None
        assert summary is not None
        assert len(summary.sections) == 4

    def test_one_bad_slot_only_degrades_that_slot(self) -> None:
        slots = [
            {"slot_id": "T-01", "name": "销售额", "current": 500.0,
             "previous": 150.0, "change": 233.3},
            {"slot_id": "T-02", "name": "订单数", "current": 2.0,
             "previous": 2.0, "change": 0.0},
        ]
        raw = json.dumps({
            "schema_version": "1.0",
            "sections": [
                {"slot_id": "T-01", "text": "本期销售额 99999 元。"},
                {"slot_id": "T-02", "text": "本期订单数 2。"},
            ],
        }, ensure_ascii=False)
        summary, reason, _meta = _service(FakeGateway(raw_text=raw)).generate_and_validate(
            report_id="r1", slot_results=slots
        )
        assert reason == "partial_validation_failed"
        assert summary is not None
        assert [(s.slot_id, s.text) for s in summary.sections] == [
            ("T-02", "本期订单数 2。")
        ]

    def test_other_slot_numbers_are_not_valid_for_current_slot(self) -> None:
        slots = [
            {"slot_id": "T-01", "name": "销售额", "current": 500.0,
             "previous": 150.0, "change": 233.3},
            {"slot_id": "T-02", "name": "订单数", "current": 2.0,
             "previous": 2.0, "change": 0.0},
        ]
        raw = json.dumps({
            "schema_version": "1.0",
            "sections": [
                {"slot_id": "T-01", "text": "本期销售额 2。"},
                {"slot_id": "T-02", "text": "本期订单数 2。"},
            ],
        }, ensure_ascii=False)
        summary, reason, _meta = _service(FakeGateway(raw_text=raw)).generate_and_validate(
            report_id="r1", slot_results=slots
        )
        assert reason == "partial_validation_failed"
        assert summary is not None
        assert [s.slot_id for s in summary.sections] == ["T-02"]


class TestRejection:
    def test_fabricated_number_discarded(self) -> None:
        raw = (
            '{"schema_version": "1.0", "sections": '
            '[{"slot_id": "T-01", "text": "本期销售额 99999 元。"}]}'
        )
        summary, reason, _meta =_service(FakeGateway(raw_text=raw)).generate_and_validate(
            report_id="r1", slot_results=SLOTS
        )
        assert summary is None
        assert reason == "validation_failed"

    def test_unknown_slot_discarded(self) -> None:
        raw = (
            '{"schema_version": "1.0", "sections": '
            '[{"slot_id": "T-99", "text": "本期销售额 500.0。"}]}'
        )
        summary, reason, _meta =_service(FakeGateway(raw_text=raw)).generate_and_validate(
            report_id="r1", slot_results=SLOTS
        )
        assert summary is None
        assert reason == "validation_failed"

    def test_missing_slot_discarded(self) -> None:
        slots = SLOTS + [
            {"slot_id": "T-02", "name": "订单数", "current": 2.0, "previous": 2.0, "change": 0.0}
        ]
        summary, reason, _meta =_service(FakeGateway(raw_text=_valid_raw())).generate_and_validate(
            report_id="r1", slot_results=slots
        )
        assert summary is None
        assert reason == "validation_failed"

    def test_invalid_json_discarded(self) -> None:
        summary, reason, _meta =_service(FakeGateway(raw_text="不是 JSON")).generate_and_validate(
            report_id="r1", slot_results=SLOTS
        )
        assert summary is None
        assert reason == "model_error"


class TestDegradation:
    def test_gateway_exception_degrades(self) -> None:
        gw = FakeGateway(exc=RuntimeError("boom"))
        summary, reason, _meta =_service(gw).generate_and_validate(
            report_id="r1", slot_results=SLOTS
        )
        assert summary is None
        # REM-03：未知异常不再冒充超时；真实超时由下面的专用用例覆盖。
        assert reason == "model_error"

    def test_timeout_exception_degrades_as_timeout(self) -> None:
        from datapilot.infrastructure.model.errors import ModelUnavailableError

        exc = ModelUnavailableError("timeout", kind="timeout")
        gw = FakeGateway(exc=exc)
        summary, reason, _meta =_service(gw).generate_and_validate(
            report_id="r1", slot_results=SLOTS
        )
        assert summary is None
        assert reason == "model_timeout"

    def test_no_gateway_returns_no_model(self) -> None:
        summary, reason, _meta =ReportSummaryService(gateway=None).generate_and_validate(
            report_id="r1", slot_results=SLOTS
        )
        assert summary is None
        assert reason == "no_model"

    def test_empty_slots_returns_no_model(self) -> None:
        summary, reason, _meta =_service(FakeGateway(raw_text=_valid_raw())).generate_and_validate(
            report_id="r1", slot_results=[]
        )
        assert summary is None
        assert reason == "no_model"

    def test_degradation_never_raises(self) -> None:
        """降级路径绝不抛异常（报告成功状态不受影响的前提）。"""
        for gw in (None, FakeGateway(exc=TimeoutError()), FakeGateway(raw_text="{}")):
            summary, reason, _meta =_service(gw).generate_and_validate(
                report_id="r1", slot_results=SLOTS
            )
            assert summary is None
            assert reason in {"no_model", "model_timeout", "model_error", "validation_failed"}


class TestRegistryContract:
    def test_report_summarize_registered_and_renderable(self) -> None:
        """注册表契约：REM-04 后 report.summarize v2 为 active，SHA-256 与变量渲染有效。"""
        from pathlib import Path

        from datapilot.services.prompt_registry import PromptRegistry

        prompts_dir = Path(__file__).resolve().parents[2] / "prompts"
        registry = PromptRegistry(prompts_dir)
        entry = registry.get_active("report.summarize")
        assert entry.version == "v2"
        assert "change_abs_pct" in (prompts_dir / entry.file).read_text(encoding="utf-8")
        text = registry.render(
            "report.summarize",
            {"report_summary_json": '{"slots": []}', "safety_rules": "RULES"},
        )
        assert '{"slots": []}' in text
        assert "RULES" in text
