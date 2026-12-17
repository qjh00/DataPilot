"""DP-057 联合查询端到端集成测试（TDD 先红后绿，FakeGateway 零 API）。

SpecDD 规格：specs/18-v1.2-specdd.md DP-057 节（TC-057-01～08 集成部分）。
假模型输出携带 dataset_refs/relation_refs，走真实编排链：
范围校验 → 关联解析 → JOIN 编译 → AST 白名单 → 只读执行 → 反译。
fan-out 种子：订单 o1↔明细 i1,i2 / o2↔i3 / o3↔无明细（LEFT JOIN 4 行、主表去重计数 3）。
"""
from __future__ import annotations

from tests.conftest import make_test_client

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from datapilot.app import create_app
from datapilot.config import Settings
from datapilot.domain.catalog import DatasetCatalog
from datapilot.domain.schemas import (
    AnalysisIntent,
    FieldMeasure,
    Filter,
    ModelOutput,
    RowsMeasure,
)
from datapilot.domain.schemas.common import SCHEMA_VERSION
from datapilot.infrastructure.db.connection import connect_metadata
from datapilot.infrastructure.model.gateway import ModelResult

NOW = "2026-12-09T12:00:00+00:00"
DS_A, DS_B, DS_C = "ds-a", "ds-b", "ds-c"
T_A, T_B, T_C = "ds_" + "a" * 32, "ds_" + "b" * 32, "ds_" + "c" * 32


def _app(tmp_path: Path) -> TestClient:
    return make_test_client(Settings(workspace_root=tmp_path))


def _seed(client: TestClient) -> None:
    """固定种子：ds-a 订单（key/amount/date）+ ds-b 明细（key/price）+ ds-c 广告（key）。
    字段 internal_name 分别 c_0/c_1/c_2；analytics 表名与 datasets.internal_table_name 一致。"""
    with connect_metadata(client.app.state.metadata_db_path) as conn:
        from datapilot.infrastructure.db.connection import transaction

        with transaction(conn):
            for ds_id, name, table in [
                (DS_A, "订单", T_A),
                (DS_B, "明细", T_B),
                (DS_C, "广告", T_C),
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
                    (ds_id, f"src-{ds_id}", name, table, NOW, NOW),
                )
            fields = [
                ("f_a_key", DS_A, 0, "订单号", "c_0", "text"),
                ("f_a_amount", DS_A, 1, "实付金额", "c_1", "real"),
                ("f_a_date", DS_A, 2, "交易日期", "c_2", "date"),
                ("f_b_key", DS_B, 0, "订单号", "c_0", "text"),
                ("f_b_price", DS_B, 1, "商品价格", "c_1", "real"),
                ("f_c_key", DS_C, 0, "订单号", "c_0", "text"),
            ]
            for fid, ds_id, ordinal, src, internal, ftype in fields:
                conn.execute(
                    "INSERT INTO dataset_fields (id, dataset_id, ordinal,"
                    " source_name, internal_name, inferred_type, effective_type)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (fid, ds_id, ordinal, src, internal, ftype, ftype),
                )
    # analytics 种子（fan-out）
    import sqlite3

    conn = sqlite3.connect(str(client.app.state.analytics_db_path))
    try:
        conn.execute(f'CREATE TABLE "{T_A}" ("c_0" TEXT, "c_1" REAL, "c_2" TEXT)')
        conn.executemany(
            f'INSERT INTO "{T_A}" VALUES (?, ?, ?)',
            [("k1", 10.0, "2026-01-01"), ("k2", 20.0, "2026-01-02"),
             ("k3", 30.0, "2026-01-03")],
        )
        conn.execute(f'CREATE TABLE "{T_B}" ("c_0" TEXT, "c_1" REAL)')
        conn.executemany(
            f'INSERT INTO "{T_B}" VALUES (?, ?)',
            [("k1", 5.0), ("k1", 6.0), ("k2", 7.0)],
        )
        conn.execute(f'CREATE TABLE "{T_C}" ("c_0" TEXT)')
        conn.execute(f'INSERT INTO "{T_C}" VALUES (?)', ("k1",))
        conn.commit()
    finally:
        conn.close()


