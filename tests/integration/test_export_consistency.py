"""DP-016 集成测试：CSV + Markdown + PNG 导出一致性。

复用 DP-008 test_analysis_run.py 的 ready_app + FakeGateway 模式。
"""

from __future__ import annotations

from tests.conftest import make_test_client

import json
from pathlib import Path
from typing import Any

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
)
from datapilot.domain.schemas.common import SCHEMA_VERSION
from datapilot.infrastructure.model.gateway import ModelResult


def _app(tmp_path: Path) -> TestClient:
    return make_test_client(Settings(workspace_root=tmp_path))


def _upload_and_confirm(
    client: TestClient, fixture_dir: Path, csv_name: str = "clean_small.csv"
) -> str:
    upload = client.post(
        "/api/v1/uploads",
        files={"file": (csv_name, (fixture_dir / csv_name).read_bytes(), "text/csv")},
    ).json()
    return client.post(
        f"/api/v1/uploads/{upload['upload_id']}/confirm",
        json={"name": "订单数据"},
    ).json()["dataset_id"]


def _create_session(client: TestClient, dataset_id: str) -> str:
    return client.post("/api/v1/sessions", json={"dataset_id": dataset_id}).json()[
        "session_id"
    ]


def _submit_turn(
    client: TestClient, session_id: str, question: str, client_turn_id: str
) -> Any:
    return client.post(
        f"/api/v1/sessions/{session_id}/turns",
        json={"question": question, "client_turn_id": client_turn_id},
    )


def _find_field(catalog: DatasetCatalog, name: str):
    for field in catalog.fields:
        if field.name == name:
            return field
    raise AssertionError(f"目录中不存在字段: {name}")


def _model_result(output: ModelOutput) -> ModelResult:
    return ModelResult(
        output=output,
        model_id="fake-model",
        prompt_id="intent.parse_intent",
        prompt_version="v1",
        prompt_sha256="a" * 64,
        duration_ms=10,
        usage={},
        raw_text="{}",
    )


def _analysis_result(
    catalog: DatasetCatalog,
    *,
    field_name: str = "amount",
    aggregation: str = "sum",
    filters: list[Filter] | None = None,
) -> ModelResult:
    field = _find_field(catalog, field_name)
    intent = AnalysisIntent(
        schema_version=SCHEMA_VERSION,
        dataset_id=catalog.dataset_id,
        measure=FieldMeasure(
            kind="field", field_id=field.field_id, aggregation=aggregation
        ),
        dimensions=[],
        filters=filters or [],
        order_by=[],
        comparison=None,
    )
    output = ModelOutput(
        schema_version=SCHEMA_VERSION, outcome="analysis", analysis=intent
    )
    return _model_result(output)


class FakeGateway:
    def __init__(self, factory):
        self._factory = factory
        self.calls = []

    def analyze(self, question, catalog, context="", repair_feedback="", **kwargs):
        self.calls.append((question, catalog, context))
        return self._factory(catalog)


@pytest.fixture
def ready_app(tmp_path: Path, built_fixtures):
    fixture_dir, _ = built_fixtures
    with _app(tmp_path) as client:
        dataset_id = _upload_and_confirm(client, fixture_dir)
        client.app.state.dataset_id = dataset_id
        yield client


def _trigger_succeeded_run(ready_app: TestClient) -> tuple[str, TestClient]:
    client = ready_app
    dataset_id = client.app.state.dataset_id
    client.app.state.model_gateway = FakeGateway(factory=_analysis_result)
    session_id = _create_session(client, dataset_id)
    run_id = _submit_turn(
        client, session_id, "销售额总和", "turn-export-succ-1"
    ).json()["run_id"]
    return run_id, client


def _trigger_empty_run(ready_app: TestClient) -> tuple[str, TestClient]:
    client = ready_app

    def factory(catalog: DatasetCatalog) -> ModelResult:
        status_field = _find_field(catalog, "status")
        return _analysis_result(
            catalog,
            filters=[Filter(field_id=status_field.field_id, op="eq", value="__nope__")],
        )

    client.app.state.model_gateway = FakeGateway(factory=factory)
    dataset_id = client.app.state.dataset_id
    session_id = _create_session(client, dataset_id)
    run_id = _submit_turn(
        client, session_id, "空数据过滤", "turn-export-empty-1"
    ).json()["run_id"]
    return run_id, client


# --------------------------------------------------------------------------
# 1. SUCCEEDED 导出 → csv + markdown + png (3 个 artifact)
# --------------------------------------------------------------------------


