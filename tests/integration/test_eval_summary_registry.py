"""DP-081 集成测试：评估登记仓储（FR-065 / BR-070）。

TDD 先红后绿；夹具直接用仓储层写库。
覆盖：append-only 幂等（重复拒绝）、最新登记排序、FR-007 删除联动
（数据集删除联动 runs/feedback 统计变化，eval_summaries 不受影响）。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from datapilot.api.evaluations import validate_import_payload
from datapilot.infrastructure.db.connection import connect_metadata, transaction
from datapilot.infrastructure.db.migrations import apply_migrations
from datapilot.repositories.dataset_repository import DatasetRepository
from datapilot.repositories.eval_summary_repository import (
    EvalDuplicateError,
    EvalSummaryRepository,
)
from datapilot.repositories.evaluation_repository import EvaluationRepository
from datapilot.repositories.metadata_repository import MetadataRepository
from datapilot.repositories.run_repository import RunRepository

_SHA = "60907f6cb1773b05587f8073c85af9d5440e85524c27e9db75c258a79277ad5d"


def _payload(
    *,
    eval_run_id: str | None = None,
    generated_at: str = "2026-12-08T06:53:53Z",
    version: str = "v7",
) -> dict:
    payload = {
        "generated_at": generated_at,
        "environment": {"model_id": "qwen3.8-flash"},
        "prompt": {"prompt_id": "intent.parse_intent", "version": version,
                   "sha256": _SHA},
        "dataset": {"test_set": "tests/golden/model_cases.json", "total_cases": 25},
        "metrics": {"overall_match_rate": 1.0, "struct_failure_count": 0,
                    "match_count": 25},
        "outcome_breakdown": {"refusal": {"total": 8, "match": 8}},
    }
    if eval_run_id is not None:
        payload["eval_run_id"] = eval_run_id
    return payload


def _seed_env(tmp_path: Path) -> tuple[Path, str, str]:
    """建库 + ready 数据集，返回 (db_path, dataset_id, source_file_id)。"""
    db_path = tmp_path / "data" / "metadata.db"
    conn = connect_metadata(db_path)
    apply_migrations(conn)
    meta = MetadataRepository(conn)
    sf = meta.create_source_file(
        original_name="t.csv",
        stored_relative_path="sources/t.csv",
        size_bytes=10,
        mime_type="text/csv",
        sha256="0" * 64,
    )
    ds = meta.create_dataset(
        source_file_id=sf.id,
        name="电商数据",
        kind="business",
        status="ready",
        internal_table_name="t_data",
    )
    conn.close()
    return db_path, ds.id, sf.id


def _seed_run(db_path: Path, dataset_id: str, run_id: str, state: str) -> None:
    conn = connect_metadata(db_path)
    repo = RunRepository(conn)
    session_id = repo.create_session(dataset_id)
    turn_id = repo.create_turn(session_id, 1, "问题？", None)
    repo.create_run(
        run_id=run_id,
        turn_id=turn_id,
        dataset_id=dataset_id,
        data_version=1,
        client_turn_id=run_id,
    )
    repo.update_run_fields(
        run_id,
        state=state,
        started_at="2026-12-05T00:00:00+00:00",
        completed_at="2026-12-05T00:00:00+00:00",
        duration_ms=100,
    )
    conn.close()


def test_append_only_and_latest_ordering(tmp_path: Path) -> None:
    """BR-070：登记 append-only；latest 按 generated_at 取最新。"""
    db_path, _, _ = _seed_env(tmp_path)
    conn = connect_metadata(db_path)
    try:
        repo = EvalSummaryRepository(conn)
        repo.insert_summary(
            validate_import_payload(_payload(generated_at="2026-12-01T00:00:00Z"))
        )
        repo.insert_summary(
            validate_import_payload(
                _payload(generated_at="2026-12-08T00:00:00Z", version="v8")
            )
        )

        assert repo.count() == 2
        latest = repo.latest()
        assert latest is not None
        assert latest["prompt_version"] == "v8"

        items = repo.list_summaries(limit=10, offset=0)
        assert [row["prompt_version"] for row in items] == ["v8", "v7"]
    finally:
        conn.close()


def test_duplicate_eval_run_id_rejected(tmp_path: Path) -> None:
    """BR-070：同一 eval_run_id 重复登记拒绝，零新增行。"""
    db_path, _, _ = _seed_env(tmp_path)
    conn = connect_metadata(db_path)
    try:
        repo = EvalSummaryRepository(conn)
        record = validate_import_payload(_payload(eval_run_id="eval-1"))
        repo.insert_summary(record)

        with pytest.raises(EvalDuplicateError):
            repo.insert_summary(record)
        assert repo.count() == 1
    finally:
        conn.close()


def test_fr007_dataset_delete_keeps_eval_summaries(tmp_path: Path) -> None:
    """FR-007 删除联动：runs/feedback 统计清零，eval_summaries 不受影响。"""
    db_path, dataset_id, source_file_id = _seed_env(tmp_path)
    _seed_run(db_path, dataset_id, "r-1", "SUCCEEDED")
    conn = connect_metadata(db_path)
    RunRepository(conn).upsert_feedback(run_id="r-1", rating="useful", reason=None)
    conn.close()

    conn = connect_metadata(db_path)
    try:
        EvalSummaryRepository(conn).insert_summary(
            validate_import_payload(_payload(eval_run_id="eval-1"))
        )
    finally:
        conn.close()

    # FR-007：删除数据集（调用方负责事务，BR-039）
    conn = connect_metadata(db_path)
    try:
        with transaction(conn):
            DatasetRepository(conn).delete_dataset_cascade(
                dataset_id=dataset_id, source_file_id=source_file_id
            )
    finally:
        conn.close()

    conn = connect_metadata(db_path)
    try:
        eval_repo = EvaluationRepository(conn)
        run_stats = eval_repo.run_stats()
        feedback_stats = eval_repo.feedback_stats()
        assert run_stats["total"] == 0
        assert feedback_stats["useful"] == 0
        # 登记为全局实验记录（BR-070）：不随数据集删除
        assert EvalSummaryRepository(conn).count() == 1
    finally:
        conn.close()
