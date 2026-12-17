"""DP-116 归属过滤穿透 API 集成测试（TC-116-01~05、07~11、13、16）。

口径（FR-072 三条 GWT / AR-T21 / Q-D115-A、Q-D116-A~D，DEC-20261210-106）：
- 列表只出现可见数据集及其派生结果；不可见单点统一 404（防存在性探测）；
- 可见 ≠ 可改：改/删仅 owner 或管理员，其余 403；
- 新建数据集 owner=创建者、visibility='private'；
- 会话绑定/scope 引用不可见数据集按 404 口径拒绝。
"""

from __future__ import annotations

import json
import sqlite3
from contextlib import ExitStack
from pathlib import Path

from datapilot.config import Settings
from datapilot.services.ownership_guard import OwnershipGuard
from tests.conftest import make_test_client

TS = "2026-12-10T10:00:00+00:00"
UA, UB = "user-a", "user-b"


def _settings(tmp_path: Path) -> Settings:
    return Settings(workspace_root=tmp_path, _env_file=None)


def _seed_all(db_path: Path) -> None:
    """铺底：D1(A,private) / D2(A,team) / D3(A,NULL) + 各自 run/report/metric/artifact。"""
    conn = sqlite3.connect(db_path)
    try:
        conn.execute(
            "INSERT OR IGNORE INTO source_files (id, original_name, stored_relative_path,"
            " size_bytes, mime_type, sha256, created_at)"
            " VALUES ('sf1','o.csv','data/o.csv',1,'text/csv',?,?)",
            ("a" * 64, TS),
        )
        for ds, vis in (("ds-priv", "private"), ("ds-team", "team"), ("ds-null", None)):
            conn.execute(
                "INSERT INTO datasets (id, source_file_id, name, kind, status,"
                " created_at, updated_at, owner_user_id, visibility)"
                " VALUES (?, 'sf1', ?, 'business', 'ready', ?, ?, ?, ?)",
                (ds, ds, TS, TS, UA, vis),
            )
        schema_json = json.dumps(
            {
                "columns": [{"name": "c0", "data_type": "text"}],
                "rows": [["1"]],
                "row_count": 1,
                "total_row_count": 1,
                "truncated": False,
                "result_hash": "h",
            }
        )
        for tag, ds in (("priv", "ds-priv"), ("team", "ds-team")):
            conn.execute(
                "INSERT INTO analysis_sessions"
                " (id, dataset_id, status, created_at, updated_at, created_by)"
                " VALUES (?, ?, 'ACTIVE', ?, ?, ?)",
                (f"ses-{tag}", ds, TS, TS, UA),
            )
            conn.execute(
                "INSERT INTO conversation_turns (id, session_id, sequence, user_question,"
                " created_at) VALUES (?, ?, 1, '问题', ?)",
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
                " schema_json, created_at) VALUES (?, ?, 'table', ?, ?, ?)",
                (f"art-{tag}", f"run-{tag}", f"table://{tag}", schema_json, TS),
            )
            conn.execute(
                "INSERT INTO reports (id, dataset_id, data_version, period_type,"
                " period_start, period_end, status, artifacts_json, created_at)"
                " VALUES (?, ?, 1, 'week', '2026-12-01', '2026-12-07', 'SUCCEEDED', ?, ?)",
                (
                    f"rep-{tag}",
                    ds,
                    json.dumps(
                        [
                            {
                                "id": f"artdoc-{tag}",
                                "kind": "markdown",
                                "relative_path": f"exports/{tag}/doc.md",
                            }
                        ]
                    ),
                    TS,
                ),
            )
            conn.execute(
                "INSERT INTO metrics (id, dataset_id, name, definition_json,"
                " aggregation, status, created_at, updated_at)"
                " VALUES (?, ?, ?, ?, 'sum', 'active', ?, ?)",
                (
                    f"met-{tag}",
                    ds,
                    f"指标-{tag}",
                    json.dumps(
                        {"version": "v1", "field_id": "f1", "aggregation": "sum"}
                    ),
                    TS,
                    TS,
                ),
            )
        conn.commit()
    finally:
        conn.close()


