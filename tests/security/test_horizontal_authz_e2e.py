"""DP-116 水平越权安全测试（TC-116-06 二跳解析 / TC-116-14 机械遍历零遗漏 / TC-116-15 端到端 GWT）。

口径（AR-T21、TC-COL-05，DEC-20261210-106）：
- artifact 单点经二跳（artifact → run → dataset）判定可见性；
- 带 run_id/report_id/artifact_id/metric_id/session_id 或 body.dataset_id 的业务路由
  逐一机械探测他者私有目标，无一漏挂（对齐 TC-115-16 清单遍历口径）；
- 端到端 GWT：登录→上传→设共享→他者验证可见性（"设共享"用仓储直写夹具，Q-D116-D 选 A）。
"""

from __future__ import annotations

import json
import sqlite3
from contextlib import ExitStack
from pathlib import Path

from datapilot.config import Settings
from tests.conftest import make_test_client

TS = "2026-12-10T10:00:00+00:00"
UA, UB = "user-a", "user-b"

_TARGET_PARAM_IDS = {
    "run_id": "run-priv",
    "report_id": "rep-priv",
    "artifact_id": "art-priv",
    "metric_id": "met-priv",
    "session_id": "ses-priv",
    "revision": "1",
}


def _settings(tmp_path: Path) -> Settings:
    return Settings(workspace_root=tmp_path, _env_file=None)


def _seed(db_path: Path) -> None:
    """与集成测试同构的铺底：D1(A,private) + run/report/metric/artifact/session 链。"""
    conn = sqlite3.connect(db_path)
    try:
        conn.execute(
            "INSERT OR IGNORE INTO source_files (id, original_name, stored_relative_path,"
            " size_bytes, mime_type, sha256, created_at)"
            " VALUES ('sf1','o.csv','data/o.csv',1,'text/csv',?,?)",
            ("a" * 64, TS),
        )
        for ds, vis in (("ds-priv", "private"), ("ds-team", "team")):
            conn.execute(
                "INSERT INTO datasets (id, source_file_id, name, kind, status,"
                " created_at, updated_at, owner_user_id, visibility)"
                " VALUES (?, 'sf1', ?, 'business', 'ready', ?, ?, ?, ?)",
                (ds, ds, TS, TS, UA, vis),
            )
        for tag, ds in (("priv", "ds-priv"), ("team", "ds-team")):
            conn.execute(
                "INSERT INTO analysis_sessions (id, dataset_id, status, created_at,"
                " updated_at, created_by) VALUES (?, ?, 'ACTIVE', ?, ?, ?)",
                (f"ses-{tag}", ds, TS, TS, UA),
            )
            conn.execute(
                "INSERT INTO conversation_turns (id, session_id, sequence,"
                " user_question, created_at) VALUES (?, ?, 1, '问题', ?)",
                (f"turn-{tag}", f"ses-{tag}", TS),
            )
            conn.execute(
                "INSERT INTO runs (id, turn_id, dataset_id, data_version, state,"
                " prompt_id, prompt_version, prompt_hash, client_turn_id, started_at)"
                " VALUES (?, ?, ?, 1, 'SUCCEEDED', 'p', 'v1', ?, ?, ?)",
                (f"run-{tag}", f"turn-{tag}", ds, "a" * 64, f"client-{tag}", TS),
            )
            conn.execute(
                "INSERT INTO result_artifacts (id, run_id, kind, relative_path,"
                " created_at) VALUES (?, ?, 'table', ?, ?)",
                (f"art-{tag}", f"run-{tag}", f"table://{tag}", TS),
            )
            conn.execute(
                "INSERT INTO reports (id, dataset_id, data_version, period_type,"
                " period_start, period_end, status, created_at)"
                " VALUES (?, ?, 1, 'week', '2026-12-01', '2026-12-07', 'SUCCEEDED', ?)",
                (f"rep-{tag}", ds, TS),
            )
            conn.execute(
                "INSERT INTO metrics (id, dataset_id, name, definition_json,"
                " aggregation, status, created_at, updated_at)"
                " VALUES (?, ?, ?, '{}', 'sum', 'active', ?, ?)",
                (f"met-{tag}", ds, f"指标-{tag}", TS, TS),
            )
        conn.commit()
    finally:
        conn.close()


def _clients(tmp_path: Path):
    settings = _settings(tmp_path)
    stack = ExitStack()
    client_a = stack.enter_context(
        make_test_client(settings, role="analyst", user_id=UA)
    )
    client_b = stack.enter_context(
        make_test_client(settings, role="analyst", user_id=UB)
    )
    _seed(settings.workspace_root / "data" / "metadata.db")
    return stack, client_a, client_b, settings


# --------------------------------------------------------------------------
# TC-116-06：artifact 二跳解析（artifact → run → dataset）
# --------------------------------------------------------------------------


