"""DP-131：独立工作区首个管理员初始化测试。

覆盖服务层空库/既有用户/校验/审计回滚/并发，以及 CLI 的工作区隔离、
退出码、环境变量凭证和错误输出脱敏。测试全部使用临时 SQLite 数据库，
不连接模型，也不读取项目开发库。
"""

from __future__ import annotations

import importlib.util
import json
import os
import sqlite3
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

import pytest

from datapilot.api.errors import ApiError
from datapilot.infrastructure.db.connection import connect_metadata
from datapilot.infrastructure.db.migrations import apply_migrations
from datapilot.repositories.audit_repository import AuditRepository
from datapilot.services.account_service import AccountService
from datapilot.services.audit_service import AuditWriteError
from datapilot.services.password_hasher import PasswordHasher

PROJECT_ROOT = Path(__file__).resolve().parents[2]
CLI_PATH = PROJECT_ROOT / "scripts" / "bootstrap_admin.py"
FAST = {"n": 2**10, "r": 8, "p": 1}
T0 = datetime(2026, 12, 12, 12, 0, 0, tzinfo=timezone.utc)
PLAIN = "correct-horse-1"
NEW_PASSWORD = "replacement-pass-2"
CLI_SECRET = "cli-must-not-be-printed"

# 与 CLI 公开退出码契约保持一致。
EXIT_CONFIG = 2
EXIT_ALREADY_EXISTS = 3
EXIT_DATABASE = 4


def _db(tmp_path: Path) -> Path:
    db_path = tmp_path / "data" / "metadata.db"
    conn = connect_metadata(db_path)
    try:
        apply_migrations(conn)
    finally:
        conn.close()
    return db_path


def _service(db_path: Path) -> AccountService:
    return AccountService(db_path, hasher=PasswordHasher(**FAST))


def _seed_user(
    db_path: Path,
    *,
    status: str = "disabled",
    role: str = "viewer",
) -> None:
    encoded = PasswordHasher(**FAST).hash(PLAIN)
    conn = connect_metadata(db_path)
    try:
        conn.execute(
            "INSERT INTO users (id, username, password_hash, salt, role, status,"
            " must_change_password, failed_login_count, locked_until,"
            " created_at, updated_at)"
            " VALUES ('existing-user', 'existing', ?, ?, ?, ?, 0, 4,"
            " '2099-01-01T00:00:00+00:00', ?, ?)",
            (
                encoded,
                encoded.split("$")[4],
                role,
                status,
                T0.isoformat(),
                T0.isoformat(),
            ),
        )
        conn.commit()
    finally:
        conn.close()


def _user_count(db_path: Path) -> int:
    conn = connect_metadata(db_path)
    try:
        return int(conn.execute("SELECT COUNT(*) FROM users").fetchone()[0])
    finally:
        conn.close()


def _user_row(db_path: Path, user_id: str) -> dict:
    conn = connect_metadata(db_path)
    try:
        row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        assert row is not None
        return dict(row)
    finally:
        conn.close()


def _audit_rows(db_path: Path) -> list[dict]:
    conn = connect_metadata(db_path)
    try:
        return [dict(row) for row in conn.execute("SELECT * FROM audit_logs")]
    finally:
        conn.close()


# ---- AccountService.bootstrap_first_admin -------------------------------


def test_bootstrap_first_admin_success_and_null_actor_audit(tmp_path: Path) -> None:
    db_path = _db(tmp_path)
    assert _user_count(db_path) == 0

    created = _service(db_path).bootstrap_first_admin(
        username="first-admin", password=PLAIN, now=T0,
    )

    row = _user_row(db_path, created["user_id"])
    assert _user_count(db_path) == 1
    assert row["username"] == "first-admin"
    assert row["role"] == "admin"
    assert row["status"] == "active"
    assert row["must_change_password"] == 1
    assert row["failed_login_count"] == 0
    assert row["locked_until"] is None
    assert row["password_hash"].startswith("scrypt$")
    assert row["salt"] == row["password_hash"].split("$")[4]
    assert PLAIN not in str(row)

    audits = _audit_rows(db_path)
    assert len(audits) == 1
    audit = audits[0]
    assert audit["action"] == "user.create"
    assert audit["result"] == "success"
    assert audit["actor_user_id"] is None
    assert audit["target_type"] == "user"
    assert audit["target_id"] == created["user_id"]
    assert "first-admin" in (audit["detail_json"] or "")
    assert "admin" in (audit["detail_json"] or "")
    assert PLAIN not in (audit["detail_json"] or "")


