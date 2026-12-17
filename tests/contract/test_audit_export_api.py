"""DP-075 契约测试：审计导出 API（FR-054）。

POST /api/v1/audit-exports 触发导出；GET /api/v1/audit-exports/{filename} 下载。
TDD 先红后绿；夹具直接用仓储层写 run，started_at 显式可控。
"""

from __future__ import annotations

from tests.conftest import make_test_client

import json
from pathlib import Path

from fastapi.testclient import TestClient

from datapilot.app import create_app
from datapilot.config import Settings
from datapilot.infrastructure.db.connection import connect_metadata
from datapilot.repositories.metadata_repository import MetadataRepository
from datapilot.repositories.run_repository import RunRepository


def _app(tmp_path: Path) -> TestClient:
    return make_test_client(Settings(workspace_root=tmp_path))


def _prepare_ready_dataset(client: TestClient) -> str:
    csv_content = (
        "order_id,channel,amount\n1,JD,100.00\n2,TM,200.50\n"
    ).encode("utf-8")
    r = client.post(
        "/api/v1/uploads",
        files={"file": ("test.csv", csv_content, "text/csv")},
    )
    assert r.status_code == 201, r.text
    upload_id = r.json()["upload_id"]
    r = client.post(f"/api/v1/uploads/{upload_id}/confirm", json={"name": "test"})
    assert r.status_code in (200, 201), r.text
    return r.json()["dataset_id"]


def _seed_run(
    db_path: Path,
    dataset_id: str,
    *,
    run_id: str = "run-1",
    started_at: str = "2026-12-05T10:00:00+00:00",
) -> None:
    conn = connect_metadata(db_path)
    repo = RunRepository(conn)
    session_id = repo.create_session(dataset_id)
    turn_id = repo.create_turn(session_id, 1, "上个月销售额是多少？", None)
    repo.create_run(
        run_id=run_id,
        turn_id=turn_id,
        dataset_id=dataset_id,
        data_version=1,
        client_turn_id=run_id,
    )
    repo.update_run_fields(
        run_id,
        state="SUCCEEDED",
        started_at=started_at,
        completed_at=started_at,
        duration_ms=100,
    )
    conn.close()


_RANGE = {"start": "2026-12-01T00:00:00+00:00", "end": "2026-12-31T23:59:59+00:00"}


def test_audit_export_and_download_roundtrip(tmp_path: Path) -> None:
    with _app(tmp_path) as client:
        dataset_id = _prepare_ready_dataset(client)
        _seed_run(client.app.state.metadata_db_path, dataset_id)

        r = client.post("/api/v1/audit-exports", json=_RANGE)
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["run_count"] == 1
        assert body["json_file"].startswith("audit_")
        assert body["csv_file"].startswith("audit_")

        # 下载 JSON：内容可解析、含执行记录
        r = client.get(f"/api/v1/audit-exports/{body['json_file']}")
        assert r.status_code == 200
        assert "application/json" in r.headers["content-type"]
        data = json.loads(r.content)
        assert data["runs"][0]["question"] == "上个月销售额是多少？"

        # 下载 CSV：text/csv
        r = client.get(f"/api/v1/audit-exports/{body['csv_file']}")
        assert r.status_code == 200
        assert "text/csv" in r.headers["content-type"]

        # EX-058：重复导出生成新文件名，不覆盖
        r2 = client.post("/api/v1/audit-exports", json=_RANGE)
        assert r2.status_code == 200
        assert r2.json()["json_file"] != body["json_file"]


def test_audit_export_range_errors(tmp_path: Path) -> None:
    with _app(tmp_path) as client:
        dataset_id = _prepare_ready_dataset(client)
        _seed_run(client.app.state.metadata_db_path, dataset_id)

        # EX-054：start > end
        r = client.post(
            "/api/v1/audit-exports",
            json={"start": _RANGE["end"], "end": _RANGE["start"]},
        )
        assert r.status_code == 400
        assert r.json()["error"]["code"] == "AUDIT_RANGE_INVALID"

        # EX-054：跨度 > 1 年
        r = client.post(
            "/api/v1/audit-exports",
            json={"start": "2026-01-01T00:00:00+00:00", "end": "2027-02-05T00:00:00+00:00"},
        )
        assert r.status_code == 400
        assert r.json()["error"]["code"] == "AUDIT_RANGE_INVALID"

        # 缺字段 → 422（Pydantic 严格校验）
        r = client.post("/api/v1/audit-exports", json={"start": _RANGE["start"]})
        assert r.status_code == 422


def test_audit_export_empty_range(tmp_path: Path) -> None:
    with _app(tmp_path) as client:
        dataset_id = _prepare_ready_dataset(client)
        _seed_run(client.app.state.metadata_db_path, dataset_id)

        # EX-055：合法范围但无执行记录
        r = client.post(
            "/api/v1/audit-exports",
            json={"start": "2025-01-01T00:00:00+00:00", "end": "2025-02-01T00:00:00+00:00"},
        )
        assert r.status_code == 404
        assert r.json()["error"]["code"] == "AUDIT_EMPTY_RANGE"
        assert "无执行记录" in r.json()["error"]["message"]

        # 空范围不生成文件
        audit_dir = tmp_path / "exports" / "audit"
        assert not audit_dir.exists() or not any(audit_dir.iterdir())
