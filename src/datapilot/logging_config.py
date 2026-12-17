from __future__ import annotations

import json
import logging
import re
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from logging.handlers import QueueHandler, QueueListener, RotatingFileHandler
from pathlib import Path
from queue import Queue
from typing import Any

ALLOWED_EXTRA_FIELDS = (
    "event",
    "request_id",
    "run_id",
    "report_id",
    "dataset_id",
    "slot_id",
    "duration_ms",
    "timeout_seconds",
    "error_code",
    "error_type",
    "error_kind",
    "ungrounded_count",
    "allowed_number_count",
    "model_call_id",
    "model_stage",
    "prompt_tokens",
    "completion_tokens",
    "total_tokens",
    "cached_tokens",
    "artifact_id",
    "state",
)

SECRET_PATTERN = re.compile(r"sk-[A-Za-z0-9_\-]{8,}", re.IGNORECASE)


def redact_text(value: str) -> str:
    """对常见 API Key 形式做兜底脱敏，不依赖读取真实密钥值。"""
    return SECRET_PATTERN.sub("[REDACTED]", value)


class JsonFormatter(logging.Formatter):
    """只输出白名单字段，避免任意 extra 泄露敏感信息。"""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.fromtimestamp(
                record.created, tz=timezone.utc
            ).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": redact_text(record.getMessage()),
        }

        for field in ALLOWED_EXTRA_FIELDS:
            if hasattr(record, field):
                payload[field] = getattr(record, field)

        if record.exc_info and record.exc_info[0] is not None:
            payload["exc_type"] = record.exc_info[0].__name__

        return json.dumps(payload, ensure_ascii=False)


@dataclass
class LoggingRuntime:
    listener: QueueListener
    handlers: tuple[logging.Handler, ...]

    def stop(self) -> None:
        self.listener.stop()
        for handler in self.handlers:
            handler.close()


def configure_logging(log_dir: Path, level: str = "INFO") -> LoggingRuntime:
    """配置 JSON 结构化日志；返回对象负责停止监听并关闭文件句柄。"""
    log_dir.mkdir(parents=True, exist_ok=True)

    logger = logging.getLogger("datapilot")
    logger.setLevel(level)
    logger.propagate = False
    for handler in list(logger.handlers):
        logger.removeHandler(handler)
        handler.close()

    formatter = JsonFormatter()

    stream_handler = logging.StreamHandler(sys.stdout)
    stream_handler.setFormatter(formatter)

    file_handler = RotatingFileHandler(
        log_dir / "app.log",
        maxBytes=5_000_000,
        backupCount=3,
        encoding="utf-8",
    )
    file_handler.setFormatter(formatter)

    queue: Queue[logging.LogRecord] = Queue(-1)
    queue_handler = QueueHandler(queue)
    logger.addHandler(queue_handler)

    listener = QueueListener(
        queue,
        stream_handler,
        file_handler,
        respect_handler_level=False,
    )
    listener.start()

    return LoggingRuntime(
        listener=listener,
        handlers=(queue_handler, stream_handler, file_handler),
    )
