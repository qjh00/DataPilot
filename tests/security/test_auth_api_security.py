"""DP-118 登录/账号管理安全测试（TC-118-08/15/16/17/18/19）。

口径：TV-18 锁定并发不绕过阈值、SEC-016 身份不可伪造、FR-073 成败均留痕 + 脱敏、
Q-D118-A 审计档位（user.* 敏感档 fail-closed / auth.* 普通档放行记错）、
TV-17/Q-T2 Cookie 双保险（HttpOnly + SameSite=Lax + Origin/Sec-Fetch-Site 校验）、
EX-049 停用即会话失效 + 运行终止（Q-D118-C A）。
"""

from __future__ import annotations

import logging
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from datapilot.config import Settings
from datapilot.infrastructure.db.connection import connect_metadata
from datapilot.infrastructure.db.migrations import apply_migrations
from datapilot.repositories.audit_repository import AuditRepository
from datapilot.services.auth_service import AuthService
from datapilot.services.password_hasher import PasswordHasher
from tests.conftest import make_test_client

FAST = {"n": 2**10, "r": 8, "p": 1}
T0 = datetime(2026, 12, 1, 12, 0, 0, tzinfo=timezone.utc)
PLAIN = "correct-horse-1"


class _AuditLogCapture(logging.Handler):
    """datapilot logger propagate=False，直挂 datapilot.audit 捕获（同 TC-117 手法）。"""

    def __init__(self) -> None:
        super().__init__()
        self.messages: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.messages.append(record.getMessage())


@contextmanager
def _capture_audit_log():
    handler = _AuditLogCapture()
    log = logging.getLogger("datapilot.audit")
    log.addHandler(handler)
    try:
        yield handler
    finally:
        log.removeHandler(handler)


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
                must_change, T0.isoformat(), T0.isoformat(),
            ),
        )
        conn.commit()
    finally:
        conn.close()


def _audit_rows(settings: Settings, **filters) -> list[dict]:
    conn = connect_metadata(settings.workspace_root / "data" / "metadata.db")
    try:
        rows = [dict(r) for r in conn.execute("SELECT * FROM audit_logs")]
    finally:
        conn.close()
    for key, value in filters.items():
        rows = [r for r in rows if r.get(key) == value]
    return rows


def _seed_runs(db_path: Path, owner_id: str, states: dict[str, str]) -> None:
    conn = connect_metadata(db_path)
    try:
        conn.execute(
            "INSERT OR IGNORE INTO source_files (id, original_name,"
            " stored_relative_path, size_bytes, mime_type, sha256, created_at)"
            " VALUES ('sf-ex49','o.csv','data/o.csv',1,'text/csv',?, ?)",
            ("a" * 64, T0.isoformat()),
        )
        conn.execute(
            "INSERT INTO datasets (id, source_file_id, name, kind, status,"
            " created_at, updated_at, owner_user_id, visibility)"
            " VALUES ('ds-ex49','sf-ex49','数据EX49','business','ready', ?, ?, ?, 'private')",
            (T0.isoformat(), T0.isoformat(), owner_id),
        )
        conn.execute(
            "INSERT INTO analysis_sessions (id, dataset_id, status, created_at, updated_at)"
            " VALUES ('as-ex49','ds-ex49','active', ?, ?)",
            (T0.isoformat(), T0.isoformat()),
        )
        conn.execute(
            "INSERT INTO conversation_turns (id, session_id, sequence, user_question,"
            " clarification_round, created_at) VALUES ('ct-ex49','as-ex49',1,'问',0, ?)",
            (T0.isoformat(),),
        )
        for run_id, state in states.items():
            conn.execute(
                "INSERT INTO runs (id, turn_id, dataset_id, data_version, state,"
                " client_turn_id) VALUES (?, 'ct-ex49', 'ds-ex49', 1, ?, ?)",
                (run_id, state, f"client-{run_id}"),
            )
        conn.commit()
    finally:
        conn.close()


