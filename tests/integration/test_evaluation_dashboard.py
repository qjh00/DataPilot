"""DP-079 集成测试：评估看板统计内核（FR-065 / BR-067~069）。

TDD 先红后绿：先写「12 状态种子数据 → 聚合结果与手算值逐项一致」等断言，再实现仓储。
夹具直接用仓储层写库（同 test_audit_export 模式），started_at / 状态显式可控、可复现。
"""

from __future__ import annotations

from pathlib import Path

from datapilot.infrastructure.db.connection import connect_metadata
from datapilot.infrastructure.db.migrations import apply_migrations
from datapilot.repositories.evaluation_repository import EvaluationRepository
from datapilot.repositories.metadata_repository import MetadataRepository
from datapilot.repositories.run_repository import RunRepository


def _seed_env(tmp_path: Path) -> tuple[Path, str]:
    """建库 + 一个 ready 数据集，返回 (db_path, dataset_id)。"""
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
    return db_path, ds.id


def _seed_run(
    db_path: Path,
    dataset_id: str,
    *,
    run_id: str,
    state: str,
    started_at: str | None = "2026-12-01T00:00:00Z",
    duration_ms: int | None = None,
    error_code: str | None = None,
    truncated: int = 0,
    attempt_count: int = 0,
    prompt_id: str | None = "intent.parse_intent",
    prompt_version: str | None = "v7",
) -> None:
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
        started_at=started_at,
        completed_at=started_at,
        duration_ms=duration_ms,
        row_count=0,
        total_row_count=0,
        truncated=truncated,
        attempt_count=attempt_count,
        prompt_id=prompt_id,
        prompt_version=prompt_version,
        prompt_hash="hash-1",
        error_code=error_code,
    )
    conn.close()


def _seed_feedback(
    db_path: Path, run_id: str, rating: str, reason: str | None
) -> None:
    conn = connect_metadata(db_path)
    RunRepository(conn).upsert_feedback(
        run_id=run_id, rating=rating, reason=reason
    )
    conn.close()


def _stats(db_path: Path, start: str | None = None, end: str | None = None):
    conn = connect_metadata(db_path)
    try:
        repo = EvaluationRepository(conn)
        return repo.run_stats(start=start, end=end), repo.feedback_stats(
            start=start, end=end
        )
    finally:
        conn.close()


def test_run_and_feedback_stats_match_hand_computed(tmp_path: Path) -> None:
    """验收 1：12 状态各 1 条 + 3 条反馈，聚合结果与手算值逐项一致。"""
    db_path, dataset_id = _seed_env(tmp_path)

    # 进行中 6 态 + 澄清挂起：无耗时
    for idx, state in enumerate(
        [
            "CREATED",
            "PARSING",
            "GENERATING",
            "VALIDATING",
            "EXECUTING",
            "VERIFYING",
            "PENDING_CLARIFICATION",
        ]
    ):
        _seed_run(
            db_path,
            dataset_id,
            run_id=f"r-{state}",
            state=state,
            prompt_version="v6" if idx < 2 else "v7",
        )
    # 终态 5 态：带耗时；其中 2 条带重试、3 条带错误码、1 条截断
    _seed_run(
        db_path, dataset_id, run_id="r-SUCCEEDED", state="SUCCEEDED",
        duration_ms=1000, truncated=1,
    )
    _seed_run(
        db_path, dataset_id, run_id="r-EMPTY", state="EMPTY", duration_ms=2000
    )
    _seed_run(
        db_path, dataset_id, run_id="r-REFUSED", state="REFUSED",
        duration_ms=500, error_code="READ_ONLY_VIOLATION", attempt_count=1,
    )
    _seed_run(
        db_path, dataset_id, run_id="r-TIMED_OUT", state="TIMED_OUT",
        duration_ms=15000, error_code="TIMED_OUT",
    )
    _seed_run(
        db_path, dataset_id, run_id="r-FAILED", state="FAILED",
        duration_ms=300, error_code="QUERY_WORKER_FAILED", attempt_count=2,
    )

    _seed_feedback(db_path, "r-SUCCEEDED", "useful", None)
    _seed_feedback(db_path, "r-EMPTY", "useful", None)
    _seed_feedback(db_path, "r-FAILED", "useless", "metric_error")

    run_stats, feedback_stats = _stats(db_path)

    assert run_stats == {
        "groups": {
            "succeeded": 2,
            "refused": 1,
            "pending_clarification": 1,
            "failed": 2,
            "in_progress": 6,
            "other": 0,
        },
        "total": 12,
        "terminal": 5,
        "success_rate": 0.4,
        "duration_ms": {"avg": 3760.0, "max": 15000},
        "error_codes": {
            "READ_ONLY_VIOLATION": 1,
            "TIMED_OUT": 1,
            "QUERY_WORKER_FAILED": 1,
        },
        "truncated_rate": 0.5,
        "prompt_versions": [
            {"prompt_id": "intent.parse_intent", "version": "v6", "count": 2},
            {"prompt_id": "intent.parse_intent", "version": "v7", "count": 10},
        ],
        "with_retry": 2,
    }
    assert feedback_stats == {
        "coverage_rate": 0.6,
        "useful": 2,
        "useless": 1,
        "useful_rate": 0.6667,
        "reasons": {"metric_error": 1},
    }


