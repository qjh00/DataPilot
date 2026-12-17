"""DP-110 contract: FR-068 周报/月报 API（TC-RP-08 + TC-RP-10 DB 级联）。

- POST /api/v1/reports：同步生成；成功体含槽位值/证据/产物清单/report_hash
- GET /api/v1/reports：列表脱敏（不含 slots/executed_sql，error_detail 截断）
- GET /api/v1/reports/{id}：详情含执行 SQL 与 result_hash
- GET .../artifacts/{id}/download：三件套下载（路径安全）
- 错误契约：404/404/409/422 各口径；未知请求字段拒绝
- 级联：删除数据集 → 报告记录（FK CASCADE）与产物文件（补偿清理）一并消失

夹具 CSV 固定 5 行（期望值手工核算）：本期 SUM=500.0、环比期=150.0、环比 +233.3%。
无模型 key → 解读自动降级模板文本（不影响报告成功）。
"""

from __future__ import annotations

from tests.conftest import make_test_client

import json
from datetime import date, timedelta
from pathlib import Path

from fastapi.testclient import TestClient

from datapilot.app import create_app
from datapilot.config import Settings
from datapilot.infrastructure.db.connection import connect_metadata
from datapilot.repositories.metadata_repository import MetadataRepository

CSV_CONTENT = (
    "订单编号,日期,数量,实付金额,退货数量\n"
    "A1,2026-11-25,2,100.0,1.0\n"
    "A2,2026-11-30,1,50.0,0.0\n"
    "A3,2026-12-01,3,200.0,2.0\n"
    "A4,2026-12-07,4,300.0,1.0\n"
    "A5,2026-12-15,5,999.0,9.0\n"
).encode("utf-8")

CSV_NO_DATE = (
    "订单编号,数量,实付金额\n1,2,100.0\n2,1,50.0\n"
).encode("utf-8")


def _app(tmp_path: Path) -> TestClient:
    return make_test_client(Settings(workspace_root=tmp_path))


def _prepare_dataset(client: TestClient, csv_content: bytes = CSV_CONTENT) -> tuple[str, str | None]:
    r = client.post(
        "/api/v1/uploads", files={"file": ("test.csv", csv_content, "text/csv")}
    )
    assert r.status_code == 201, r.text
    upload_id = r.json()["upload_id"]
    r = client.post(f"/api/v1/uploads/{upload_id}/confirm", json={"name": "电商经营数据"})
    assert r.status_code in (200, 201), r.text
    dataset_id = r.json()["dataset_id"]
    with connect_metadata(client.app.state.metadata_db_path) as conn:
        fields = MetadataRepository(conn).list_dataset_fields(dataset_id)
    date_fields = [f for f in fields if f.effective_type == "date"]
    date_field_id = date_fields[0].id if date_fields else None
    return dataset_id, date_field_id


def _create_report(client: TestClient, dataset_id: str, date_field_id: str) -> dict:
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
    return r.json()


class TestCreateReport:
    def test_success_document(self, tmp_path: Path) -> None:
        with _app(tmp_path) as client:
            dataset_id, fid = _prepare_dataset(client)
            body = _create_report(client, dataset_id, fid)

            assert body["status"] == "SUCCEEDED"
            assert body["period_start"] == "2026-12-01"
            assert body["period_end"] == "2026-12-07"
            assert len(body["report_hash"]) == 64

            t01 = next(s for s in body["slots"] if s["slot_id"] == "T-01")
            assert t01["current"] == 500.0
            assert t01["previous"] == 150.0
            assert t01["change"] == 233.3

            # scale 口径钉（BR-114）：仅 scale=100 的比值是百分比，客单价不带 %
            assert next(s for s in body["slots"] if s["slot_id"] == "T-03")["scale"] == 1
            assert next(s for s in body["slots"] if s["slot_id"] == "T-05")["scale"] == 100

            kinds = sorted(a["kind"] for a in body["artifacts"])
            assert kinds == ["chart_png", "chart_png", "csv", "markdown"]
            for a in body["artifacts"]:
                assert len(a["id"]) == 16
                assert a["relative_path"].startswith("exports/reports/")

            # 无模型 key → 解读降级模板文本，报告照常成功
            assert all(s["source"] == "template" for s in body["sections"])

    def test_default_previous_week(self, tmp_path: Path) -> None:
        with _app(tmp_path) as client:
            dataset_id, fid = _prepare_dataset(client)
            r = client.post(
                "/api/v1/reports",
                json={
                    "dataset_id": dataset_id,
                    "period_type": "week",
                    "time_field_id": fid,
                },
            )
            assert r.status_code == 200, r.text
            today = date.today()
            this_monday = today - timedelta(days=today.isoweekday() - 1)
            expected_start = (this_monday - timedelta(days=7)).isoformat()
            expected_end = (this_monday - timedelta(days=1)).isoformat()
            assert r.json()["period_start"] == expected_start
            assert r.json()["period_end"] == expected_end


