"""DP-070/DP-073 集成测试：指标版本与审计留痕（FR-014）。

TDD 先红后绿：先验证 metric_revisions 留痕不存在/不工作，再实现。
模式沿用 test_metric_crud.py：tmp_path + _app() + 上传 CSV 建 ready 数据集。
DP-073（Q4=A / BR-061）：run 语义快照固化指标版本 + 证据视图平铺标注。
"""

from __future__ import annotations

from tests.conftest import make_test_client

import json
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from datapilot.app import create_app
from datapilot.config import Settings
from datapilot.infrastructure.db.connection import connect_metadata
from datapilot.infrastructure.db.migrations import apply_migrations
from datapilot.repositories.metadata_repository import MetadataRepository


def _app(tmp_path: Path, **settings_kwargs) -> TestClient:
    return make_test_client(Settings(workspace_root=tmp_path, **settings_kwargs))


def _prepare_ready_dataset(client: TestClient) -> tuple[str, str]:
    """上传 CSV → confirm → 返回 (dataset_id, 第一个字段 id)。"""
    csv_content = (
        "order_id,channel,amount,order_date\n"
        "1,JD,100.00,2026-11-01\n"
        "2,TM,200.50,2026-11-02\n"
        "3,JD,50.00,2026-11-03\n"
    ).encode("utf-8")
    r = client.post(
        "/api/v1/uploads",
        files={"file": ("test.csv", csv_content, "text/csv")},
    )
    assert r.status_code == 201, r.text
    upload_id = r.json()["upload_id"]
    r = client.post(f"/api/v1/uploads/{upload_id}/confirm", json={"name": "test"})
    assert r.status_code in (200, 201), r.text
    dataset_id = r.json()["dataset_id"]

    with connect_metadata(client.app.state.metadata_db_path) as db_conn:
        fields = MetadataRepository(db_conn).list_dataset_fields(dataset_id)
    return dataset_id, fields[0].id


def _create_metric(client: TestClient, dataset_id: str, fid: str, name: str = "销售金额"):
    r = client.post(
        f"/api/v1/datasets/{dataset_id}/metrics",
        json={
            "name": name,
            "description": "有效订单商品金额总和",
            "definition": {"version": "v1", "field_id": fid, "aggregation": "sum"},
            "time_field_id": None,
        },
    )
    assert r.status_code == 201, r.text
    return r.json()


def _revisions(client: TestClient, metric_id: str) -> list[dict]:
    with connect_metadata(client.app.state.metadata_db_path) as db_conn:
        rows = db_conn.execute(
            "SELECT * FROM metric_revisions WHERE metric_id = ?"
            " ORDER BY revision",
            (metric_id,),
        ).fetchall()
    return [dict(r) for r in rows]


# ---------------------------------------------------------------------------
# 创建 / 修改 / 删除留痕
# ---------------------------------------------------------------------------


def test_create_metric_records_v1_revision(tmp_path: Path) -> None:
    with _app(tmp_path) as client:
        dataset_id, fid = _prepare_ready_dataset(client)
        metric = _create_metric(client, dataset_id, fid)
        metric_id = metric["metric_id"]

        rows = _revisions(client, metric_id)
        assert len(rows) == 1, rows
        rev = rows[0]
        assert rev["revision"] == 1
        assert rev["change_type"] == "created"
        assert rev["dataset_id"] == dataset_id
        assert rev["operator"] == "本地用户"  # Q5 默认值
        assert rev["effective_at"]
        assert rev["created_at"]
        snapshot = json.loads(rev["snapshot_json"])
        assert snapshot["name"] == "销售金额"
        assert snapshot["description"] == "有效订单商品金额总和"
        assert snapshot["definition"] == {
            "version": "v1",
            "field_id": fid,
            "aggregation": "sum",
        }
        assert snapshot["aggregation"] == "sum"
        assert snapshot["time_field_id"] is None
        assert snapshot["status"] == "active"


