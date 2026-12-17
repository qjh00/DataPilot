"""UI10 Task2 / FR-8~11 / AC-04：数据集显示名称重命名隔离集成测试。

覆盖名称边界、extra=forbid、owner/admin/RBAC/可见性、幂等、普通审计，
以及重命名不触碰内部表、字段、指标、历史 run、结果产物和结果哈希。
"""

from __future__ import annotations

import json
import sqlite3
from contextlib import ExitStack
from pathlib import Path

import pytest

from datapilot.config import Settings
from datapilot.infrastructure.analytics.sqlite_catalog import AnalyticsCatalog
from datapilot.infrastructure.db.connection import connect_metadata, transaction
from datapilot.repositories.run_repository import RunRepository
from tests.conftest import make_test_client

TS = "2026-12-11T10:00:00+00:00"
UA, UB = "user-a", "user-b"
DATASET_ID = "ds-main"
INTERNAL_TABLE = "ds_" + "a" * 32
RUN_ID = "run-old"
RESULT_HASH = "b" * 64
RENAME_ACTION = "dataset.name.update"

EXCLUDED_METADATA_SNAPSHOT_TABLES = {"datasets", "audit_logs", "user_sessions"}


def _settings(tmp_path: Path) -> Settings:
    return Settings(workspace_root=tmp_path, _env_file=None)


def _seed_dataset(db_path: Path, *, visibility: str) -> None:
    conn = connect_metadata(db_path)
    try:
        with transaction(conn, immediate=True):
            conn.execute(
                "INSERT INTO source_files (id, original_name, stored_relative_path,"
                " size_bytes, mime_type, sha256, created_at)"
                " VALUES ('sf-old','old.csv','data/old.csv',2,'text/csv',?,?)",
                ("a" * 64, TS),
            )
            conn.execute(
                "INSERT INTO datasets (id, source_file_id, name, kind, status,"
                " row_count, column_count, internal_table_name, data_version,"
                " created_at, updated_at, owner_user_id, visibility)"
                " VALUES (?, 'sf-old', '原始名称', 'business', 'ready', 1, 2, ?, 3,"
                " ?, ?, ?, ?)",
                (DATASET_ID, INTERNAL_TABLE, TS, TS, UA, visibility),
            )
            conn.executemany(
                "INSERT INTO dataset_fields (id, dataset_id, ordinal, source_name,"
                " internal_name, inferred_type, effective_type, missing_count,"
                " non_null_count, sample_values_json, is_queryable)"
                " VALUES (?, ?, ?, ?, ?, 'text', 'text', 0, 1, ?, 1)",
                [
                    ("f-old-1", DATASET_ID, 0, "渠道", "c_0", '["线上"]'),
                    ("f-old-2", DATASET_ID, 1, "金额", "c_1", '["10"]'),
                ],
            )
            conn.execute(
                "INSERT INTO metrics (id, dataset_id, name, description,"
                " definition_json, aggregation, status, created_at, updated_at)"
                " VALUES ('m-old', ?, '旧指标', '口径不变', ?, 'sum', 'active', ?, ?)",
                (
                    DATASET_ID,
                    json.dumps({"version": "v1", "aggregation": "sum"}),
                    TS,
                    TS,
                ),
            )
            conn.execute(
                "INSERT INTO analysis_sessions (id, dataset_id, status, created_at,"
                " updated_at, created_by) VALUES ('ses-old', ?, 'ACTIVE', ?, ?, ?)",
                (DATASET_ID, TS, TS, UA),
            )
            conn.execute(
                "INSERT INTO conversation_turns (id, session_id, sequence,"
                " user_question, created_at) VALUES ('turn-old', 'ses-old', 1, ?, ?)",
                ("历史问题", TS),
            )
            conn.execute(
                "INSERT INTO runs (id, turn_id, dataset_id, data_version, state,"
                " row_count, total_row_count, truncated, started_at, completed_at,"
                " duration_ms, client_turn_id)"
                " VALUES (?, 'turn-old', ?, 3, 'SUCCEEDED', 1, 1, 0, ?, ?, 12,"
                " 'client-old')",
                (RUN_ID, DATASET_ID, TS, TS),
            )
            schema = {
                "columns": [
                    {"name": "渠道", "data_type": "text"},
                    {"name": "金额", "data_type": "text"},
                ],
                "rows": [["线上", "10"]],
                "row_count": 1,
                "total_row_count": 1,
                "truncated": False,
                "empty": False,
                "result_hash": RESULT_HASH,
            }
            conn.execute(
                "INSERT INTO result_artifacts (id, run_id, kind, relative_path,"
                " schema_json, result_hash, row_count, total_row_count, truncated,"
                " created_at) VALUES ('art-old', ?, 'table', 'table://run-old',"
                " ?, ?, 1, 1, 0, ?)",
                (RUN_ID, json.dumps(schema, ensure_ascii=False), RESULT_HASH, TS),
            )
    finally:
        conn.close()

    catalog = AnalyticsCatalog(db_path.parent / "analytics.db")
    analytics = catalog.connect()
    try:
        catalog.create_table(analytics, INTERNAL_TABLE, 2)
        catalog.insert_rows(analytics, INTERNAL_TABLE, [["线上", "10"]], 2)
        analytics.commit()
    finally:
        analytics.close()


