"""DP-060 API 集成测试：FR-025 推荐问题端点（接口契约 + BR-049 点击等价链路）。

SpecDD 规格：specs/19-increment-prd-fr025-suggested-questions.md §4.2 / DP-060。
契约用例直接落库种子 + TestClient；BR-049 用例走真实上传 + FakeGateway，
零真实模型调用。TDD：先红后绿（本文件先于实现创建）。
"""

from __future__ import annotations

from tests.conftest import make_test_client

from pathlib import Path

from fastapi.testclient import TestClient

from datapilot.app import create_app
from datapilot.config import Settings
from datapilot.infrastructure.db.connection import connect_metadata, transaction
from tests.integration.test_analysis_run import (
    FakeGateway,
    _analysis_result,
    _create_session,
    _submit_turn,
    _upload_and_confirm,
)

NOW = "2026-12-09T12:00:00+00:00"


def _app(tmp_path: Path) -> TestClient:
    return make_test_client(Settings(workspace_root=tmp_path))


def _seed(client: TestClient) -> None:
    """固定种子：ds-metric（有指标）/ ds-num（无指标有数值字段）/ ds-bare（仅文本）。"""
    with connect_metadata(client.app.state.metadata_db_path) as conn:
        with transaction(conn):
            for ds_id, name in [
                ("ds-metric", "销售"),
                ("ds-num", "无指标"),
                ("ds-bare", "仅文本"),
            ]:
                conn.execute(
                    "INSERT INTO source_files (id, original_name,"
                    " stored_relative_path, size_bytes, mime_type, sha256,"
                    " created_at) VALUES (?, ?, ?, 8, 'text/csv', ?, ?)",
                    (f"src-{ds_id}", f"{name}.csv",
                     f"data/uploads/{ds_id}/{name}.csv", "c" * 64, NOW),
                )
                conn.execute(
                    "INSERT INTO datasets (id, source_file_id, name, kind,"
                    " status, internal_table_name, created_at, updated_at)"
                    " VALUES (?, ?, ?, 'business', 'ready', ?, ?, ?)",
                    (ds_id, f"src-{ds_id}", name,
                     f"ds_{'x' * 30}{ds_id[-1]}", NOW, NOW),
                )
            fields = [
                ("f-m-dim", "ds-metric", 0, "text", "渠道"),
                ("f-m-date", "ds-metric", 1, "date", "交易日期"),
                ("f-m-num", "ds-metric", 2, "number", "订单金额"),
                ("f-n-num", "ds-num", 0, "number", "订单金额"),
                ("f-b-text", "ds-bare", 0, "text", "渠道"),
            ]
            for field_id, ds_id, ordinal, ftype, label in fields:
                conn.execute(
                    "INSERT INTO dataset_fields (id, dataset_id, ordinal,"
                    " source_name, internal_name, inferred_type, effective_type)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (field_id, ds_id, ordinal, label, f"c_{ordinal}",
                     ftype, ftype),
                )
            conn.execute(
                "INSERT INTO metrics (id, dataset_id, name, definition_json,"
                " aggregation, status, created_at, updated_at)"
                " VALUES ('m-1', 'ds-metric', '销售额', '{}', 'sum', 'active',"
                " ?, ?)",
                (NOW, NOW),
            )


def _get(client: TestClient, dataset_id: str):
    return client.get(f"/api/v1/datasets/{dataset_id}/suggested-questions")


# ---------------------------------------------------------------------------
# TC-060-01 200 结构契约 + 有指标时按模板产出（§4.2）
# ---------------------------------------------------------------------------


class TestContract:
    def test_shape_with_metric(self, tmp_path: Path) -> None:
        with _app(tmp_path) as client:
            _seed(client)
            resp = _get(client, "ds-metric")
            assert resp.status_code == 200, resp.text
            body = resp.json()
            assert body["dataset_id"] == "ds-metric"
            items = body["items"]
            assert [i["id"] for i in items] == ["sug-1", "sug-2", "sug-3", "sug-4"]
            assert [i["text"] for i in items] == [
                "按月查看销售额的变化趋势",
                "各渠道的销售额合计",
                "销售额最高的5个渠道",
                "销售额合计是多少",
            ]
            assert all(set(i.keys()) == {"id", "text"} for i in items)

    def test_number_field_fallback_without_metric(self, tmp_path: Path) -> None:
        with _app(tmp_path) as client:
            _seed(client)
            items = _get(client, "ds-num").json()["items"]
            assert [i["text"] for i in items] == ["订单金额合计是多少"]

    def test_empty_items_when_no_material(self, tmp_path: Path) -> None:
        with _app(tmp_path) as client:
            _seed(client)
            resp = _get(client, "ds-bare")
            assert resp.status_code == 200
            assert resp.json()["items"] == []

    def test_404_matches_get_dataset(self, tmp_path: Path) -> None:
        with _app(tmp_path) as client:
            got = _get(client, "ds-none")
            ref = client.get("/api/v1/datasets/ds-none")
            assert got.status_code == 404
            got_body, ref_body = got.json(), ref.json()
            # request_id 每次请求不同，剥离后其余错误体应完全一致
            got_body["error"].pop("request_id", None)
            ref_body["error"].pop("request_id", None)
            assert got_body == ref_body


# ---------------------------------------------------------------------------
# TC-060-02 BR-049：点击推荐问题 = 原文走正常链路，不跳过任何环节
# ---------------------------------------------------------------------------


class TestClickEquivalence:
    def test_suggestion_text_runs_through_normal_pipeline(
        self, tmp_path: Path, built_fixtures
    ) -> None:
        fixture_dir, _ = built_fixtures
        with _app(tmp_path) as client:
            dataset_id = _upload_and_confirm(client, fixture_dir)
            items = _get(client, dataset_id).json()["items"]
            assert items, "clean_small 应至少产出 1 条推荐问题"
            question = items[0]["text"]

            gateway = FakeGateway(factory=lambda catalog: _analysis_result(catalog))
            client.app.state.model_gateway = gateway
            session_id = _create_session(client, dataset_id)
            run_id = _submit_turn(
                client, session_id, question, "turn-sug-1"
            ).json()["run_id"]

            run = client.get(f"/api/v1/runs/{run_id}").json()
            assert run["state"] == "SUCCEEDED"
            # 点击即原文提交：模型收到的问题与推荐文本逐字一致（BR-049）
            assert gateway.calls[0][0] == question