class FakeGateway:
    """记录模型输入契约（relations/extra_catalogs），返回指定意图。"""

    def __init__(self, factory):
        self._factory = factory
        self.calls: list[dict] = []

    def analyze(self, question, catalog, context="", repair_feedback="",
                relations="", extra_catalogs=()):
        self.calls.append(
            {
                "question": question,
                "relations": relations,
                "extra_catalogs": tuple(extra_catalogs),
            }
        )
        return self._factory(catalog, relations=relations,
                             extra_catalogs=extra_catalogs)

    def explain(self, *args, **kwargs):
        raise RuntimeError("fake gateway 无解释能力")


def _model_result(intent: AnalysisIntent) -> ModelResult:
    output = ModelOutput(
        schema_version=SCHEMA_VERSION, outcome="analysis", analysis=intent
    )
    return ModelResult(
        output=output,
        model_id="fake-model",
        prompt_id="intent.parse_intent",
        prompt_version="v9",
        prompt_sha256="a" * 64,
        duration_ms=10,
        usage={},
        raw_text="{}",
    )


def _intent(
    *,
    dataset_refs: list[str],
    relation_refs: list[str],
    measure=None,
) -> AnalysisIntent:
    return AnalysisIntent(
        schema_version=SCHEMA_VERSION,
        dataset_id=DS_A,
        measure=measure or RowsMeasure(kind="rows"),
        dimensions=[],
        filters=[],
        order_by=[],
        comparison=None,
        dataset_refs=dataset_refs,
        relation_refs=relation_refs,
    )


@pytest.fixture
def api(tmp_path: Path):
    with _app(tmp_path) as client:
        _seed(client)
        yield client


def _declare_and_scope(client: TestClient) -> str:
    """声明 ds-a.f_a_key ↔ ds-b.f_b_key 并登记会话范围，返回 relation_id。"""
    resp = client.post(
        f"/api/v1/datasets/{DS_A}/relations",
        json={
            "left_field_id": "f_a_key",
            "right_dataset_id": DS_B,
            "right_field_id": "f_b_key",
            "join_type": "LEFT",
        },
    )
    assert resp.status_code == 200
    rel_id = resp.json()["id"]
    sid = client.post("/api/v1/sessions", json={"dataset_id": DS_A}).json()[
        "session_id"
    ]
    put = client.put(
        f"/api/v1/sessions/{sid}/scope",
        json={
            "primary_dataset_id": DS_A,
            "joined": [{"dataset_id": DS_B, "relation_id": rel_id}],
        },
    )
    assert put.status_code == 200
    return sid, rel_id


def _submit(client: TestClient, sid: str, factory, question: str = "联合问题"):
    client.app.state.model_gateway = FakeGateway(factory)
    resp = client.post(
        f"/api/v1/sessions/{sid}/turns",
        json={"question": question, "client_turn_id": f"ct-{id(factory)}"},
    )
    assert resp.status_code == 202
    return resp.json()["run_id"], client.app.state.model_gateway


def _run_row(client: TestClient, run_id: str):
    with connect_metadata(client.app.state.metadata_db_path) as conn:
        return conn.execute(
            "SELECT state, error_code FROM runs WHERE id = ?", (run_id,)
        ).fetchone()


# ---------- TC-057-01/02：联合查询成功路径 + 去重计数 ----------


def test_joint_rows_query_succeeds(api):
    sid, rel_id = _declare_and_scope(api)

    def factory(catalog, relations="", extra_catalogs=()):
        return _model_result(
            _intent(
                dataset_refs=[DS_A, DS_B],
                relation_refs=[rel_id],
                measure=RowsMeasure(kind="rows"),
            )
        )

    run_id, _ = _submit(api, sid, factory)
    row = _run_row(api, run_id)
    assert row["state"] == "SUCCEEDED", row
    result = api.get(f"/api/v1/runs/{run_id}/result").json()
    # 标准 JOIN 行集：o1×2 + o2×1 + o3（LEFT 补空）= 4 行明细
    assert result["row_count"] == 4
    col_names = [c["name"] for c in result["columns"]]
    for expected in ("订单号", "实付金额", "交易日期", "商品价格"):
        assert expected in col_names
    assert not any("c_" in n or "t_a" in n for n in col_names)  # 无 internal 泄漏


