"""DP-085：多轮上下文组装器单元测试（FR-066 子能力 A）。

TDD 先红后绿：覆盖 BR-073/074/076/077 与 EX-064/065。
不通过 app，直连 metadata.db 构造场景（沿用 test_feedback_service 模式：
connect_metadata + apply_migrations + 手工补齐外键链）。
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from datapilot.infrastructure.db.connection import connect_metadata
from datapilot.infrastructure.db.migrations import apply_migrations
from datapilot.repositories.run_repository import RunRepository
from datapilot.services.context_builder import build_parse_context
from datapilot.services.conversation_service import ConversationService

NOW = "2026-12-09T10:00:00+00:00"

_INTENT = {
    "schema_version": "1.0",
    "dataset_id": "ds-1",
    "measure": {"kind": "field", "field_id": "f_amt", "aggregation": "sum"},
    "dimensions": [],
    "time_range": None,
    "filters": [],
    "order_by": [],
    "comparison": None,
}

_RESULT_DICT = {
    "columns": [
        {"name": "渠道", "data_type": "text"},
        {"name": "销售额", "data_type": "number"},
    ],
    "rows": [["天猫", 100], ["京东", 200]],  # 数据行，绝不能进上下文（BR-076）
    "row_count": 2,
    "total_row_count": 2,
    "truncated": False,
    "result_hash": "b" * 64,
}


def _make_db(tmp_path: Path) -> sqlite3.Connection:
    conn = connect_metadata(tmp_path / "data" / "metadata.db")
    apply_migrations(conn)
    return conn


def _seed_session_turn_run(
    conn: sqlite3.Connection,
    *,
    session_id: str = "sess-1",
    turn_id: str = "turn-1",
    run_id: str = "run-1",
    sequence: int = 1,
    question: str = "最近30天各渠道销售额",
    state: str = "SUCCEEDED",
    intent_json: str | None = json.dumps(_INTENT, ensure_ascii=False),
    row_count: int | None = 2,
    with_artifact: bool = False,
) -> None:
    """补齐 source_files → datasets → sessions → turns → runs 外键链。"""
    conn.execute(
        "INSERT OR IGNORE INTO source_files (id, original_name, stored_relative_path,"
        " size_bytes, mime_type, sha256, created_at)"
        " VALUES (?, ?, ?, ?, ?, ?, ?)",
        ("src-1", "orders.csv", "data/uploads/orders.csv", 10, "text/csv", "a" * 64, NOW),
    )
    conn.execute(
        "INSERT OR IGNORE INTO datasets (id, source_file_id, name, kind, status,"
        " created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
        ("ds-1", "src-1", "订单数据", "business", "ready", NOW, NOW),
    )
    conn.execute(
        "INSERT OR IGNORE INTO analysis_sessions (id, dataset_id, status, created_at, updated_at)"
        " VALUES (?, ?, ?, ?, ?)",
        (session_id, "ds-1", "ACTIVE", NOW, NOW),
    )
    conn.execute(
        "INSERT INTO conversation_turns (id, session_id, sequence, user_question, created_at)"
        " VALUES (?, ?, ?, ?, ?)",
        (turn_id, session_id, sequence, question, NOW),
    )
    conn.execute(
        "INSERT INTO runs (id, turn_id, dataset_id, data_version, state, client_turn_id,"
        " intent_json, row_count, total_row_count, truncated)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            run_id,
            turn_id,
            "ds-1",
            1,
            state,
            f"ct-{run_id}",
            intent_json,
            row_count,
            row_count,
            0,
        ),
    )
    if with_artifact:
        conn.execute(
            "INSERT INTO result_artifacts (id, run_id, kind, relative_path, schema_json,"
            " result_hash, row_count, total_row_count, truncated, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                f"art-{run_id}",
                run_id,
                "table",
                "table://result",
                json.dumps(_RESULT_DICT, ensure_ascii=False),
                "b" * 64,
                2,
                2,
                0,
                NOW,
            ),
        )


# ---------------------------------------------------------------------------
# BR-074：继承源筛选
# ---------------------------------------------------------------------------


class TestInheritanceSource:
    def test_no_history_returns_empty_context(self, tmp_path: Path) -> None:
        """EX-064：无继承源 → 空上下文，不报错、不降级。"""
        conn = _make_db(tmp_path)
        _seed_session_turn_run(conn, run_id="run-1", state="PENDING_CLARIFICATION", intent_json=None)
        ctx = build_parse_context(tmp_path / "data" / "metadata.db", session_id="sess-1", run_id="run-2")
        assert ctx.payload == {}
        assert ctx.source_run_id is None
        assert ctx.degraded is False
        conn.close()

    def test_skips_refused_and_failed_runs(self, tmp_path: Path) -> None:
        """拒答/失败轮不作继承源，选更早但有效的 run。"""
        conn = _make_db(tmp_path)
        _seed_session_turn_run(conn, turn_id="turn-1", run_id="run-1", sequence=1, state="SUCCEEDED")
        _seed_session_turn_run(
            conn, turn_id="turn-2", run_id="run-2", sequence=2, question="删掉数据",
            state="REFUSED", intent_json=None,
        )
        _seed_session_turn_run(
            conn, turn_id="turn-3", run_id="run-3", sequence=3, question="出错了",
            state="FAILED", intent_json=None,
        )
        ctx = build_parse_context(tmp_path / "data" / "metadata.db", session_id="sess-1", run_id="run-4")
        assert ctx.source_run_id == "run-1"
        conn.close()

    def test_picks_nearest_intent_run(self, tmp_path: Path) -> None:
        """多个候选时取最近一个（turn sequence 最大）。"""
        conn = _make_db(tmp_path)
        _seed_session_turn_run(conn, turn_id="turn-1", run_id="run-1", sequence=1)
        _seed_session_turn_run(
            conn, turn_id="turn-2", run_id="run-2", sequence=2, question="按渠道拆一下",
        )
        ctx = build_parse_context(tmp_path / "data" / "metadata.db", session_id="sess-1", run_id="run-3")
        assert ctx.source_run_id == "run-2"
        assert ctx.payload["previous"]["question"] == "按渠道拆一下"
        conn.close()

    def test_current_run_excluded(self, tmp_path: Path) -> None:
        """当前 run 自身不作继承源（澄清恢复重解析时不自引用）。"""
        conn = _make_db(tmp_path)
        _seed_session_turn_run(conn, turn_id="turn-1", run_id="run-1", sequence=1)
        ctx = build_parse_context(tmp_path / "data" / "metadata.db", session_id="sess-1", run_id="run-1")
        assert ctx.source_run_id is None
        assert ctx.payload == {}
        conn.close()

    def test_other_session_not_inherited(self, tmp_path: Path) -> None:
        """BR-073：不跨会话继承。"""
        conn = _make_db(tmp_path)
        _seed_session_turn_run(conn, session_id="sess-1", turn_id="turn-1", run_id="run-1")
        _seed_session_turn_run(conn, session_id="sess-2", turn_id="turn-2", run_id="run-2")
        ctx = build_parse_context(tmp_path / "data" / "metadata.db", session_id="sess-2", run_id="run-3")
        # sess-2 有自己的 run-2（intent 存在）→ 只允许继承 run-2，绝不能是 run-1
        assert ctx.source_run_id == "run-2"
        conn.close()


# ---------------------------------------------------------------------------
# BR-076/077：payload 组成与白名单
# ---------------------------------------------------------------------------


class TestResetContext:
    def test_reset_context_does_not_read_previous_intent(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """FR-20：禁用继承时不得选取/读取 previous intent，且不是降级。"""
        conn = _make_db(tmp_path)
        _seed_session_turn_run(conn, with_artifact=True)
        conn.close()

        previous_reads: list[str] = []

        def record_previous_read(*args, **kwargs):
            previous_reads.append("get_last_intent_run")
            return None

        monkeypatch.setattr(
            RunRepository, "get_last_intent_run", record_previous_read
        )
        ctx = build_parse_context(
            tmp_path / "data" / "metadata.db",
            session_id="sess-1",
            run_id="run-2",
            reset_context=True,
        )
        assert previous_reads == []
        assert ctx.payload == {}
        assert ctx.source_run_id is None
        assert ctx.degraded is False

    def test_explicit_false_keeps_existing_inheritance(self, tmp_path: Path) -> None:
        conn = _make_db(tmp_path)
        _seed_session_turn_run(conn)
        ctx = build_parse_context(
            tmp_path / "data" / "metadata.db",
            session_id="sess-1",
            run_id="run-2",
            reset_context=False,
        )
        assert ctx.source_run_id == "run-1"
        assert ctx.payload["previous"]["question"] == "最近30天各渠道销售额"
        conn.close()


class TestPayload:
    def test_previous_contains_question_intent_and_summary(self, tmp_path: Path) -> None:
        conn = _make_db(tmp_path)
        _seed_session_turn_run(conn, with_artifact=True)
        ctx = build_parse_context(tmp_path / "data" / "metadata.db", session_id="sess-1", run_id="run-2")
        prev = ctx.payload["previous"]
        assert prev["question"] == "最近30天各渠道销售额"
        assert prev["intent"]["measure"]["field_id"] == "f_amt"
        summary = prev["result_summary"]
        assert summary["columns"] == ["渠道", "销售额"]
        assert summary["row_count"] == 2
        assert summary["total_row_count"] == 2
        assert summary["truncated"] is False
        conn.close()

    def test_payload_never_contains_data_rows(self, tmp_path: Path) -> None:
        """BR-076：上下文不含任何数据行。"""
        conn = _make_db(tmp_path)
        _seed_session_turn_run(conn, with_artifact=True)
        ctx = build_parse_context(tmp_path / "data" / "metadata.db", session_id="sess-1", run_id="run-2")
        dumped = ctx.to_json()
        assert "rows" not in json.dumps(ctx.payload)
        assert "天猫" not in dumped
        assert "100" not in dumped
        conn.close()

    def test_missing_artifact_still_yields_summary_numbers(self, tmp_path: Path) -> None:
        """产物缺失（EX-065 边缘）：列名退化为空，行数取 runs 列，不整体降级。"""
        conn = _make_db(tmp_path)
        _seed_session_turn_run(conn, with_artifact=False)
        ctx = build_parse_context(tmp_path / "data" / "metadata.db", session_id="sess-1", run_id="run-2")
        assert ctx.degraded is False
        assert ctx.payload["previous"]["result_summary"]["columns"] == []
        assert ctx.payload["previous"]["result_summary"]["row_count"] == 2
        conn.close()


# ---------------------------------------------------------------------------
# EX-065：降级
# ---------------------------------------------------------------------------


class TestDegraded:
    def test_corrupt_intent_degrades_to_empty(self, tmp_path: Path) -> None:
        """intent_json 损坏 → previous 整体降级，degraded=True。"""
        conn = _make_db(tmp_path)
        _seed_session_turn_run(conn, intent_json="{ 损坏的 JSON")
        ctx = build_parse_context(tmp_path / "data" / "metadata.db", session_id="sess-1", run_id="run-2")
        assert ctx.payload == {}
        assert ctx.source_run_id is None
        assert ctx.degraded is True
        conn.close()

    def test_corrupt_artifact_schema_does_not_degrade(self, tmp_path: Path) -> None:
        """产物 schema_json 损坏只丢列名，不丢继承（intent 仍有效）。"""
        conn = _make_db(tmp_path)
        _seed_session_turn_run(conn, with_artifact=True)
        conn.execute(
            "UPDATE result_artifacts SET schema_json = 'not-json' WHERE run_id = 'run-1'"
        )
        ctx = build_parse_context(tmp_path / "data" / "metadata.db", session_id="sess-1", run_id="run-2")
        assert ctx.degraded is False
        assert ctx.payload["previous"]["result_summary"]["columns"] == []
        conn.close()


# ---------------------------------------------------------------------------
# BR-077：turn 上下文快照落库
# ---------------------------------------------------------------------------


class TestTurnSnapshot:
    def test_update_turn_context_persists(self, tmp_path: Path) -> None:
        conn = _make_db(tmp_path)
        _seed_session_turn_run(conn)
        repo = RunRepository(conn)
        repo.update_turn_context("turn-1", '{"previous": {}}')
        row = conn.execute(
            "SELECT context_snapshot_json FROM conversation_turns WHERE id = 'turn-1'"
        ).fetchone()
        assert json.loads(row["context_snapshot_json"]) == {"previous": {}}
        conn.close()


class TestResetContextSubmission:
    def test_submit_records_true_and_idempotent_replay_keeps_original(
        self, tmp_path: Path
    ) -> None:
        db_path = tmp_path / "data" / "metadata.db"
        conn = _make_db(tmp_path)
        _seed_session_turn_run(conn)
        conn.close()
        service = ConversationService(db_path)

        run_id, is_new = service.submit_turn(
            "sess-1",
            "独立问题",
            "ct-reset-once",
            reset_context=True,
        )
        assert is_new is True
        replay_id, replay_is_new = service.submit_turn(
            "sess-1",
            "同幂等键的不同问题",
            "ct-reset-once",
            reset_context=False,
        )
        assert replay_is_new is False
        assert replay_id == run_id

        conn = connect_metadata(db_path)
        try:
            turns = conn.execute(
                "SELECT id, sequence, user_question, context_snapshot_json"
                " FROM conversation_turns WHERE session_id = 'sess-1'"
                " ORDER BY sequence"
            ).fetchall()
            assert len(turns) == 2  # 重放不新增 turn/run
            created = turns[1]
            assert created["user_question"] == "独立问题"
            assert json.loads(created["context_snapshot_json"]) == {
                "reset_context": True
            }
            session = conn.execute(
                "SELECT dataset_id, status FROM analysis_sessions WHERE id = 'sess-1'"
            ).fetchone()
            assert dict(session) == {"dataset_id": "ds-1", "status": "ACTIVE"}
        finally:
            conn.close()

    def test_submit_defaults_snapshot_flag_true(self, tmp_path: Path) -> None:
        db_path = tmp_path / "data" / "metadata.db"
        conn = _make_db(tmp_path)
        _seed_session_turn_run(conn)
        conn.close()
        service = ConversationService(db_path)

        service.submit_turn("sess-1", "普通追问", "ct-reset-default")
        conn = connect_metadata(db_path)
        try:
            row = conn.execute(
                "SELECT context_snapshot_json FROM conversation_turns"
                " WHERE session_id = 'sess-1' AND sequence = 2"
            ).fetchone()
            # UI11：普通新问题默认独立；显式 reset_context=False 才继承。
            assert json.loads(row["context_snapshot_json"]) == {
                "reset_context": True
            }
        finally:
            conn.close()
