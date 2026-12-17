"""DP-048 API 集成测试：DELETE /api/v1/datasets/{dataset_id}（FR-007）。

复用 ready_app + 直接落库种子（构造进行中 run）模式。
"""

from __future__ import annotations

from tests.conftest import make_test_client

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from datapilot.app import create_app
from datapilot.config import Settings
from datapilot.infrastructure.db.connection import connect_metadata

NOW = "2026-12-08T10:00:00+00:00"


def _app(tmp_path: Path) -> TestClient:
    return make_test_client(Settings(workspace_root=tmp_path))


def _upload_and_confirm(
    client: TestClient, fixture_dir: Path, csv_name: str = "clean_small.csv"
) -> str:
    upload = client.post(
        "/api/v1/uploads",
        files={"file": (csv_name, (fixture_dir / csv_name).read_bytes(), "text/csv")},
    ).json()
    return client.post(
        f"/api/v1/uploads/{upload['upload_id']}/confirm",
        json={"name": "订单数据"},
    ).json()["dataset_id"]


@pytest.fixture
def ready_app(tmp_path: Path, built_fixtures):
    fixture_dir, _ = built_fixtures
    with _app(tmp_path) as client:
        client.app.state.dataset_id = _upload_and_confirm(client, fixture_dir)
        yield client


def _seed_in_progress_run(client: TestClient, dataset_id: str, state: str = "EXECUTING"):
    """直接落库构造进行中 run（确定性，不依赖运行时状态竞态）。"""
    with connect_metadata(client.app.state.metadata_db_path) as conn:
        conn.execute(
            "INSERT INTO analysis_sessions (id, dataset_id, status, created_at, updated_at)"
            " VALUES ('sess-del', ?, 'ACTIVE', ?, ?)",
            (dataset_id, NOW, NOW),
        )
        conn.execute(
            "INSERT INTO conversation_turns (id, session_id, sequence, user_question, created_at)"
            " VALUES ('turn-del', 'sess-del', 1, '种子问题', ?)",
            (NOW,),
        )
        conn.execute(
            "INSERT INTO runs (id, turn_id, dataset_id, data_version, state, client_turn_id)"
            " VALUES ('run-del', 'turn-del', ?, 1, ?, 'client-del')",
            (dataset_id, state),
        )


# --------------------------------------------------------------------------
# 1. 路由存在（DELETE 方法）
# --------------------------------------------------------------------------


def test_delete_route_exists():
    from datapilot.api.datasets import router

    routes = [r for r in router.routes if getattr(r, "path", "").endswith("/datasets/{dataset_id}")]
    assert routes, "router 应包含 /datasets/{dataset_id} 路由"
    assert any("DELETE" in getattr(r, "methods", set()) for r in routes), "应支持 DELETE 方法"


# --------------------------------------------------------------------------
# 2. 正常：删除成功 + 摘要 + 列表消失
# --------------------------------------------------------------------------


def test_delete_dataset_happy_path(ready_app: TestClient):
    client = ready_app
    dataset_id = client.app.state.dataset_id

    resp = client.delete(f"/api/v1/datasets/{dataset_id}")
    assert resp.status_code == 200
    body = resp.json()
    assert body["dataset_id"] == dataset_id
    assert body["warnings"] == []
    # 级联摘要（BR-037 清单口径）
    assert body["deleted"]["datasets"] == 1
    assert body["deleted"]["source_files"] == 1

    listing = client.get("/api/v1/datasets").json()
    assert all(d["dataset_id"] != dataset_id for d in listing["datasets"])


# --------------------------------------------------------------------------
# 3. 异常：404（EX-035）与重复删除
# --------------------------------------------------------------------------


def test_delete_missing_dataset_returns_404(ready_app: TestClient):
    client = ready_app
    resp = client.delete("/api/v1/datasets/no-such-dataset")
    assert resp.status_code == 404
    assert resp.json()["error"]["code"] == "DATASET_NOT_FOUND"


def test_repeat_delete_returns_404(ready_app: TestClient):
    client = ready_app
    dataset_id = client.app.state.dataset_id

    assert client.delete(f"/api/v1/datasets/{dataset_id}").status_code == 200
    assert client.delete(f"/api/v1/datasets/{dataset_id}").status_code == 404


# --------------------------------------------------------------------------
# 4. 异常：正在执行的分析阻断 409 DELETE_BLOCKED（EX-036），零改动
# --------------------------------------------------------------------------


@pytest.mark.parametrize("state", ["CREATED", "EXECUTING"])
def test_delete_blocked_by_in_progress_run(ready_app: TestClient, state: str):
    client = ready_app
    dataset_id = client.app.state.dataset_id
    _seed_in_progress_run(client, dataset_id, state)

    resp = client.delete(f"/api/v1/datasets/{dataset_id}")
    assert resp.status_code == 409
    body = resp.json()
    assert body["error"]["code"] == "DELETE_BLOCKED"
    # 钉住前端展示用的真实原因文案（含数量）
    assert "正在执行的分析" in body["error"]["message"]

    # 零改动：数据集仍在列表
    listing = client.get("/api/v1/datasets").json()
    assert any(d["dataset_id"] == dataset_id for d in listing["datasets"])


def test_delete_allows_pending_clarification_runs(ready_app: TestClient):
    """DEC-20261208-49：等待澄清不阻断删除，随数据集级联清掉。"""
    client = ready_app
    dataset_id = client.app.state.dataset_id
    _seed_in_progress_run(client, dataset_id, "PENDING_CLARIFICATION")

    resp = client.delete(f"/api/v1/datasets/{dataset_id}")

    assert resp.status_code == 200
    listing = client.get("/api/v1/datasets").json()
    assert all(d["dataset_id"] != dataset_id for d in listing["datasets"])


# --------------------------------------------------------------------------
# 5. 边界：删除后重新导入同名文件成功（无残留阻塞）
# --------------------------------------------------------------------------


def test_delete_then_reimport_same_file(ready_app: TestClient, built_fixtures):
    client = ready_app
    fixture_dir, _ = built_fixtures
    dataset_id = client.app.state.dataset_id

    assert client.delete(f"/api/v1/datasets/{dataset_id}").status_code == 200

    new_id = _upload_and_confirm(client, fixture_dir)
    assert new_id != dataset_id
    listing = client.get("/api/v1/datasets").json()
    assert any(d["dataset_id"] == new_id for d in listing["datasets"])
