"""DP-064（FR-042 图表类型切换）API 契约/集成测试（TDD：先红后绿）。

覆盖 docs/20 §4.2 接口契约与 §3.4 验收标准：
- GET /api/v1/runs/{run_id}/chart：有图契约（available/switchable/result_hash）与无图 reason；
- POST 切换：产物替换（同 kind 一行）、source_result_hash 与表格 result_hash 一致（BR-051/053）、
  chart.switched 事件（BR-054）、同类型重复切换幂等；
- 不适合类型 → 422 带原因、产物不动（BR-052/EX-049）；
- 无图 run → 409（EX-048）；run 不存在 → 404；
- 切换后导出 PNG 跟随新产物（FR-044 联动）。
"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from fastapi.testclient import TestClient

from tests.integration.test_analysis_run import (
    FakeGateway,
    _analysis_result,
    _app,
    _create_session,
    _submit_turn,
    _upload_and_confirm,
)
from tests.integration.test_explanation_chart_wiring import _grouped_result

NOW = "2026-12-09T10:00:00+00:00"


def _db(tmp_path: Path) -> sqlite3.Connection:
    db = tmp_path / "data" / "metadata.db"
    assert db.exists(), f"元数据库不存在: {db}"
    return sqlite3.connect(db)


def _chart_artifact_row(conn: sqlite3.Connection, run_id: str) -> list[dict]:
    conn.row_factory = sqlite3.Row
    return [
        dict(r)
        for r in conn.execute(
            "SELECT * FROM result_artifacts WHERE run_id=? AND kind='chart_png'",
            (run_id,),
        ).fetchall()
    ]


def _grouped_run(tmp_path: Path, client: TestClient, fixture_dir: Path) -> str:
    """真实链路跑一个分组聚合 run（>1 行、文本维度 → 自动柱状图，可出图）。"""
    dataset_id = _upload_and_confirm(client, fixture_dir)
    client.app.state.model_gateway = FakeGateway(factory=_grouped_result)
    session_id = _create_session(client, dataset_id)
    run_id = _submit_turn(
        client, session_id, "按品类看销售额", "turn-chart-switch-1"
    ).json()["run_id"]
    assert client.get(f"/api/v1/runs/{run_id}").json()["state"] == "SUCCEEDED"
    return run_id


# ---- GET 契约 -------------------------------------------------------------


def test_get_chart_contract(tmp_path, built_fixtures) -> None:
    """有图 run：GET 返回 available/类型/产物 id/switchable/result_hash（§4.2）。"""
    fixture_dir, _ = built_fixtures
    with _app(tmp_path) as client:
        run_id = _grouped_run(tmp_path, client, fixture_dir)
        resp = client.get(f"/api/v1/runs/{run_id}/chart")
        assert resp.status_code == 200
        body = resp.json()
        assert body["available"] is True
        assert body["run_id"] == run_id
        assert body["chart_type"] in ("bar", "line")
        assert body["is_default"] is True  # 自动选型的默认类型
        assert body["default_type"] == body["chart_type"]
        assert body["artifact_id"]
        assert body["result_hash"]
        assert body["switchable"] == {"bar": True, "line": True}
        assert body["reasons"]["bar"] is None
        # 同源：图表 result_hash 与表格 result_hash 一致
        table = client.get(f"/api/v1/runs/{run_id}/result").json()
        assert body["result_hash"] == table["result_hash"]
        # 产物可下载 PNG
        art = client.get(f"/api/v1/artifacts/{body['artifact_id']}")
        assert art.status_code == 200
        assert art.headers["content-type"] == "image/png"


def test_get_chart_unavailable_reason(tmp_path, built_fixtures) -> None:
    """单行汇总 run（FR-041 不出图）：GET available=false + reason，非错误。"""
    fixture_dir, _ = built_fixtures
    with _app(tmp_path) as client:
        dataset_id = _upload_and_confirm(client, fixture_dir)
        client.app.state.model_gateway = FakeGateway(factory=_analysis_result)
        session_id = _create_session(client, dataset_id)
        run_id = _submit_turn(
            client, session_id, "销售额总和是多少", "turn-chart-switch-2"
        ).json()["run_id"]
        assert client.get(f"/api/v1/runs/{run_id}").json()["state"] == "SUCCEEDED"

        resp = client.get(f"/api/v1/runs/{run_id}/chart")
        assert resp.status_code == 200
        body = resp.json()
        assert body["available"] is False
        assert body["reason"] == "single_row"


# ---- POST 切换 ------------------------------------------------------------


def test_switch_replaces_artifact_and_keeps_values(tmp_path, built_fixtures) -> None:
    """切换成功：产物替换（旧 id 失效/新 id 可下载）、数值不变、chart.switched 落库。"""
    fixture_dir, _ = built_fixtures
    with _app(tmp_path) as client:
        run_id = _grouped_run(tmp_path, client, fixture_dir)
        before = client.get(f"/api/v1/runs/{run_id}/chart").json()
        table_before = client.get(f"/api/v1/runs/{run_id}/result").json()
        target = "line" if before["chart_type"] == "bar" else "bar"

        resp = client.post(
            f"/api/v1/runs/{run_id}/chart", json={"chart_type": target}
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["chart_type"] == target
        assert body["is_default"] is False
        assert body["default_type"] != body["chart_type"]
        assert body["artifact_id"] != before["artifact_id"]

        # BR-051：同一结果集，数值不变
        table_after = client.get(f"/api/v1/runs/{run_id}/result").json()
        assert table_after["rows"] == table_before["rows"]
        assert body["result_hash"] == table_before["result_hash"]

        # 旧产物 id 已失效（被替换），新产物可下载 PNG
        assert (
            client.get(f"/api/v1/artifacts/{before['artifact_id']}").status_code == 404
        )
        art = client.get(f"/api/v1/artifacts/{body['artifact_id']}")
        assert art.status_code == 200
        assert art.headers["content-type"] == "image/png"

    # BR-053/054：同 kind 仅一行、metadata.source_result_hash 同源、事件落库
    conn = _db(tmp_path)
    try:
        rows = _chart_artifact_row(conn, run_id)
        assert len(rows) == 1
        meta = json.loads(rows[0]["schema_json"])
        assert meta["chart_type"] == target
        assert meta["source_result_hash"] == table_before["result_hash"]
        events = [
            r[0]
            for r in conn.execute(
                "SELECT event_type FROM run_events WHERE run_id=?", (run_id,)
            ).fetchall()
        ]
        assert "chart.switched" in events
    finally:
        conn.close()


def test_switch_same_type_is_idempotent(tmp_path, built_fixtures) -> None:
    """同类型重复切换：幂等覆盖，仍只有一行 chart_png 产物。"""
    fixture_dir, _ = built_fixtures
    with _app(tmp_path) as client:
        run_id = _grouped_run(tmp_path, client, fixture_dir)
        cur = client.get(f"/api/v1/runs/{run_id}/chart").json()["chart_type"]
        for _ in range(2):
            resp = client.post(
                f"/api/v1/runs/{run_id}/chart", json={"chart_type": cur}
            )
            assert resp.status_code == 200
            assert resp.json()["chart_type"] == cur

    conn = _db(tmp_path)
    try:
        assert len(_chart_artifact_row(conn, run_id)) == 1
    finally:
        conn.close()


def test_switch_to_bar_returns_422_when_categories_exceed_limit(
    tmp_path, built_fixtures
) -> None:
    """BR-052/EX-049：类别 31 个 > 上限 30 → 422 带原因、产物不动。

    真实夹具类别数不足 30，用直接落库种子构造 31 行结果（先例：
    test_dataset_delete_core 的全链种子方式）。
    """
    fixture_dir, _ = built_fixtures  # noqa: F841（保持夹具初始化一致）
    run_id = "run-chart-seed-1"
    result_dict = {
        "columns": [
            {"name": "cat", "data_type": "text"},
            {"name": "amount", "data_type": "real"},
        ],
        "rows": [[f"c{i}", float(i)] for i in range(31)],
        "row_count": 31,
        "total_row_count": 31,
        "truncated": False,
        "empty": False,
        "result_hash": "e" * 64,
        "elapsed_ms": 5,
    }
    with _app(tmp_path) as client:
        # 产物文件真实落盘（422 断言"旧产物仍可下载"）
        png_path = tmp_path / "exports" / run_id / "chart.png"
        png_path.parent.mkdir(parents=True, exist_ok=True)
        png_path.write_bytes(b"fake-png")

        conn = _db(tmp_path)
        try:
            with conn:
                conn.execute(
                    "INSERT INTO source_files (id, original_name, stored_relative_path,"
                    " size_bytes, mime_type, sha256, created_at)"
                    " VALUES ('src-s1', 'seed.csv', 'data/uploads/seed.csv', 8,"
                    " 'text/csv', ?, ?)",
                    ("d" * 64, NOW),
                )
                conn.execute(
                    "INSERT INTO datasets (id, source_file_id, name, kind, status,"
                    " internal_table_name, created_at, updated_at)"
                    " VALUES ('ds-s1', 'src-s1', '种子数据', 'business', 'ready',"
                    " 'ds_seed', ?, ?)",
                    (NOW, NOW),
                )
                conn.execute(
                    "INSERT INTO analysis_sessions (id, dataset_id, status,"
                    " created_at, updated_at)"
                    " VALUES ('sess-s1', 'ds-s1', 'ACTIVE', ?, ?)",
                    (NOW, NOW),
                )
                conn.execute(
                    "INSERT INTO conversation_turns (id, session_id, sequence,"
                    " user_question, created_at)"
                    " VALUES ('turn-s1', 'sess-s1', 1, '种子问题', ?)",
                    (NOW,),
                )
                conn.execute(
                    "INSERT INTO runs (id, turn_id, dataset_id, data_version, state,"
                    " client_turn_id)"
                    " VALUES (?, 'turn-s1', 'ds-s1', 1, 'SUCCEEDED', 'client-s1')",
                    (run_id,),
                )
                conn.execute(
                    "INSERT INTO result_artifacts (id, run_id, kind, relative_path,"
                    " result_hash, row_count, total_row_count, truncated, schema_json,"
                    " created_at)"
                    " VALUES ('ar-tbl-s1', ?, 'table', 'table://result', ?, 31, 31, 0,"
                    " ?, ?)",
                    (run_id, "e" * 64, json.dumps(result_dict, ensure_ascii=False), NOW),
                )
                conn.execute(
                    "INSERT INTO result_artifacts (id, run_id, kind, relative_path,"
                    " result_hash, schema_json, created_at)"
                    " VALUES ('ar-chart-s1', ?, 'chart_png', ?, ?, ?, ?)",
                    (
                        run_id,
                        f"exports/{run_id}/chart.png",
                        "e" * 64,
                        json.dumps({"chart_type": "bar"}, ensure_ascii=False),
                        NOW,
                    ),
                )
        finally:
            conn.close()

        # GET：bar 不可选且带原因
        body = client.get(f"/api/v1/runs/{run_id}/chart").json()
        assert body["available"] is True
        assert body["switchable"]["bar"] is False
        assert "柱状图" in body["reasons"]["bar"]

        # POST bar → 422，产物不动
        resp = client.post(f"/api/v1/runs/{run_id}/chart", json={"chart_type": "bar"})
        assert resp.status_code == 422
        err = resp.json()["error"]
        assert err["code"] == "CHART_TYPE_NOT_SUPPORTED"
        assert "柱状图" in err["message"]
        assert (
            client.get("/api/v1/artifacts/ar-chart-s1").status_code == 200
        ), "422 后旧产物必须完好可下载"

        # POST line（适合）→ 200 可切换
        resp = client.post(f"/api/v1/runs/{run_id}/chart", json={"chart_type": "line"})
        assert resp.status_code == 200
        assert resp.json()["chart_type"] == "line"


# ---- 异常口径 -------------------------------------------------------------


def test_post_without_chart_returns_409(tmp_path, built_fixtures) -> None:
    """EX-048：无图 run 切换 → 409 CHART_NOT_AVAILABLE。"""
    fixture_dir, _ = built_fixtures
    with _app(tmp_path) as client:
        dataset_id = _upload_and_confirm(client, fixture_dir)
        client.app.state.model_gateway = FakeGateway(factory=_analysis_result)
        session_id = _create_session(client, dataset_id)
        run_id = _submit_turn(
            client, session_id, "销售额总和是多少", "turn-chart-switch-3"
        ).json()["run_id"]
        assert client.get(f"/api/v1/runs/{run_id}").json()["state"] == "SUCCEEDED"

        resp = client.post(f"/api/v1/runs/{run_id}/chart", json={"chart_type": "line"})
        assert resp.status_code == 409
        assert resp.json()["error"]["code"] == "CHART_NOT_AVAILABLE"


def test_unknown_run_returns_404(tmp_path, built_fixtures) -> None:
    """run 不存在 → 404 RUN_NOT_FOUND（GET/POST 同口径）。"""
    fixture_dir, _ = built_fixtures  # noqa: F841
    with _app(tmp_path) as client:
        for resp in (
            client.get("/api/v1/runs/no-such-run/chart"),
            client.post(
                "/api/v1/runs/no-such-run/chart", json={"chart_type": "line"}
            ),
        ):
            assert resp.status_code == 404
            assert resp.json()["error"]["code"] == "RUN_NOT_FOUND"


def test_export_png_follows_switch(tmp_path, built_fixtures) -> None:
    """FR-044 联动：切换后导出 PNG 指向替换后的新产物。"""
    fixture_dir, _ = built_fixtures
    with _app(tmp_path) as client:
        run_id = _grouped_run(tmp_path, client, fixture_dir)
        before = client.get(f"/api/v1/runs/{run_id}/chart").json()
        target = "line" if before["chart_type"] == "bar" else "bar"
        after = client.post(
            f"/api/v1/runs/{run_id}/chart", json={"chart_type": target}
        ).json()

        exp = client.post(f"/api/v1/runs/{run_id}/exports")
        assert exp.status_code == 200
        assert exp.json()["png_artifact_id"] == after["artifact_id"]