class TestListAndDetail:
    def test_list_desensitized(self, tmp_path: Path) -> None:
        with _app(tmp_path) as client:
            dataset_id, fid = _prepare_dataset(client)
            _create_report(client, dataset_id, fid)
            r = client.get("/api/v1/reports", params={"dataset_id": dataset_id})
            assert r.status_code == 200, r.text
            body = r.json()
            assert body["total"] == 1
            item = body["items"][0]
            assert set(item.keys()) == {
                "report_id", "dataset_id", "period_type", "period_start",
                "period_end", "status", "report_hash", "created_at",
                "completed_at", "error_code", "error_detail",
            }
            raw = r.text
            assert "executed_sql" not in raw
            assert "SELECT" not in raw

    def test_detail_contains_evidence(self, tmp_path: Path) -> None:
        with _app(tmp_path) as client:
            dataset_id, fid = _prepare_dataset(client)
            created = _create_report(client, dataset_id, fid)
            r = client.get(f"/api/v1/reports/{created['report_id']}")
            assert r.status_code == 200, r.text
            body = r.json()
            t01 = next(s for s in body["slots"] if s["slot_id"] == "T-01")
            assert t01["queries"]
            for q in t01["queries"]:
                assert q["sql"].strip().upper().startswith("SELECT")
                assert len(q["result_hash"]) == 64
                assert q["params"]

    def test_download_artifact(self, tmp_path: Path) -> None:
        with _app(tmp_path) as client:
            dataset_id, fid = _prepare_dataset(client)
            created = _create_report(client, dataset_id, fid)
            md = next(a for a in created["artifacts"] if a["kind"] == "markdown")
            r = client.get(
                f"/api/v1/reports/{created['report_id']}/artifacts/{md['id']}/download"
            )
            assert r.status_code == 200, r.text
            assert "经营周报" in r.text
            assert "500.0" in r.text


class TestSlotsPrecheck:
    """DP-111：GET /reports/slots 槽位预检（规格 §3.1 匹配状态实时标注）。"""

    def test_precheck_shape(self, tmp_path: Path) -> None:
        with _app(tmp_path) as client:
            dataset_id, _ = _prepare_dataset(client)
            r = client.get("/api/v1/reports/slots", params={"dataset_id": dataset_id})
            assert r.status_code == 200, r.text
            body = r.json()
            assert body["dataset_id"] == dataset_id
            # 日期字段候选（BR-112）
            assert [f["name"] for f in body["date_fields"]] == ["日期"]
            # 5 个槽位按模板顺序
            assert [s["slot_id"] for s in body["slots"]] == [
                "T-01", "T-02", "T-03", "T-04", "T-05",
            ]
            t04 = next(s for s in body["slots"] if s["slot_id"] == "T-04")
            assert t04["matched"] is False
            assert t04["missing_roles"]
            # 已匹配槽位给出 角色→字段名 映射（前端实时标注用）
            for s in body["slots"]:
                if s["matched"]:
                    assert s["field_mapping"]
                    for m in s["field_mapping"]:
                        assert m["field_name"] in {"订单编号", "日期", "数量", "实付金额", "退货数量"}

    def test_precheck_dataset_not_found(self, tmp_path: Path) -> None:
        with _app(tmp_path) as client:
            r = client.get("/api/v1/reports/slots", params={"dataset_id": "ds_missing"})
            assert r.status_code == 404
            assert r.json()["error"]["code"] == "DATASET_NOT_FOUND"


