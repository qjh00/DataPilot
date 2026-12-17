"""DP-056 会话数据集范围 API 集成测试（TDD 先红后绿，零 API）。

SpecDD 规格：specs/18-v1.2-specdd.md DP-056 节（TC-056-01～13）。
直接落库种子 + TestClient，只测 HTTP 契约与错误码；不调用真实模型。
"""
from __future__ import annotations

from tests.conftest import make_test_client

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from datapilot.app import create_app
from datapilot.config import Settings
from datapilot.infrastructure.db.connection import connect_metadata, transaction

NOW = "2026-12-09T12:00:00+00:00"


def _app(tmp_path: Path) -> TestClient:
    return make_test_client(Settings(workspace_root=tmp_path))


def _seed(client: TestClient) -> None:
    """固定种子：4 个业务数据集（ds-a 主 + ds-b/c/d 候选），各带文本关联列。"""
    with connect_metadata(client.app.state.metadata_db_path) as conn:
        with transaction(conn):
            for ds_id, name in [
                ("ds-a", "销售"),
                ("ds-b", "商品"),
                ("ds-c", "广告"),
                ("ds-d", "库存"),
            ]:
                conn.execute(
                    "INSERT INTO source_files (id, original_name,"
                    " stored_relative_path, size_bytes, mime_type, sha256,"
                    " created_at) VALUES (?, ?, ?, 8, 'text/csv', ?, ?)",
                    (f"src-{ds_id}", f"{name}.csv",
                     f"data/uploads/{ds_id}/{name}.csv", "c" * 64, NOW),
                )
                conn.execute(
                    "INSERT INTO datasets (id, source_file_id, name, kind,"
                    " status, internal_table_name, created_at, updated_at)"
                    " VALUES (?, ?, ?, 'business', 'ready', ?, ?, ?)",
                    (ds_id, f"src-{ds_id}", name,
                     f"ds_{'x' * 30}{ds_id[-1]}", NOW, NOW),
                )
                conn.execute(
                    "INSERT INTO dataset_fields (id, dataset_id, ordinal,"
                    " source_name, internal_name, inferred_type, effective_type)"
                    " VALUES (?, ?, 0, ?, 'c_0', 'text', 'text')",
                    (f"f-{ds_id[-1]}-text", ds_id, f"{name}ID"),
                )


@pytest.fixture
def api(tmp_path: Path):
    with _app(tmp_path) as client:
        _seed(client)
        yield client


def _declare_relation(client: TestClient, left_ds: str, right_ds: str):
    return client.post(
        f"/api/v1/datasets/{left_ds}/relations",
        json={
            "left_field_id": f"f-{left_ds[-1]}-text",
            "right_dataset_id": right_ds,
            "right_field_id": f"f-{right_ds[-1]}-text",
            "join_type": "LEFT",
        },
    )


def _new_session(client: TestClient, dataset_id: str = "ds-a") -> str:
    resp = client.post("/api/v1/sessions", json={"dataset_id": dataset_id})
    assert resp.status_code == 201
    return resp.json()["session_id"]


def _put_scope(client: TestClient, session_id: str, primary: str, joined: list):
    return client.put(
        f"/api/v1/sessions/{session_id}/scope",
        json={"primary_dataset_id": primary, "joined": joined},
    )


def _create_run_in_state(client: TestClient, session_id: str, state: str) -> str:
    """直接落库创建 run 并置指定状态（确定性，不走编排/模型）。"""
    from datapilot.repositories.run_repository import RunRepository

    with connect_metadata(client.app.state.metadata_db_path) as conn:
        with transaction(conn):
            repo = RunRepository(conn)
            turn_id = repo.create_turn(session_id, 1, "问题", None)
            run_id = "run-" + session_id[:8] + state.lower()
            repo.create_run(
                run_id=run_id,
                turn_id=turn_id,
                dataset_id="ds-a",
                data_version=1,
                client_turn_id=f"ct-{state}",
            )
            repo.update_run_fields(run_id, state=state)
    return run_id


# ---------- TC-056-01/02：登记与整单替换 ----------


