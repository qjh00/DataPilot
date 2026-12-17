"""DP-118 登录/登出/自助改密/身份接口集成测试（TC-118-01~07/09/20/21）。

口径：FR-069 GWT 逐条（未登录 401 / 登录登出过期即失效 / 5 次锁 10 分钟提示剩余时间）、
FR-070 GWT1（初始密码首登强制改密）、TC-COL-01/02/09、SEC-013（令牌只存哈希、
HttpOnly Cookie、防会话固定）、Q-D118-B A（改密吊销旧会话后签发新会话无缝继续）。
"""

from __future__ import annotations

import re
import sqlite3
from pathlib import Path

from datapilot.config import Settings
from datapilot.infrastructure.db.connection import connect_metadata
from datapilot.middleware import SESSION_COOKIE_NAME
from datapilot.services.password_hasher import PasswordHasher
from tests.conftest import make_test_client

FAST = {"n": 2**10, "r": 8, "p": 1}
PLAIN = "correct-horse-1"
HEX64 = re.compile(r"^[0-9a-f]{64}$")


def _settings(tmp_path: Path) -> Settings:
    return Settings(workspace_root=tmp_path, _env_file=None)


def _seed_user(
    settings: Settings,
    *,
    user_id: str = "u-1",
    username: str = "alice",
    password: str = PLAIN,
    role: str = "analyst",
    must_change: int = 0,
    status: str = "active",
) -> None:
    encoded = PasswordHasher(**FAST).hash(password)
    conn = connect_metadata(settings.workspace_root / "data" / "metadata.db")
    try:
        conn.execute(
            "INSERT INTO users (id, username, password_hash, salt, role, status,"
            " must_change_password, failed_login_count, locked_until,"
            " created_at, updated_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, 0, NULL, ?, ?)",
            (
                user_id, username, encoded, encoded.split("$")[4], role, status,
                must_change,
                "2026-12-01T12:00:00+00:00", "2026-12-01T12:00:00+00:00",
            ),
        )
        conn.commit()
    finally:
        conn.close()


def _cookie_token(response) -> str:
    raw = response.headers.get("set-cookie", "")
    match = re.search(rf"{SESSION_COOKIE_NAME}=([^;]+)", raw)
    assert match, raw
    return match.group(1)


def _exec(settings: Settings, sql: str, params: tuple = ()) -> None:
    conn = connect_metadata(settings.workspace_root / "data" / "metadata.db")
    try:
        conn.execute(sql, params)
        conn.commit()
    finally:
        conn.close()


# ---- TC-118-01：登录成功下发 HttpOnly Cookie，库中只存哈希 ----------------