class TestErrorContract:
    def test_report_not_found(self, tmp_path: Path) -> None:
        with _app(tmp_path) as client:
            r = client.get("/api/v1/reports/does-not-exist")
            assert r.status_code == 404
            assert r.json()["error"]["code"] == "REPORT_NOT_FOUND"

    def test_dataset_not_found(self, tmp_path: Path) -> None:
        with _app(tmp_path) as client:
            r = client.post(
                "/api/v1/reports",
                json={"dataset_id": "ds_missing", "period_type": "week"},
            )
            assert r.status_code == 404
            assert r.json()["error"]["code"] == "DATASET_NOT_FOUND"

    def test_period_invalid(self, tmp_path: Path) -> None:
        with _app(tmp_path) as client:
            dataset_id, fid = _prepare_dataset(client)
            r = client.post(
                "/api/v1/reports",
                json={
                    "dataset_id": dataset_id,
                    "period_type": "week",
                    "period_start": "2026-12-07",
                    "period_end": "2026-12-01",
                    "time_field_id": fid,
                },
            )
            assert r.status_code == 422
            assert r.json()["error"]["code"] == "PERIOD_INVALID"

    def test_no_date_field(self, tmp_path: Path) -> None:
        with _app(tmp_path) as client:
            dataset_id, _ = _prepare_dataset(client, CSV_NO_DATE)
            r = client.post(
                "/api/v1/reports", json={"dataset_id": dataset_id, "period_type": "week"}
            )
            assert r.status_code == 422
            assert r.json()["error"]["code"] == "NO_DATE_FIELD"

    def test_slot_not_matched(self, tmp_path: Path) -> None:
        with _app(tmp_path) as client:
            dataset_id, fid = _prepare_dataset(client)
            r = client.post(
                "/api/v1/reports",
                json={
                    "dataset_id": dataset_id,
                    "period_type": "week",
                    "period_start": "2026-12-01",
                    "period_end": "2026-12-07",
                    "time_field_id": fid,
                    "slot_ids": ["T-04"],
                },
            )
            assert r.status_code == 422
            assert r.json()["error"]["code"] == "SLOT_NOT_MATCHED"

    def test_unknown_request_field_rejected(self, tmp_path: Path) -> None:
        with _app(tmp_path) as client:
            r = client.post(
                "/api/v1/reports",
                json={"dataset_id": "x", "period_type": "week", "evil": 1},
            )
            assert r.status_code == 422

    def test_dataset_not_ready(self, tmp_path: Path) -> None:
        with _app(tmp_path) as client:
            dataset_id, fid = _prepare_dataset(client)
            with connect_metadata(client.app.state.metadata_db_path) as conn:
                conn.execute(
                    "UPDATE datasets SET status = 'parsing' WHERE id = ?", (dataset_id,)
                )
            r = client.post(
                "/api/v1/reports",
                json={
                    "dataset_id": dataset_id,
                    "period_type": "week",
                    "period_start": "2026-12-01",
                    "period_end": "2026-12-07",
                    "time_field_id": fid,
                },
            )
            assert r.status_code == 409
            assert r.json()["error"]["code"] == "DATASET_NOT_READY"

    def test_error_payload_sanitized(self, tmp_path: Path) -> None:
        with _app(tmp_path) as client:
            r = client.post(
                "/api/v1/reports",
                json={"dataset_id": "ds_missing", "period_type": "week"},
            )
            raw = r.text
            assert "Traceback" not in raw
            assert "site-packages" not in raw
            assert "E:\\" not in raw and "/src/" not in raw

    def test_artifact_path_escape_rejected(self, tmp_path: Path) -> None:
        """TC-RP-09 安全边界：持久化数据被污染含 ../ 时下载必须拒绝。"""
        with _app(tmp_path) as client:
            dataset_id, fid = _prepare_dataset(client)
            created = _create_report(client, dataset_id, fid)
            evil = json.dumps(
                [
                    {
                        "id": "evil",
                        "kind": "markdown",
                        "relative_path": "../../secrets.txt",
                        "sha256": "0" * 64,
                    }
                ]
            )
            with connect_metadata(client.app.state.metadata_db_path) as conn:
                conn.execute(
                    "UPDATE reports SET artifacts_json = ? WHERE id = ?",
                    (evil, created["report_id"]),
                )
            r = client.get(
                f"/api/v1/reports/{created['report_id']}/artifacts/evil/download"
            )
            assert r.status_code == 400
            assert r.json()["error"]["code"] == "ARTIFACT_PATH_INVALID"


class TestCascadeCleanup:
    def test_delete_dataset_removes_report_record_and_files(self, tmp_path: Path) -> None:
        """TC-RP-10：删除数据集 → 报告记录（FK 级联）+ 产物文件（补偿清理）。"""
        with _app(tmp_path) as client:
            dataset_id, fid = _prepare_dataset(client)
            created = _create_report(client, dataset_id, fid)
            report_id = created["report_id"]

            artifact_paths = [
                tmp_path / a["relative_path"] for a in created["artifacts"]
            ]
            assert all(p.exists() for p in artifact_paths)

            r = client.delete(f"/api/v1/datasets/{dataset_id}")
            assert r.status_code in (200, 204), r.text

            # 记录随 FK 级联消失
            r = client.get(f"/api/v1/reports/{report_id}")
            assert r.status_code == 404

            # 文件补偿清理无残留
            assert all(not p.exists() for p in artifact_paths)