def test_put_scope_and_get_roundtrip(api):
    assert _declare_relation(api, "ds-a", "ds-b").status_code == 200
    sid = _new_session(api)
    resp = _put_scope(api, sid, "ds-a", [{"dataset_id": "ds-b", "relation_id": _rel_id(api, "ds-a", "ds-b")}])
    assert resp.status_code == 200
    body = resp.json()
    assert body["primary_dataset_id"] == "ds-a"
    assert body["dataset_ids"] == ["ds-a", "ds-b"]
    got = api.get(f"/api/v1/sessions/{sid}/scope").json()
    assert got["primary_dataset_id"] == "ds-a"
    assert [j["dataset_id"] for j in got["joined"]] == ["ds-b"]


def test_put_scope_replaces_previous(api):
    assert _declare_relation(api, "ds-a", "ds-b").status_code == 200
    assert _declare_relation(api, "ds-a", "ds-c").status_code == 200
    sid = _new_session(api)
    _put_scope(api, sid, "ds-a", [{"dataset_id": "ds-b", "relation_id": _rel_id(api, "ds-a", "ds-b")}])
    resp = _put_scope(api, sid, "ds-a", [{"dataset_id": "ds-c", "relation_id": _rel_id(api, "ds-a", "ds-c")}])
    assert resp.status_code == 200
    got = api.get(f"/api/v1/sessions/{sid}/scope").json()
    assert [j["dataset_id"] for j in got["joined"]] == ["ds-c"]


# ---------- TC-056-03～05/09：范围校验矩阵 ----------


def test_put_scope_third_joined_rejected(api):
    for right in ("ds-b", "ds-c", "ds-d"):
        assert _declare_relation(api, "ds-a", right).status_code == 200
    sid = _new_session(api)
    joined = [
        {"dataset_id": d, "relation_id": _rel_id(api, "ds-a", d)}
        for d in ("ds-b", "ds-c", "ds-d")
    ]
    resp = _put_scope(api, sid, "ds-a", joined)
    assert resp.status_code == 422
    assert resp.json()["error"]["code"] == "SCOPE_LIMIT_EXCEEDED"


def test_put_scope_bad_relation_rejected(api):
    assert _declare_relation(api, "ds-a", "ds-b").status_code == 200
    sid = _new_session(api)
    resp = _put_scope(
        api, sid, "ds-a", [{"dataset_id": "ds-b", "relation_id": "rel-none"}]
    )
    assert resp.status_code == 422
    assert resp.json()["error"]["code"] == "SCOPE_INVALID"


def test_put_scope_duplicate_dataset_rejected(api):
    assert _declare_relation(api, "ds-a", "ds-b").status_code == 200
    sid = _new_session(api)
    rel = _rel_id(api, "ds-a", "ds-b")
    resp = _put_scope(
        api,
        sid,
        "ds-a",
        [
            {"dataset_id": "ds-b", "relation_id": rel},
            {"dataset_id": "ds-b", "relation_id": rel},
        ],
    )
    assert resp.status_code == 422
    assert resp.json()["error"]["code"] == "SCOPE_INVALID"


def test_put_scope_primary_mismatch_rejected(api):
    sid = _new_session(api)  # 会话主数据集 = ds-a
    resp = _put_scope(api, sid, "ds-b", [])
    assert resp.status_code == 422
    assert resp.json()["error"]["code"] == "SCOPE_INVALID"


# ---------- TC-056-06/07：404 与未知字段 ----------


def test_put_scope_missing_session_or_dataset_404(api):
    resp = _put_scope(api, "no-such-session", "ds-a", [])
    assert resp.status_code == 404
    assert resp.json()["error"]["code"] == "SESSION_NOT_FOUND"
    sid = _new_session(api)
    resp2 = _put_scope(api, sid, "ds-nope", [])
    assert resp2.status_code == 404
    assert resp2.json()["error"]["code"] == "DATASET_NOT_FOUND"


def test_put_scope_unknown_field_rejected(api):
    sid = _new_session(api)
    resp = api.put(
        f"/api/v1/sessions/{sid}/scope",
        json={"primary_dataset_id": "ds-a", "joined": [], "internal": "x"},
    )
    assert resp.status_code == 422


# ---------- TC-056-08：执行中禁改 ----------