@pytest.mark.parametrize(
    ("username", "password", "code"),
    [
        ("first-admin", "short", "PASSWORD_POLICY"),
        ("a b!", PLAIN, "USERNAME_INVALID"),
    ],
)
def test_bootstrap_rejects_invalid_credentials_without_side_effects(
    tmp_path: Path, username: str, password: str, code: str,
) -> None:
    db_path = _db(tmp_path)

    with pytest.raises(ApiError) as exc:
        _service(db_path).bootstrap_first_admin(
            username=username, password=password, now=T0,
        )

    assert exc.value.status_code == 400
    assert exc.value.code == code
    assert _user_count(db_path) == 0
    assert _audit_rows(db_path) == []


@pytest.mark.parametrize("status", ["active", "disabled"])
def test_bootstrap_rejects_any_existing_user_and_preserves_row(
    tmp_path: Path, status: str,
) -> None:
    db_path = _db(tmp_path)
    _seed_user(db_path, status=status)
    before = _user_row(db_path, "existing-user")

    with pytest.raises(ApiError) as exc:
        _service(db_path).bootstrap_first_admin(
            username="another-admin", password=NEW_PASSWORD, now=T0,
        )

    assert exc.value.status_code == 409
    assert _user_count(db_path) == 1
    assert _user_row(db_path, "existing-user") == before
    assert _audit_rows(db_path) == []


def test_bootstrap_audit_failure_rolls_back_user(tmp_path: Path, monkeypatch) -> None:
    db_path = _db(tmp_path)

    def _boom(*args, **kwargs):
        raise RuntimeError("injected audit failure")

    monkeypatch.setattr(AuditRepository, "insert", _boom)

    with pytest.raises(AuditWriteError):
        _service(db_path).bootstrap_first_admin(
            username="first-admin", password=PLAIN, now=T0,
        )

    assert _user_count(db_path) == 0


def test_bootstrap_concurrent_calls_have_exactly_one_winner(tmp_path: Path) -> None:
    db_path = _db(tmp_path)
    service = _service(db_path)

    def _bootstrap(username: str) -> tuple[str, int | None]:
        try:
            service.bootstrap_first_admin(
                username=username, password=PLAIN, now=T0,
            )
            return ("success", None)
        except ApiError as exc:
            return ("api_error", exc.status_code)

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(_bootstrap, ["admin-one", "admin-two"]))

    successes = [item for item in outcomes if item[0] == "success"]
    conflicts = [item for item in outcomes if item == ("api_error", 409)]
    assert len(successes) == 1, outcomes
    assert len(conflicts) == 1, outcomes
    assert _user_count(db_path) == 1
    audits = _audit_rows(db_path)
    assert len(audits) == 1 and audits[0]["actor_user_id"] is None


# ---- scripts/bootstrap_admin.py CLI -------------------------------------


def _cli_env(
    username: str | None = "first-admin",
    password: str | None = PLAIN,
) -> dict[str, str]:
    env = os.environ.copy()
    if username is not None:
        env["DATAPILOT_BOOTSTRAP_ADMIN_USERNAME"] = username
    else:
        env.pop("DATAPILOT_BOOTSTRAP_ADMIN_USERNAME", None)
    if password is not None:
        env["DATAPILOT_BOOTSTRAP_ADMIN_PASSWORD"] = password
    else:
        env.pop("DATAPILOT_BOOTSTRAP_ADMIN_PASSWORD", None)
    return env


def _run_cli(
    args: list[str],
    *,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(CLI_PATH), *args],
        cwd=PROJECT_ROOT,
        env=env or _cli_env(),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
        check=False,
    )