def _clients(tmp_path: Path):
    """A(分析师/owner)、B(分析师/他者)、管理员、查看者 共享同一库。"""
    settings = _settings(tmp_path)
    stack = ExitStack()
    client_a = stack.enter_context(
        make_test_client(settings, role="analyst", user_id=UA)
    )
    client_b = stack.enter_context(
        make_test_client(settings, role="analyst", user_id=UB)
    )
    client_admin = stack.enter_context(make_test_client(settings, role="admin"))
    client_viewer = stack.enter_context(make_test_client(settings, role="viewer"))
    _seed_all(settings.workspace_root / "data" / "metadata.db")
    return stack, client_a, client_b, client_admin, client_viewer, settings


# --------------------------------------------------------------------------
# TC-116-01：列表过滤矩阵
# --------------------------------------------------------------------------


def test_api_dataset_list_matrix(tmp_path: Path) -> None:
    stack, ca, cb, cadmin, cviewer, _ = _clients(tmp_path)
    with stack:
        ids_a = {
            d["dataset_id"] for d in ca.get("/api/v1/datasets").json()["datasets"]
        }
        assert ids_a == {"ds-priv", "ds-team", "ds-null"}
        ids_b = {d["dataset_id"] for d in cb.get("/api/v1/datasets").json()["datasets"]}
        assert ids_b == {"ds-team"}  # NULL 视同 private 不可见
        ids_admin = {
            d["dataset_id"] for d in cadmin.get("/api/v1/datasets").json()["datasets"]
        }
        assert ids_admin == {"ds-priv", "ds-team", "ds-null"}
        ids_viewer = {
            d["dataset_id"] for d in cviewer.get("/api/v1/datasets").json()["datasets"]
        }
        assert ids_viewer == {"ds-team"}


# --------------------------------------------------------------------------
# TC-116-02：单点直访统一 404（防存在性探测）
# --------------------------------------------------------------------------


def test_run_detail_full_question_only_for_session_owner_or_admin(tmp_path: Path) -> None:
    stack, ca, cb, cadmin, cviewer, settings = _clients(tmp_path)
    long_question = "团队会话的完整原问题：" + "问" * 150
    with stack:
        db = settings.workspace_root / "data" / "metadata.db"
        conn = sqlite3.connect(db)
        try:
            conn.execute(
                "UPDATE conversation_turns SET user_question=? WHERE id='turn-team'",
                (long_question,),
            )
            conn.commit()
        finally:
            conn.close()

        owner = ca.get("/api/v1/runs/run-team")
        admin = cadmin.get("/api/v1/runs/run-team")
        assert owner.status_code == 200
        assert owner.json()["question"] == long_question
        assert admin.status_code == 200
        assert admin.json()["question"] == long_question

        for other in (cb, cviewer):
            response = other.get("/api/v1/runs/run-team")
            assert response.status_code == 200
            assert "question" not in response.json()

        assert cb.get("/api/v1/runs/run-priv").status_code == 404


def test_run_list_question_and_keyword_respect_session_ownership(
    tmp_path: Path,
) -> None:
    stack, ca, cb, cadmin, _, settings = _clients(tmp_path)
    secret = "SECRET-UI10-LIST 不应被共享用户搜索"
    with stack:
        db = settings.workspace_root / "data" / "metadata.db"
        conn = sqlite3.connect(db)
        try:
            conn.execute(
                "UPDATE conversation_turns SET user_question=? WHERE id='turn-team'",
                (secret,),
            )
            conn.commit()
        finally:
            conn.close()

        shared = cb.get("/api/v1/runs?limit=200")
        assert shared.status_code == 200
        shared_team = next(
            item for item in shared.json()["items"] if item["run_id"] == "run-team"
        )
        assert shared_team["question"] is None
        assert shared_team["state"] == "SUCCEEDED"

        shared_search = cb.get("/api/v1/runs", params={"keyword": secret[:12]})
        assert shared_search.status_code == 200
        assert shared_search.json()["total"] == 0

        for privileged in (ca, cadmin):
            visible = privileged.get("/api/v1/runs?limit=200")
            assert visible.status_code == 200
            team = next(
                item
                for item in visible.json()["items"]
                if item["run_id"] == "run-team"
            )
            assert secret in team["question"]
            searched = privileged.get(
                "/api/v1/runs", params={"keyword": secret[:12]}
            )
            assert searched.status_code == 200
            assert searched.json()["total"] >= 1


