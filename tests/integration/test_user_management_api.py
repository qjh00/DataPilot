"""DP-118 账号管理 API 集成测试（TC-118-10~14/22 契约口径）。

口径：FR-070 GWT 逐条（创建/首登改密/角色分配/停用/重置，仅管理员 403 全量）、
BR-129（无删除接口 405）、角色实时生效、重置清零解锁（06 §17.3）、
Q-D118-D A（自我保护 + 最后一个管理员保护）。
"""

from __future__ import annotations

from pathlib import Path

from datapilot.config import Settings
from datapilot.infrastructure.db.connection import connect_metadata
from tests.conftest import make_test_client


def _settings(tmp_path: Path) -> Settings:
    return Settings(workspace_root=tmp_path, _env_file=None)


def _audit_rows(settings: Settings, **filters) -> list[dict]:
    conn = connect_metadata(settings.workspace_root / "data" / "metadata.db")
    try:
        rows = [dict(r) for r in conn.execute("SELECT * FROM audit_logs")]
    finally:
        conn.close()
    for key, value in filters.items():
        rows = [r for r in rows if r.get(key) == value]
    return rows


def _user_row(settings: Settings, user_id: str) -> dict:
    conn = connect_metadata(settings.workspace_root / "data" / "metadata.db")
    try:
        row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        assert row is not None, user_id
        return dict(row)
    finally:
        conn.close()


def _create_user(admin, username: str, role: str = "analyst", password: str = "initial-pass-1") -> dict:
    response = admin.post(
        "/api/v1/users",
        json={"username": username, "password": password, "role": role},
    )
    assert response.status_code == 201, response.text
    return response.json()


# ---- TC-118-10：非管理员全量 403（FR-070 GWT3/TC-COL-03）-----------------


