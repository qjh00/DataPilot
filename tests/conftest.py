import os
from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def clean_datapilot_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """隔离测试环境，避免本机配置影响断言。"""
    for name in list(os.environ):
        if name.startswith("DATAPILOT_") or name in {"DASHSCOPE_API_KEY", "DEEPSEEK_API_KEY"}:
            monkeypatch.delenv(name, raising=False)


@pytest.fixture(scope="session")
def built_fixtures(tmp_path_factory: pytest.TempPathFactory):
    """在临时目录生成一次确定性夹具，供多个测试共享。"""
    from tests.fixtures.build_fixtures import build_all

    output_dir = tmp_path_factory.mktemp("datapilot-fixtures")
    return output_dir, build_all(output_dir)


@pytest.fixture(scope="session")
def golden_dir() -> Path:
    return Path(__file__).parent / "golden"


def make_test_client(
    settings,
    *,
    role: str | None = "admin",
    must_change: int = 0,
    extra_router=None,
    user_id: str | None = None,
):
    """DP-115（Q-D115-C 选 A）：带真实会话身份的 TestClient 工厂。

    建库（迁移幂等）→ 建指定角色用户 → 签发真实会话 → 注入 HttpOnly Cookie；
    role=None 返回匿名客户端（无会话，用于 401 场景）。
    DP-116：可传 user_id 指定用户 id（多用户归属测试需要知道 owner 身份）。
    调用形态沿用既有惯例：`with make_test_client(...) as client:`（lifespan 由 with 触发）。
    """
    from datetime import datetime, timezone
    from uuid import uuid4

    from fastapi.testclient import TestClient

    from datapilot.app import create_app
    from datapilot.infrastructure.db.connection import connect_metadata
    from datapilot.infrastructure.db.migrations import apply_migrations
    from datapilot.middleware import SESSION_COOKIE_NAME
    from datapilot.services.session_service import SessionService

    db_path = settings.workspace_root / "data" / "metadata.db"
    token = None
    if role is not None:
        conn = connect_metadata(db_path)
        try:
            apply_migrations(conn)
            user_id = user_id or uuid4().hex
            conn.execute(
                "INSERT INTO users (id, username, password_hash, salt, role, status,"
                " must_change_password, failed_login_count, locked_until,"
                " created_at, updated_at)"
                " VALUES (?, ?, 'test-hash', 'test-salt', ?, 'active', ?, 0, NULL, ?, ?)",
                (
                    user_id,
                    f"u-{user_id[:8]}",
                    role,
                    must_change,
                    datetime.now(timezone.utc).isoformat(timespec="seconds"),
                    datetime.now(timezone.utc).isoformat(timespec="seconds"),
                ),
            )
            conn.commit()
        finally:
            conn.close()
        token, _ = SessionService(db_path).issue(user_id, datetime.now(timezone.utc))

    app = create_app(settings)
    if extra_router is not None:
        app.include_router(extra_router)
    client = TestClient(app)
    if token is not None:
        client.cookies.set(SESSION_COOKIE_NAME, token)
    return client
