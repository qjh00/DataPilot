import json
from dataclasses import asdict

import pytest

from datapilot.config import KeyStatus


def test_reads_presence_without_exposing_values(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DASHSCOPE_API_KEY", "sk-test-secret-123456")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-deepseek-secret-999999")

    status = KeyStatus.from_environment()
    serialized = json.dumps(asdict(status), ensure_ascii=False)

    assert status.dashscope_configured is True
    assert status.deepseek_configured is True
    assert "sk-test-secret" not in serialized
    assert "sk-deepseek-secret" not in serialized
    assert "sk-test-secret" not in repr(status)


def test_blank_and_missing_keys_are_false(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DASHSCOPE_API_KEY", "   ")
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)

    status = KeyStatus.from_environment()

    assert status.dashscope_configured is False
    assert status.deepseek_configured is False


def test_configured_for_provider(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-test-secret-123456")

    status = KeyStatus.from_environment()

    assert status.configured_for("deepseek") is True
    assert status.configured_for("dashscope") is False


def test_configured_for_rejects_unknown_provider(monkeypatch: pytest.MonkeyPatch) -> None:
    status = KeyStatus.from_environment()

    with pytest.raises(ValueError):
        status.configured_for("unknown")