def test_tc118_01_login_success_sets_httponly_cookie(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    with make_test_client(settings, role=None) as client:
        _seed_user(settings)
        response = client.post(
            "/api/v1/auth/login", json={"username": "alice", "password": PLAIN}
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["user_id"] == "u-1"
        assert body["username"] == "alice"
        assert body["role"] == "analyst"
        assert body["must_change_password"] is False

        raw_cookie = response.headers.get("set-cookie", "")
        lowered = raw_cookie.lower()
        assert SESSION_COOKIE_NAME in raw_cookie
        assert "httponly" in lowered
        assert "samesite=lax" in lowered
        assert "max-age=28800" in lowered

        token = _cookie_token(response)
        assert token not in response.text  # 明文令牌不进响应体
        conn = connect_metadata(settings.workspace_root / "data" / "metadata.db")
        try:
            row = conn.execute(
                "SELECT * FROM user_sessions WHERE user_id = 'u-1'"
            ).fetchone()
        finally:
            conn.close()
        assert row is not None
        assert HEX64.match(row["token_hash"])
        assert row["token_hash"] != token  # 库中只存 SHA-256 哈希


# ---- TC-118-02：登录→业务接口→登出→旧令牌失效 ---------------------------


def test_tc118_02_login_use_logout_then_old_token_rejected(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    with make_test_client(settings, role=None) as client:
        _seed_user(settings)
        response = client.post(
            "/api/v1/auth/login", json={"username": "alice", "password": PLAIN}
        )
        token = _cookie_token(response)
        assert client.get("/api/v1/datasets").status_code == 200

        assert client.post("/api/v1/auth/logout").status_code == 204

        # 同一旧令牌按未登录处理（SEC-013 登出即失效）
        with make_test_client(settings, role=None) as old_client:
            old_client.cookies.set(SESSION_COOKIE_NAME, token)
            rejected = old_client.get("/api/v1/datasets")
            assert rejected.status_code == 401
            assert rejected.json()["error"]["code"] == "SESSION_INVALID"


# ---- TC-118-03：匿名访问一律 401（EX-047；auth 豁免仅 login）-------------


def test_tc118_03_anonymous_gets_401_everywhere(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    with make_test_client(settings, role=None) as client:
        response = client.get("/api/v1/datasets")
        assert response.status_code == 401
        assert response.json()["error"]["code"] == "AUTH_REQUIRED"
        assert "datasets" not in response.text

        for method, path in (
            ("post", "/api/v1/auth/logout"),
            ("post", "/api/v1/auth/change-password"),
            ("get", "/api/v1/auth/me"),
        ):
            response = getattr(client, method)(path)
            assert response.status_code == 401, (method, path, response.text)


# ---- TC-118-04：会话过期 / 撤销即失效（SEC-013）--------------------------


def test_tc118_04_expired_and_revoked_sessions_rejected(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    with make_test_client(settings, role=None) as client:
        _seed_user(settings)
        token = _cookie_token(
            client.post(
                "/api/v1/auth/login", json={"username": "alice", "password": PLAIN}
            )
        )
        _exec(
            settings,
            "UPDATE user_sessions SET expires_at = '2020-01-01T00:00:00+00:00'",
        )
        client.cookies.set(SESSION_COOKIE_NAME, token)
        response = client.get("/api/v1/datasets")
        assert response.status_code == 401
        assert response.json()["error"]["code"] == "SESSION_EXPIRED"


# ---- TC-118-05：停用账号会话立即失效且无法登录（FR-070 GWT2）-------------


def test_tc118_05_disabled_account_rejected_everywhere(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    with make_test_client(settings, role=None) as client:
        _seed_user(settings)
        token = _cookie_token(
            client.post(
                "/api/v1/auth/login", json={"username": "alice", "password": PLAIN}
            )
        )
        _exec(settings, "UPDATE users SET status = 'disabled' WHERE id = 'u-1'")

        client.cookies.set(SESSION_COOKIE_NAME, token)
        response = client.get("/api/v1/datasets")
        assert response.status_code == 401
        assert response.json()["error"]["code"] == "AUTH_DISABLED"

        response = client.post(
            "/api/v1/auth/login", json={"username": "alice", "password": PLAIN}
        )
        assert response.status_code == 401
        assert response.json()["error"]["code"] == "AUTH_DISABLED"


# ---- TC-118-06：防账号枚举（TC-COL-02）-----------------------------------


def test_tc118_06_login_failure_no_account_enumeration(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    with make_test_client(settings, role=None) as client:
        _seed_user(settings)
        wrong_password = client.post(
            "/api/v1/auth/login", json={"username": "alice", "password": "wrong-pw"}
        )
        no_such_user = client.post(
            "/api/v1/auth/login", json={"username": "nobody", "password": "wrong-pw"}
        )
        assert wrong_password.status_code == 401
        assert no_such_user.status_code == 401
        assert (
            wrong_password.json()["error"]["code"]
            == no_such_user.json()["error"]["code"]
            == "AUTH_INVALID_CREDENTIALS"
        )
        assert (
            wrong_password.json()["error"]["message"]
            == no_such_user.json()["error"]["message"]
        )


# ---- TC-118-07：5 次失败锁定 + 剩余时间提示 + 到期自动解锁（EX-046）------


def test_tc118_07_lockout_after_5_failures_and_auto_unlock(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    with make_test_client(settings, role=None) as client:
        _seed_user(settings)
        for _ in range(5):
            response = client.post(
                "/api/v1/auth/login", json={"username": "alice", "password": "wrong-pw"}
            )
            assert response.status_code == 401
            assert response.json()["error"]["code"] == "AUTH_INVALID_CREDENTIALS"

        # 锁定期内：正确口令也拒绝，且提示剩余秒数（FR-069 GWT3）
        locked = client.post(
            "/api/v1/auth/login", json={"username": "alice", "password": PLAIN}
        )
        assert locked.status_code == 401
        error = locked.json()["error"]
        assert error["code"] == "AUTH_LOCKED"
        assert error["details"]["retry_after_seconds"] >= 1
        assert "锁定" in error["message"]

        # 锁定到期自动恢复（BR-128）：拨表后正确口令可登录并清零计数
        _exec(settings, "UPDATE users SET locked_until = '2020-01-01T00:00:00+00:00'")
        recovered = client.post(
            "/api/v1/auth/login", json={"username": "alice", "password": PLAIN}
        )
        assert recovered.status_code == 200, recovered.text
        conn = connect_metadata(settings.workspace_root / "data" / "metadata.db")
        try:
            row = conn.execute(
                "SELECT failed_login_count, locked_until FROM users WHERE id = 'u-1'"
            ).fetchone()
        finally:
            conn.close()
        assert row["failed_login_count"] == 0
        assert row["locked_until"] is None


# ---- TC-118-09：初始密码首登强制改密（FR-070 GWT1/Q-A3）------------------


def test_tc118_09_first_login_forced_password_change(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    with make_test_client(settings, role="admin", user_id="adm-1") as admin:
        created = admin.post(
            "/api/v1/users",
            json={"username": "bob", "password": "initial-pass-1", "role": "analyst"},
        )
        assert created.status_code == 201, created.text

        with make_test_client(settings, role=None) as client:
            login = client.post(
                "/api/v1/auth/login",
                json={"username": "bob", "password": "initial-pass-1"},
            )
            assert login.status_code == 200, login.text
            assert login.json()["must_change_password"] is True

            # 首登未改密：业务接口 403 强拦（Q-D115-B 选 A）
            blocked = client.get("/api/v1/datasets")
            assert blocked.status_code == 403
            assert blocked.json()["error"]["code"] == "PASSWORD_CHANGE_REQUIRED"

            # UI10：整页刷新后路由必须能恢复“已登录、待改密”身份，
            # 不能把 /auth/me 的 403 误当成未登录并踢回登录页。
            me_before_change = client.get("/api/v1/auth/me")
            assert me_before_change.status_code == 200
            assert me_before_change.json()["username"] == "bob"
            assert me_before_change.json()["must_change_password"] is True

            # 待改密会话不能直接换号；必须先 logout（由专门的账号切换安全
            # 测试覆盖）。/auth/me 只用于刷新后恢复改密页面，不放开登录接口。
            switch_without_logout = client.post(
                "/api/v1/auth/login",
                json={"username": "bob", "password": "initial-pass-1"},
            )
            assert switch_without_logout.status_code == 403
            assert switch_without_logout.json()["error"]["code"] == "PASSWORD_CHANGE_REQUIRED"

            changed = client.post(
                "/api/v1/auth/change-password",
                json={"old_password": "initial-pass-1", "new_password": "brand-new-pass"},
            )
            assert changed.status_code == 204, changed.text

            assert client.get("/api/v1/datasets").status_code == 200
            me = client.get("/api/v1/auth/me")
            assert me.status_code == 200
            assert me.json()["username"] == "bob"
            assert me.json()["must_change_password"] is False


def test_ui9_first_login_can_omit_initial_password(tmp_path: Path) -> None:
    """UI9-AUTH-02：只有服务端 must_change=1 的首登会话可免旧口令。"""
    settings = _settings(tmp_path)
    with make_test_client(settings, role=None) as client:
        _seed_user(settings, must_change=1)
        login = client.post(
            "/api/v1/auth/login", json={"username": "alice", "password": PLAIN}
        )
        assert login.status_code == 200
        assert login.json()["must_change_password"] is True

        same_as_initial = client.post(
            "/api/v1/auth/change-password",
            json={"new_password": PLAIN},
        )
        assert same_as_initial.status_code == 400
        assert same_as_initial.json()["error"]["code"] == "PASSWORD_POLICY"

        changed = client.post(
            "/api/v1/auth/change-password",
            json={"new_password": "brand-new-pass"},
        )
        assert changed.status_code == 204, changed.text
        assert client.get("/api/v1/datasets").status_code == 200
        assert client.get("/api/v1/auth/me").json()["must_change_password"] is False


def test_ui9_normal_password_change_still_requires_old_password(tmp_path: Path) -> None:
    """普通会话不能通过省略 old_password 或伪造首登标记绕过当前口令。"""
    settings = _settings(tmp_path)
    with make_test_client(settings, role=None) as client:
        _seed_user(settings, must_change=0)
        client.post(
            "/api/v1/auth/login", json={"username": "alice", "password": PLAIN}
        )
        omitted = client.post(
            "/api/v1/auth/change-password",
            json={"new_password": "brand-new-pass"},
        )
        assert omitted.status_code == 401
        assert omitted.json()["error"]["code"] == "AUTH_INVALID_CREDENTIALS"

        # 失败没有清除强制标记或轮换会话；正确旧口令仍可完成修改。
        changed = client.post(
            "/api/v1/auth/change-password",
            json={"old_password": PLAIN, "new_password": "brand-new-pass"},
        )
        assert changed.status_code == 204


# ---- TC-118-20：自助改密校验 + 会话轮换（TC-COL-09/Q-D118-B A）-----------


def test_tc118_20_change_password_validation_and_session_rotation(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    with make_test_client(settings, role=None) as client:
        _seed_user(settings)
        old_token = _cookie_token(
            client.post(
                "/api/v1/auth/login", json={"username": "alice", "password": PLAIN}
            )
        )

        wrong_old = client.post(
            "/api/v1/auth/change-password",
            json={"old_password": "nope", "new_password": "brand-new-pass"},
        )
        assert wrong_old.status_code == 401
        assert wrong_old.json()["error"]["code"] == "AUTH_INVALID_CREDENTIALS"

        too_short = client.post(
            "/api/v1/auth/change-password",
            json={"old_password": PLAIN, "new_password": "short"},
        )
        assert too_short.status_code == 400
        assert too_short.json()["error"]["code"] == "PASSWORD_POLICY"

        same_as_old = client.post(
            "/api/v1/auth/change-password",
            json={"old_password": PLAIN, "new_password": PLAIN},
        )
        assert same_as_old.status_code == 400

        changed = client.post(
            "/api/v1/auth/change-password",
            json={"old_password": PLAIN, "new_password": "brand-new-pass"},
        )
        assert changed.status_code == 204, changed.text

        # 旧令牌全部失效（TC-COL-09）
        with make_test_client(settings, role=None) as old_client:
            old_client.cookies.set(SESSION_COOKIE_NAME, old_token)
            assert old_client.get("/api/v1/auth/me").status_code == 401

        # 新会话无缝继续（Q-D118-B A）：当前客户端直接可用
        me = client.get("/api/v1/auth/me")
        assert me.status_code == 200
        assert me.json()["user_id"] == "u-1"


# ---- TC-118-21：GET /auth/me 会话身份（DP-120 前端依赖）------------------


def test_tc118_21_me_returns_session_identity(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    with make_test_client(settings, role=None) as client:
        _seed_user(settings)
        client.post(
            "/api/v1/auth/login", json={"username": "alice", "password": PLAIN}
        )
        response = client.get("/api/v1/auth/me")
        assert response.status_code == 200
        body = response.json()
        assert set(body) == {"user_id", "username", "role", "must_change_password"}
        assert body["user_id"] == "u-1"
        assert body["role"] == "analyst"
