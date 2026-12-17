"""DP-080 契约测试：评估看板 API（FR-065 / BR-067~071 / EX-060~063）。

GET /api/v1/evaluations/dashboard：只读聚合看板。
TDD 先红后绿；夹具直接用仓储层写库（同 test_audit_export_api 模式），
started_at / 状态显式可控、可复现。
"""

from __future__ import annotations

from tests.conftest import make_test_client

from pathlib import Path

from fastapi.testclient import TestClient

from datapilot.app import create_app
from datapilot.config import Settings
from datapilot.infrastructure.db.connection import connect_metadata
from datapilot.repositories.metadata_repository import MetadataRepository
from datapilot.repositories.run_repository import RunRepository


def _app(tmp_path: Path) -> TestClient:
    return make_test_client(Settings(workspace_root=tmp_path))


def _seed_env(db_path: Path) -> str:
    """建一个 ready 数据集，返回 dataset_id。"""
    conn = connect_metadata(db_path)
    try:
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
        return ds.id
    finally:
        conn.close()


def _seed_run(
    db_path: Path,
    dataset_id: str,
    *,
    run_id: str,
    state: str = "SUCCEEDED",
    question: str = "上个月销售额是多少？",
    started_at: str | None = "2026-12-05T10:00:00+00:00",
    duration_ms: int | None = 100,
    error_code: str | None = None,
) -> None:
    conn = connect_metadata(db_path)
    try:
        repo = RunRepository(conn)
        session_id = repo.create_session(dataset_id)
        turn_id = repo.create_turn(session_id, 1, question, None)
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
            error_code=error_code,
        )
    finally:
        conn.close()


def test_dashboard_empty_environment(tmp_path: Path) -> None:
    """EX-060：无任何数据 → 200 全 0/null 结构，无 NaN/undefined。"""
    with _app(tmp_path) as client:
        r = client.get("/api/v1/evaluations/dashboard")
        assert r.status_code == 200, r.text
        body = r.json()

        assert set(body) == {
            "range",
            "generated_at",
            "run_stats",
            "feedback_stats",
            "eval_summary",
        }
        assert body["range"] == {"start": None, "end": None}
        assert isinstance(body["generated_at"], str) and body["generated_at"]

        run_stats = body["run_stats"]
        assert set(run_stats) == {
            "groups",
            "total",
            "terminal",
            "success_rate",
            "duration_ms",
            "error_codes",
            "truncated_rate",
            "prompt_versions",
            "with_retry",
        }
        assert run_stats["groups"] == {
            "succeeded": 0,
            "refused": 0,
            "pending_clarification": 0,
            "failed": 0,
            "in_progress": 0,
            "other": 0,
        }
        assert run_stats["total"] == 0
        assert run_stats["terminal"] == 0
        # BR-068：分母为 0 → null（不返回 0% 误导）
        assert run_stats["success_rate"] is None
        assert run_stats["duration_ms"] == {"avg": None, "max": None}
        assert run_stats["error_codes"] == {}
        assert run_stats["truncated_rate"] is None
        assert run_stats["prompt_versions"] == []
        assert run_stats["with_retry"] == 0

        assert body["feedback_stats"] == {
            "coverage_rate": None,
            "useful": 0,
            "useless": 0,
            "useful_rate": None,
            "reasons": {},
        }
        assert body["eval_summary"] == {"latest": None, "history_count": 0}

        text = r.text
        assert "NaN" not in text and "undefined" not in text