def _load_cli_module():
    spec = importlib.util.spec_from_file_location("dp131_bootstrap_admin", CLI_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_cli_empty_workspace_success_then_existing_user_without_secret(
    tmp_path: Path,
) -> None:
    workspace = tmp_path / "dp096" / "workspace"

    created = _run_cli(["--workspace-root", str(workspace)])
    assert created.returncode == 0, created.stdout + created.stderr
    payload = json.loads(created.stdout)
    assert payload["ok"] is True
    assert payload["username"] == "first-admin"
    assert payload["role"] == "admin"
    assert payload["must_change_password"] is True

    db_path = workspace / "data" / "metadata.db"
    row = _user_row(db_path, payload["user_id"])
    assert row["role"] == "admin" and row["status"] == "active"
    assert row["must_change_password"] == 1
    assert PLAIN not in created.stdout + created.stderr
    assert row["password_hash"] not in created.stdout + created.stderr
    for directory in ("data", "exports", "logs", "backup"):
        assert (workspace / directory).is_dir()

    before = dict(row)
    second = _run_cli(
        ["--workspace-root", str(workspace)],
        env=_cli_env(username="other-admin", password=NEW_PASSWORD),
    )
    assert second.returncode == EXIT_ALREADY_EXISTS, second.stdout + second.stderr
    assert _user_count(db_path) == 1
    assert _user_row(db_path, payload["user_id"]) == before
    combined = second.stdout + second.stderr
    assert NEW_PASSWORD not in combined
    assert before["password_hash"] not in combined


@pytest.mark.parametrize(
    ("username", "password"),
    [("first-admin", "short"), ("a b!", PLAIN)],
)
def test_cli_validation_errors_exit_config_and_leave_empty_users(
    tmp_path: Path, username: str, password: str,
) -> None:
    workspace = tmp_path / "workspace"
    result = _run_cli(
        ["--workspace-root", str(workspace)],
        env=_cli_env(username=username, password=password),
    )

    assert result.returncode == EXIT_CONFIG, result.stdout + result.stderr
    assert password not in result.stdout + result.stderr
    db_path = workspace / "data" / "metadata.db"
    assert _user_count(db_path) == 0
    assert _audit_rows(db_path) == []


def test_cli_missing_credentials_is_config_error(tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
    result = _run_cli(
        ["--workspace-root", str(workspace)],
        env=_cli_env(password=None),
    )

    assert result.returncode == EXIT_CONFIG
    assert not (workspace / "data" / "metadata.db").exists()


def test_cli_requires_explicit_workspace_and_rejects_abbreviation(
    tmp_path: Path,
) -> None:
    missing = _run_cli([])
    assert missing.returncode == EXIT_CONFIG
    assert "--workspace-root" in missing.stdout

    workspace = tmp_path / "abbreviated-must-not-be-accepted"
    abbreviated = _run_cli(["--workspace-ro", str(workspace)])
    assert abbreviated.returncode == EXIT_CONFIG
    assert not workspace.exists()


@pytest.mark.parametrize(
    "forbidden_args",
    [
        ["--password", CLI_SECRET],
        ["--force"],
        ["--reset-password", CLI_SECRET],
    ],
)
def test_cli_rejects_secret_or_reset_arguments_without_echo(
    tmp_path: Path, forbidden_args: list[str],
) -> None:
    workspace = tmp_path / "workspace"
    result = _run_cli(
        ["--workspace-root", str(workspace), *forbidden_args],
        env=_cli_env(),
    )

    assert result.returncode == EXIT_CONFIG
    assert CLI_SECRET not in result.stdout + result.stderr
    assert not (workspace / "data" / "metadata.db").exists()


def test_cli_help_advertises_no_secret_or_reset_options() -> None:
    result = _run_cli(["--help"], env=_cli_env())
    assert result.returncode == 0
    for option in ("--password", "--force", "--reset-password"):
        assert option not in result.stdout


@pytest.mark.parametrize(
    "workspace",
    [PROJECT_ROOT, PROJECT_ROOT / "data"],
)
def test_cli_refuses_development_roots_before_database_work(
    tmp_path: Path, monkeypatch, capsys, workspace: Path,
) -> None:
    module = _load_cli_module()
    monkeypatch.setenv("DATAPILOT_BOOTSTRAP_ADMIN_USERNAME", "first-admin")
    monkeypatch.setenv("DATAPILOT_BOOTSTRAP_ADMIN_PASSWORD", PLAIN)

    def _must_not_run(*args, **kwargs):
        raise AssertionError("开发库防护必须在建目录/连接数据库之前生效")

    monkeypatch.setattr(module, "ensure_workspace_dirs", _must_not_run)
    monkeypatch.setattr(module, "connect_metadata", _must_not_run)

    code = module.main(["--workspace-root", str(workspace)])

    assert code == EXIT_CONFIG
    output = capsys.readouterr()
    assert PLAIN not in output.out + output.err


def test_cli_database_error_has_distinct_exit_code(
    tmp_path: Path, monkeypatch, capsys,
) -> None:
    module = _load_cli_module()
    monkeypatch.setenv("DATAPILOT_BOOTSTRAP_ADMIN_USERNAME", "first-admin")
    monkeypatch.setenv("DATAPILOT_BOOTSTRAP_ADMIN_PASSWORD", PLAIN)

    def _broken_connect(*args, **kwargs):
        raise sqlite3.OperationalError("injected database failure")

    monkeypatch.setattr(module, "connect_metadata", _broken_connect)

    code = module.main(["--workspace-root", str(tmp_path / "workspace")])

    assert code == EXIT_DATABASE
    output = capsys.readouterr()
    assert PLAIN not in output.out + output.err
    assert "DATABASE_ERROR" in output.out