def test_markdown_export_and_download_redact_other_users_question(
    tmp_path: Path,
) -> None:
    stack, ca, cb, cadmin, _, settings = _clients(tmp_path)
    secret = "SECRET-UI10-A1 团队私有提问"
    with stack:
        db = settings.workspace_root / "data" / "metadata.db"
        conn = sqlite3.connect(db)
        try:
            conn.execute(
                "UPDATE conversation_turns SET user_question=? WHERE id='turn-team'",
                (secret,),
            )
            legacy_rel = "exports/run-team/legacy-evidence.md"
            legacy_path = settings.workspace_root / legacy_rel
            legacy_path.parent.mkdir(parents=True, exist_ok=True)
            legacy_path.write_text(
                "# DataPilot 分析结果口径与证据\n- 用户问题：" + secret + "\n",
                encoding="utf-8",
            )
            conn.execute(
                "INSERT INTO result_artifacts (id, run_id, kind, relative_path,"
                " schema_json, created_at) VALUES ('art-md-legacy-team', 'run-team',"
                " 'markdown', ?, NULL, ?)",
                (legacy_rel, TS),
            )
            conn.commit()
        finally:
            conn.close()

        # 旧文件即使已经含原问题，共享用户下载时也必须被服务端脱敏。
        for other in (cb,):
            denied_legacy = other.get("/api/v1/artifacts/art-md-legacy-team")
            assert denied_legacy.status_code == 200
            assert secret not in denied_legacy.text
            assert "无权查看他人提问" in denied_legacy.text

        # owner/admin 仍可取得旧文件完整问题；随后共享用户重新导出会按既有
        # “同 run 同 kind 覆盖”规则删除该旧 artifact，因此先验证旧 ID。
        for privileged in (ca, cadmin):
            legacy_response = privileged.get("/api/v1/artifacts/art-md-legacy-team")
            assert legacy_response.status_code == 200
            assert secret in legacy_response.text

        # 共享用户触发的新导出不能把他人原问题持久化到 Markdown。
        created = cb.post("/api/v1/runs/run-team/exports")
        assert created.status_code == 200, created.text
        markdown_id = created.json()["markdown_artifact_id"]
        assert markdown_id
        generated_path = settings.workspace_root / "exports/run-team/evidence.md"
        assert secret not in generated_path.read_text(encoding="utf-8")

        shared_download = cb.get(f"/api/v1/artifacts/{markdown_id}")
        assert shared_download.status_code == 200
        assert secret not in shared_download.text
        assert "无权查看他人提问" in shared_download.text

        # 共享用户覆盖生成的文件本身不含问题；owner/admin 下载该脱敏产物时
        # 从当前 turn 动态恢复完整问题，不需要再执行一次导出。
        for privileged in (ca, cadmin):
            response = privileged.get(f"/api/v1/artifacts/{markdown_id}")
            assert response.status_code == 200
            assert secret in response.text


def test_api_dataset_direct_access_404(tmp_path: Path) -> None:
    stack, ca, cb, *_ = _clients(tmp_path)
    with stack:
        for ds in ("ds-priv", "ds-null"):
            resp = cb.get(f"/api/v1/datasets/{ds}")
            assert resp.status_code == 404
            assert resp.json()["error"]["code"] == "DATASET_NOT_FOUND"
        assert cb.get("/api/v1/datasets/ds-team").status_code == 200
        assert ca.get("/api/v1/datasets/ds-priv").status_code == 200


# --------------------------------------------------------------------------
# TC-116-03：可见 ≠ 可改（BR-124）
# --------------------------------------------------------------------------


def test_visible_not_writable_403(tmp_path: Path) -> None:
    stack, ca, cb, *_ = _clients(tmp_path)
    with stack:
        # 他者对 team 数据集：删除 / 改指标 / 建指标 → 403
        resp = cb.delete("/api/v1/datasets/ds-team")
        assert resp.status_code == 403
        assert resp.json()["error"]["code"] == "PERMISSION_DENIED"
        assert cb.put("/api/v1/metrics/met-team", json={}).status_code == 403
        assert (
            cb.post("/api/v1/datasets/ds-team/metrics", json={}).status_code == 403
        )
        # owner 可改（写通路放行；用指标删除验证，避免破坏铺底数据集）
        resp_a = ca.delete("/api/v1/metrics/met-team")
        assert resp_a.status_code == 204