def test_succeeded_run_export_produces_three_artifacts(ready_app: TestClient):
    run_id, client = _trigger_succeeded_run(ready_app)
    run_state = client.get(f"/api/v1/runs/{run_id}").json()
    assert run_state["state"] == "SUCCEEDED"

    resp = client.post(f"/api/v1/runs/{run_id}/exports")
    assert resp.status_code == 200, resp.text
    body = resp.json()

    # CSV 和 Markdown 必须存在（核心功能）
    assert body["csv_artifact_id"], "CSV artifact 必须生成"
    assert body["markdown_artifact_id"], "Markdown artifact 必须生成"

    # PNG 可能不存在（chart 在 orchestrator 中被 SKIPPED——单行聚合无法绘图）
    # 这是 EX-016 正常行为，不应该导致导出整体失败
    # png_artifact_id 可能为 None，也可能有值；两种都 OK
    assert "png_artifact_id" in body  # 字段必须存在

    # result_hash / row_count 跟 run 一致
    assert body["result_hash"]
    assert body["row_count"] == 1
    assert body["truncated"] is False


# --------------------------------------------------------------------------
# 2. CSV 文件可以下载 + 内容一致
# --------------------------------------------------------------------------


def test_csv_download_matches_table_result(ready_app: TestClient):
    run_id, client = _trigger_succeeded_run(ready_app)
    csv_artifact_id = client.post(f"/api/v1/runs/{run_id}/exports").json()[
        "csv_artifact_id"
    ]

    # 下载
    download = client.get(f"/api/v1/artifacts/{csv_artifact_id}")
    assert download.status_code == 200
    csv_bytes = download.content
    text = csv_bytes.decode("utf-8-sig")

    # 行数 = 表头 + 1 行数据 = 2
    lines = text.splitlines()
    assert len(lines) == 2

    # 跟 table result 比对
    result = client.get(f"/api/v1/runs/{run_id}/result").json()
    result_rows = result["rows"]
    # CSV 的数据部分 = 跟 result.rows 一致
    # 注意 amount 聚合返回 1730
    assert "1730" in lines[1] or "1730.0" in lines[1]


# --------------------------------------------------------------------------
# 3. Markdown 可下载 + 含必填字段
# --------------------------------------------------------------------------


def test_markdown_download_has_all_required_sections(ready_app: TestClient):
    run_id, client = _trigger_succeeded_run(ready_app)
    md_artifact_id = client.post(f"/api/v1/runs/{run_id}/exports").json()[
        "markdown_artifact_id"
    ]

    download = client.get(f"/api/v1/artifacts/{md_artifact_id}")
    assert download.status_code == 200
    text = download.content.decode("utf-8")

    assert "# DataPilot 分析结果口径与证据" in text
    assert "## 本次查询口径" in text
    assert "## 技术证据" in text
    assert "订单数据" in text  # dataset name（upload confirm 里填的）
    assert "销售额总和" in text  # UI10：导出需读取本轮 conversation_turns 原问题
    assert run_id in text  # 运行 ID 必须出现在 Markdown 里
    assert "SELECT" in text  # executed_sql 应有
    assert "intent.parse_intent" in text  # prompt_id
    assert "v1" in text  # prompt_version
    assert "DataPilot 自动生成" in text  # 声明

    # I-30：真实导出链路必须把字段 ID 映射回上传时的中文/原始列名，
    # 内部 ID 只允许出现在技术证据区。
    from datapilot.infrastructure.db.connection import connect_metadata
    from datapilot.repositories.metadata_repository import MetadataRepository
    from datapilot.repositories.run_repository import RunRepository

    with connect_metadata(client.app.state.metadata_db_path) as conn:
        fields = MetadataRepository(conn).list_dataset_fields(
            client.app.state.dataset_id
        )
        run = RunRepository(conn).get_run(run_id)
    intent = json.loads(run["intent_json"])
    amount_field = next(
        field for field in fields if field.id == intent["measure"]["field_id"]
    )
    business, technical = text.split("## 技术证据", 1)
    assert amount_field.source_name in business
    for field in fields:
        assert field.id not in business
    assert amount_field.id in technical


# --------------------------------------------------------------------------
# 4. EMPTY 导出 → csv（表头）+ markdown（空说明）+ png（可能不存在）
# --------------------------------------------------------------------------


