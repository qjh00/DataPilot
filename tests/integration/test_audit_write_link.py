"""DP-117（TC-117-01~03/05/13）：审计写入链路挂点集成测试。

关键操作成败均留痕、actor 取自会话身份不可伪造、脱敏落库；
挂点清单见 specs/30-v2.0-specdd.md DP-117 节。
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from datapilot.config import Settings
from datapilot.infrastructure.db.connection import connect_metadata
from tests.conftest import make_test_client

UA = "user-a-0000000000000000000000000001"

CSV_TEXT = (
    "订单编号,日期,数量,实付金额(元),退货数量\n"
    "A1,2026-11-25,2,100.0,1.0\n"
    "A2,2026-11-30,1,50.0,0.0\n"
    "A3,2026-12-01,3,200.0,2.0\n"
    "A4,2026-12-07,4,300.0,1.0\n"
)

CSV_REPLACE = (
    "订单编号,日期,数量,实付金额(元),退货数量\n"
    "B1,2026-12-01,1,10.0,0.0\n"
)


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


def _upload_and_confirm(client, name: str = "订单数据") -> str:
    response = client.post(
        "/api/v1/uploads",
        files={"file": ("orders.csv", CSV_TEXT.encode("utf-8"), "text/csv")},
    )
    assert response.status_code == 201, response.text
    confirmed = client.post(
        f"/api/v1/uploads/{response.json()['upload_id']}/confirm",
        json={"name": name},
    )
    assert confirmed.status_code == 201, confirmed.text
    return confirmed.json()["dataset_id"]


def _field_id(client, dataset_id: str, source_name: str) -> str:
    detail = client.get(f"/api/v1/datasets/{dataset_id}").json()
    for f in detail["fields"]:
        if f["source_name"] == source_name:
            return f["id"]
    raise AssertionError(f"字段不存在: {source_name}")


# --------------------------------------------------------------------------
# TC-117-01：敏感操作成功留痕（成功/失败均记，actor 真实）
# --------------------------------------------------------------------------


def test_tc117_01_sensitive_success_rows(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    with make_test_client(settings, role="analyst", user_id=UA) as client:
        dataset_id = _upload_and_confirm(client)
        amount_field = _field_id(client, dataset_id, "数量")

        r = client.post(
            f"/api/v1/datasets/{dataset_id}/metrics",
            json={
                "name": "销量合计",
                "definition": {
                    "version": "v1",
                    "field_id": amount_field,
                    "aggregation": "sum",
                },
            },
        )
        assert r.status_code == 201, r.text
        metric_id = r.json()["metric_id"]

        r = client.put(f"/api/v1/metrics/{metric_id}", json={"name": "销量合计2"})
        assert r.status_code == 200, r.text

        r = client.delete(f"/api/v1/metrics/{metric_id}")
        assert r.status_code == 204, r.text

        r = client.delete(f"/api/v1/datasets/{dataset_id}")
        assert r.status_code == 200, r.text

        for action, target_id in (
            ("metric.create", metric_id),
            ("metric.update", metric_id),
            ("metric.delete", metric_id),
            ("dataset.delete", dataset_id),
        ):
            rows = _audit_rows(settings, action=action)
            assert len(rows) == 1, (action, rows)
            assert rows[0]["result"] == "success"
            assert rows[0]["actor_user_id"] == UA
            assert rows[0]["target_id"] == target_id
            assert rows[0]["detail_json"] is None or "password" not in rows[0]["detail_json"]


# --------------------------------------------------------------------------
# TC-117-02：普通操作成功留痕（上传/替换/字段类型/报告生成/导出）
# --------------------------------------------------------------------------


def test_tc117_02_normal_success_rows(tmp_path: Path, monkeypatch) -> None:
    settings = _settings(tmp_path)
    with make_test_client(settings, role="analyst", user_id=UA) as client:
        dataset_id = _upload_and_confirm(client)
        rows = _audit_rows(settings, action="dataset.create")
        assert len(rows) == 1 and rows[0]["result"] == "success"
        assert rows[0]["target_id"] == dataset_id

        # 替换（真实 multipart 上传）
        r = client.post(
            f"/api/v1/datasets/{dataset_id}/replace",
            files={"file": ("new.csv", CSV_REPLACE.encode("utf-8"), "text/csv")},
        )
        assert r.status_code == 200, r.text
        rows = _audit_rows(settings, action="dataset.replace")
        assert len(rows) == 1 and rows[0]["result"] == "success"

        # 字段类型修正（number → text，全量转换可行）
        field_id = _field_id(client, dataset_id, "退货数量")
        r = client.patch(
            f"/api/v1/datasets/{dataset_id}/fields/{field_id}/type",
            json={"target_type": "text"},
        )
        assert r.status_code == 200, r.text
        rows = _audit_rows(settings, action="dataset.field_type.update")
        assert len(rows) == 1 and rows[0]["result"] == "success"

        # 报告生成（真实链路，模型网关缺失自动降级为确定性摘要）
        date_field_id = _field_id(client, dataset_id, "日期")
        r = client.post(
            "/api/v1/reports",
            json={
                "dataset_id": dataset_id,
                "period_type": "week",
                "period_start": "2026-12-01",
                "period_end": "2026-12-07",
                "time_field_id": date_field_id,
            },
        )
        assert r.status_code == 200, r.text
        report_id = r.json()["report_id"]
        rows = _audit_rows(settings, action="report.generate")
        assert len(rows) == 1 and rows[0]["result"] == "success"
        assert rows[0]["target_id"] == report_id

        # 导出（业务重步骤以窄缝替身代替，审计挂点为真实代码路径）
        run_id = _seed_run(settings, dataset_id)
        monkeypatch.setattr(
            "datapilot.services.export_service.ExportService.trigger_export",
            lambda self, rid: {"export_id": "exp-1", "run_id": rid},
        )
        r = client.post(f"/api/v1/runs/{run_id}/exports")
        assert r.status_code == 200, r.text
        rows = _audit_rows(settings, action="export.create")
        assert len(rows) == 1 and rows[0]["result"] == "success"
        assert rows[0]["target_id"] == run_id


def _seed_run(settings: Settings, dataset_id: str) -> str:
    """铺底一条 SUCCEEDED run（导出目标解析与审计挂点需要真实 run 行）。"""
    conn = connect_metadata(settings.workspace_root / "data" / "metadata.db")
    try:
        conn.execute(
            "INSERT INTO analysis_sessions (id, dataset_id, status, created_at,"
            " updated_at) VALUES ('ses-audit', ?, 'ACTIVE', ?, ?)",
            (dataset_id, "2026-12-10T00:00:00+00:00", "2026-12-10T00:00:00+00:00"),
        )
        conn.execute(
            "INSERT INTO conversation_turns (id, session_id, sequence,"
            " user_question, created_at) VALUES ('turn-audit', 'ses-audit', 1,"
            " '问题', ?)",
            ("2026-12-10T00:00:00+00:00",),
        )
        conn.execute(
            "INSERT INTO runs (id, turn_id, dataset_id, data_version, state,"
            " prompt_id, prompt_version, prompt_hash, client_turn_id, started_at)"
            " VALUES ('run-audit', 'turn-audit', ?, 1, 'SUCCEEDED', 'p', 'v1', ?,"
            " 'client-audit', ?)",
            (dataset_id, "a" * 64, "2026-12-10T00:00:00+00:00"),
        )
        conn.commit()
    finally:
        conn.close()
    return "run-audit"


# --------------------------------------------------------------------------
# TC-117-03：操作失败留痕（result='fail' + detail 含错误码）
# --------------------------------------------------------------------------


def test_tc117_03_failure_rows(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    with make_test_client(settings, role="analyst", user_id=UA) as client:
        dataset_id = _upload_and_confirm(client)

        # 业务校验失败：文本字段转 number 必然失败
        field_id = _field_id(client, dataset_id, "订单编号")
        r = client.patch(
            f"/api/v1/datasets/{dataset_id}/fields/{field_id}/type",
            json={"target_type": "number"},
        )
        assert r.status_code in (400, 409, 422), r.text
        rows = _audit_rows(settings, action="dataset.field_type.update")
        assert len(rows) == 1 and rows[0]["result"] == "fail"
        assert rows[0]["actor_user_id"] == UA
        detail = json.loads(rows[0]["detail_json"] or "{}")
        assert "error_code" in detail

        # 目标不存在：报告生成失败也留痕
        r = client.post(
            "/api/v1/reports",
            json={
                "dataset_id": "ds-missing",
                "period_type": "week",
                "period_start": "2026-12-01",
                "period_end": "2026-12-07",
            },
        )
        assert r.status_code == 404, r.text
        rows = _audit_rows(settings, action="report.generate")
        assert len(rows) == 1 and rows[0]["result"] == "fail"


# --------------------------------------------------------------------------
# TC-117-05：actor 不可由请求参数伪造（SEC-016）
# --------------------------------------------------------------------------


def test_tc117_05_forged_actor_params_ignored(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    with make_test_client(settings, role="analyst", user_id=UA) as client:
        dataset_id = _upload_and_confirm(client)
        r = client.delete(
            f"/api/v1/datasets/{dataset_id}",
            params={"user_id": "FAKE-USER", "role": "admin", "actor_user_id": "FAKE"},
        )
        assert r.status_code == 200, r.text
        rows = _audit_rows(settings, action="dataset.delete")
        assert len(rows) == 1
        assert rows[0]["actor_user_id"] == UA  # 仍是会话身份，不是 FAKE-USER


# --------------------------------------------------------------------------
# TC-117-13：模板应用留痕（1 条，detail 记模板）
# --------------------------------------------------------------------------


def test_tc117_13_from_template_single_row(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    with make_test_client(settings, role="analyst", user_id=UA) as client:
        dataset_id = _upload_and_confirm(client)
        amount_field = _field_id(client, dataset_id, "实付金额(元)")
        r = client.post(
            f"/api/v1/datasets/{dataset_id}/metrics/from-template",
            json={"template_id": "T-01", "field_mapping": {"amount": amount_field}},
        )
        assert r.status_code == 201, r.text
        metric_id = r.json()["metric"]["metric_id"]
        rows = _audit_rows(settings, action="metric.create_from_template")
        assert len(rows) == 1, rows
        assert rows[0]["result"] == "success"
        assert rows[0]["target_id"] == metric_id
        detail = json.loads(rows[0]["detail_json"] or "{}")
        assert detail.get("template_id") == "T-01"