def test_update_metric_records_incremental_revision(tmp_path: Path) -> None:
    with _app(tmp_path) as client:
        dataset_id, fid = _prepare_ready_dataset(client)
        metric = _create_metric(client, dataset_id, fid)
        metric_id = metric["metric_id"]

        r = client.put(
            f"/api/v1/metrics/{metric_id}",
            json={
                "name": "销售金额 v2",
                "description": "改口径说明",
                "definition": metric["definition"],
            },
        )
        assert r.status_code == 200, r.text

        rows = _revisions(client, metric_id)
        assert [rev["revision"] for rev in rows] == [1, 2]
        assert rows[1]["change_type"] == "updated"
        snap_v1 = json.loads(rows[0]["snapshot_json"])
        snap_v2 = json.loads(rows[1]["snapshot_json"])
        # v2 快照 = 修改后状态；v1 快照不被改写（历史只读，BR-059）
        assert snap_v2["name"] == "销售金额 v2"
        assert snap_v2["description"] == "改口径说明"
        assert snap_v1["name"] == "销售金额"
        assert snap_v1["description"] == "有效订单商品金额总和"
        assert "名称" in (rows[1]["change_summary"] or "")
        assert "说明" in (rows[1]["change_summary"] or "")

        # 无变化的更新不产生新版本
        r = client.put(
            f"/api/v1/metrics/{metric_id}",
            json={"name": "销售金额 v2", "definition": metric["definition"]},
        )
        assert r.status_code == 200, r.text
        assert len(_revisions(client, metric_id)) == 2


def test_delete_metric_records_deleted_revision_and_keeps_history(
    tmp_path: Path,
) -> None:
    with _app(tmp_path) as client:
        dataset_id, fid = _prepare_ready_dataset(client)
        metric = _create_metric(client, dataset_id, fid)
        metric_id = metric["metric_id"]

        r = client.delete(f"/api/v1/metrics/{metric_id}")
        assert r.status_code == 204, r.text

        rows = _revisions(client, metric_id)
        assert [rev["revision"] for rev in rows] == [1, 2]
        assert rows[1]["change_type"] == "deleted"
        snap_deleted = json.loads(rows[1]["snapshot_json"])
        assert snap_deleted["name"] == "销售金额"  # 删除前状态留痕

        with connect_metadata(client.app.state.metadata_db_path) as db_conn:
            gone = db_conn.execute(
                "SELECT 1 FROM metrics WHERE id = ?", (metric_id,)
            ).fetchone()
        assert gone is None  # 指标本体已删
        assert len(rows) == 2  # 历史保留（Q6=A）


# ---------------------------------------------------------------------------
# 变更人（Q5=A）与版本约束
# ---------------------------------------------------------------------------


def test_operator_comes_from_settings(tmp_path: Path) -> None:
    with _app(tmp_path, operator="张三") as client:
        dataset_id, fid = _prepare_ready_dataset(client)
        metric = _create_metric(client, dataset_id, fid)
        rows = _revisions(client, metric["metric_id"])
        assert rows[0]["operator"] == "张三"


def test_metric_revisions_unique_constraint(tmp_path: Path) -> None:
    conn = connect_metadata(tmp_path / "data" / "metadata.db")
    try:
        apply_migrations(conn)
        conn.execute(
            "INSERT INTO metric_revisions"
            " (id, metric_id, dataset_id, revision, snapshot_json,"
            "  change_type, change_summary, operator, effective_at, created_at)"
            " VALUES ('r1', 'm1', 'd1', 1, '{}', 'created', NULL, 'x', 't', 't')"
        )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO metric_revisions"
                " (id, metric_id, dataset_id, revision, snapshot_json,"
                "  change_type, change_summary, operator, effective_at, created_at)"
                " VALUES ('r2', 'm1', 'd1', 1, '{}', 'created', NULL, 'x', 't', 't')"
            )
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# 数据集级联清理（BR-060）
# ---------------------------------------------------------------------------


def test_dataset_delete_cleans_metric_revisions(tmp_path: Path) -> None:
    with _app(tmp_path) as client:
        dataset_id, fid = _prepare_ready_dataset(client)
        metric = _create_metric(client, dataset_id, fid)
        metric_id = metric["metric_id"]
        # 先单独删指标（历史应保留），再删数据集（历史应随数据集清理）
        r = client.delete(f"/api/v1/metrics/{metric_id}")
        assert r.status_code == 204, r.text
        assert len(_revisions(client, metric_id)) == 2

        r = client.delete(f"/api/v1/datasets/{dataset_id}")
        assert r.status_code in (200, 204), r.text

        with connect_metadata(client.app.state.metadata_db_path) as db_conn:
            count = db_conn.execute(
                "SELECT COUNT(*) AS c FROM metric_revisions WHERE dataset_id = ?",
                (dataset_id,),
            ).fetchone()["c"]
        assert count == 0


# ---------------------------------------------------------------------------
# 仓储层历史查询（DP-071 API 的数据基础）
# ---------------------------------------------------------------------------