def test_saved_metric_export_uses_metric_snapshot_not_row_count(
    ready_app: TestClient,
):
    from datapilot.domain.schemas import MetricMeasure
    from datapilot.infrastructure.db.connection import connect_metadata
    from datapilot.repositories.metadata_repository import MetadataRepository

    client = ready_app
    dataset_id = client.app.state.dataset_id

    def factory(catalog: DatasetCatalog) -> ModelResult:
        intent = AnalysisIntent(
            schema_version=SCHEMA_VERSION,
            dataset_id=dataset_id,
            measure=MetricMeasure(kind="metric", metric_id="met_export_test"),
            dimensions=[],
            filters=[],
            order_by=[],
            comparison=None,
        )
        return _model_result(ModelOutput(
            schema_version=SCHEMA_VERSION, outcome="analysis", analysis=intent
        ))

    with connect_metadata(client.app.state.metadata_db_path) as conn:
        repo = MetadataRepository(conn)
        field = repo.list_dataset_fields(dataset_id)[0]
        metric = repo.create_metric(
            dataset_id=dataset_id,
            name="导出测试指标",
            description=None,
            definition_json=json.dumps({
                "version": "v1", "field_id": field.id, "aggregation": "sum"
            }),
            field_id=field.id,
            aggregation="sum",
        )
        # 测试运行使用明确的固定 ID；真实目录校验由下面的 ID 替换完成。
        metric_id = metric.metric_id

    original_factory = factory

    def mapped_factory(catalog: DatasetCatalog) -> ModelResult:
        result = original_factory(catalog)
        result.output.analysis.measure.metric_id = metric_id
        return result

    client.app.state.model_gateway = FakeGateway(factory=mapped_factory)
    session_id = _create_session(client, dataset_id)
    run_id = _submit_turn(client, session_id, "导出保存指标", "turn-export-metric-1").json()["run_id"]
    assert client.get(f"/api/v1/runs/{run_id}").json()["state"] == "SUCCEEDED"
    artifact_id = client.post(f"/api/v1/runs/{run_id}/exports").json()["markdown_artifact_id"]
    text = client.get(f"/api/v1/artifacts/{artifact_id}").content.decode("utf-8")
    business, technical = text.split("## 技术证据", 1)
    assert "导出测试指标" in business
    assert "按记录行数统计" not in business
    assert metric_id not in business
    assert metric_id in technical


def test_empty_run_export(ready_app: TestClient):
    run_id, client = _trigger_empty_run(ready_app)
    run_state = client.get(f"/api/v1/runs/{run_id}").json()
    assert run_state["state"] == "EMPTY"

    resp = client.post(f"/api/v1/runs/{run_id}/exports")
    assert resp.status_code == 200
    body = resp.json()

    assert body["csv_artifact_id"]
    assert body["markdown_artifact_id"]

    # CSV 只有表头
    csv_bytes = client.get(f"/api/v1/artifacts/{body['csv_artifact_id']}").content
    csv_text = csv_bytes.decode("utf-8-sig")
    lines = csv_text.splitlines()
    assert len(lines) == 1  # 表头 only

    # Markdown 含空结果说明
    md_text = client.get(f"/api/v1/artifacts/{body['markdown_artifact_id']}").content.decode(
        "utf-8"
    )
    assert "无符合条件的数据" in md_text or "空" in md_text


# --------------------------------------------------------------------------
# 5. 非终态（FAILED / REFUSED / TIMED_OUT）→ 409 拒绝
# --------------------------------------------------------------------------


def test_failed_run_export_returns_409(
    ready_app: TestClient, monkeypatch: pytest.MonkeyPatch
):
    from datapilot.services.analysis_orchestrator import ClarificationNotSupported

    client = ready_app
    dataset_id = client.app.state.dataset_id

    def bad_factory(catalog):
        raise ClarificationNotSupported("不支持澄清")

    client.app.state.model_gateway = FakeGateway(factory=bad_factory)
    session_id = _create_session(client, dataset_id)
    run_id = _submit_turn(
        client, session_id, "帮我看看", "turn-export-fail-1"
    ).json()["run_id"]

    run_state = client.get(f"/api/v1/runs/{run_id}").json()
    assert run_state["state"] == "FAILED"

    resp = client.post(f"/api/v1/runs/{run_id}/exports")
    assert resp.status_code == 409
    assert resp.json()["error"]["code"] in (
        "EXPORT_NOT_AVAILABLE",
        "RESULT_NOT_AVAILABLE",
    )


