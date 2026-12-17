"""DP-074 集成测试：审计导出内核（FR-054）。

TDD 先红后绿：先写时间边界/空范围/脱敏/确定性/结构断言，再实现服务。
夹具（fixture）直接用仓储层写库，started_at / effective_at 显式可控、可复现。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from datapilot.infrastructure.db.connection import connect_metadata
from datapilot.infrastructure.db.migrations import apply_migrations
from datapilot.repositories.metadata_repository import MetadataRepository
from datapilot.repositories.run_repository import RunRepository
from datapilot.services.audit_export_service import (
    AuditEmptyRangeError,
    AuditExportService,
    AuditRangeError,
)


def _seed_env(tmp_path: Path):
    """建库 + 一个 ready 数据集 + 一个指标，返回 (db_path, dataset_id, field_id)。"""
    db_path = tmp_path / "data" / "metadata.db"
    conn = connect_metadata(db_path)
    apply_migrations(conn)
    meta = MetadataRepository(conn)
    sf = meta.create_source_file(
        original_name="t.csv",
        stored_relative_path="sources/t.csv",
        size_bytes=10,
        mime_type="text/csv",
        sha256="0" * 64,
    )
    ds = meta.create_dataset(
        source_file_id=sf.id,
        name="电商数据",
        kind="business",
        status="ready",
        internal_table_name="t_data",
    )
    meta.add_dataset_field(
        ds.id,
        ordinal=1,
        source_name="amount",
        internal_name="c_amount",
        inferred_type="number",
    )
    field_id = meta.list_dataset_fields(ds.id)[0].id
    conn.close()
    return db_path, ds.id, field_id


def _seed_run(
    db_path: Path,
    dataset_id: str,
    *,
    run_id: str,
    question: str,
    started_at: str,
    state: str = "SUCCEEDED",
    error_detail: str | None = None,
    executed_sql: str | None = "SELECT 1",
    with_events: bool = True,
    feedback: tuple[str, str] | None = None,
) -> None:
    conn = connect_metadata(db_path)
    repo = RunRepository(conn)
    session_id = repo.create_session(dataset_id)
    turn_id = repo.create_turn(session_id, 1, question, None)
    repo.create_run(
        run_id=run_id,
        turn_id=turn_id,
        dataset_id=dataset_id,
        data_version=1,
        client_turn_id=run_id,
    )
    repo.update_run_fields(
        run_id,
        state=state,
        started_at=started_at,
        completed_at=started_at,
        duration_ms=1234,
        row_count=5,
        total_row_count=5,
        truncated=0,
        executed_sql=executed_sql,
        prompt_id="P-001",
        prompt_version="v1",
        prompt_hash="hash-1",
        error_code="QUERY_WORKER_FAILED" if error_detail else None,
        error_detail=error_detail,
    )
    if with_events:
        repo.append_event(
            run_id=run_id,
            sequence=1,
            event_type="parsing.started",
            from_state="CREATED",
            to_state="PARSING",
            message_code=None,
            payload={"note": "内部负载不导出"},
        )
        repo.append_event(
            run_id=run_id,
            sequence=2,
            event_type="execution.succeeded",
            from_state="EXECUTING",
            to_state="SUCCEEDED",
            message_code=None,
            payload={},
        )
    if feedback:
        repo.upsert_feedback(run_id=run_id, rating=feedback[0], reason=feedback[1])
    conn.close()


def _svc(tmp_path: Path, db_path: Path) -> AuditExportService:
    return AuditExportService(metadata_db_path=db_path, workspace_root=tmp_path)


def _read_exports(tmp_path: Path) -> tuple[dict, str]:
    """读回唯一一次导出的 JSON（解析）与 CSV（原文本）。"""
    audit_dir = tmp_path / "exports" / "audit"
    json_files = sorted(audit_dir.glob("audit_*.json"))
    csv_files = sorted(audit_dir.glob("audit_*.csv"))
    assert len(json_files) == 1 and len(csv_files) == 1
    data = json.loads(json_files[0].read_text(encoding="utf-8"))
    csv_text = csv_files[0].read_text(encoding="utf-8-sig")
    return data, csv_text


# ---------------------------------------------------------------------------
# 结构与内容（Q1=A 双文件 / Q2=A 三类内容 / JSON 含事件时间线）
# ---------------------------------------------------------------------------


def test_export_writes_json_and_csv_with_full_content(tmp_path: Path) -> None:
    db_path, dataset_id, fid = _seed_env(tmp_path)
    _seed_run(
        db_path,
        dataset_id,
        run_id="run-a",
        question="上个月销售额是多少？",
        started_at="2026-12-05T10:00:00+00:00",
        feedback=("useful", "metric_error"),
    )
    # 指标变更（Q2=A）：范围内创建 + 修改
    conn = connect_metadata(db_path)
    meta = MetadataRepository(conn)
    metric = meta.create_metric(
        dataset_id=dataset_id,
        name="销售金额",
        description="金额总和",
        definition_json='{"version":"v1","field_id":"%s","aggregation":"sum"}' % fid,
        field_id=fid,
        aggregation="sum",
        operator="张三",
    )
    meta.update_metric(metric.metric_id, name="销售金额 v2", operator="张三")
    conn.close()

    svc = _svc(tmp_path, db_path)
    result = svc.export(start="2026-12-01T00:00:00+00:00", end="2026-12-31T23:59:59+00:00")

    assert result["run_count"] == 1
    assert result["metric_revision_count"] == 2
    assert result["json_file"].startswith("audit_") and result["json_file"].endswith(".json")
    assert result["csv_file"].startswith("audit_") and result["csv_file"].endswith(".csv")

    data, csv_text = _read_exports(tmp_path)

    # JSON：范围 + runs + 指标变更
    assert data["range"]["start"] == "2026-12-01T00:00:00+00:00"
    run = data["runs"][0]
    assert run["run_id"] == "run-a"
    assert run["question"] == "上个月销售额是多少？"
    assert run["state"] == "SUCCEEDED"
    assert run["duration_ms"] == 1234
    assert run["error_code"] is None
    assert run["executed_sql"] == "SELECT 1"  # Q3=A 含完整 SQL
    assert run["feedback_rating"] == "useful"
    assert run["feedback_reason"] == "metric_error"  # 反馈原因枚举（FR-053）
    # 事件时间线（仅 JSON）：类型/状态迁移/时间；payload 不导出
    assert [e["event_type"] for e in run["events"]] == [
        "parsing.started",
        "execution.succeeded",
    ]
    assert run["events"][0]["from_state"] == "CREATED"
    assert run["events"][0]["to_state"] == "PARSING"
    assert run["events"][0]["created_at"]
    assert "payload" not in run["events"][0]
    # 指标变更记录（Q2=A）
    revs = data["metric_revisions"]
    assert [r["change_type"] for r in revs] == ["created", "updated"]
    assert revs[0]["metric_name"] == "销售金额"
    assert revs[1]["metric_name"] == "销售金额 v2"
    assert revs[0]["operator"] == "张三"
    assert revs[0]["effective_at"]

    # CSV：一行一 run（BR-063 摘要列），无事件/指标变更
    lines = csv_text.strip().splitlines()
    assert len(lines) == 2  # 表头 + 1 行
    assert "上个月销售额是多少？" in lines[1]
    assert "useful" in lines[1]
    assert "run-a" in lines[1]


# ---------------------------------------------------------------------------
# 时间边界（BR-062 / EX-054 / EX-055）
# ---------------------------------------------------------------------------


def test_export_time_range_closed_interval(tmp_path: Path) -> None:
    db_path, dataset_id, _ = _seed_env(tmp_path)
    for rid, ts in [
        ("run-at-start", "2026-12-01T00:00:00+00:00"),
        ("run-at-end", "2026-12-31T23:59:59+00:00"),
        ("run-before", "2026-11-30T23:59:59+00:00"),
        ("run-after", "2027-01-01T00:00:00+00:00"),
    ]:
        _seed_run(db_path, dataset_id, run_id=rid, question="q", started_at=ts)

    svc = _svc(tmp_path, db_path)
    svc.export(start="2026-12-01T00:00:00+00:00", end="2026-12-31T23:59:59+00:00")
    data, _ = _read_exports(tmp_path)
    assert [r["run_id"] for r in data["runs"]] == ["run-at-start", "run-at-end"]

    # 起=止：只含该时刻的记录（闭区间）
    import shutil

    shutil.rmtree(tmp_path / "exports" / "audit")
    svc.export(start="2026-12-01T00:00:00+00:00", end="2026-12-01T00:00:00+00:00")
    data2, _ = _read_exports(tmp_path)
    assert [r["run_id"] for r in data2["runs"]] == ["run-at-start"]


def test_export_rejects_invalid_ranges_without_files(tmp_path: Path) -> None:
    db_path, dataset_id, _ = _seed_env(tmp_path)
    _seed_run(
        db_path,
        dataset_id,
        run_id="run-a",
        question="q",
        started_at="2026-12-05T10:00:00+00:00",
    )
    svc = _svc(tmp_path, db_path)

    # EX-054：start > end / 跨度 > 1 年
    with pytest.raises(AuditRangeError):
        svc.export(start="2026-12-31T00:00:00+00:00", end="2026-12-01T00:00:00+00:00")
    with pytest.raises(AuditRangeError):
        svc.export(start="2026-01-01T00:00:00+00:00", end="2027-02-05T00:00:00+00:00")
    with pytest.raises(AuditRangeError):
        svc.export(start="not-a-time", end="2026-12-31T00:00:00+00:00")

    # EX-055：合法范围但无执行记录 → 不生成文件
    with pytest.raises(AuditEmptyRangeError):
        svc.export(start="2025-01-01T00:00:00+00:00", end="2025-02-01T00:00:00+00:00")

    audit_dir = tmp_path / "exports" / "audit"
    assert not audit_dir.exists() or not any(audit_dir.iterdir())


# ---------------------------------------------------------------------------
# 脱敏（BR-064 / Q3=A）
# ---------------------------------------------------------------------------


def test_export_desensitizes_error_detail(tmp_path: Path) -> None:
    db_path, dataset_id, _ = _seed_env(tmp_path)
    nasty = (
        "Traceback (most recent call last): 文件 E:\\Users\\secret\\key.pem "
        "api_key=sk-abc123def456ghi789 " + "x" * 500
    )
    _seed_run(
        db_path,
        dataset_id,
        run_id="run-bad",
        question="完整问题原文保留",
        started_at="2026-12-05T10:00:00+00:00",
        state="FAILED",
        error_detail=nasty,
    )

    svc = _svc(tmp_path, db_path)
    svc.export(start="2026-12-01T00:00:00+00:00", end="2026-12-31T23:59:59+00:00")
    data, csv_text = _read_exports(tmp_path)
    audit_dir = tmp_path / "exports" / "audit"
    json_raw = next(audit_dir.glob("audit_*.json")).read_text(encoding="utf-8")

    run = data["runs"][0]
    assert len(run["error_detail"]) <= 200  # 截断 200
    for raw in (json_raw, csv_text):
        assert "Traceback" not in raw
        assert "E:\\Users" not in raw
        assert "sk-abc123" not in raw
    # 永不包含 intent_json / 结果数据行
    assert "intent_json" not in json_raw
    # Q3=A：问题完整保留
    assert "完整问题原文保留" in json_raw


# ---------------------------------------------------------------------------
# 确定性 + 重复导出不覆盖（BR-066 / EX-058）
# ---------------------------------------------------------------------------


def test_export_deterministic_and_no_overwrite(tmp_path: Path) -> None:
    db_path, dataset_id, _ = _seed_env(tmp_path)
    _seed_run(
        db_path,
        dataset_id,
        run_id="run-a",
        question="q",
        started_at="2026-12-05T10:00:00+00:00",
    )
    svc = _svc(tmp_path, db_path)
    r1 = svc.export(start="2026-12-01T00:00:00+00:00", end="2026-12-31T23:59:59+00:00")
    r2 = svc.export(start="2026-12-01T00:00:00+00:00", end="2026-12-31T23:59:59+00:00")

    # EX-058：重复导出生成新文件，不覆盖
    assert r1["json_file"] != r2["json_file"]
    assert r1["csv_file"] != r2["csv_file"]
    audit_dir = tmp_path / "exports" / "audit"
    assert len(list(audit_dir.glob("audit_*.json"))) == 2
    assert len(list(audit_dir.glob("audit_*.csv"))) == 2

    # BR-066：同范围两次导出内容一致（除导出时间/文件名）
    d1 = json.loads((audit_dir / r1["json_file"]).read_text(encoding="utf-8"))
    d2 = json.loads((audit_dir / r2["json_file"]).read_text(encoding="utf-8"))
    assert d1["runs"] == d2["runs"]
    assert d1["metric_revisions"] == d2["metric_revisions"]
    assert (
        (audit_dir / r1["csv_file"]).read_bytes()
        == (audit_dir / r2["csv_file"]).read_bytes()
    )