def test_tc118_10_non_admin_forbidden_on_all_account_apis(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    for role in ("analyst", "viewer"):
        with make_test_client(settings, role=role, user_id=f"u-{role}") as client:
            checks = [
                client.get("/api/v1/users"),
                client.post(
                    "/api/v1/users",
                    json={"username": f"x-{role}", "password": "12345678", "role": "viewer"},
                ),
                client.patch("/api/v1/users/probe-x", json={"role": "viewer"}),
                client.post("/api/v1/users/probe-x/disable"),
                client.post("/api/v1/users/probe-x/enable"),
                client.post(
                    "/api/v1/users/probe-x/reset-password",
                    json={"new_password": "12345678"},
                ),
            ]
            for response in checks:
                assert response.status_code == 403, (role, response.text)
                assert response.json()["error"]["code"] == "PERMISSION_DENIED"


# ---- TC-118-11：无删除接口（BR-129/TC-COL-03）----------------------------


def test_tc118_11_no_delete_route_for_accounts(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    with make_test_client(settings, role="admin", user_id="adm-1") as admin:
        response = admin.delete("/api/v1/users/adm-1")
        assert response.status_code == 405


# ---- TC-118-12：角色分配实时生效 + 审计（SEC-013/FR-070）-----------------


def test_tc118_12_role_update_takes_effect_next_request(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    with make_test_client(settings, role="admin", user_id="adm-1") as admin:
        created = _create_user(admin, "bob")
        bob_id = created["user_id"]

        with make_test_client(settings, role=None) as bob:
            login = bob.post(
                "/api/v1/auth/login",
                json={"username": "bob", "password": "initial-pass-1"},
            )
            assert login.status_code == 200, login.text
            # 首登强制改密后才可用业务接口（FR-070 GWT1）
            changed = bob.post(
                "/api/v1/auth/change-password",
                json={"old_password": "initial-pass-1", "new_password": "brand-new-pass"},
            )
            assert changed.status_code == 204, changed.text
            # 分析师可上传
            upload = bob.post(
                "/api/v1/uploads",
                files={"file": ("a.csv", b"a,b\n1,2\n", "text/csv")},
            )
            assert upload.status_code == 201, upload.text

            updated = admin.patch(
                f"/api/v1/users/{bob_id}", json={"role": "viewer"}
            )
            assert updated.status_code == 200, updated.text

            # 旧会话不吊销但角色实时生效：下一请求即按查看者拒绝写（SEC-013/FR-071）
            upload2 = bob.post(
                "/api/v1/uploads",
                files={"file": ("b.csv", b"a,b\n1,2\n", "text/csv")},
            )
            assert upload2.status_code == 403
            assert upload2.json()["error"]["code"] == "PERMISSION_DENIED"

        rows = _audit_rows(settings, action="user.role.update")
        assert len(rows) == 1
        assert rows[0]["result"] == "success"
        assert rows[0]["target_id"] == bob_id
        detail = rows[0]["detail_json"] or ""
        assert "analyst" in detail and "viewer" in detail


# ---- TC-118-13：重置密码清零解锁 + 旧会话失效（FR-070/06 §17.3）----------


def test_tc118_13_reset_password_clears_lock_and_revokes_sessions(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    with make_test_client(settings, role="admin", user_id="adm-1") as admin:
        created = _create_user(admin, "bob")
        bob_id = created["user_id"]

        with make_test_client(settings, role=None) as bob:
            bob.post(
                "/api/v1/auth/login",
                json={"username": "bob", "password": "initial-pass-1"},
            )
            conn = connect_metadata(settings.workspace_root / "data" / "metadata.db")
            try:
                conn.execute(
                    "UPDATE users SET failed_login_count = 5,"
                    " locked_until = '2099-01-01T00:00:00+00:00',"
                    " must_change_password = 0 WHERE id = ?",
                    (bob_id,),
                )
                conn.commit()
            finally:
                conn.close()

            reset = admin.post(
                f"/api/v1/users/{bob_id}/reset-password",
                json={"new_password": "brand-new-pass"},
            )
            assert reset.status_code == 204, reset.text

            row = _user_row(settings, bob_id)
            assert row["must_change_password"] == 1
            assert row["failed_login_count"] == 0
            assert row["locked_until"] is None

            # 旧会话立即失效
            assert bob.get("/api/v1/auth/me").status_code == 401

        # 旧口令失效、新口令登录且强制改密
        with make_test_client(settings, role=None) as bob2:
            old = bob2.post(
                "/api/v1/auth/login",
                json={"username": "bob", "password": "initial-pass-1"},
            )
            assert old.status_code == 401
            new = bob2.post(
                "/api/v1/auth/login",
                json={"username": "bob", "password": "brand-new-pass"},
            )
            assert new.status_code == 200, new.text
            assert new.json()["must_change_password"] is True


# ---- TC-118-14：创建校验（重名 409 / 口令策略 400 / 参数 422）-------------


def test_tc118_14_create_validation_and_uniqueness(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    with make_test_client(settings, role="admin", user_id="adm-1") as admin:
        _create_user(admin, "bob")

        duplicate = admin.post(
            "/api/v1/users",
            json={"username": "bob", "password": "12345678", "role": "viewer"},
        )
        assert duplicate.status_code == 409
        assert duplicate.json()["error"]["code"] == "USERNAME_TAKEN"

        short_password = admin.post(
            "/api/v1/users",
            json={"username": "eve", "password": "short", "role": "viewer"},
        )
        assert short_password.status_code == 400
        assert short_password.json()["error"]["code"] == "PASSWORD_POLICY"

        bad_role = admin.post(
            "/api/v1/users",
            json={"username": "eve", "password": "12345678", "role": "hacker"},
        )
        assert bad_role.status_code == 422

        bad_username = admin.post(
            "/api/v1/users",
            json={"username": "a b!", "password": "12345678", "role": "viewer"},
        )
        assert bad_username.status_code == 422

        missing_field = admin.post("/api/v1/users", json={"username": "eve"})
        assert missing_field.status_code == 422

        # 非法创建全部不落库
        conn = connect_metadata(settings.workspace_root / "data" / "metadata.db")
        try:
            count = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        finally:
            conn.close()
        assert count == 2  # adm-1 + bob


# ---- TC-118-22：自我保护（Q-D118-D A）------------------------------------


def test_tc118_22_self_disable_and_demote_forbidden(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    with make_test_client(settings, role="admin", user_id="adm-1") as admin:
        disable_self = admin.post("/api/v1/users/adm-1/disable")
        assert disable_self.status_code == 400
        assert disable_self.json()["error"]["code"] == "SELF_MANAGEMENT_FORBIDDEN"

        demote_self = admin.patch("/api/v1/users/adm-1", json={"role": "viewer"})
        assert demote_self.status_code == 400
        assert demote_self.json()["error"]["code"] == "SELF_MANAGEMENT_FORBIDDEN"

        row = _user_row(settings, "adm-1")
        assert row["status"] == "active" and row["role"] == "admin"


# ---- 账号列表契约：无敏感字段 ---------------------------------------------


def test_list_users_without_secrets(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    with make_test_client(settings, role="admin", user_id="adm-1") as admin:
        _create_user(admin, "bob")
        response = admin.get("/api/v1/users")
        assert response.status_code == 200
        users = response.json()["users"]
        assert any(u["username"] == "bob" for u in users)
        for u in users:
            assert "password_hash" not in u and "salt" not in u