# --------------------------------------------------------------------------
# TC-116-04：run 单点可见性跟随数据集
# --------------------------------------------------------------------------


def test_run_single_points_follow_dataset_visibility(tmp_path: Path) -> None:
    stack, ca, cb, *_ = _clients(tmp_path)
    with stack:
        for path in (
            "/api/v1/runs/run-priv",
            "/api/v1/runs/run-priv/result",
            "/api/v1/runs/run-priv/evidence",
            "/api/v1/runs/run-priv/chart",
        ):
            resp = cb.get(path)
            assert resp.status_code == 404, path
        # 可见数据集的 run：详情/证据/结果可达（FR-072 GWT"看结果"）
        assert cb.get("/api/v1/runs/run-team").status_code == 200
        assert cb.get("/api/v1/runs/run-team/evidence").status_code == 200
        assert cb.get("/api/v1/runs/run-team/result").status_code == 200
        assert ca.get("/api/v1/runs/run-priv").status_code == 200


# --------------------------------------------------------------------------
# TC-116-05：报告/导出可见性跟随数据集（FR-072 GWT 三）
# --------------------------------------------------------------------------


def test_report_single_points_follow_dataset_visibility(tmp_path: Path) -> None:
    stack, ca, cb, *_, settings = _clients(tmp_path)
    with stack:
        assert cb.get("/api/v1/reports/rep-priv").status_code == 404
        assert (
            cb.get("/api/v1/reports/rep-priv/artifacts/artdoc-priv/download").status_code
            == 404
        )
        assert cb.get("/api/v1/reports/rep-team").status_code == 200
        # 可见报告的产物下载可达（真实文件落盘）
        doc = settings.workspace_root / "exports" / "team" / "doc.md"
        doc.parent.mkdir(parents=True, exist_ok=True)
        doc.write_text("# 报告\n", encoding="utf-8")
        resp = cb.get("/api/v1/reports/rep-team/artifacts/artdoc-team/download")
        assert resp.status_code == 200
        assert "报告" in resp.text


# --------------------------------------------------------------------------
# TC-116-07：指标单点（读跟随可见、写仅 owner/管理员）
# --------------------------------------------------------------------------


def test_metric_single_points(tmp_path: Path) -> None:
    stack, ca, cb, *_ = _clients(tmp_path)
    with stack:
        assert cb.get("/api/v1/metrics/met-priv").status_code == 404
        assert cb.put("/api/v1/metrics/met-priv", json={}).status_code == 404
        assert cb.delete("/api/v1/metrics/met-priv").status_code == 404
        assert cb.get("/api/v1/metrics/met-team").status_code == 200
        assert cb.delete("/api/v1/metrics/met-team").status_code == 403
        # owner 可删（写通路放行）
        assert ca.delete("/api/v1/metrics/met-team").status_code == 204


# --------------------------------------------------------------------------
# TC-116-08：会话归属（FR-072 GWT"可提问"）
# --------------------------------------------------------------------------


def test_session_single_points(tmp_path: Path) -> None:
    stack, ca, cb, *_ = _clients(tmp_path)
    with stack:
        assert cb.get("/api/v1/sessions/ses-priv").status_code == 404
        assert cb.get("/api/v1/sessions/ses-priv/turns").status_code == 404
        resp = cb.post(
            "/api/v1/sessions/ses-priv/turns",
            json={"question": "问题", "client_turn_id": "c1"},
        )
        assert resp.status_code == 404
        # REM-05：共享数据集只代表数据可见，不代表他人会话可见。
        assert cb.get("/api/v1/sessions/ses-team/turns").status_code == 404
        assert ca.get("/api/v1/sessions/ses-priv").status_code == 200
        assert ca.get("/api/v1/sessions/ses-team/turns").status_code == 200


# --------------------------------------------------------------------------
# TC-116-09：会话绑定/scope 引用不可见数据集拒绝
# --------------------------------------------------------------------------