def test_dashboard_aggregates_seeded_data(tmp_path: Path) -> None:
    """验收 1 口径：种子 run/反馈 → 聚合值与手算一致。"""
    with _app(tmp_path) as client:
        db_path = client.app.state.metadata_db_path
        dataset_id = _seed_env(db_path)
        _seed_run(
            db_path, dataset_id, run_id="r-ok", state="SUCCEEDED", duration_ms=100
        )
        _seed_run(
            db_path,
            dataset_id,
            run_id="r-bad",
            state="FAILED",
            duration_ms=300,
            error_code="INTERNAL_ERROR",
        )
        conn = connect_metadata(db_path)
        try:
            RunRepository(conn).upsert_feedback(
                run_id="r-ok", rating="useful", reason=None
            )
        finally:
            conn.close()

        r = client.get("/api/v1/evaluations/dashboard")
        assert r.status_code == 200, r.text
        body = r.json()

        run_stats = body["run_stats"]
        assert run_stats["groups"]["succeeded"] == 1
        assert run_stats["groups"]["failed"] == 1
        assert run_stats["total"] == 2
        assert run_stats["terminal"] == 2
        assert run_stats["success_rate"] == 0.5
        assert run_stats["duration_ms"] == {"avg": 200.0, "max": 300}
        assert run_stats["error_codes"] == {"INTERNAL_ERROR": 1}
        assert run_stats["truncated_rate"] == 0.0
        assert run_stats["with_retry"] == 0

        feedback_stats = body["feedback_stats"]
        assert feedback_stats["coverage_rate"] == 0.5
        assert feedback_stats["useful"] == 1
        assert feedback_stats["useless"] == 0
        assert feedback_stats["useful_rate"] == 1.0
        assert feedback_stats["reasons"] == {}

        # 时间范围过滤生效（r-ok/r-bad 都在 2026-12-05）
        r = client.get(
            "/api/v1/evaluations/dashboard",
            params={
                "start": "2026-12-06T00:00:00+00:00",
                "end": "2026-12-07T00:00:00+00:00",
            },
        )
        assert r.status_code == 200
        assert r.json()["run_stats"]["total"] == 0

        # range 回显归一化后的时间（isoformat seconds，UTC）
        r = client.get(
            "/api/v1/evaluations/dashboard",
            params={
                "start": "2026-12-01T00:00:00Z",
                "end": "2026-12-31T23:59:59Z",
            },
        )
        assert r.status_code == 200
        assert r.json()["range"] == {
            "start": "2026-12-01T00:00:00+00:00",
            "end": "2026-12-31T23:59:59+00:00",
        }


def test_dashboard_invalid_time_range(tmp_path: Path) -> None:
    """EX-062：start > end / 格式非法 / 注入形态 → 400 INVALID_TIME_RANGE。"""
    with _app(tmp_path) as client:
        cases = [
            {"start": "2026-12-09T00:00:00", "end": "2026-12-01T00:00:00"},
            {"start": "not-a-date", "end": "2026-12-01T00:00:00"},
            {"start": "' OR 1=1 --", "end": "2026-12-01T00:00:00"},
            {"start": "2026-12-01T00:00:00", "end": "2026-13-40"},
        ]
        for params in cases:
            r = client.get("/api/v1/evaluations/dashboard", params=params)
            assert r.status_code == 400, (params, r.text)
            err = r.json()["error"]
            assert err["code"] == "INVALID_TIME_RANGE"
            assert err["message"]
            assert "request_id" in err


def test_dashboard_readonly_and_sanitized(tmp_path: Path) -> None:
    """BR-071 / EX-063：只读（无写方法）+ 响应不含问题明文/SQL/路径。"""
    with _app(tmp_path) as client:
        db_path = client.app.state.metadata_db_path
        dataset_id = _seed_env(db_path)
        _seed_run(
            db_path,
            dataset_id,
            run_id="r-1",
            state="FAILED",
            question="绝密问题：SELECT * FROM users WHERE token='sk-1234567890'",
            duration_ms=10,
            error_code="INTERNAL_ERROR",
        )

        r = client.get("/api/v1/evaluations/dashboard")
        assert r.status_code == 200
        text = r.text
        # 不回显问题明文、SQL、错误明细与绝对路径（BR-071）
        assert "绝密问题" not in text
        assert "SELECT" not in text
        assert "sk-1234567890" not in text
        assert "error_detail" not in text
        assert "user_question" not in text
        assert "executed_sql" not in text
        assert "C:\\" not in text and "C:/" not in text

        # 只读：评估路由不注册任何写方法
        write_methods = {"POST", "PUT", "PATCH", "DELETE"}
        for route in client.app.routes:
            path = getattr(route, "path", "")
            if path.startswith("/api/v1/evaluations"):
                methods = set(getattr(route, "methods", set()) or set())
                assert not methods & write_methods, (path, methods)