def _clients(tmp_path: Path, *, visibility: str = "private"):
    settings = _settings(tmp_path)
    stack = ExitStack()
    owner = stack.enter_context(
        make_test_client(settings, role="analyst", user_id=UA)
    )
    other = stack.enter_context(
        make_test_client(settings, role="analyst", user_id=UB)
    )
    admin = stack.enter_context(make_test_client(settings, role="admin"))
    viewer = stack.enter_context(make_test_client(settings, role="viewer"))
    db_path = settings.workspace_root / "data" / "metadata.db"
    _seed_dataset(db_path, visibility=visibility)
    return stack, owner, other, admin, viewer, settings


def _db_path(settings: Settings) -> Path:
    return settings.workspace_root / "data" / "metadata.db"


def _dataset_row(db_path: Path) -> dict:
    conn = connect_metadata(db_path)
    try:
        return dict(
            conn.execute(
                "SELECT * FROM datasets WHERE id = ?", (DATASET_ID,)
            ).fetchone()
        )
    finally:
        conn.close()


def _snapshot(settings: Settings) -> dict:
    """除 datasets.name/updated_at 外的全部相关元数据与分析内部表快照。"""
    db_path = _db_path(settings)
    conn = connect_metadata(db_path)
    try:
        dataset = dict(
            conn.execute(
                "SELECT * FROM datasets WHERE id = ?", (DATASET_ID,)
            ).fetchone()
        )
        dataset.pop("name")
        dataset.pop("updated_at")
        tables = {}
        table_names = [
            row["name"]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
                " AND name NOT LIKE 'sqlite_%' ORDER BY name"
            )
            if row["name"] not in EXCLUDED_METADATA_SNAPSHOT_TABLES
        ]
        for table in table_names:
            tables[table] = [
                dict(row)
                for row in conn.execute(f"SELECT * FROM {table} ORDER BY rowid")
            ]
    finally:
        conn.close()

    analytics_path = settings.workspace_root / "data" / "analytics.db"
    analytics = sqlite3.connect(str(analytics_path))
    analytics.row_factory = sqlite3.Row
    try:
        table_rows = {}
        names = [
            row["name"]
            for row in analytics.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
                " AND name NOT LIKE 'sqlite_%' ORDER BY name"
            )
        ]
        for name in names:
            table_rows[name] = [
                dict(row)
                for row in analytics.execute(f'SELECT * FROM "{name}" ORDER BY rowid')
            ]
    finally:
        analytics.close()
    return {"dataset": dataset, "metadata": tables, "analytics": table_rows}


def _rename_audits(db_path: Path) -> list[dict]:
    conn = connect_metadata(db_path)
    try:
        rows = conn.execute(
            "SELECT actor_user_id, action, result, target_type, target_id,"
            " detail_json FROM audit_logs WHERE action = ? AND target_id = ?"
            " ORDER BY rowid",
            (RENAME_ACTION, DATASET_ID),
        ).fetchall()
        return [dict(row) for row in rows]
    finally:
        conn.close()


def _patch_name(client, name, *, dataset_id: str = DATASET_ID):
    return client.patch(f"/api/v1/datasets/{dataset_id}/name", json={"name": name})


