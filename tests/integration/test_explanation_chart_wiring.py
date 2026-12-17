"""DP-025 解释与图表链路接线回归测试（TDD：先红后绿）。

背景（2026-12-07 实机核验发现的真实缺陷）：编排层 _maybe_explain / _maybe_chart
调用了 RunRepository 中不存在的 create_event 方法，每次成功运行都静默
AttributeError 并随事务回滚，导致 FR-042/043（受限解释/降级）与 FR-040/041
（图表 PNG 证据）在真实运行中从未生效（107 个历史 run 零解释、零 chart 产物）。
逃逸原因：服务层单测通过，但"编排 → 写库"接线层无测试覆盖。
本文件锁定接线：解释必须落库 + 产生解释事件；图表必须产生 chart 事件，
且 chart.generated 时必须有 chart_png 产物。
"""
from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from datapilot.domain.schemas import AnalysisIntent, ModelOutput
from datapilot.domain.schemas.common import SCHEMA_VERSION
from datapilot.infrastructure.model.gateway import ModelResult
from tests.integration.test_analysis_run import (
    FakeGateway,
    _analysis_result,
    _app,
    _create_session,
    _find_field,
    _model_result,
    _submit_turn,
    _upload_and_confirm,
)


def _grouped_result(catalog) -> ModelResult:
    """分组聚合意图（category_code 分组 + sum(amount)）：>1 行可出柱状图。"""
    cat = _find_field(catalog, "category_code")
    amount = _find_field(catalog, "amount")
    intent = AnalysisIntent.model_validate(
        {
            "schema_version": SCHEMA_VERSION,
            "dataset_id": catalog.dataset_id,
            "measure": {
                "kind": "field",
                "field_id": amount.field_id,
                "aggregation": "sum",
            },
            "dimensions": [{"field_id": cat.field_id}],
            "filters": [],
            "order_by": [],
            "limit": None,
        }
    )
    output = ModelOutput(
        schema_version=SCHEMA_VERSION, outcome="analysis", analysis=intent
    )
    return _model_result(output)


def _db(tmp_path: Path) -> sqlite3.Connection:
    db = tmp_path / "data" / "metadata.db"
    assert db.exists(), f"元数据库不存在: {db}"
    conn = sqlite3.connect(db)
    return conn


def _events(conn: sqlite3.Connection, run_id: str) -> list[str]:
    return [
        r[0]
        for r in conn.execute(
            "SELECT event_type FROM run_events WHERE run_id=? ORDER BY created_at",
            (run_id,),
        ).fetchall()
    ]


def test_on_demand_explanation_persists_result_and_event(tmp_path, built_fixtures) -> None:
    """DP-128：首查不自动解释；显式 POST 后结果落库并产生 explanation.* 事件。"""
    fixture_dir, _ = built_fixtures
    with _app(tmp_path) as client:
        dataset_id = _upload_and_confirm(client, fixture_dir)
        client.app.state.model_gateway = FakeGateway(factory=_analysis_result)
        session_id = _create_session(client, dataset_id)
        run_id = _submit_turn(
            client, session_id, "销售额总和是多少", "turn-expl-wire-1"
        ).json()["run_id"]
        assert client.get(f"/api/v1/runs/{run_id}").json()["state"] == "SUCCEEDED"
        assert client.get(f"/api/v1/runs/{run_id}/explanation").json()[
            "status"
        ] == "not_generated"
        generated = client.post(f"/api/v1/runs/{run_id}/explanation")
        # FakeGateway.explain 返回非解释结构，因此应走可重试降级并写事件；
        # 真实合法解释的落库复用由 test_explanation_on_demand 覆盖。
        assert generated.status_code == 200
        assert generated.json()["status"] == "unavailable"

    conn = _db(tmp_path)
    try:
        kinds = _events(conn, run_id)
        assert any(k.startswith("explanation.") for k in kinds), (
            f"缺少 explanation.* 事件，实际事件: {kinds}"
        )
    finally:
        conn.close()


def test_grouped_run_produces_chart_event_and_artifact(
    tmp_path, built_fixtures
) -> None:
    """分组聚合 run：必须产生 chart.* 事件；chart.generated 时必须有 chart_png 产物。"""
    fixture_dir, _ = built_fixtures
    with _app(tmp_path) as client:
        dataset_id = _upload_and_confirm(client, fixture_dir)
        client.app.state.model_gateway = FakeGateway(factory=_grouped_result)
        session_id = _create_session(client, dataset_id)
        run_id = _submit_turn(
            client, session_id, "按品类看销售额", "turn-chart-wire-1"
        ).json()["run_id"]
        assert client.get(f"/api/v1/runs/{run_id}").json()["state"] == "SUCCEEDED"

    conn = _db(tmp_path)
    try:
        kinds = _events(conn, run_id)
        chart_events = [k for k in kinds if k.startswith("chart.")]
        assert chart_events, f"缺少 chart.* 事件，实际事件: {kinds}"
        arts = [
            r[0]
            for r in conn.execute(
                "SELECT kind FROM result_artifacts WHERE run_id=?", (run_id,)
            ).fetchall()
        ]
        if "chart.generated" in chart_events:
            assert "chart_png" in arts, (
                f"chart.generated 但无 chart_png 产物，实际产物: {arts}"
            )
    finally:
        conn.close()
