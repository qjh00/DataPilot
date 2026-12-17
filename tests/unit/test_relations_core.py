"""DP-052 单元测试：关联声明内核（FR-062 / BR-042～044）。

SpecDD 规格：specs/18-v1.2-specdd.md DP-052 节（TC-052-02～13、15）。
服务入口 RelationService；错误统一 ApiError + 语义错误码。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from datapilot.api.errors import ApiError
from datapilot.infrastructure.db.connection import connect_metadata, transaction
from datapilot.infrastructure.db.migrations import apply_migrations
from datapilot.services.relation_service import RelationService

NOW = "2026-12-08T12:00:00+00:00"


def _seed(conn) -> None:
    """固定内容种子：2 业务数据集 + 1 汇总表 + 1 字典 + 字段 + 会话 + 运行。"""
    datasets = [
        ("ds-a", "销售", "business"),
        ("ds-b", "商品", "business"),
        ("ds-c", "广告", "business"),
        ("ds-d", "库存", "business"),
        ("ds-sum", "汇总", "summary"),
        ("ds-dict", "字典", "dictionary"),
    ]
    for ds_id, name, kind in datasets:
        conn.execute(
            "INSERT INTO source_files (id, original_name, stored_relative_path,"
            " size_bytes, mime_type, sha256, created_at)"
            " VALUES (?, ?, ?, 8, 'text/csv', ?, ?)",
            (f"src-{ds_id}", f"{name}.csv", f"data/uploads/{ds_id}/{name}.csv",
             "c" * 64, NOW),
        )
        conn.execute(
            "INSERT INTO datasets (id, source_file_id, name, kind, status,"
            " internal_table_name, created_at, updated_at)"
            " VALUES (?, ?, ?, ?, 'ready', ?, ?, ?)",
            (ds_id, f"src-{ds_id}", name, kind, f"ds_{'x' * 30}{ds_id[-2:]}", NOW, NOW),
        )
    fields = [
        ("f-a-text", "ds-a", 0, "text"),
        ("f-a-num", "ds-a", 1, "number"),
        ("f-a-odd", "ds-a", 2, "text"),        # inferred=text，effective=number（修正后）
        ("f-b-text", "ds-b", 0, "text"),
        ("f-b-num", "ds-b", 1, "number"),
        ("f-b-date", "ds-b", 2, "date"),
        ("f-c-text", "ds-c", 0, "text"),
        ("f-d-text", "ds-d", 0, "text"),
        ("f-s-num", "ds-sum", 0, "number"),
    ]
    for field_id, ds_id, ordinal, ftype in fields:
        effective = "number" if field_id == "f-a-odd" else ftype
        conn.execute(
            "INSERT INTO dataset_fields (id, dataset_id, ordinal, source_name,"
            " internal_name, inferred_type, effective_type)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (field_id, ds_id, ordinal, f"col_{ordinal}", f"c_{ordinal}", ftype, effective),
        )
    conn.execute(
        "INSERT INTO analysis_sessions (id, dataset_id, status, created_at, updated_at)"
        " VALUES ('sess-1', 'ds-a', 'ACTIVE', ?, ?)",
        (NOW, NOW),
    )
    conn.execute(
        "INSERT INTO conversation_turns (id, session_id, sequence, user_question,"
        " created_at) VALUES ('turn-1', 'sess-1', 1, '销售额多少', ?)",
        (NOW,),
    )
    conn.execute(
        "INSERT INTO runs (id, turn_id, dataset_id, data_version, state, client_turn_id)"
        " VALUES ('run-1', 'turn-1', 'ds-a', 1, 'SUCCEEDED', 'client-1')",
    )


def _make_service(tmp_path: Path) -> RelationService:
    db = tmp_path / "metadata.db"
    with connect_metadata(db) as conn:
        apply_migrations(conn)
        with transaction(conn):
            _seed(conn)
    return RelationService(db)


# --------------------------------------------------------------------------
# 1. 正常：合法声明（TC-052-02）
# --------------------------------------------------------------------------


def test_create_relation_success(tmp_path: Path):
    service = _make_service(tmp_path)

    relation = service.create_relation(
        left_dataset_id="ds-a", left_field_id="f-a-text",
        right_dataset_id="ds-b", right_field_id="f-b-text",
    )

    assert relation["join_type"] in ("LEFT", "INNER")
    listed = service.list_relations("ds-a")
    assert len(listed) == 1
    assert service.list_relations("ds-b")[0]["id"] == relation["id"]


def test_create_relation_default_left_join(tmp_path: Path):
    service = _make_service(tmp_path)

    relation = service.create_relation(
        left_dataset_id="ds-a", left_field_id="f-a-text",
        right_dataset_id="ds-b", right_field_id="f-b-text",
    )

    assert relation["join_type"] == "LEFT"  # Q9=A 默认 LEFT


# --------------------------------------------------------------------------
# 2. 异常：声明校验矩阵（TC-052-03～08）
# --------------------------------------------------------------------------


def _create(service, **kwargs):
    params = dict(
        left_dataset_id="ds-a", left_field_id="f-a-text",
        right_dataset_id="ds-b", right_field_id="f-b-text",
    )
    params.update(kwargs)
    return service.create_relation(**params)


def test_field_not_belonging_to_dataset_rejected(tmp_path: Path):
    service = _make_service(tmp_path)

    with pytest.raises(ApiError) as exc:
        _create(service, right_field_id="f-a-num")  # f-a-num 属于 ds-a，不属 ds-b

    assert exc.value.code == "RELATION_FIELD_NOT_FOUND"


def test_type_mismatch_rejected(tmp_path: Path):
    service = _make_service(tmp_path)

    with pytest.raises(ApiError) as exc:
        _create(service, right_field_id="f-b-num")  # text ↔ number

    assert exc.value.code == "RELATION_TYPE_MISMATCH"


def test_duplicate_relation_rejected(tmp_path: Path):
    service = _make_service(tmp_path)
    _create(service)

    with pytest.raises(ApiError) as exc:
        _create(service)

    assert exc.value.code == "RELATION_DUPLICATE"


def test_self_relation_rejected(tmp_path: Path):
    service = _make_service(tmp_path)

    with pytest.raises(ApiError) as exc:
        _create(service, right_dataset_id="ds-a", right_field_id="f-a-num")

    assert exc.value.code == "RELATION_INVALID"


@pytest.mark.parametrize("kind_ds", ["ds-sum", "ds-dict"])
def test_summary_and_dictionary_rejected(tmp_path: Path, kind_ds: str):
    """BR-019：汇总表/数据字典不参与关联。"""
    service = _make_service(tmp_path)

    with pytest.raises(ApiError) as exc:
        _create(service, right_dataset_id=kind_ds, right_field_id="f-s-num"
                if kind_ds == "ds-sum" else "f-b-num")

    assert exc.value.code == "RELATION_INVALID"


def test_invalid_join_type_rejected(tmp_path: Path):
    service = _make_service(tmp_path)

    with pytest.raises(ApiError) as exc:
        _create(service, join_type="CROSS")

    assert exc.value.code == "RELATION_INVALID"


# --------------------------------------------------------------------------
# 3. 边界：effective_type 修正后兼容判定（TC-052-09）
# --------------------------------------------------------------------------


def test_effective_type_drives_compatibility(tmp_path: Path):
    """f-a-odd：推断 text、修正后 number → 与 number 列兼容。"""
    service = _make_service(tmp_path)

    relation = service.create_relation(
        left_dataset_id="ds-a", left_field_id="f-a-odd",
        right_dataset_id="ds-b", right_field_id="f-b-num",
    )

    assert relation["id"]


# --------------------------------------------------------------------------
# 4. 范围登记（TC-052-10～13）与 update/delete（TC-052-15）
# --------------------------------------------------------------------------


def _prepare_relation(service, left="f-a-text", right="f-b-text"):
    return service.create_relation(
        left_dataset_id="ds-a", left_field_id=left,
        right_dataset_id="ds-b", right_field_id=right,
    )


def test_session_scope_register_and_limit(tmp_path: Path):
    service = _make_service(tmp_path)
    rel_ab = _prepare_relation(service)
    rel_ac = service.create_relation(
        left_dataset_id="ds-a", left_field_id="f-a-text",
        right_dataset_id="ds-c", right_field_id="f-c-text",
    )
    rel_ad = service.create_relation(
        left_dataset_id="ds-a", left_field_id="f-a-text",
        right_dataset_id="ds-d", right_field_id="f-d-text",
    )

    scope = service.register_session_scope(
        "sess-1", "ds-a", [("ds-b", rel_ab["id"])]
    )
    assert {row["role"] for row in scope} == {"primary", "joined"}

    # 3 个 joined 全部合法（均有连接主数据集的声明）→ 仅超限应报 SCOPE_LIMIT_EXCEEDED
    with pytest.raises(ApiError) as exc:
        service.register_session_scope(
            "sess-1", "ds-a",
            [
                ("ds-b", rel_ab["id"]),
                ("ds-c", rel_ac["id"]),
                ("ds-d", rel_ad["id"]),
            ],
        )
    assert exc.value.code == "SCOPE_LIMIT_EXCEEDED"


def test_session_scope_bad_relation_reference(tmp_path: Path):
    """relation 必须连接范围内数据集（引用校验）。"""
    service = _make_service(tmp_path)
    rel = _prepare_relation(service)

    with pytest.raises(ApiError) as exc:
        service.register_session_scope("sess-1", "ds-b", [("ds-sum", rel["id"])])
    assert exc.value.code == "SCOPE_INVALID"


def test_session_scope_duplicate_dataset_rejected(tmp_path: Path):
    service = _make_service(tmp_path)
    rel = _prepare_relation(service)

    with pytest.raises(ApiError) as exc:
        service.register_session_scope(
            "sess-1", "ds-a", [("ds-b", rel["id"]), ("ds-b", rel["id"])],
        )
    assert exc.value.code == "SCOPE_INVALID"


def test_run_scope_snapshot(tmp_path: Path):
    service = _make_service(tmp_path)
    rel = _prepare_relation(service)
    service.register_session_scope("sess-1", "ds-a", [("ds-b", rel["id"])])

    rows = service.snapshot_run_scope("run-1", "sess-1")

    assert len(rows) == 2
    assert sum(1 for r in rows if r["role"] == "joined") == 1
    listed = service.list_run_scope("run-1")
    assert len(listed) == 2


def test_list_scope_empty_for_legacy_run(tmp_path: Path):
    """TC-052-16 内核部分：无 scope 行返回空列表，不报错（零迁移承诺）。"""
    service = _make_service(tmp_path)

    assert service.list_run_scope("run-1") == []
    assert service.list_session_scope("sess-1") == []


def test_update_relation_join_type(tmp_path: Path):
    service = _make_service(tmp_path)
    rel = _prepare_relation(service)

    updated = service.update_relation(rel["id"], join_type="INNER")

    assert updated["join_type"] == "INNER"


def test_delete_relation_keeps_scope_row_with_null_reference(tmp_path: Path):
    """TC-052-15：删除关联后 scope 行保留、relation_id 置空。"""
    service = _make_service(tmp_path)
    rel = _prepare_relation(service)
    service.register_session_scope("sess-1", "ds-a", [("ds-b", rel["id"])])

    service.delete_relation(rel["id"])

    scope = service.list_session_scope("sess-1")
    joined = [r for r in scope if r["role"] == "joined"]
    assert joined and joined[0]["relation_id"] is None
