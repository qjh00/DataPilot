"""DP-008：运行、事件、会话、轮次的轻量领域模型。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class RunEvent:
    sequence: int
    event_type: str
    from_state: str | None
    to_state: str
    message_code: str | None
    payload: dict[str, Any] = field(default_factory=dict)
    created_at: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "sequence": self.sequence,
            "event_type": self.event_type,
            "from_state": self.from_state,
            "to_state": self.to_state,
            "message_code": self.message_code,
            "payload": self.payload,
            "created_at": self.created_at,
        }