def test_owner_rename_trims_and_preserves_data_results_and_audit(tmp_path: Path) -> None:
    stack, owner, *_rest, settings = _clients(tmp_path)
    db_path = _db_path(settings)
    with stack:
        before = _snapshot(settings)
        before_dataset = _dataset_row(db_path)
        before_result = owner.get(f"/api/v1/runs/{RUN_ID}/result").json()
        before_preview = owner.get(f"/api/v1/datasets/{DATASET_ID}/preview").json()

        response = _patch_name(owner, "  新名称  ")
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["dataset_id"] == DATASET_ID
        assert body["name"] == "新名称"
        assert body["previous_name"] == "原始名称"
        assert "data_version" not in body
        assert "internal_table_name" not in body
        assert "fields" not in body
        assert "source_file" not in body

        listed = owner.get("/api/v1/datasets").json()["datasets"][0]
        assert {k: v for k, v in body.items() if k != "previous_name"} == listed
        detail = owner.get(f"/api/v1/datasets/{DATASET_ID}").json()
        assert detail["name"] == "新名称"
        assert detail["data_version"] == 3
        assert detail["internal_table_name"] == INTERNAL_TABLE
        assert listed["name"] == "新名称"

        after_dataset = _dataset_row(db_path)
        assert after_dataset["name"] == "新名称"
        assert after_dataset["updated_at"] != before_dataset["updated_at"]
        assert _snapshot(settings) == before
        assert owner.get(f"/api/v1/runs/{RUN_ID}/result").json() == before_result
        assert owner.get(f"/api/v1/datasets/{DATASET_ID}/preview").json() == before_preview

        rows = _rename_audits(db_path)
        assert len(rows) == 1
        assert rows[0]["actor_user_id"] == UA
        assert rows[0]["result"] == "success"
        assert rows[0]["target_type"] == "dataset"
        detail_json = json.loads(rows[0]["detail_json"])
        assert detail_json == {"from": "原始名称", "to": "新名称"}


@pytest.mark.parametrize(
    ("raw_name", "expected"),
    [("  x  ", "x"), ("  " + "名" * 100 + "  ", "名" * 100)],
)
def test_rename_accepts_trimmed_1_and_100_chars(
    tmp_path: Path, raw_name: str, expected: str
) -> None:
    stack, owner, *_rest, settings = _clients(tmp_path)
    with stack:
        response = _patch_name(owner, raw_name)
        assert response.status_code == 200, response.text
        assert response.json()["name"] == expected
        assert _dataset_row(_db_path(settings))["name"] == expected


@pytest.mark.parametrize(
    "raw_name",
    [
        "",
        "   ",
        "名" * 101,
        "含\n换行",
        "含\r回车",
        "含\t制表",
        "含\x00空字符",
        "含\x1f控制字符",
    ],
)
def test_rename_rejects_empty_overlong_and_control_chars(
    tmp_path: Path, raw_name: str
) -> None:
    stack, owner, *_rest, settings = _clients(tmp_path)
    db_path = _db_path(settings)
    with stack:
        before = _dataset_row(db_path)
        response = _patch_name(owner, raw_name)
        assert response.status_code == 422, response.text
        assert response.json()["error"]["code"] == "DATASET_NAME_INVALID"
        after = _dataset_row(db_path)
        assert after["name"] == before["name"]
        assert after["updated_at"] == before["updated_at"]
        rows = _rename_audits(db_path)
        assert len(rows) == 1 and rows[0]["result"] == "fail"
        assert json.loads(rows[0]["detail_json"]) == {
            "error_code": "DATASET_NAME_INVALID"
        }


def test_rename_rejects_extra_fields_and_missing_name(tmp_path: Path) -> None:
    stack, owner, *_rest, settings = _clients(tmp_path)
    db_path = _db_path(settings)
    with stack:
        extra = owner.patch(
            f"/api/v1/datasets/{DATASET_ID}/name",
            json={
                "name": "试图改内部标识",
                "dataset_id": "other",
                "internal_table_name": "ds_" + "c" * 32,
                "data_version": 99,
            },
        )
        assert extra.status_code == 422
        missing = owner.patch(
            f"/api/v1/datasets/{DATASET_ID}/name", json={"visibility": "team"}
        )
        assert missing.status_code == 422
        assert _dataset_row(db_path)["name"] == "原始名称"
        # 框架请求体 422 走默认 detail，不伪装成业务 DATASET_NAME_INVALID；
        # 现有失败审计只覆盖 ApiError/HTTPException，故这里只断言零成功审计。
        assert all(row["result"] != "success" for row in _rename_audits(db_path))


def test_same_name_after_trim_is_idempotent_without_write_or_audit(
    tmp_path: Path,
) -> None:
    stack, owner, *_rest, settings = _clients(tmp_path)
    db_path = _db_path(settings)
    with stack:
        before = _dataset_row(db_path)
        response = _patch_name(owner, "  原始名称  ")
        assert response.status_code == 200, response.text
        assert response.json()["name"] == "原始名称"
        assert response.json()["previous_name"] == "原始名称"
        after = _dataset_row(db_path)
        assert after["name"] == before["name"]
        assert after["updated_at"] == before["updated_at"]
        assert _rename_audits(db_path) == []