def test_session_binding_and_scope_visibility(tmp_path: Path) -> None:
    stack, ca, cb, *_ = _clients(tmp_path)
    with stack:
        # 他者私有数据集：创建会话 / 切换 → 404
        resp = cb.post("/api/v1/sessions", json={"dataset_id": "ds-priv"})
        assert resp.status_code == 404
        resp = cb.post(
            "/api/v1/sessions/ses-team/switch", json={"dataset_id": "ds-priv"}
        )
        assert resp.status_code == 404
        # scope 引用不可见的 joined 数据集 → 404
        resp = cb.put(
            "/api/v1/sessions/ses-team/scope",
            json={
                "primary_dataset_id": "ds-team",
                "joined": [{"dataset_id": "ds-priv", "relation_id": "r1"}],
            },
        )
        assert resp.status_code == 404
        # 可见数据集创建会话放行
        assert ca.post("/api/v1/sessions", json={"dataset_id": "ds-priv"}).status_code == 201


# --------------------------------------------------------------------------
# TC-116-10：run / report 列表穿透（API 面）
# --------------------------------------------------------------------------


def test_runs_reports_lists_filtered(tmp_path: Path) -> None:
    stack, ca, cb, *_ = _clients(tmp_path)
    with stack:
        runs_b = cb.get("/api/v1/runs").json()
        assert [r["run_id"] for r in runs_b["items"]] == ["run-team"]
        assert runs_b["total"] == 1
        reports_b = cb.get("/api/v1/reports").json()
        assert [r["report_id"] for r in reports_b["items"]] == ["rep-team"]
        runs_a = ca.get("/api/v1/runs").json()
        assert runs_a["total"] == 2


# --------------------------------------------------------------------------
# TC-116-11：新建数据集默认归属（真实上传链路，owner=创建者、默认私有）
# --------------------------------------------------------------------------


def test_new_dataset_default_owner_private(tmp_path: Path) -> None:
    stack, ca, cb, *_, settings = _clients(tmp_path)
    with stack:
        resp = cb.post(
            "/api/v1/uploads",
            files={"file": ("b.csv", b"c1,c2\n1,2\n", "text/csv")},
        )
        assert resp.status_code == 201, resp.text
        upload_id = resp.json()["upload_id"]
        resp = cb.post(f"/api/v1/uploads/{upload_id}/confirm", json={"name": "B 的数据"})
        assert resp.status_code == 201, resp.text
        dataset_id = resp.json()["dataset_id"]

        conn = sqlite3.connect(settings.workspace_root / "data" / "metadata.db")
        conn.row_factory = sqlite3.Row
        try:
            row = conn.execute(
                "SELECT owner_user_id, visibility FROM datasets WHERE id = ?",
                (dataset_id,),
            ).fetchone()
        finally:
            conn.close()
        assert row["owner_user_id"] == UB
        assert row["visibility"] == "private"
        # 创建者可见、他者（含 A）列表与直访均不可见
        assert dataset_id in {
            d["dataset_id"] for d in cb.get("/api/v1/datasets").json()["datasets"]
        }
        assert dataset_id not in {
            d["dataset_id"] for d in ca.get("/api/v1/datasets").json()["datasets"]
        }
        assert ca.get(f"/api/v1/datasets/{dataset_id}").status_code == 404


# --------------------------------------------------------------------------
# TC-116-13：归属判定异常 fail-closed（不放行不泄露）
# --------------------------------------------------------------------------


def test_fail_closed_on_guard_error(tmp_path: Path, monkeypatch) -> None:
    stack, ca, cb, *_ = _clients(tmp_path)
    with stack:
        def _boom(self, actor, dataset_id):
            raise RuntimeError("注入的判定故障")

        monkeypatch.setattr(OwnershipGuard, "check_visible", _boom)
        resp = cb.get("/api/v1/datasets/ds-team")
        assert resp.status_code == 403
        assert resp.json()["error"]["code"] == "PERMISSION_DENIED"


# --------------------------------------------------------------------------
# TC-116-16：范围排除回归（项目级工具路由不被归属过滤误伤）
# --------------------------------------------------------------------------


def test_global_routes_not_filtered(tmp_path: Path) -> None:
    stack, ca, cb, cadmin, *_ = _clients(tmp_path)
    with stack:
        # 全局工具路由不按数据集归属过滤（范围排除，防误伤）
        assert cb.get("/api/v1/metric-templates").status_code == 200
        # 评估看板是管理员工具（RBAC 门槛），过门槛后不因归属过滤消失
        assert cb.get("/api/v1/evaluations/dashboard").status_code == 403
        assert cadmin.get("/api/v1/evaluations/dashboard").status_code == 200