def test_put_scope_locked_while_executing(api):
    sid = _new_session(api)
    _create_run_in_state(api, sid, "EXECUTING")
    resp = _put_scope(api, sid, "ds-a", [])
    assert resp.status_code == 409
    assert resp.json()["error"]["code"] == "SCOPE_LOCKED"
    # 终态后允许再改（DEC-20261208-49 口径）
    with connect_metadata(api.app.state.metadata_db_path) as conn:
        with transaction(conn):
            conn.execute("UPDATE runs SET state = 'SUCCEEDED'")
    resp2 = _put_scope(api, sid, "ds-a", [])
    assert resp2.status_code == 200


# ---------- TC-056-10/11：run 范围快照 ----------


def test_run_scope_snapshot_on_submit_turn(api, monkeypatch):
    assert _declare_relation(api, "ds-a", "ds-b").status_code == 200
    sid = _new_session(api)
    rel = _rel_id(api, "ds-a", "ds-b")
    _put_scope(api, sid, "ds-a", [{"dataset_id": "ds-b", "relation_id": rel}])

    monkeypatch.setattr(
        "datapilot.api.sessions._orchestrator",
        lambda request: type("O", (), {"execute_run": lambda self, run_id: None})(),
    )
    resp = api.post(
        f"/api/v1/sessions/{sid}/turns",
        json={"question": "跨表问题", "client_turn_id": "ct-1"},
    )
    assert resp.status_code == 202
    run_id = resp.json()["run_id"]

    with connect_metadata(api.app.state.metadata_db_path) as conn:
        rows = conn.execute(
            "SELECT dataset_id, role, relation_id FROM run_dataset_scope"
            " WHERE run_id = ? ORDER BY role",
            (run_id,),
        ).fetchall()
    got = {(r["dataset_id"], r["role"], r["relation_id"]) for r in rows}
    assert got == {("ds-a", "primary", None), ("ds-b", "joined", rel)}


def test_no_scope_no_snapshot_rows(api, monkeypatch):
    sid = _new_session(api)
    monkeypatch.setattr(
        "datapilot.api.sessions._orchestrator",
        lambda request: type("O", (), {"execute_run": lambda self, run_id: None})(),
    )
    resp = api.post(
        f"/api/v1/sessions/{sid}/turns",
        json={"question": "单表问题", "client_turn_id": "ct-1"},
    )
    assert resp.status_code == 202
    run_id = resp.json()["run_id"]
    with connect_metadata(api.app.state.metadata_db_path) as conn:
        n = conn.execute(
            "SELECT COUNT(*) AS n FROM run_dataset_scope WHERE run_id = ?",
            (run_id,),
        ).fetchone()["n"]
    assert n == 0  # 零迁移承诺：无登记不写快照


# ---------- TC-056-12：GET 无登记默认单数据集 ----------


def test_get_scope_default_single_dataset(api):
    sid = _new_session(api)
    got = api.get(f"/api/v1/sessions/{sid}/scope").json()
    assert got["primary_dataset_id"] == "ds-a"
    assert got["joined"] == []
    assert got["dataset_ids"] == ["ds-a"]


# ---------- TC-056-13：错误建议文案契约 ----------


def test_error_suggestions_contract():
    from datapilot.api.runs import _ERROR_SUGGESTIONS

    for code in ("JOIN_NOT_DECLARED", "JOIN_NOT_SUPPORTED"):
        assert _ERROR_SUGGESTIONS.get(code), f"{code} 缺少建议文案"


def _rel_id(client: TestClient, left_ds: str, other_ds: str | None = None) -> str:
    """取 left_ds 与 other_ds 之间关联的 id（按端点数据集匹配，避免列表顺序不稳定）。"""
    resp = client.get(f"/api/v1/datasets/{left_ds}/relations")
    assert resp.status_code == 200
    rels = resp.json()["relations"]
    if other_ds is not None:
        for r in rels:
            if {r["left_dataset_id"], r["right_dataset_id"]} == {left_ds, other_ds}:
                return r["id"]
        raise AssertionError(f"未找到 {left_ds} 与 {other_ds} 之间的关联")
    return rels[0]["id"]
