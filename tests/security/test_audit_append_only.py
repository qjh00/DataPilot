"""DP-117（TC-117-04/07/08/10/14）：审计只增与 fail-closed 安全测试。

AR-T22：敏感操作审计写失败 → 拒绝且无副作用残留；普通操作放行记错。
AR-T23：接口面无审计改删路由。
"""

from __future__ import annotations

import logging
import sqlite3
from contextlib import contextmanager
from pathlib import Path

from datapilot.config import Settings
from datapilot.infrastructure.db.connection import connect_metadata
from datapilot.repositories.audit_repository import AuditRepository
from tests.conftest import make_test_client


class _AuditLogCapture(logging.Handler):
    """datapilot logger propagate=False（logging_config），caplog 收不到，
    直接挂到 datapilot.audit logger 上捕获（测试观测，不改生产日志行为）。"""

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

UA = "user-a-0000000000000000000000000001"
UB = "user-b-0000000000000000000000000002"
UV = "user-v-0000000000000000000000000003"

CSV_TEXT = (
    "订单编号,日期,数量,实付金额(元),退货数量\n"
    "A1,2026-11-25,2,100.0,1.0\n"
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
# TC-117-04：越权被拒同样留痕（fail 行），响应保持拒绝
# --------------------------------------------------------------------------


def test_tc117_04_denied_sensitive_ops_audited(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    from contextlib import ExitStack

    stack = ExitStack()
    try:
        client_a = stack.enter_context(
            make_test_client(settings, role="analyst", user_id=UA)
        )
        client_b = stack.enter_context(
            make_test_client(settings, role="analyst", user_id=UB)
        )
        client_viewer = stack.enter_context(
            make_test_client(settings, role="viewer", user_id=UV)
        )
        dataset_id = _upload_and_confirm(client_a)

        # 查看者删数据集：垂直越权 403，留 fail 行
        r = client_viewer.delete(f"/api/v1/datasets/{dataset_id}")
        assert r.status_code == 403, r.text
        rows = _audit_rows(settings, action="dataset.delete", actor_user_id=UV)
        assert len(rows) == 1 and rows[0]["result"] == "fail"

        # 他者动私有数据集：防探测口径 404，同样留 fail 行
        r = client_b.delete(f"/api/v1/datasets/{dataset_id}")
        assert r.status_code == 404, r.text
        rows = _audit_rows(settings, action="dataset.delete", actor_user_id=UB)
        assert len(rows) == 1 and rows[0]["result"] == "fail"

        # 业务未被误执行
        assert client_a.get(f"/api/v1/datasets/{dataset_id}").status_code == 200
    finally:
        stack.close()


# --------------------------------------------------------------------------
# TC-117-07：敏感操作 fail-closed（AR-T22）：审计写失败 → 503 + 无副作用残留
# --------------------------------------------------------------------------


def test_tc117_07_sensitive_fail_closed(
    tmp_path: Path, monkeypatch
) -> None:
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

        def _boom(*args, **kwargs):
            raise sqlite3.OperationalError("injected audit failure")

        monkeypatch.setattr(AuditRepository, "insert", _boom)

        with _capture_audit_log() as logs:
            r = client.delete(f"/api/v1/datasets/{dataset_id}")
        assert r.status_code == 503, r.text
        assert r.json()["error"]["code"] == "AUDIT_UNAVAILABLE"
        assert any("audit_write_failed" in m for m in logs.messages)

        with _capture_audit_log():
            r = client.put(f"/api/v1/metrics/{metric_id}", json={"name": "改名"})
        assert r.status_code == 503, r.text

        # 无副作用残留：数据集与指标均保持原状
        monkeypatch.undo()
        assert client.get(f"/api/v1/datasets/{dataset_id}").status_code == 200
        metric = client.get(f"/api/v1/metrics/{metric_id}").json()
        assert metric["name"] == "销量合计"


# --------------------------------------------------------------------------
# TC-117-08：普通操作审计写失败 → 业务放行 + 错误日志（EX-051）
# --------------------------------------------------------------------------


def test_tc117_08_normal_audit_failure_passes(
    tmp_path: Path, monkeypatch
) -> None:
    settings = _settings(tmp_path)
    with make_test_client(settings, role="analyst", user_id=UA) as client:
        dataset_id = _upload_and_confirm(client)

        def _boom(*args, **kwargs):
            raise sqlite3.OperationalError("injected audit failure")

        monkeypatch.setattr(AuditRepository, "insert", _boom)

        field_id = _field_id(client, dataset_id, "退货数量")
        with _capture_audit_log() as logs:
            r = client.patch(
                f"/api/v1/datasets/{dataset_id}/fields/{field_id}/type",
                json={"target_type": "text"},
            )
        assert r.status_code == 200, r.text  # 业务照常生效
        assert any("audit_write_failed" in m for m in logs.messages)


# --------------------------------------------------------------------------
# TC-117-10：接口面无审计改删路由（AR-T23）
# --------------------------------------------------------------------------


def test_tc117_10_no_audit_mutation_routes(tmp_path: Path) -> None:
    from datapilot.app import create_app

    app = create_app(_settings(tmp_path))
    offenders = []
    for route in app.routes:
        path = getattr(route, "path", "")
        methods = set(getattr(route, "methods", None) or set())
        if "audit" in path and methods & {"PUT", "PATCH", "DELETE"}:
            offenders.append((path, sorted(methods)))
    assert offenders == []


# --------------------------------------------------------------------------
# TC-117-14：失败路径审计补写失败不得覆盖原业务错误
# --------------------------------------------------------------------------


def test_tc117_14_fail_row_write_failure_keeps_original_error(
    tmp_path: Path, monkeypatch
) -> None:
    settings = _settings(tmp_path)
    with make_test_client(settings, role="analyst", user_id=UA) as client:
        dataset_id = _upload_and_confirm(client)

        def _boom(*args, **kwargs):
            raise sqlite3.OperationalError("injected audit failure")

        monkeypatch.setattr(AuditRepository, "insert", _boom)

        with _capture_audit_log() as logs:
            r = client.post(
                f"/api/v1/reports",
                json={
                    "dataset_id": "ds-missing",
                    "period_type": "week",
                    "period_start": "2026-12-01",
                    "period_end": "2026-12-07",
                },
            )
        assert r.status_code == 404  # 原业务错误保持，不是 503
        assert any("audit_write_failed" in m for m in logs.messages)
