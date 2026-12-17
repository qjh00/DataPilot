"""DP-115 鉴权横切安全测试（TC-115-06～17，AR-T19/AR-T20、TC-COL-04、SEC-016）。

口径：无/坏/过期/撤销/停用会话一律 401 零业务数据；越权 403；
身份只来自服务端会话（伪造参数无效）；接口清单机械遍历防漏挂（AR-T19）；
首登强制改密后端强拦（Q-D115-B 选 A）。
"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi import APIRouter, Depends, Request

from datapilot.api.deps import require_access, require_role
from datapilot.config import Settings
from datapilot.middleware import SESSION_COOKIE_NAME
from datapilot.services.rbac_guard import OperationCategory
from tests.conftest import make_test_client

T0 = datetime(2026, 12, 1, 12, 0, 0, tzinfo=timezone.utc)
HEX_PREFIX = "probe-dataset"


def _probe_router() -> APIRouter:
    """测试探针路由：5 操作类别 + 可见/可写档位，挂载与业务路由同一套依赖链。"""
    router = APIRouter()

    @router.get("/probe/read")
    def _read(actor=Depends(require_role(OperationCategory.READ))):
        return {"user_id": actor.user_id, "role": actor.role}

    @router.post("/probe/upload")
    def _upload(actor=Depends(require_role(OperationCategory.UPLOAD))):
        return {"user_id": actor.user_id}

    @router.delete("/probe/dataset-manage")
    def _manage(actor=Depends(require_role(OperationCategory.DATASET_MANAGE))):
        return {"user_id": actor.user_id}

    @router.put("/probe/metric-write")
    def _metric(actor=Depends(require_role(OperationCategory.METRIC_WRITE))):
        return {"user_id": actor.user_id}

    @router.get("/probe/admin")
    def _admin(actor=Depends(require_role(OperationCategory.ADMIN))):
        return {"user_id": actor.user_id}

    @router.get("/probe/datasets/{dataset_id}/visible")
    def _visible(
        actor=Depends(require_access(write=False)),
    ):
        return {"user_id": actor.user_id}

    @router.post("/probe/datasets/{dataset_id}/writable")
    def _writable(
        actor=Depends(require_access(write=True)),
    ):
        return {"user_id": actor.user_id}

    return router


def _settings(tmp_path: Path) -> Settings:
    return Settings(workspace_root=tmp_path, _env_file=None)


def _seed_dataset(db_path: Path, dataset_id: str, owner: str, visibility: str | None) -> None:
    conn = sqlite3.connect(db_path)
    try:
        conn.execute(
            "INSERT OR IGNORE INTO source_files (id, original_name, stored_relative_path,"
            " size_bytes, mime_type, sha256, created_at)"
            " VALUES ('sf1','o.csv','data/o.csv',1,'text/csv',?,?)",
            ("a" * 64, T0.isoformat()),
        )
        conn.execute(
            "INSERT INTO datasets (id, source_file_id, name, kind, status,"
            " created_at, updated_at, owner_user_id, visibility)"
            " VALUES (?, 'sf1', ?, 'business', 'ready', ?, ?, ?, ?)",
            (dataset_id, f"数据{dataset_id}", T0.isoformat(), T0.isoformat(), owner, visibility),
        )
        conn.commit()
    finally:
        conn.close()


def _user_id_of(client) -> str:
    """从 /probe/read 拿到会话身份（READ 全角色放行）。"""
    response = client.get("/probe/read")
    assert response.status_code == 200, response.text
    return response.json()["user_id"]


# ---- 401 场景（EX-047） ---------------------------------------------------


def test_no_token_gets_401_with_zero_business_data(tmp_path: Path) -> None:
    """TC-115-09：无 Cookie 任意业务接口 → 401 AUTH_REQUIRED，零业务数据。"""
    with make_test_client(_settings(tmp_path), role=None) as client:
        response = client.get("/api/v1/datasets")
        assert response.status_code == 401
        assert response.json()["error"]["code"] == "AUTH_REQUIRED"
        assert "datasets" not in response.text


def test_unknown_or_tampered_token_401(tmp_path: Path) -> None:
    """TC-115-10：未知令牌 / 篡改令牌 → 401 SESSION_INVALID。"""
    with make_test_client(_settings(tmp_path), role=None) as client:
        client.cookies.set(SESSION_COOKIE_NAME, "no-such-token")
        assert client.get("/api/v1/datasets").json()["error"]["code"] == "SESSION_INVALID"
        client.cookies.set(SESSION_COOKIE_NAME, "a" * 43)
        assert client.get("/api/v1/datasets").json()["error"]["code"] == "SESSION_INVALID"


def test_expired_and_revoked_tokens_401(tmp_path: Path) -> None:
    """TC-115-11：过期 → 401 SESSION_EXPIRED；已撤销 → 401 SESSION_INVALID。"""
    settings = _settings(tmp_path)
    with make_test_client(settings, role="analyst", extra_router=_probe_router()) as client:
        token = client.cookies.get(SESSION_COOKIE_NAME)
        db_path = settings.workspace_root / "data" / "metadata.db"
        conn = sqlite3.connect(db_path)
        try:
            conn.execute(
                "UPDATE user_sessions SET expires_at = ? WHERE token_hash IS NOT NULL",
                ((T0 - timedelta(hours=1)).isoformat(),),
            )
            conn.commit()
        finally:
            conn.close()
        assert client.get("/api/v1/datasets").json()["error"]["code"] == "SESSION_EXPIRED"

    with make_test_client(settings, role="analyst", extra_router=_probe_router()) as client:
        db_path = settings.workspace_root / "data" / "metadata.db"
        conn = sqlite3.connect(db_path)
        try:
            conn.execute("UPDATE user_sessions SET revoked_at = '2026-12-01T00:00:00+00:00'")
            conn.commit()
        finally:
            conn.close()
        assert client.get("/api/v1/datasets").json()["error"]["code"] == "SESSION_INVALID"
        assert token  # 令牌存在性验证（TC-COL-09 同口径）


def test_disabled_user_401(tmp_path: Path) -> None:
    """TC-115-12：停用用户令牌 → 401 AUTH_DISABLED（EX-047/049）。"""
    settings = _settings(tmp_path)
    with make_test_client(settings, role="analyst", extra_router=_probe_router()) as client:
        db_path = settings.workspace_root / "data" / "metadata.db"
        conn = sqlite3.connect(db_path)
        try:
            conn.execute("UPDATE users SET status = 'disabled'")
            conn.commit()
        finally:
            conn.close()
        assert client.get("/api/v1/datasets").json()["error"]["code"] == "AUTH_DISABLED"


# ---- 豁免路径（TC-115-13） ------------------------------------------------


def test_exempt_paths_reachable_without_token(tmp_path: Path) -> None:
    """TC-115-13：/healthz、/docs、/openapi.json、/api/v1/auth/login 免鉴权。"""
    with make_test_client(_settings(tmp_path), role=None) as client:
        assert client.get("/healthz").status_code == 200
        assert client.get("/docs").status_code == 200
        assert client.get("/openapi.json").status_code == 200
        # login 接口 DP-118 才实现；当前放行进路由（404/405），不得被 401 拦截
        assert client.post("/api/v1/auth/login").status_code != 401


# ---- 403 场景（EX-048）与 AR-T20 权限矩阵全组合 ---------------------------


MATRIX_PROBES = [
    ("/probe/read", "get", {"admin": 200, "analyst": 200, "viewer": 200}),
    ("/probe/upload", "post", {"admin": 200, "analyst": 200, "viewer": 403}),
    ("/probe/dataset-manage", "delete", {"admin": 200, "analyst": 200, "viewer": 403}),
    ("/probe/metric-write", "put", {"admin": 200, "analyst": 200, "viewer": 403}),
    ("/probe/admin", "get", {"admin": 200, "analyst": 403, "viewer": 403}),
]


@pytest.mark.parametrize("path,method,expected", MATRIX_PROBES)
@pytest.mark.parametrize("role", ["admin", "analyst", "viewer"])
def test_permission_matrix_full_grid(
    tmp_path: Path, path: str, method: str, expected: dict, role: str
) -> None:
    """TC-115-06/07/08/15（AR-T20）：操作类别×角色全组合逐格，越权拦截 100%。"""
    with make_test_client(_settings(tmp_path), role=role, extra_router=_probe_router()) as client:
        response = getattr(client, method)(path)
        assert response.status_code == expected[role], (path, role, response.text)
        if expected[role] == 403:
            assert response.json()["error"]["code"] == "PERMISSION_DENIED"


def test_viewer_write_apis_denied_on_real_routes(tmp_path: Path) -> None:
    """TC-115-06（TC-COL-04）：查看者伪造请求绕前端调真实写接口 → 403。"""
    with make_test_client(_settings(tmp_path), role="viewer") as client:
        assert client.delete("/api/v1/datasets/whatever").status_code == 403
        assert client.post("/api/v1/datasets/whatever/replace").status_code == 403
        assert client.put("/api/v1/metrics/m1").status_code == 403
        assert client.post("/api/v1/uploads").status_code == 403


# ---- SEC-016：身份不可伪造 -----------------------------------------------


def test_forged_identity_params_ignored(tmp_path: Path) -> None:
    """TC-115-14：请求参数伪造 user_id/role 不改变会话身份（SEC-016）。"""
    with make_test_client(_settings(tmp_path), role="viewer", extra_router=_probe_router()) as client:
        real_id = _user_id_of(client)
        response = client.get(
            "/probe/read", params={"user_id": "u-admin", "role": "admin"}
        )
        assert response.status_code == 200
        assert response.json()["role"] == "viewer"  # 参数伪造无效
        assert response.json()["user_id"] == real_id
        # 伪造参数也不改变越权判定
        assert client.get("/probe/admin", params={"role": "admin"}).status_code == 403


# ---- AR-T19 接口清单全覆盖 ------------------------------------------------


def test_every_api_route_rejects_anonymous(tmp_path: Path) -> None:
    """TC-115-16（AR-T19）：机械遍历全部 /api/v1/* 业务路由×方法，无令牌全部 401。"""
    app_client = make_test_client(_settings(tmp_path), role=None)
    with app_client as client:
        checked = 0
        schema = app_client.app.openapi()
        for path, operations in schema["paths"].items():
            if not path.startswith("/api/v1"):
                continue
            if path == "/api/v1/auth/login":  # 豁免清单：仅 login（DP-118 收窄）
                continue
            probe_path = path
            for name in (
                "{dataset_id}", "{session_id}", "{run_id}", "{metric_id}",
                "{report_id}", "{artifact_id}", "{upload_id}", "{field_id}",
                "{relation_id}", "{revision}", "{filename}", "{user_id}",
            ):
                probe_path = probe_path.replace(name, "probe-x")
            for method in operations:
                if method.lower() not in ("get", "post", "put", "patch", "delete"):
                    continue
                response = getattr(client, method.lower())(probe_path)
                assert response.status_code == 401, (method, path, response.status_code)
                checked += 1
        assert checked > 30, f"接口清单覆盖数异常: {checked}"


# ---- 首登强制改密（Q-D115-B 选 A） ---------------------------------------


def test_must_change_password_blocked_until_changed(tmp_path: Path) -> None:
    """TC-115-17：must_change_password=1 → 业务接口 403 PASSWORD_CHANGE_REQUIRED；
    改密/登出接口不受该拦截（仍需登录）。"""
    with make_test_client(_settings(tmp_path), role="analyst", must_change=1) as client:
        response = client.get("/api/v1/datasets")
        assert response.status_code == 403
        assert response.json()["error"]["code"] == "PASSWORD_CHANGE_REQUIRED"
        # 改密/登出路径不被改密拦截（放行进路由，DP-118 实现前 404/405）
        assert client.post("/api/v1/auth/change-password").status_code != 403
        assert client.post("/api/v1/auth/logout").status_code != 403


# ---- OwnershipGuard 组合格（Q-D115-A 404/403 口径） -----------------------


def test_ownership_visibility_grid(tmp_path: Path) -> None:
    """TC-115-15 组合格：他者 private 直访 404（防存在性探测）；team 可见。"""
    settings = _settings(tmp_path)
    with make_test_client(settings, role="analyst", extra_router=_probe_router()) as client:
        owner_id = _user_id_of(client)
        _seed_dataset(settings.workspace_root / "data" / "metadata.db",
                      f"{HEX_PREFIX}-private", owner_id, "private")
        _seed_dataset(settings.workspace_root / "data" / "metadata.db",
                      f"{HEX_PREFIX}-team", owner_id, "team")

    with make_test_client(settings, role="analyst", extra_router=_probe_router()) as client:  # 他者（非 owner）
        assert client.get(f"/probe/datasets/{HEX_PREFIX}-private/visible").status_code == 404
        assert client.get(f"/probe/datasets/{HEX_PREFIX}-team/visible").status_code == 200

    with make_test_client(settings, role="admin", extra_router=_probe_router()) as client:
        assert client.get(f"/probe/datasets/{HEX_PREFIX}-private/visible").status_code == 200


def test_ownership_writable_grid_visible_not_writable(tmp_path: Path) -> None:
    """TC-115-02/15 组合格：他者 team 可见但不可写 → 403（可见 ≠ 可改）。"""
    settings = _settings(tmp_path)
    with make_test_client(settings, role="analyst", extra_router=_probe_router()) as client:
        owner_id = _user_id_of(client)
        _seed_dataset(settings.workspace_root / "data" / "metadata.db",
                      f"{HEX_PREFIX}-team2", owner_id, "team")

    with make_test_client(settings, role="analyst", extra_router=_probe_router()) as client:
        assert client.post(
            f"/probe/datasets/{HEX_PREFIX}-team2/writable"
        ).status_code == 403

    with make_test_client(settings, role="admin", extra_router=_probe_router()) as client:
        assert client.post(
            f"/probe/datasets/{HEX_PREFIX}-team2/writable"
        ).status_code == 200