def test_non_owner_team_dataset_403_and_fail_audit(tmp_path: Path) -> None:
    stack, _owner, other, *_rest, settings = _clients(tmp_path, visibility="team")
    db_path = _db_path(settings)
    with stack:
        response = _patch_name(other, "越权名称")
        assert response.status_code == 403, response.text
        assert response.json()["error"]["code"] == "PERMISSION_DENIED"
        assert _dataset_row(db_path)["name"] == "原始名称"
        rows = _rename_audits(db_path)
        assert len(rows) == 1 and rows[0]["result"] == "fail"
        assert rows[0]["actor_user_id"] == UB
        assert json.loads(rows[0]["detail_json"]) == {
            "error_code": "PERMISSION_DENIED"
        }


def test_invisible_dataset_and_missing_dataset_have_same_404(
    tmp_path: Path,
) -> None:
    stack, _owner, other, *_rest, settings = _clients(tmp_path, visibility="private")
    db_path = _db_path(settings)
    with stack:
        invisible = _patch_name(other, "不可见改名")
        missing = _patch_name(other, "不存在改名", dataset_id="no-such-dataset")
        assert invisible.status_code == missing.status_code == 404
        invisible_error = invisible.json()["error"]
        missing_error = missing.json()["error"]
        assert invisible_error["code"] == missing_error["code"] == "DATASET_NOT_FOUND"
        assert invisible_error["message"] == missing_error["message"]
        assert invisible_error["details"] == missing_error["details"]
        assert "原始名称" not in invisible.text
        assert _dataset_row(db_path)["name"] == "原始名称"
        assert all(row["result"] == "fail" for row in _rename_audits(db_path))


def test_viewer_forbidden_even_for_visible_team_dataset(tmp_path: Path) -> None:
    stack, _owner, _other, _admin, viewer, settings = _clients(
        tmp_path, visibility="team"
    )
    db_path = _db_path(settings)
    with stack:
        response = _patch_name(viewer, "viewer 改名")
        assert response.status_code == 403, response.text
        assert response.json()["error"]["code"] == "PERMISSION_DENIED"
        assert _dataset_row(db_path)["name"] == "原始名称"
        rows = _rename_audits(db_path)
        assert len(rows) == 1 and rows[0]["result"] == "fail"


def test_admin_can_rename_other_users_dataset(tmp_path: Path) -> None:
    stack, _owner, _other, admin, _viewer, settings = _clients(tmp_path)
    db_path = _db_path(settings)
    with stack:
        response = _patch_name(admin, "管理员改名")
        assert response.status_code == 200, response.text
        assert response.json()["name"] == "管理员改名"
        rows = _rename_audits(db_path)
        assert len(rows) == 1 and rows[0]["result"] == "success"
        assert rows[0]["actor_user_id"] != UA


def test_historical_sessions_and_runs_show_current_name_without_snapshot(
    tmp_path: Path,
) -> None:
    stack, owner, *_rest, settings = _clients(tmp_path)
    db_path = _db_path(settings)
    with stack:
        assert _patch_name(owner, "当前新名称").status_code == 200

        sessions = owner.get("/api/v1/sessions").json()["items"]
        assert len(sessions) == 1
        assert sessions[0]["dataset_id"] == DATASET_ID
        assert sessions[0]["dataset_name"] == "当前新名称"

        conn = connect_metadata(db_path)
        try:
            audit_runs = RunRepository(conn).list_runs_for_audit(
                start="2026-12-01T00:00:00+00:00",
                end="2026-12-31T23:59:59+00:00",
            )
            run_columns = {
                row["name"]
                for row in conn.execute("PRAGMA table_info(runs)").fetchall()
            }
            dataset_columns = {
                row["name"]
                for row in conn.execute("PRAGMA table_info(datasets)").fetchall()
            }
        finally:
            conn.close()
        assert len(audit_runs) == 1
        assert audit_runs[0]["run_id"] == RUN_ID
        assert audit_runs[0]["dataset_name"] == "当前新名称"
        assert audit_runs[0]["data_version"] == 3
        assert "dataset_name" not in run_columns
        assert "previous_name" not in dataset_columns
        assert "name_snapshot" not in run_columns
