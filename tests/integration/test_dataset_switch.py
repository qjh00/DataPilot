"""DP-011：会话切换数据集 + 执行中禁止切换。"""

from __future__ import annotations

from tests.conftest import make_test_client

import uuid
from pathlib import Path

from fastapi.testclient import TestClient

from datapilot.app import create_app
from datapilot.config import Settings
from tests.fixtures.build_fixtures import build_all


def _app(tmp_path: Path) -> TestClient:
    return make_test_client(Settings(workspace_root=tmp_path))


def _upload_confirm(client: TestClient, path: Path, name: str):
    u = client.post(
        "/api/v1/uploads",
        files={"file": (path.name, path.read_bytes(), "text/csv")},
    ).json()
    return client.post(
        f"/api/v1/uploads/{u['upload_id']}/confirm", json={"name": name}
    ).json()["dataset_id"]


def test_switch_changes_dataset_isolation_preserved(
    tmp_path: Path, built_fixtures
) -> None:
    fixture_dir, _ = built_fixtures
    source = fixture_dir / "clean_small.csv"

    with _app(tmp_path) as client:
        ds_a = _upload_confirm(client, source, "A")
        ds_b = _upload_confirm(client, source, "B")

        # 建 session on A
        s = client.post("/api/v1/sessions", json={"dataset_id": ds_a}).json()
        sid = s["session_id"]

        assert client.get(f"/api/v1/sessions/{sid}").json()["dataset_id"] == ds_a

        # DP-133：模拟旧轮次留下的白名单上下文快照；切换后不得污染新数据集。
        from datapilot.infrastructure.db.connection import connect_metadata

        db_path = client.app.state.metadata_db_path
        with connect_metadata(db_path) as conn:
            conn.execute(
                "INSERT INTO conversation_turns "
                "(id, session_id, sequence, user_question, context_snapshot_json, created_at) "
                "VALUES (?, ?, 1, 'old question', ?, ?)",
                (
                    uuid.uuid4().hex, sid,
                    '{"filters": [{"field_id": "old-filter"}]}',
                    "2026-12-13T00:00:00+00:00",
                ),
            )
            conn.commit()

        # 切到 B
        sw = client.post(
            f"/api/v1/sessions/{sid}/switch", json={"dataset_id": ds_b}
        )
        assert sw.status_code == 200, sw.text

        got = client.get(f"/api/v1/sessions/{sid}").json()
        assert got["dataset_id"] == ds_b
        with connect_metadata(db_path) as conn:
            snapshots = conn.execute(
                "SELECT context_snapshot_json FROM conversation_turns "
                "WHERE session_id=?",
                (sid,),
            ).fetchall()
        assert snapshots and all(row[0] is None for row in snapshots)


def test_switch_to_same_dataset_noop(
    tmp_path: Path, built_fixtures
) -> None:
    fixture_dir, _ = built_fixtures
    source = fixture_dir / "clean_small.csv"

    with _app(tmp_path) as client:
        ds = _upload_confirm(client, source, "X")
        s = client.post("/api/v1/sessions", json={"dataset_id": ds}).json()
        sid = s["session_id"]

        sw = client.post(
            f"/api/v1/sessions/{sid}/switch", json={"dataset_id": ds}
        )
        assert sw.status_code == 409
        assert sw.json()["error"]["code"] == "SAME_DATASET"


def test_switch_nonexistent_dataset_404(
    tmp_path: Path, built_fixtures
) -> None:
    fixture_dir, _ = built_fixtures
    source = fixture_dir / "clean_small.csv"

    with _app(tmp_path) as client:
        ds = _upload_confirm(client, source, "Y")
        s = client.post("/api/v1/sessions", json={"dataset_id": ds}).json()
        sid = s["session_id"]

        sw = client.post(
            f"/api/v1/sessions/{sid}/switch",
            json={"dataset_id": uuid.uuid4().hex},
        )
        assert sw.status_code == 404
        assert sw.json()["error"]["code"] == "DATASET_NOT_FOUND"


def test_switch_missing_session_404(tmp_path: Path) -> None:
    with _app(tmp_path) as client:
        sw = client.post(
            f"/api/v1/sessions/{uuid.uuid4().hex}/switch",
            json={"dataset_id": uuid.uuid4().hex},
        )
        assert sw.status_code == 404
        assert sw.json()["error"]["code"] == "SESSION_NOT_FOUND"
