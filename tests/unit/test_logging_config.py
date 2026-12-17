import json
import logging
from pathlib import Path

from datapilot.logging_config import JsonFormatter, configure_logging


def _read_json_lines(path: Path) -> list[dict]:
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def test_json_log_redacts_secret_and_drops_unknown_fields(tmp_path: Path) -> None:
    runtime = configure_logging(tmp_path / "logs", level="INFO")
    try:
        logger = logging.getLogger("datapilot")
        logger.info(
            "请求使用了 sk-test-secret-123456",
            extra={
                "event": "test.event",
                "request_id": "req-1",
                "password": "hunter2",
            },
        )
    finally:
        runtime.stop()

    entries = _read_json_lines(tmp_path / "logs" / "app.log")

    assert len(entries) == 1
    entry = entries[0]
    assert entry["event"] == "test.event"
    assert entry["request_id"] == "req-1"
    assert entry["level"] == "INFO"
    assert "password" not in entry

    serialized = json.dumps(entry, ensure_ascii=False)
    assert "hunter2" not in serialized
    assert "sk-test-secret-123456" not in serialized
    assert "[REDACTED]" in entry["message"]


def test_auxiliary_failure_safe_fields_are_whitelisted() -> None:
    record = logging.LogRecord(
        name="datapilot.report_summary", level=logging.WARNING, pathname=__file__,
        lineno=1, msg="report_summary_gateway_failed", args=(), exc_info=None,
    )
    record.event = "report_summary_gateway_failed"
    record.report_id = "r1"
    record.error_kind = "timeout"
    record.error_type = "APITimeoutError"
    record.timeout_seconds = 10
    record.ungrounded_count = 2
    record.model_raw_text = "must never be logged"

    entry = json.loads(JsonFormatter().format(record))

    assert entry["report_id"] == "r1"
    assert entry["error_kind"] == "timeout"
    assert entry["error_type"] == "APITimeoutError"
    assert entry["timeout_seconds"] == 10
    assert entry["ungrounded_count"] == 2
    assert "model_raw_text" not in entry
    assert "must never be logged" not in json.dumps(entry)