def test_repository_lists_and_gets_revisions(tmp_path: Path) -> None:
    with _app(tmp_path) as client:
        dataset_id, fid = _prepare_ready_dataset(client)
        metric = _create_metric(client, dataset_id, fid)
        metric_id = metric["metric_id"]
        client.put(
            f"/api/v1/metrics/{metric_id}",
            json={"name": "销售金额 v2", "definition": metric["definition"]},
        )

        with connect_metadata(client.app.state.metadata_db_path) as db_conn:
            repo = MetadataRepository(db_conn)
            listed = repo.list_metric_revisions(metric_id)
            assert [r["revision"] for r in listed] == [2, 1]  # 新版本在前
            one = repo.get_metric_revision(metric_id, 1)
            assert one is not None
            assert json.loads(one["snapshot_json"])["name"] == "销售金额"
            assert repo.get_metric_revision(metric_id, 99) is None
            assert repo.list_metric_revisions("no-such-metric") == []


# ---------------------------------------------------------------------------
# DP-073（Q4=A / BR-061）：run 固化指标版本 + 证据视图标注
# ---------------------------------------------------------------------------


def _evidence_run_dict(**overrides) -> dict:
    """EvidenceService.build_view 所需的最小 run 行。"""
    base = {
        "id": "run-1",
        "dataset_id": "ds-1",
        "data_version": 1,
        "state": "SUCCEEDED",
        "executed_sql": "SELECT 1",
        "prompt_id": "P-001",
        "prompt_version": "v1",
        "prompt_hash": "abc",
        "started_at": "2026-12-09T10:00:00",
        "completed_at": "2026-12-09T10:00:01",
        "duration_ms": 1000,
        "row_count": 1,
        "total_row_count": 1,
        "truncated": 0,
        "semantic_snapshot_json": None,
    }
    base.update(overrides)
    return base


def test_semantic_snapshot_freezes_metric_revision(tmp_path: Path) -> None:
    """run 建立时的语义快照记录当时指标版本；指标修改后旧快照不变。"""
    from datapilot.services.analysis_orchestrator import AnalysisOrchestrator

    with _app(tmp_path) as client:
        dataset_id, fid = _prepare_ready_dataset(client)
        metric = _create_metric(client, dataset_id, fid)
        metric_id = metric["metric_id"]
        orch = AnalysisOrchestrator(
            metadata_db_path=client.app.state.metadata_db_path,
            analytics_db_path=client.app.state.analytics_db_path,
            gateway=None,
            settings=client.app.state.settings,
        )

        # v1 时刻的快照（等价 run 建立时固化的内容）
        _, catalog, _ = orch._load_catalogs(dataset_id)
        snap_v1 = json.loads(AnalysisOrchestrator._semantic_snapshot(catalog))
        assert snap_v1["metrics"] == [
            {"metric_id": metric_id, "name": "销售金额", "revision": 1}
        ]

        # 指标修改后（v2），新快照记 2
        r = client.put(
            f"/api/v1/metrics/{metric_id}",
            json={"name": "销售金额 v2", "definition": metric["definition"]},
        )
        assert r.status_code == 200, r.text
        _, catalog2, _ = orch._load_catalogs(dataset_id)
        snap_v2 = json.loads(AnalysisOrchestrator._semantic_snapshot(catalog2))
        assert snap_v2["metrics"][0]["revision"] == 2

        # 旧快照不被改写（BR-061：历史 run 显示建立时的版本号）
        assert snap_v1["metrics"][0]["revision"] == 1


def test_evidence_view_exposes_frozen_metric_versions(tmp_path: Path) -> None:
    """证据视图平铺输出指标版本；历史 run 标注的是建立时的版本号。"""
    from datapilot.services.evidence_service import EvidenceService

    frozen = json.dumps(
        {
            "fields": [],
            "metrics": [
                {"metric_id": "m1", "name": "销售金额", "revision": 1},
            ],
        },
        ensure_ascii=False,
    )
    view = EvidenceService.build_view(
        _evidence_run_dict(semantic_snapshot_json=frozen)
    )
    assert view["metric_versions"] == [
        {"metric_id": "m1", "name": "销售金额", "revision": 1}
    ]


def test_evidence_view_metric_versions_legacy_and_absent() -> None:
    """旧快照（无 revision 键）不报错、revision=None；无指标快照时为 None。"""
    from datapilot.services.evidence_service import EvidenceService

    legacy = json.dumps(
        {"fields": [], "metrics": [{"metric_id": "m1", "name": "销售金额"}]},
        ensure_ascii=False,
    )
    view = EvidenceService.build_view(
        _evidence_run_dict(semantic_snapshot_json=legacy)
    )
    assert view["metric_versions"] == [
        {"metric_id": "m1", "name": "销售金额", "revision": None}
    ]

    no_metrics = json.dumps({"fields": []}, ensure_ascii=False)
    view2 = EvidenceService.build_view(
        _evidence_run_dict(semantic_snapshot_json=no_metrics)
    )
    assert view2["metric_versions"] is None
