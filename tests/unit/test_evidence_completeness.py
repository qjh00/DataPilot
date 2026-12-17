"""DP-008 单元测试：证据完整性校验——证据缺失不得标记成功。"""

from __future__ import annotations

import pytest

from datapilot.domain.runs.run_state import RunState
from datapilot.services.evidence_service import EvidenceIncomplete, EvidenceService


def _complete(**overrides: object) -> dict[str, object]:
    base: dict[str, object] = {
        "executed_sql": "SELECT count(*) FROM t",
        "prompt_id": "intent.parse_intent",
        "prompt_version": "v1",
        "prompt_hash": "a" * 64,
        "result_hash": "b" * 64,
        "row_count": 1,
        "total_row_count": 1,
        "semantic_snapshot_json": "{}",
    }
    base.update(overrides)
    return base


def test_succeeded_with_complete_evidence_passes() -> None:
    EvidenceService.check_complete(RunState.SUCCEEDED, **_complete())


def test_empty_with_complete_evidence_passes() -> None:
    EvidenceService.check_complete(
        RunState.EMPTY, **_complete(row_count=0, total_row_count=0)
    )


@pytest.mark.parametrize(
    "missing",
    [
        "executed_sql",
        "prompt_id",
        "prompt_version",
        "prompt_hash",
        "result_hash",
        "semantic_snapshot_json",
    ],
)
def test_succeeded_missing_required_field_raises(missing: str) -> None:
    with pytest.raises(EvidenceIncomplete):
        EvidenceService.check_complete(
            RunState.SUCCEEDED, **_complete(**{missing: None})
        )


def test_succeeded_with_empty_string_sql_is_incomplete() -> None:
    with pytest.raises(EvidenceIncomplete):
        EvidenceService.check_complete(
            RunState.SUCCEEDED, **_complete(executed_sql="")
        )


@pytest.mark.parametrize(
    "state",
    [RunState.REFUSED, RunState.FAILED, RunState.TIMED_OUT],
)
def test_non_success_states_do_not_require_evidence(state: RunState) -> None:
    EvidenceService.check_complete(
        state,
        executed_sql=None,
        prompt_id=None,
        prompt_version=None,
        prompt_hash=None,
        result_hash=None,
        row_count=None,
        total_row_count=None,
        semantic_snapshot_json=None,
    )


def test_evidence_incomplete_message_names_the_missing_field() -> None:
    with pytest.raises(EvidenceIncomplete) as excinfo:
        EvidenceService.check_complete(
            RunState.SUCCEEDED, **_complete(result_hash=None)
        )
    assert "result_hash" in str(excinfo.value)
