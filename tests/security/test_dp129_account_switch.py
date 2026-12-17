"""DP-129 / AC32-105：待改密会话必须先 logout，才能换另一账号登录。

不调用模型；口令哈希使用低强度测试参数，仅用于临时工作区。
"""

from __future__ import annotations

import re
from pathlib import Path

from datapilot.config import Settings
from datapilot.infrastructure.db.connection import connect_metadata
from datapilot.middleware import SESSION_COOKIE_NAME
from datapilot.services.password_hasher import PasswordHasher
from tests.conftest import make_test_client

FAST = {"n": 2**10, "r": 8, "p": 1}
ALICE_PASSWORD = "alice-initial-pass"
BOB_PASSWORD = "bob-correct-pass"


def _settings(tmp_path: Path) -> Settings:
    return Settings(workspace_root=tmp_path, _env_file=None)


def _seed_user(
    settings: Settings,
    *,
    user_id: str,
    username: str,
    password: str,
    role: str,
    must_change: int,
) -> None:
    encoded = PasswordHasher(**FAST).hash(password)
    conn = connect_metadata(settings.workspace_root / "data" / "metadata.db")
    try:
        conn.execute(
            "INSERT INTO users (id, username, password_hash, salt, role, status,"
            " must_change_password, failed_login_count, locked_until,"
            " created_at, updated_at)"
            " VALUES (?, ?, ?, ?, ?, 'active', ?, 0, NULL,"
            " '2026-12-01T12:00:00+00:00', '2026-12-01T12:00:00+00:00')",
            (
                user_id,
                username,
                encoded,
                encoded.split("$")[4],
                role,
                must_change,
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


def test_must_change_logout_then_another_account_login(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    with make_test_client(settings, role=None) as client:
        _seed_user(
            settings,
            user_id="u-alice",
            username="alice",
            password=ALICE_PASSWORD,
            role="analyst",
            must_change=1,
        )
        _seed_user(
            settings,
            user_id="u-bob",
            username="bob",
            password=BOB_PASSWORD,
            role="viewer",
            must_change=0,
        )

        login = client.post(
            "/api/v1/auth/login",
            json={"username": "alice", "password": ALICE_PASSWORD},
        )
        assert login.status_code == 200, login.text
        assert login.json()["must_change_password"] is True
        old_token = _cookie_token(login)

        blocked = client.get("/api/v1/datasets")
        assert blocked.status_code == 403
        assert blocked.json()["error"]["code"] == "PASSWORD_CHANGE_REQUIRED"

        # 不允许借登录接口直接覆盖待改密会话；必须先成功 logout。
        switch_without_logout = client.post(
            "/api/v1/auth/login",
            json={"username": "bob", "password": BOB_PASSWORD},
        )
        assert switch_without_logout.status_code == 403
        assert (
            switch_without_logout.json()["error"]["code"]
            == "PASSWORD_CHANGE_REQUIRED"
        )

        logout = client.post("/api/v1/auth/logout")
        assert logout.status_code == 204, logout.text

        wrong_password = client.post(
            "/api/v1/auth/login",
            json={"username": "bob", "password": "definitely-wrong"},
        )
        assert wrong_password.status_code == 401
        assert (
            wrong_password.json()["error"]["code"]
            == "AUTH_INVALID_CREDENTIALS"
        )

        bob_login = client.post(
            "/api/v1/auth/login",
            json={"username": "bob", "password": BOB_PASSWORD},
        )
        assert bob_login.status_code == 200, bob_login.text
        assert bob_login.json()["username"] == "bob"
        assert bob_login.json()["must_change_password"] is False

        me = client.get("/api/v1/auth/me")
        assert me.status_code == 200
        assert me.json()["user_id"] == "u-bob"

    # logout 已使 Alice 的旧服务端会话失效，不能只靠浏览器清 Cookie 伪装成功。
    with make_test_client(settings, role=None) as old_client:
        old_client.cookies.set(SESSION_COOKIE_NAME, old_token)
        old_me = old_client.get("/api/v1/auth/me")
        assert old_me.status_code == 401
        assert old_me.json()["error"]["code"] == "SESSION_INVALID"
