"""DP-123 共享设置变更 API 集成测试（TC-123-03~09）。

口径（FR-072 / BR-124 / UX-T44 / DEC-20261211-120 全选 A）：
- 新端点 PATCH /api/v1/datasets/{dataset_id}/visibility，body {visibility: private|team}；
- 鉴权：DATASET_MANAGE 角色 + require_access(write=True) → owner 或 admin，否则 403/404；
- 成功写普通档审计 dataset.share.update（detail from/to），失败由中间件补记 fail 行；
- GET /datasets 与 GET /datasets/{id} 含 owner_user_id/owner_username/visibility，NULL→private；
- 幂等：切同值不写审计；非法 body 422。
"""

from __future__ import annotations

import json
import sqlite3
from contextlib import ExitStack
from pathlib import Path

from datapilot.config import Settings
from tests.conftest import make_test_client

TS = "2026-12-11T10:00:00+00:00"
UA, UB = "user-a", "user-b"


def _settings(tmp_path: Path) -> Settings:
    return Settings(workspace_root=tmp_path, _env_file=None)


def _seed_datasets(db_path: Path) -> None:
    conn = sqlite3.connect(str(db_path))
    try:
        conn.execute(
            "INSERT OR IGNORE INTO source_files (id, original_name, stored_relative_path,"
            " size_bytes, mime_type, sha256, created_at)"
            " VALUES ('sf1','o.csv','data/o.csv',1,'text/csv',?,?)",
            ("a" * 64, TS),
        )
        for ds, owner, vis in (
            ("ds-priv", UA, "private"),
            ("ds-team", UA, "team"),
            ("ds-null", UA, None),  # 存量未标记，应归一化显示为 private
        ):
            conn.execute(
                "INSERT INTO datasets (id, source_file_id, name, kind, status,"
                " created_at, updated_at, owner_user_id, visibility)"
                " VALUES (?, 'sf1', ?, 'business', 'ready', ?, ?, ?, ?)",
                (ds, ds, TS, TS, owner, vis),
            )
        conn.commit()
    finally:
        conn.close()