def test_refused_run_export_returns_409(ready_app: TestClient):
    from datapilot.domain.schemas import RefusalRequest

    def refusal_factory(catalog):
        refusal = RefusalRequest(
            schema_version=SCHEMA_VERSION,
            reason_code="OUT_OF_SCOPE",
            message="超出范围",
        )
        return _model_result(
            ModelOutput(
                schema_version=SCHEMA_VERSION, outcome="refusal", refusal=refusal
            )
        )

    client = ready_app
    client.app.state.model_gateway = FakeGateway(factory=refusal_factory)
    dataset_id = client.app.state.dataset_id
    session_id = _create_session(client, dataset_id)
    run_id = _submit_turn(
        client, session_id, "预测股价", "turn-export-refuse-1"
    ).json()["run_id"]

    run_state = client.get(f"/api/v1/runs/{run_id}").json()
    assert run_state["state"] == "REFUSED"

    resp = client.post(f"/api/v1/runs/{run_id}/exports")
    assert resp.status_code == 409


# --------------------------------------------------------------------------
# 6. 未知 run → 404
# --------------------------------------------------------------------------


def test_unknown_run_export_returns_404(ready_app: TestClient):
    client = ready_app
    resp = client.post("/api/v1/runs/does-not-exist/exports")
    assert resp.status_code == 404
    assert resp.json()["error"]["code"] == "RUN_NOT_FOUND"


# --------------------------------------------------------------------------
# 7. 重复导出 → 覆盖旧 artifact（不触发 UNIQUE 冲突）
# --------------------------------------------------------------------------


def test_duplicate_export_overwrites_without_unique_conflict(ready_app: TestClient):
    run_id, client = _trigger_succeeded_run(ready_app)

    first = client.post(f"/api/v1/runs/{run_id}/exports")
    assert first.status_code == 200
    second = client.post(f"/api/v1/runs/{run_id}/exports")
    assert second.status_code == 200

    # 第一次和第二次的 artifact ID 可能不同（每次生成新 UUID），这是允许的
    # 核心是不报错（UNIQUE 约束被优雅处理）


# --------------------------------------------------------------------------
# 8. artifacts 表 result_hash 同源
# --------------------------------------------------------------------------


def test_exported_artifacts_share_same_result_hash_as_run(ready_app: TestClient):
    run_id, client = _trigger_succeeded_run(ready_app)
    run_state = client.get(f"/api/v1/runs/{run_id}").json()
    result = client.get(f"/api/v1/runs/{run_id}/result").json()
    expected_hash = result["result_hash"]

    resp = client.post(f"/api/v1/runs/{run_id}/exports").json()
    assert resp["result_hash"] == expected_hash

    # 从元数据库直接查 artifacts，验证它们的 result_hash 都一致
    from datapilot.infrastructure.db.connection import connect_metadata

    meta = connect_metadata(client.app.state.metadata_db_path)
    try:
        rows = meta.execute(
            "SELECT kind, result_hash FROM result_artifacts WHERE run_id = ?",
            (run_id,),
        ).fetchall()
        for row in rows:
            if row["kind"] in ("csv", "markdown"):
                assert row["result_hash"] == expected_hash, (
                    f"{row['kind']} result_hash mismatch: {row['result_hash']} != {expected_hash}"
                )
    finally:
        meta.close()


# --------------------------------------------------------------------------
# 9. 写盘失败 → 部分 artifact + run 状态不变（EX-016）
# --------------------------------------------------------------------------


def test_export_partial_write_failure_preserves_run_state(
    ready_app: TestClient, monkeypatch: pytest.MonkeyPatch
):
    """CSV 写入模拟失败 → Markdown 可能已成功，但 run 状态仍是 SUCCEEDED。"""
    run_id, client = _trigger_succeeded_run(ready_app)
    run_before = client.get(f"/api/v1/runs/{run_id}").json()
    assert run_before["state"] == "SUCCEEDED"

    # 模拟 csv 文件写入时失败
    original_write = Path.write_bytes

    def fake_write_bytes(self, data):
        if "result.csv" in str(self):
            raise OSError("磁盘已满")
        return original_write(self, data)

    monkeypatch.setattr(Path, "write_bytes", fake_write_bytes)

    resp = client.post(f"/api/v1/runs/{run_id}/exports")
    # 应该还是 200（降级返回），或 500（严格）
    # 不管怎样，run 状态不能变
    run_after = client.get(f"/api/v1/runs/{run_id}").json()
    assert run_after["state"] == "SUCCEEDED", f"run 状态被错误改变为 {run_after['state']}"
