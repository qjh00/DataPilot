"""DP-119（TC-119-02/07/08/09/10）：审计查看 API 安全测试。

口径：FR-073 GWT4（非管理员 403 / 匿名 401 零泄露）、BR-126（detail 脱敏出参）、
TC-COL-07（无改删接口）、Q-D119-C（参数化防注入）、业务规则 9（查看不留痕）。
"""

from __future__ import annotations

import json
from pathlib import Path

from datapilot.config import Settings
from datapilot.infrastructure.db.connection import connect_metadata
from datapilot.services.audit_service import AuditService
from tests.conftest import make_test_client

ADMIN_ID = "adm-sec-00001"


def _settings(tmp_path: Path) -> Settings:
    return Settings(workspace_root=tmp_path, _env_file=None)


def _seed_audit(settings: Settings, rows: list[dict]) -> None:
    conn = connect_metadata(settings.workspace_root / "data" / "metadata.db")
    try:
        for r in rows:
            conn.execute(
                "INSERT INTO audit_logs"
                " (id, actor_user_id, action, target_type, target_id, result,"
                " detail_json, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    r["id"], r.get("actor_user_id"), r["action"],
                    r.get("target_type"), r.get("target_id"), r["result"],
                    r.get("detail_json"), r["created_at"],
                ),
            )
        conn.commit()
    finally:
        conn.close()


def _audit_count(settings: Settings) -> int:
    conn = connect_metadata(settings.workspace_root / "data" / "metadata.db")
    try:
        return conn.execute("SELECT COUNT(*) FROM audit_logs").fetchone()[0]
    finally:
        conn.close()


# ---- TC-119-02：非管理员 403 / 匿名 401 零泄露（FR-073 GWT4）--------------


def test_tc119_02_non_admin_and_anonymous_forbidden(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    with make_test_client(settings, role="admin", user_id=ADMIN_ID) as admin:
        _seed_audit(
            settings,
            [
                {"id": "s1", "actor_user_id": ADMIN_ID, "action": "auth.login",
                 "result": "success", "detail_json": None,
                 "created_at": "2026-12-11T10:00:00"},
            ],
        )
    for role in ("analyst", "viewer"):
        with make_test_client(settings, role=role, user_id=f"u-{role}") as client:
            response = client.get("/api/v1/audit/logs")
            assert response.status_code == 403, (role, response.text)
            assert response.json()["error"]["code"] == "PERMISSION_DENIED"
            assert "items" not in response.json()

    with make_test_client(settings, role=None) as anon:
        response = anon.get("/api/v1/audit/logs")
        assert response.status_code == 401, response.text
        assert response.json()["error"]["code"] == "AUTH_REQUIRED"
        assert "items" not in response.json()


# ---- TC-119-07：非法参数 422 ----------------------------------------------


def test_tc119_07_invalid_params_return_422(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    with make_test_client(settings, role="admin", user_id=ADMIN_ID) as admin:
        bad_cases = [
            {"result": "not-a-result"},
            {"limit": 0},
            {"limit": 201},
            {"offset": -1},
            {"created_from": "not-a-date"},
        ]
        for params in bad_cases:
            response = admin.get("/api/v1/audit/logs", params=params)
            assert response.status_code == 422, (params, response.text)


# ---- TC-119-08：SQL 注入参数安全（参数化，不泄露不 500）--------------------


def test_tc119_08_sql_injection_params_safe(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    with make_test_client(settings, role="admin", user_id=ADMIN_ID) as admin:
        _seed_audit(
            settings,
            [
                {"id": "i1", "actor_user_id": ADMIN_ID, "action": "auth.login",
                 "result": "success", "detail_json": None,
                 "created_at": "2026-12-11T10:00:00"},
            ],
        )
        injected = admin.get(
            "/api/v1/audit/logs", params={"action": "x' OR '1'='1"}
        )
        assert injected.status_code == 200, injected.text
        assert injected.json()["items"] == []

        bad_time = admin.get(
            "/api/v1/audit/logs",
            params={"created_from": "2026-12-11' OR '1'='1"},
        )
        assert bad_time.status_code == 422


# ---- TC-119-09：detail 脱敏出参（经写入侧 sanitize，读取侧透传无泄露）-----


def test_tc119_09_detail_no_sensitive_leak(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    secret = "super-secret-password-xyz"
    with make_test_client(settings, role="admin", user_id=ADMIN_ID) as admin:
        AuditService(settings.workspace_root / "data" / "metadata.db").record(
            actor=None,
            action="auth.login",
            result="fail",
            actor_user_id=ADMIN_ID,
            detail={"password": secret, "username": "bob", "note": "ok"},
        )
        body = admin.get("/api/v1/audit/logs").json()
    item = body["items"][0]
    raw = json.dumps(item)
    assert secret not in raw
    assert "password" not in item["detail"]
    assert item["detail"]["username"] == "bob"


# ---- TC-119-10：无写路由（404）+ 查看不留痕（TC-COL-07 / 业务规则 9）------


def test_tc119_10_no_write_routes_and_view_leaves_no_audit(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    with make_test_client(settings, role="admin", user_id=ADMIN_ID) as admin:
        # GET /audit/logs 路径已存在，同路径写方法 → 405（Method Not Allowed），
        # 证明无写通路（TC-COL-07/AR-T23）；未定义子路径 → 404。
        for method in ("post", "put", "patch", "delete"):
            response = getattr(admin, method)("/api/v1/audit/logs")
            assert response.status_code == 405, (method, response.text)
        assert admin.post("/api/v1/audit/logs/ghost").status_code == 404

        before = _audit_count(settings)
        admin.get("/api/v1/audit/logs")
        after = _audit_count(settings)
    assert before == after, "查看审计不应产生新审计行"