def test_time_range_filters_by_started_at(tmp_path: Path) -> None:
    db_path, dataset_id = _seed_env(tmp_path)
    _seed_run(
        db_path, dataset_id, run_id="r-old", state="SUCCEEDED",
        started_at="2026-12-01T00:00:00Z", duration_ms=10,
    )
    _seed_run(
        db_path, dataset_id, run_id="r-new", state="FAILED",
        started_at="2026-12-08T10:00:00Z", duration_ms=20,
        error_code="INTERNAL_ERROR",
    )

    run_stats, _ = _stats(db_path, start="2026-12-05T00:00:00", end="2026-12-09T00:00:00")
    assert run_stats["total"] == 1
    assert run_stats["groups"]["failed"] == 1

    run_stats, _ = _stats(db_path)
    assert run_stats["total"] == 2


def test_null_started_at_excluded_when_range_given(tmp_path: Path) -> None:
    """与审计口径一致：无 started_at 的 run 不落入任何带时间筛选的统计。"""
    db_path, dataset_id = _seed_env(tmp_path)
    _seed_run(db_path, dataset_id, run_id="r-null", state="CREATED", started_at=None)

    run_stats, _ = _stats(db_path, start="2026-01-01T00:00:00", end="2026-12-31T00:00:00")
    assert run_stats["total"] == 0

    run_stats, _ = _stats(db_path)
    assert run_stats["total"] == 1


def test_empty_database_returns_zero_structure(tmp_path: Path) -> None:
    db_path, _ = _seed_env(tmp_path)
    run_stats, feedback_stats = _stats(db_path)

    assert run_stats["total"] == 0
    assert run_stats["terminal"] == 0
    assert run_stats["success_rate"] is None
    assert run_stats["truncated_rate"] is None
    assert run_stats["duration_ms"] == {"avg": None, "max": None}
    assert run_stats["error_codes"] == {}
    assert run_stats["prompt_versions"] == []
    assert run_stats["with_retry"] == 0
    assert feedback_stats == {
        "coverage_rate": None,
        "useful": 0,
        "useless": 0,
        "useful_rate": None,
        "reasons": {},
    }


def test_useless_feedback_null_reason_maps_to_unclassified(tmp_path: Path) -> None:
    db_path, dataset_id = _seed_env(tmp_path)
    _seed_run(db_path, dataset_id, run_id="r-1", state="SUCCEEDED")
    _seed_feedback(db_path, "r-1", "useless", None)

    _, feedback_stats = _stats(db_path)
    assert feedback_stats["reasons"] == {"unclassified": 1}


def test_coverage_only_counts_terminal_runs(tmp_path: Path) -> None:
    """覆盖分子/分母都只算终态 run；非终态 run 上的评价计入条数与有用率。"""
    db_path, dataset_id = _seed_env(tmp_path)
    _seed_run(db_path, dataset_id, run_id="r-succ", state="SUCCEEDED")
    _seed_run(db_path, dataset_id, run_id="r-exec", state="EXECUTING")
    _seed_feedback(db_path, "r-exec", "useful", None)

    _, feedback_stats = _stats(db_path)
    # 终态仅 r-succ（1 条）且无评价 → 覆盖率 0/1 = 0.0
    assert feedback_stats["coverage_rate"] == 0.0
    assert feedback_stats["useful"] == 1
    assert feedback_stats["useful_rate"] == 1.0