# ---- TC-118-08：并发失败登录不绕过 5 次阈值（TV-18/AR-T25）----------------


def test_tc118_08_concurrent_failed_logins_do_not_bypass_threshold(tmp_path: Path) -> None:
    db_path = tmp_path / "data" / "metadata.db"
    conn = connect_metadata(db_path)
    try:
        apply_migrations(conn)
    finally:
        conn.close()
    _seed_user(_settings(tmp_path))
    auth = AuthService(
        db_path,
        hasher=PasswordHasher(**FAST),
        max_failed_logins=5,
        lockout_minutes=10,
    )

    def _attempt(_: int):
        return auth.login("alice", "wrong-pw", datetime.now(timezone.utc))

    with ThreadPoolExecutor(max_workers=6) as pool:
        outcomes = list(pool.map(_attempt, range(6)))

    assert all(not o.ok for o in outcomes)
    conn = connect_metadata(db_path)
    try:
        row = conn.execute(
            "SELECT failed_login_count, locked_until FROM users WHERE id = 'u-1'"
        ).fetchone()
    finally:
        conn.close()
    # 计数无丢失且锁定已置位——不存在"6 次失败仍未锁"的绕过状态。
    # 并发下第 6 次可能先撞上锁（AUTH_LOCKED 不再计数），故计数 ∈ [5, 6]（先红修正）。
    assert 5 <= row["failed_login_count"] <= 6
    assert row["locked_until"] is not None

    # 锁定生效：正确口令也拒绝
    locked = auth.login("alice", PLAIN, datetime.now(timezone.utc))
    assert not locked.ok and locked.error_code == "AUTH_LOCKED"


# ---- TC-118-15：请求参数伪造身份无效（SEC-016）---------------------------