def test_artifact_hop_resolution(tmp_path: Path) -> None:
    stack, ca, cb, _ = _clients(tmp_path)
    with stack:
        assert cb.get("/api/v1/artifacts/art-priv").status_code == 404
        resp = cb.get("/api/v1/artifacts/art-team")
        assert resp.status_code == 200
        assert ca.get("/api/v1/artifacts/art-priv").status_code == 200


# --------------------------------------------------------------------------
# TC-116-14：机械遍历——带目标参数的路由无一漏挂（AR-T21 零遗漏）
# --------------------------------------------------------------------------


def test_all_target_routes_reject_invisible_targets(tmp_path: Path) -> None:
    stack, _, cb, settings = _clients(tmp_path)
    with stack:
        app = cb.app
        paths = app.openapi()["paths"]
        probed = 0
        for template, item in sorted(paths.items()):
            if not template.startswith("/api/v1/"):
                continue
            if not any(
                "{" + p + "}" in template for p in _TARGET_PARAM_IDS
            ):
                continue
            url = template
            for param, value in _TARGET_PARAM_IDS.items():
                url = url.replace("{" + param + "}", value)
            # 404 错误码按目标族（与既有契约一致）；同族内不存在=不可见，防探测
            expected_code = "DATASET_NOT_FOUND"
            for param, code in (
                ("run_id", "RUN_NOT_FOUND"),
                ("report_id", "REPORT_NOT_FOUND"),
                ("artifact_id", "ARTIFACT_NOT_FOUND"),
                ("metric_id", "METRIC_NOT_FOUND"),
                ("session_id", "SESSION_NOT_FOUND"),
            ):
                if "{" + param + "}" in template:
                    expected_code = code
                    break
            for method in ("get", "post", "put", "patch", "delete"):
                if method not in item:
                    continue
                if method in ("post", "put", "patch"):
                    response = getattr(cb, method)(
                        url, json={"dataset_id": "ds-priv"}
                    )
                else:
                    response = getattr(cb, method)(url)
                probed += 1
                assert response.status_code == 404, (
                    f"{method.upper()} {url} 未按 404 拒绝他者私有目标: "
                    f"{response.status_code} {response.text[:200]}"
                )
                assert response.json()["error"]["code"] == expected_code, (
                    f"{method.upper()} {url} 错误码口径不符"
                )
        # body.dataset_id 创建类：POST /reports、POST /sessions 同口径
        assert cb.post("/api/v1/sessions", json={"dataset_id": "ds-priv"}).status_code == 404
        assert (
            cb.post(
                "/api/v1/reports",
                json={"dataset_id": "ds-priv", "period_type": "week"},
            ).status_code
            == 404
        )
        assert probed >= 15, f"遍历覆盖不足，仅探测 {probed} 条路由"


# --------------------------------------------------------------------------
# TC-116-15：端到端 GWT（登录→上传→分配→共享→他者验证，TC-COL-05 收口）
# --------------------------------------------------------------------------


def test_e2e_gwt_share_visibility(tmp_path: Path) -> None:
    stack, ca, cb, settings = _clients(tmp_path)
    with stack:
        # A 登录（真实会话 Cookie）→ 上传 → 确认（分配：owner=创建者、默认私有）
        resp = ca.post(
            "/api/v1/uploads",
            files={"file": ("sales.csv", b"d,v\n1,2\n", "text/csv")},
        )
        assert resp.status_code == 201, resp.text
        upload_id = resp.json()["upload_id"]
        resp = ca.post(
            f"/api/v1/uploads/{upload_id}/confirm", json={"name": "销售数据"}
        )
        assert resp.status_code == 201, resp.text
        dataset_id = resp.json()["dataset_id"]

        # 私有阶段：B 列表不出现、按 ID 直访 404（防水平越权）
        assert dataset_id not in {
            d["dataset_id"] for d in cb.get("/api/v1/datasets").json()["datasets"]
        }
        assert cb.get(f"/api/v1/datasets/{dataset_id}").status_code == 404

        # 设共享（Q-D116-D 选 A：共享切换 API 归 DP-123，此处仓储直写夹具）
        conn = sqlite3.connect(settings.workspace_root / "data" / "metadata.db")
        try:
            conn.execute(
                "UPDATE datasets SET visibility = 'team' WHERE id = ?", (dataset_id,)
            )
            conn.commit()
        finally:
            conn.close()

        # 共享后：B 列表出现、详情可见、可提问（创建会话放行）
        assert dataset_id in {
            d["dataset_id"] for d in cb.get("/api/v1/datasets").json()["datasets"]
        }
        assert cb.get(f"/api/v1/datasets/{dataset_id}").status_code == 200
        resp = cb.post("/api/v1/sessions", json={"dataset_id": dataset_id})
        assert resp.status_code == 201, resp.text

        # 可见 ≠ 可改：B 尝试删除数据集 / 改指标 → 403
        assert cb.delete(f"/api/v1/datasets/{dataset_id}").status_code == 403