def test_joint_count_query_uses_primary_dedup(api):
    sid, rel_id = _declare_and_scope(api)

    def factory(catalog, relations="", extra_catalogs=()):
        return _model_result(
            _intent(
                dataset_refs=[DS_A, DS_B],
                relation_refs=[rel_id],
                measure=FieldMeasure(
                    kind="field", field_id="f_a_amount", aggregation="count"
                ),
            )
        )

    run_id, _ = _submit(api, sid, factory)
    assert _run_row(api, run_id)["state"] == "SUCCEEDED"
    result = api.get(f"/api/v1/runs/{run_id}/result").json()
    assert result["rows"] == [[3]]  # 主表去重口径（3），非 JOIN 行数（4）


# ---------- TC-057-03/04：缺关联 → 引导卡错误码 ----------


def test_dataset_refs_without_relation_refs_guide_card(api):
    sid, _rel = _declare_and_scope(api)

    def factory(catalog, relations="", extra_catalogs=()):
        return _model_result(
            _intent(dataset_refs=[DS_B], relation_refs=[])
        )

    run_id, _ = _submit(api, sid, factory)
    row = _run_row(api, run_id)
    assert row["state"] == "FAILED"
    assert row["error_code"] == "JOIN_NOT_DECLARED"


def test_undeclared_relation_id_guide_card(api):
    sid, _rel = _declare_and_scope(api)

    def factory(catalog, relations="", extra_catalogs=()):
        return _model_result(
            _intent(dataset_refs=[DS_B], relation_refs=["rel-none"])
        )

    run_id, _ = _submit(api, sid, factory)
    row = _run_row(api, run_id)
    assert row["state"] == "FAILED"
    assert row["error_code"] == "JOIN_NOT_DECLARED"


# ---------- TC-057-06：单数据集零回归 ----------


def test_single_dataset_zero_regression(api):
    sid = api.post("/api/v1/sessions", json={"dataset_id": DS_A}).json()[
        "session_id"
    ]

    def factory(catalog, relations="", extra_catalogs=()):
        return _model_result(
            _intent(dataset_refs=[], relation_refs=[])
        )

    run_id, _ = _submit(api, sid, factory)
    assert _run_row(api, run_id)["state"] == "SUCCEEDED"
    with connect_metadata(api.app.state.metadata_db_path) as conn:
        sql = conn.execute(
            "SELECT executed_sql FROM runs WHERE id = ?", (run_id,)
        ).fetchone()["executed_sql"]
    assert "JOIN" not in sql and "COUNT(DISTINCT" not in sql


# ---------- TC-057-07：dataset_refs 含主数据集（v9 契约）----------


def test_dataset_refs_include_primary_accepted(api):
    sid, rel_id = _declare_and_scope(api)

    def factory(catalog, relations="", extra_catalogs=()):
        return _model_result(
            _intent(
                dataset_refs=[DS_A, DS_B],  # v9：「含当前数据集本身」
                relation_refs=[rel_id],
                measure=RowsMeasure(kind="rows"),
            )
        )

    run_id, _ = _submit(api, sid, factory)
    assert _run_row(api, run_id)["state"] == "SUCCEEDED"


# ---------- TC-057-08：模型输入契约 ----------


def test_model_input_contract(api):
    sid, rel_id = _declare_and_scope(api)

    def factory(catalog, relations="", extra_catalogs=()):
        return _model_result(
            _intent(
                dataset_refs=[DS_B],
                relation_refs=[rel_id],
                measure=RowsMeasure(kind="rows"),
            )
        )

    run_id, gw = _submit(api, sid, factory)
    call = gw.calls[0]
    assert rel_id in call["relations"]          # 关联 ID 在清单里
    assert "订单号" in call["relations"]         # 双侧业务字段名
    extra_ids = {c.dataset_id for c in call["extra_catalogs"]}
    assert extra_ids == {DS_B}                   # 关联数据集目录随输入


def test_model_input_contract_single_dataset(api):
    sid = api.post("/api/v1/sessions", json={"dataset_id": DS_A}).json()[
        "session_id"
    ]

    def factory(catalog, relations="", extra_catalogs=()):
        return _model_result(
            _intent(dataset_refs=[], relation_refs=[])
        )

    run_id, gw = _submit(api, sid, factory)
    call = gw.calls[0]
    assert call["relations"] in ("（无）", "")
    assert call["extra_catalogs"] == ()