def _audit_conn(db_path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    return conn


def _share_audit_rows(db_path: Path, target_id: str) -> list[sqlite3.Row]:
    conn = _audit_conn(db_path)
    try:
        return conn.execute(
            "SELECT action, result, target_type, target_id, detail_json, actor_user_id"
            " FROM audit_logs WHERE action = 'dataset.share.update' AND target_id = ?"
            " ORDER BY created_at, id",
            (target_id,),
        ).fetchall()
    finally:
        conn.close()


def _clients(tmp_path: Path):
    """A(分析师/owner)、B(分析师/他者)、管理员、查看者 共享同一库。"""
    settings = _settings(tmp_path)
    stack = ExitStack()
    ca = stack.enter_context(make_test_client(settings, role="analyst", user_id=UA))
    cb = stack.enter_context(make_test_client(settings, role="analyst", user_id=UB))
    cadmin = stack.enter_context(make_test_client(settings, role="admin"))
    cviewer = stack.enter_context(make_test_client(settings, role="viewer"))
    _seed_datasets(settings.workspace_root / "data" / "metadata.db")
    return stack, ca, cb, cadmin, cviewer, settings


# --------------------------------------------------------------------------
# TC-123-03：owner PATCH private→team 200，返回 previous/to，DB 已更新 + 审计 success
# --------------------------------------------------------------------------


def test_owner_toggle_private_to_team(tmp_path: Path) -> None:
    stack, ca, *_ , settings = _clients(tmp_path)
    db_path = settings.workspace_root / "data" / "metadata.db"
    with stack:
        resp = ca.patch("/api/v1/datasets/ds-priv/visibility", json={"visibility": "team"})
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["dataset_id"] == "ds-priv"
        assert body["visibility"] == "team"
        assert body["previous_visibility"] == "private"

        # DB 已落库
        conn = _audit_conn(db_path)
        try:
            row = conn.execute(
                "SELECT visibility FROM datasets WHERE id = 'ds-priv'"
            ).fetchone()
            assert row["visibility"] == "team"
        finally:
            conn.close()

        # 审计 success 行，detail 含 from/to
        rows = _share_audit_rows(db_path, "ds-priv")
        assert len(rows) == 1
        assert rows[0]["result"] == "success"
        detail = json.loads(rows[0]["detail_json"])
        assert detail["from"] == "private"
        assert detail["to"] == "team"


# --------------------------------------------------------------------------
# TC-123-04：幂等——切到同值不写审计、返回当前态
# --------------------------------------------------------------------------


def test_idempotent_toggle_no_audit(tmp_path: Path) -> None:
    stack, ca, *_ , settings = _clients(tmp_path)
    db_path = settings.workspace_root / "data" / "metadata.db"
    with stack:
        before = len(_share_audit_rows(db_path, "ds-team"))
        resp = ca.patch("/api/v1/datasets/ds-team/visibility", json={"visibility": "team"})
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["visibility"] == "team"
        assert body["previous_visibility"] == "team"
        after = len(_share_audit_rows(db_path, "ds-team"))
        assert after == before  # no-op 不写审计


# --------------------------------------------------------------------------
# TC-123-05：非 owner analyst PATCH 他人 team 数据集 → 403 + 审计 fail 行（失败留痕）
# --------------------------------------------------------------------------


def test_non_owner_patch_403_and_fail_audit(tmp_path: Path) -> None:
    stack, _, cb, *_ , settings = _clients(tmp_path)
    db_path = settings.workspace_root / "data" / "metadata.db"
    with stack:
        resp = cb.patch("/api/v1/datasets/ds-team/visibility", json={"visibility": "private"})
        assert resp.status_code == 403
        assert resp.json()["error"]["code"] == "PERMISSION_DENIED"
        # DB 未被改动
        conn = _audit_conn(db_path)
        try:
            assert conn.execute(
                "SELECT visibility FROM datasets WHERE id = 'ds-team'"
            ).fetchone()["visibility"] == "team"
        finally:
            conn.close()
        # 失败留痕：fail 审计行
        rows = _share_audit_rows(db_path, "ds-team")
        assert any(r["result"] == "fail" for r in rows)


# --------------------------------------------------------------------------
# TC-123-06：viewer PATCH → 403（角色）；不存在 → 404 不泄露存在性
# --------------------------------------------------------------------------


def test_viewer_patch_403_and_unknown_404(tmp_path: Path) -> None:
    stack, _, _, cadmin, cviewer, settings = _clients(tmp_path)
    db_path = settings.workspace_root / "data" / "metadata.db"
    with stack:
        # viewer 角色门槛 403（即使是自己也无 DATASET_MANAGE）
        resp = cviewer.patch("/api/v1/datasets/ds-team/visibility", json={"visibility": "private"})
        assert resp.status_code == 403
        # 不存在的数据集：404（与不可见同码，防探测），不是 403
        resp2 = cadmin.patch("/api/v1/datasets/no-such/visibility", json={"visibility": "team"})
        assert resp2.status_code == 404
        assert resp2.json()["error"]["code"] == "DATASET_NOT_FOUND"
        # 无 success 审计行
        rows = _share_audit_rows(db_path, "no-such")
        assert all(r["result"] != "success" for r in rows)


# --------------------------------------------------------------------------
# TC-123-07：admin PATCH 他人数据集成功；切 team 后第三方可见，切 private 后不可见（UX-T44）
# --------------------------------------------------------------------------


def test_admin_can_toggle_others_and_visibility_live(tmp_path: Path) -> None:
    stack, ca, cb, cadmin, *_ , settings = _clients(tmp_path)
    with stack:
        # 初始 B 看不见 ds-priv
        assert cb.get("/api/v1/datasets/ds-priv").status_code == 404
        # admin 把 A 的私有数据集改成 team
        resp = cadmin.patch("/api/v1/datasets/ds-priv/visibility", json={"visibility": "team"})
        assert resp.status_code == 200
        # B 立即可见（无缓存，每次重算）
        assert cb.get("/api/v1/datasets/ds-priv").status_code == 200
        assert "ds-priv" in {d["dataset_id"] for d in cb.get("/api/v1/datasets").json()["datasets"]}
        # admin 再改回 private，B 立刻不可见
        resp2 = cadmin.patch("/api/v1/datasets/ds-priv/visibility", json={"visibility": "private"})
        assert resp2.status_code == 200
        assert cb.get("/api/v1/datasets/ds-priv").status_code == 404
        assert "ds-priv" not in {d["dataset_id"] for d in cb.get("/api/v1/datasets").json()["datasets"]}


# --------------------------------------------------------------------------
# TC-123-08：GET /datasets 与 GET /datasets/{id} 含三字段；NULL 归一化 private
# --------------------------------------------------------------------------


def test_get_datasets_returns_owner_fields(tmp_path: Path) -> None:
    stack, ca, *_ , settings = _clients(tmp_path)
    with stack:
        datasets = {d["dataset_id"]: d for d in ca.get("/api/v1/datasets").json()["datasets"]}
        # A 是 owner，能看到全部三条
        assert set(datasets) == {"ds-priv", "ds-team", "ds-null"}
        for d in datasets.values():
            assert "owner_user_id" in d
            assert "owner_username" in d
            assert "visibility" in d
        assert datasets["ds-priv"]["visibility"] == "private"
        assert datasets["ds-team"]["visibility"] == "team"
        # NULL 归一化为 private（前端不感知 NULL 语义）
        assert datasets["ds-null"]["visibility"] == "private"
        # owner 用户名 = make_test_client 生成的 u-user-a
        assert datasets["ds-priv"]["owner_user_id"] == UA
        assert datasets["ds-priv"]["owner_username"] == f"u-{UA[:8]}"

        # 详情端点也含三字段
        detail = ca.get("/api/v1/datasets/ds-priv").json()
        assert detail["owner_user_id"] == UA
        assert detail["visibility"] == "private"
        assert detail["owner_username"] == f"u-{UA[:8]}"


# --------------------------------------------------------------------------
# TC-123-09：非法 body（缺字段 / 非法值 / 额外字段）→ 422
# --------------------------------------------------------------------------


def test_invalid_body_422(tmp_path: Path) -> None:
    stack, ca, *_ , settings = _clients(tmp_path)
    with stack:
        # 缺字段
        assert ca.patch("/api/v1/datasets/ds-priv/visibility", json={}).status_code == 422
        # 非法值
        assert (
            ca.patch(
                "/api/v1/datasets/ds-priv/visibility", json={"visibility": "public"}
            ).status_code
            == 422
        )
        # 额外字段（extra=forbid）
        assert (
            ca.patch(
                "/api/v1/datasets/ds-priv/visibility",
                json={"visibility": "team", "evil": 1},
            ).status_code
            == 422
        )
        # 422 不应改库
        conn = _audit_conn(settings.workspace_root / "data" / "metadata.db")
        try:
            assert conn.execute(
                "SELECT visibility FROM datasets WHERE id = 'ds-priv'"
            ).fetchone()["visibility"] == "private"
        finally:
            conn.close()