def test_tc118_15_forged_identity_params_ignored(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    with make_test_client(settings, role="viewer", user_id="uv-1") as viewer:
        response = viewer.get("/api/v1/users", params={"role": "admin", "user_id": "adm"})
        assert response.status_code == 403
        assert response.json()["error"]["code"] == "PERMISSION_DENIED"

        response = viewer.post(
            "/api/v1/users",
            params={"role": "admin"},
            json={"username": "eve", "password": "12345678", "role": "admin"},
        )
        assert response.status_code == 403

        # 越权拒绝留 fail 行，actor 为会话真实身份（不可伪造）
        rows = _audit_rows(settings, action="user.create", result="fail")
        assert len(rows) == 1
        assert rows[0]["actor_user_id"] == "uv-1"


# ---- TC-118-16：成败均留痕 + 脱敏（FR-073/BR-126）------------------------


def test_tc118_16_audit_trail_for_auth_and_account_actions(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    with make_test_client(settings, role=None) as client:
        _seed_user(settings)
        client.post("/api/v1/auth/login", json={"username": "alice", "password": PLAIN})
        client.post("/api/v1/auth/login", json={"username": "alice", "password": "wrong-pw"})
        client.post("/api/v1/auth/login", json={"username": "nobody", "password": "wrong-pw"})
        client.post("/api/v1/auth/login", json={"username": "alice", "password": PLAIN})
        client.post("/api/v1/auth/logout")
        client.post("/api/v1/auth/login", json={"username": "alice", "password": PLAIN})
        client.post(
            "/api/v1/auth/change-password",
            json={"old_password": PLAIN, "new_password": "brand-new-pass"},
        )

    with make_test_client(settings, role="admin", user_id="adm-1") as admin:
        created = admin.post(
            "/api/v1/users",
            json={"username": "bob", "password": "initial-pass-1", "role": "analyst"},
        )
        assert created.status_code == 201, created.text
        bob_id = created.json()["user_id"]
        admin.patch(f"/api/v1/users/{bob_id}", json={"role": "viewer"})
        admin.post(
            f"/api/v1/users/{bob_id}/reset-password",
            json={"new_password": "brand-new-pass"},
        )
        admin.post(f"/api/v1/users/{bob_id}/disable")
        admin.post(f"/api/v1/users/{bob_id}/enable")

    logins = _audit_rows(settings, action="auth.login")
    assert len([r for r in logins if r["result"] == "success"]) == 3
    failed = [r for r in logins if r["result"] == "fail"]
    assert len(failed) == 2
    # 登录失败：账号不存在 actor 为空、已知账号 actor 为其 id（0012/TC-117-11 语义）
    assert sorted(r["actor_user_id"] or "" for r in failed) == ["", "u-1"]

    assert len(_audit_rows(settings, action="auth.logout", result="success")) == 1
    assert len(_audit_rows(settings, action="auth.password_change", result="success")) == 1

    for action in (
        "user.create", "user.role.update", "user.password.reset",
        "user.disable", "user.enable",
    ):
        rows = _audit_rows(settings, action=action, result="success")
        assert len(rows) == 1, action
        assert rows[0]["target_id"] == bob_id

    # 脱敏：任何审计 detail 不含口令明文与敏感键（BR-126）
    conn = connect_metadata(settings.workspace_root / "data" / "metadata.db")
    try:
        details = [
            (r["detail_json"] or "")
            for r in conn.execute("SELECT detail_json FROM audit_logs")
        ]
    finally:
        conn.close()
    for detail in details:
        assert PLAIN not in detail
        assert "initial-pass-1" not in detail
        assert "brand-new-pass" not in detail
        assert "password" not in detail.lower()


# ---- TC-118-17：审计档位（Q-D118-A）：user.* fail-closed / auth.* 放行 ----


def test_tc118_17_audit_tiers_fail_closed_vs_pass(tmp_path: Path, monkeypatch) -> None:
    settings = _settings(tmp_path)

    def _boom(*args, **kwargs):
        raise sqlite3.OperationalError("injected audit failure")

    with make_test_client(settings, role="admin", user_id="adm-1") as admin:
        monkeypatch.setattr(AuditRepository, "insert", _boom)
        with _capture_audit_log() as logs:
            response = admin.post(
                "/api/v1/users",
                json={"username": "bob", "password": "initial-pass-1", "role": "analyst"},
            )
        assert response.status_code == 503, response.text
        assert response.json()["error"]["code"] == "AUDIT_UNAVAILABLE"
        assert any("audit_write_failed" in m for m in logs.messages)

        # 无副作用残留：账号未创建（敏感档 fail-closed，AR-T22）
        monkeypatch.undo()
        conn = connect_metadata(settings.workspace_root / "data" / "metadata.db")
        try:
            count = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        finally:
            conn.close()
        assert count == 1  # 仅 adm-1

        # 普通档：登录审计写失败放行记错（EX-051）
        _seed_user(settings)
        monkeypatch.setattr(AuditRepository, "insert", _boom)
        with make_test_client(settings, role=None) as client:
            with _capture_audit_log() as logs:
                login = client.post(
                    "/api/v1/auth/login", json={"username": "alice", "password": PLAIN}
                )
            assert login.status_code == 200, login.text
            assert any("audit_write_failed" in m for m in logs.messages)


# ---- TC-118-18：CSRF 双保险 + Cookie 属性（TV-17/Q-T2）-------------------


def test_tc118_18_csrf_origin_guard_and_cookie_attributes(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    with make_test_client(settings, role=None) as client:
        _seed_user(settings)
        creds = {"username": "alice", "password": PLAIN}

        # 跨源 Origin / cross-site 一律拒绝（含登录接口，防登录 CSRF）
        rejected = client.post(
            "/api/v1/auth/login", json=creds,
            headers={"Origin": "http://evil.example"},
        )
        assert rejected.status_code == 403
        assert rejected.json()["error"]["code"] == "CSRF_REJECTED"

        rejected = client.post(
            "/api/v1/auth/login", json=creds,
            headers={"Sec-Fetch-Site": "cross-site"},
        )
        assert rejected.status_code == 403

        # 同源 / 无 Origin 头（非浏览器客户端）放行
        same_origin = client.post(
            "/api/v1/auth/login", json=creds,
            headers={"Origin": "http://testserver"},
        )
        assert same_origin.status_code == 200, same_origin.text
        raw_cookie = same_origin.headers.get("set-cookie", "").lower()
        assert "httponly" in raw_cookie and "samesite=lax" in raw_cookie

    with make_test_client(settings, role="admin", user_id="adm-1") as admin:
        # 登录态写请求同样受双保险保护
        for headers in (
            {"Origin": "http://evil.example"},
            {"Sec-Fetch-Site": "cross-site"},
        ):
            response = admin.post("/api/v1/uploads", headers=headers)
            assert response.status_code == 403, response.text
            assert response.json()["error"]["code"] == "CSRF_REJECTED"

        # 读请求（GET）不拦——CSRF 只防写
        ok = admin.get("/api/v1/users", headers={"Origin": "http://evil.example"})
        assert ok.status_code == 200


# ---- TC-118-19：停用即会话失效 + 运行终止（EX-049，Q-D118-C A）-----------


def test_tc118_19_disable_revokes_sessions_and_terminates_runs(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    with make_test_client(settings, role="admin", user_id="adm-1") as admin:
        created = admin.post(
            "/api/v1/users",
            json={"username": "bob", "password": "initial-pass-1", "role": "viewer"},
        )
        assert created.status_code == 201, created.text
        bob_id = created.json()["user_id"]

        with make_test_client(settings, role=None) as bob:
            login = bob.post(
                "/api/v1/auth/login",
                json={"username": "bob", "password": "initial-pass-1"},
            )
            assert login.status_code == 200, login.text

        _seed_runs(
            settings.workspace_root / "data" / "metadata.db",
            bob_id,
            {"run-exec": "EXECUTING", "run-clar": "PENDING_CLARIFICATION"},
        )

        response = admin.post(f"/api/v1/users/{bob_id}/disable")
        assert response.status_code == 200, response.text

        conn = connect_metadata(settings.workspace_root / "data" / "metadata.db")
        try:
            user = conn.execute(
                "SELECT status FROM users WHERE id = ?", (bob_id,)
            ).fetchone()
            active = conn.execute(
                "SELECT COUNT(*) FROM user_sessions WHERE user_id = ?"
                " AND revoked_at IS NULL",
                (bob_id,),
            ).fetchone()[0]
            run_exec = conn.execute(
                "SELECT * FROM runs WHERE id = 'run-exec'"
            ).fetchone()
            run_clar = conn.execute(
                "SELECT state FROM runs WHERE id = 'run-clar'"
            ).fetchone()
            events = conn.execute(
                "SELECT message_code FROM run_events WHERE run_id = 'run-exec'"
            ).fetchall()
            datasets = conn.execute("SELECT COUNT(*) FROM datasets").fetchone()[0]
        finally:
            conn.close()

        assert user["status"] == "disabled"
        assert active == 0  # 会话立即全部失效
        assert run_exec["state"] == "FAILED"
        assert run_exec["error_code"] == "ACCOUNT_DISABLED"
        assert any(e["message_code"] == "ACCOUNT_DISABLED" for e in events)
        assert run_clar["state"] == "PENDING_CLARIFICATION"  # 挂起 run 保留、不可恢复
        assert datasets == 1  # 名下数据保留（BR-129）

        # 停用后旧会话 401
        with make_test_client(settings, role=None) as bob2:
            login = bob2.post(
                "/api/v1/auth/login",
                json={"username": "bob", "password": "initial-pass-1"},
            )
            assert login.status_code == 401
