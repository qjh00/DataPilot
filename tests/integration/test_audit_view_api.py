"""DP-119（TC-119-01/03/04/05/06/11/12）：审计查看 API 集成测试。

口径：FR-073 GWT（管理员可查、列表/筛选/分页、排序、actor 展示、空结果、actor NULL 兼容）；
Q-D119-A（LEFT JOIN 返 actor_username）；Q-D119-D（读取侧解析透传，detail 由写入侧脱敏）。
仅管理员可查的越权断言见 tests/security/test_audit_view_security.py。
"""

from __future__ import annotations

import json
from pathlib import Path

from datapilot.config import Settings
from datapilot.infrastructure.db.connection import connect_metadata
from tests.conftest import make_test_client

ADMIN_ID = "adm-audit-0001"
ADMIN_USERNAME = f"u-{ADMIN_ID[:8]}"  # conftest make_test_client 生成规则


def _settings(tmp_path: Path) -> Settings:
    return Settings(workspace_root=tmp_path, _env_file=None)


def _seed_user(
    settings: Settings, user_id: str, username: str, role: str = "analyst"
) -> None:
    conn = connect_metadata(settings.workspace_root / "data" / "metadata.db")
    try:
        conn.execute(
            "INSERT INTO users (id, username, password_hash, salt, role, status,"
            " must_change_password, failed_login_count, locked_until,"
            " created_at, updated_at)"
            " VALUES (?, ?, 'h', 's', ?, 'active', 0, 0, NULL, ?, ?)",
            (user_id, username, role, "2026-12-01T00:00:00", "2026-12-01T00:00:00"),
        )
        conn.commit()
    finally:
        conn.close()


def _seed_audit(settings: Settings, rows: list[dict]) -> None:
    """直插审计行（须在迁移建表之后调用；actor_user_id 须已存在或为 NULL）。"""
    conn = connect_metadata(settings.workspace_root / "data" / "metadata.db")
    try:
        for r in rows:
            conn.execute(
                "INSERT INTO audit_logs"
                " (id, actor_user_id, action, target_type, target_id, result,"
                " detail_json, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    r["id"],
                    r.get("actor_user_id"),
                    r["action"],
                    r.get("target_type"),
                    r.get("target_id"),
                    r["result"],
                    r.get("detail_json"),
                    r["created_at"],
                ),
            )
        conn.commit()
    finally:
        conn.close()


def _row(
    id_: str,
    *,
    action: str = "auth.login",
    result: str = "success",
    actor_user_id: str | None = ADMIN_ID,
    target_type: str | None = None,
    target_id: str | None = None,
    detail: dict | None = None,
    created_at: str = "2026-12-11T10:00:00",
) -> dict:
    return {
        "id": id_,
        "actor_user_id": actor_user_id,
        "action": action,
        "target_type": target_type,
        "target_id": target_id,
        "result": result,
        "detail_json": json.dumps(detail, ensure_ascii=False) if detail else None,
        "created_at": created_at,
    }


# ---- TC-119-01：管理员列表 + 排序 + total/limit/offset 回显 ----------------


