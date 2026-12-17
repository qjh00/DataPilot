"""DP-053 API 集成测试：关联声明 CRUD（FR-062 / UX-T24～26、30）。

SpecDD 规格：specs/18-v1.2-specdd.md DP-053 节。
直接落库种子 + TestClient，只测 HTTP 契约与错误码。
"""

from __future__ import annotations

from tests.conftest import make_test_client

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from datapilot.app import create_app
from datapilot.config import Settings
from datapilot.infrastructure.db.connection import connect_metadata, transaction

NOW = "2026-12-08T12:00:00+00:00"


def _app(tmp_path: Path) -> TestClient:
    return make_test_client(Settings(workspace_root=tmp_path))


def _seed(client: TestClient) -> None:
    """固定种子：业务 ds-a/ds-b + 汇总 ds-sum + 兼容/不兼容字段。"""
    with connect_metadata(client.app.state.metadata_db_path) as conn:
        with transaction(conn):
            for ds_id, name, kind in [
                ("ds-a", "销售", "business"),
                ("ds-b", "商品", "business"),
                ("ds-sum", "汇总", "summary"),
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
                    " VALUES (?, ?, ?, ?, 'ready', ?, ?, ?)",
                    (ds_id, f"src-{ds_id}", name, kind,
                     f"ds_{'x' * 30}{ds_id[-1]}", NOW, NOW),
                )
            fields = [
                ("f-a-text", "ds-a", 0, "text", "商品ID"),
                ("f-a-num", "ds-a", 1, "number", "销售额"),
                ("f-b-text", "ds-b", 0, "text", "商品ID"),
                ("f-b-num", "ds-b", 1, "number", "售价"),
                ("f-s-num", "ds-sum", 0, "number", "合计"),
            ]
            for field_id, ds_id, ordinal, ftype, label in fields:
                conn.execute(
                    "INSERT INTO dataset_fields (id, dataset_id, ordinal,"
                    " source_name, internal_name, inferred_type, effective_type)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (field_id, ds_id, ordinal, label, f"c_{ordinal}",
                     ftype, ftype),
                )


@pytest.fixture
def api(tmp_path: Path):
    with _app(tmp_path) as client:
        _seed(client)
        yield client


def _post(client, dataset_id="ds-a", **overrides):
    body = {
        "left_field_id": "f-a-text",
        "right_dataset_id": "ds-b",
        "right_field_id": "f-b-text",
        "join_type": "LEFT",
    }
    body.update(overrides)
    return client.post(f"/api/v1/datasets/{dataset_id}/relations", json=body)


# TC-053-01 / 02 正常与双侧可见


def test_create_relation_and_visible_from_both_sides(api):
    resp = _post(api)
    assert resp.status_code == 200, resp.text
    relation = resp.json()
    assert relation["join_type"] == "LEFT"
    assert "left_dataset_name" in relation

    left = api.get("/api/v1/datasets/ds-a/relations").json()["relations"]
    right = api.get("/api/v1/datasets/ds-b/relations").json()["relations"]
    assert len(left) == len(right) == 1
    assert left[0]["id"] == right[0]["id"] == relation["id"]


# TC-053-11 不泄露内部标识符


def test_relation_payload_has_no_internal_identifiers(api):
    relation = _post(api).json()
    for key in relation:
        assert "internal" not in key, f"响应泄露内部标识符: {key}"


# TC-053-03～06 校验矩阵


def test_type_mismatch_rejected(api):
    resp = _post(api, right_field_id="f-b-num")
    assert resp.status_code == 422
    assert resp.json()["error"]["code"] == "RELATION_TYPE_MISMATCH"


def test_field_not_belonging_rejected(api):
    resp = _post(api, right_field_id="f-a-num")
    assert resp.status_code == 422
    assert resp.json()["error"]["code"] == "RELATION_FIELD_NOT_FOUND"


def test_duplicate_rejected(api):
    assert _post(api).status_code == 200
    resp = _post(api)
    assert resp.status_code == 422
    assert resp.json()["error"]["code"] == "RELATION_DUPLICATE"


def test_self_relation_rejected(api):
    resp = _post(api, right_dataset_id="ds-a", right_field_id="f-a-num")
    assert resp.status_code == 422
    assert resp.json()["error"]["code"] == "RELATION_INVALID"


def test_summary_dataset_rejected(api):
    resp = _post(api, right_dataset_id="ds-sum", right_field_id="f-s-num")
    assert resp.status_code == 422
    assert resp.json()["error"]["code"] == "RELATION_INVALID"


# TC-053-07 PUT


def test_update_join_type(api):
    relation = _post(api).json()
    resp = api.put(
        f"/api/v1/datasets/ds-a/relations/{relation['id']}",
        json={"join_type": "INNER"},
    )
    assert resp.status_code == 200
    assert resp.json()["join_type"] == "INNER"

    bad = api.put(
        f"/api/v1/datasets/ds-a/relations/{relation['id']}",
        json={"join_type": "CROSS"},
    )
    assert bad.status_code == 422


# TC-053-08 / 09 / 10 404 与删除


def test_put_delete_unknown_or_foreign_relation_404(api):
    relation = _post(api).json()

    for method in ("put", "delete"):
        url = f"/api/v1/datasets/ds-sum/relations/{relation['id']}"
        if method == "put":
            resp = api.put(url, json={"join_type": "LEFT"})
        else:
            resp = api.delete(url)
        assert resp.status_code == 404, f"{method} 用错数据集应 404"

    missing = api.delete("/api/v1/datasets/ds-a/relations/no-such-id")
    assert missing.status_code == 404


def test_delete_relation_then_list_empty(api):
    relation = _post(api).json()
    resp = api.delete(f"/api/v1/datasets/ds-a/relations/{relation['id']}")
    assert resp.status_code == 200
    assert resp.json()["deleted"] is True

    assert api.get("/api/v1/datasets/ds-a/relations").json()["relations"] == []


def test_unknown_dataset_404(api):
    assert _post(api, dataset_id="no-such-ds").status_code == 404
    assert api.get("/api/v1/datasets/no-such-ds/relations").status_code == 404


# 请求体硬校验（extra="forbid"）


def test_request_body_rejects_unknown_fields(api):
    resp = api.post(
        "/api/v1/datasets/ds-a/relations",
        json={
            "left_field_id": "f-a-text",
            "right_dataset_id": "ds-b",
            "right_field_id": "f-b-text",
            "internal_table_name": "evil",
        },
    )
    assert resp.status_code == 422