def test_tc119_01_admin_list_sorted_desc_with_pagination_meta(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    with make_test_client(settings, role="admin", user_id=ADMIN_ID) as admin:
        _seed_audit(
            settings,
            [
                _row("a-1", created_at="2026-12-11T08:00:00"),
                _row("a-2", created_at="2026-12-11T12:00:00"),
                _row("a-3", created_at="2026-12-11T10:00:00"),
            ],
        )
        response = admin.get("/api/v1/audit/logs")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["total"] == 3
    assert body["limit"] == 50
    assert body["offset"] == 0
    assert [item["id"] for item in body["items"]] == ["a-2", "a-3", "a-1"]


# ---- TC-119-03：筛选 action/result/actor/target 精确匹配 ------------------


def test_tc119_03_filter_dimensions(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    with make_test_client(settings, role="admin", user_id=ADMIN_ID) as admin:
        _seed_user(settings, "u-other", "alice")
        _seed_audit(
            settings,
            [
                _row("r1", action="auth.login", result="success"),
                _row("r2", action="auth.login", result="fail"),
                _row("r3", action="metric.update", result="success",
                     target_type="dataset", target_id="d1"),
                _row("r4", action="auth.login", result="success",
                     actor_user_id="u-other"),
            ],
        )
        by_action = admin.get("/api/v1/audit/logs", params={"action": "auth.login"})
        assert {i["id"] for i in by_action.json()["items"]} == {"r1", "r2", "r4"}

        by_result = admin.get("/api/v1/audit/logs", params={"result": "fail"})
        assert {i["id"] for i in by_result.json()["items"]} == {"r2"}

        by_actor = admin.get("/api/v1/audit/logs", params={"actor_user_id": "u-other"})
        assert {i["id"] for i in by_actor.json()["items"]} == {"r4"}

        by_target = admin.get(
            "/api/v1/audit/logs",
            params={"target_type": "dataset", "target_id": "d1"},
        )
        assert {i["id"] for i in by_target.json()["items"]} == {"r3"}


# ---- TC-119-04：时间范围闭区间 + from>to 空 -------------------------------


def test_tc119_04_time_range_closed_interval(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    with make_test_client(settings, role="admin", user_id=ADMIN_ID) as admin:
        _seed_audit(
            settings,
            [
                _row("t1", created_at="2026-12-11T08:00:00"),
                _row("t2", created_at="2026-12-11T10:00:00"),
                _row("t3", created_at="2026-12-11T12:00:00"),
            ],
        )
        inside = admin.get(
            "/api/v1/audit/logs",
            params={"created_from": "2026-12-11T09:00:00",
                    "created_to": "2026-12-11T11:00:00"},
        )
        assert {i["id"] for i in inside.json()["items"]} == {"t2"}

        inverted = admin.get(
            "/api/v1/audit/logs",
            params={"created_from": "2026-12-11T12:00:00",
                    "created_to": "2026-12-11T08:00:00"},
        )
        assert inverted.status_code == 200
        assert inverted.json()["items"] == []
        assert inverted.json()["total"] == 0


# ---- TC-119-05：分页切片 + total 一致 + limit 上限 -------------------------


def test_tc119_05_pagination_slice_and_total(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    with make_test_client(settings, role="admin", user_id=ADMIN_ID) as admin:
        _seed_audit(
            settings,
            [_row(f"p{i}", created_at=f"2026-12-11T{i:02d}:00:00") for i in range(5)],
        )
        page = admin.get("/api/v1/audit/logs", params={"limit": 2, "offset": 1})
        body = page.json()
        assert body["total"] == 5
        assert len(body["items"]) == 2
        # 降序：i=4,3,2,1,0 → offset 1 取 i=3,2
        assert [item["id"] for item in body["items"]] == ["p3", "p2"]

        all_rows = admin.get("/api/v1/audit/logs", params={"limit": 200})
        assert all_rows.status_code == 200
        assert len(all_rows.json()["items"]) == 5


# ---- TC-119-06：出参字段白名单 + actor_username ----------------------------


def test_tc119_06_response_field_whitelist_and_actor_username(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    with make_test_client(settings, role="admin", user_id=ADMIN_ID) as admin:
        _seed_audit(
            settings,
            [_row("w1", action="auth.login", detail={"note": "hello"})],
        )
        body = admin.get("/api/v1/audit/logs").json()
    item = body["items"][0]
    assert set(item.keys()) == {
        "id", "created_at", "actor_user_id", "actor_username",
        "action", "target_type", "target_id", "result", "detail",
    }
    assert item["actor_user_id"] == ADMIN_ID
    assert item["actor_username"] == ADMIN_USERNAME
    assert item["detail"] == {"note": "hello"}
    raw = json.dumps(body)
    for forbidden in ("password_hash", "salt", "token_hash", "detail_json"):
        assert forbidden not in raw


# ---- TC-119-11：无匹配返回 200 空列表（非 404）----------------------------


def test_tc119_11_no_match_returns_200_empty(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    with make_test_client(settings, role="admin", user_id=ADMIN_ID) as admin:
        _seed_audit(settings, [_row("n1", action="auth.login")])
        body = admin.get(
            "/api/v1/audit/logs", params={"action": "does.not.exist"}
        ).json()
    assert body["items"] == []
    assert body["total"] == 0


# ---- TC-119-12：actor NULL 行正常列出（actor_username=null）---------------


def test_tc119_12_actor_null_row_listed_without_error(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    with make_test_client(settings, role="admin", user_id=ADMIN_ID) as admin:
        _seed_audit(
            settings,
            [_row("z1", action="auth.login", result="fail", actor_user_id=None)],
        )
        body = admin.get("/api/v1/audit/logs").json()
    assert body["total"] == 1
    item = body["items"][0]
    assert item["actor_user_id"] is None
    assert item["actor_username"] is None
