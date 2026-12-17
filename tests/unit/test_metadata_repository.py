import sqlite3
from pathlib import Path

import pytest

from datapilot.domain.models import DatasetKind, DatasetStatus
from datapilot.infrastructure.db.connection import connect_metadata, transaction
from datapilot.infrastructure.db.migrations import apply_migrations
from datapilot.repositories.metadata_repository import MetadataRepository
from datapilot.services.session_service import SessionContext

# DP-116：list_datasets actor 必传（Q-D116-A 选 A）；admin 通见，断言口径不变
ACTOR = SessionContext(
    session_id="ses-test",
    user_id="u-test",
    role="admin",
    status="active",
    must_change_password=False,
)


@pytest.fixture
def database(tmp_path: Path):
    conn = connect_metadata(tmp_path / "data" / "metadata.db")
    apply_migrations(conn)
    try:
        yield conn, MetadataRepository(conn)
    finally:
        conn.close()


def _create_source(repository: MetadataRepository, name: str = "orders.csv"):
    return repository.create_source_file(
        original_name=name,
        stored_relative_path=f"data/uploads/{name}",
        size_bytes=10,
        mime_type="text/csv",
        sha256="c" * 64,
    )


def test_create_and_read_source_dataset_and_fields(database) -> None:
    conn, repository = database

    with transaction(conn):
        source = _create_source(repository)
        dataset = repository.create_dataset(
            source_file_id=source.id,
            name="订单数据",
            kind=DatasetKind.BUSINESS,
            status=DatasetStatus.READY,
            row_count=10,
            column_count=2,
            internal_table_name="ds_orders",
            data_version=1,
        )
        field = repository.add_dataset_field(
            dataset.id,
            ordinal=0,
            source_name="订单号",
            internal_name="f_0",
            inferred_type="text",
            missing_count=0,
            non_null_count=10,
            sample_values_json='["A001"]',
            is_queryable=True,
        )

    assert repository.get_source_file(source.id) == source
    assert repository.get_dataset(dataset.id) == dataset
    assert repository.list_datasets(ACTOR) == [dataset]
    assert repository.list_dataset_fields(dataset.id) == [field]


def test_fields_are_ordered_by_ordinal(database) -> None:
    conn, repository = database

    with transaction(conn):
        source = _create_source(repository)
        dataset = repository.create_dataset(
            source_file_id=source.id,
            name="订单数据",
            kind="business",
            status="ready",
            internal_table_name="ds_ordered",
        )
        second = repository.add_dataset_field(
            dataset.id,
            ordinal=1,
            source_name="金额",
            internal_name="f_1",
            inferred_type="number",
        )
        first = repository.add_dataset_field(
            dataset.id,
            ordinal=0,
            source_name="订单号",
            internal_name="f_0",
            inferred_type="text",
        )

    assert repository.list_dataset_fields(dataset.id) == [first, second]


def test_field_type_override_defaults_and_explicit(database) -> None:
    """DP-029：effective_type 默认 = inferred_type；显式修正值可写入。"""
    conn, repository = database

    with transaction(conn):
        source = _create_source(repository)
        dataset = repository.create_dataset(
            source_file_id=source.id,
            name="订单数据",
            kind="business",
            status="ready",
            internal_table_name="ds_type_defaults",
        )
        plain = repository.add_dataset_field(
            dataset.id,
            ordinal=0,
            source_name="订单号",
            internal_name="f_0",
            inferred_type="text",
        )
        overridden = repository.add_dataset_field(
            dataset.id,
            ordinal=1,
            source_name="下单日期",
            internal_name="f_1",
            inferred_type="text",
            effective_type="date",
            type_source="manual",
            original_inferred_type="text",
            type_updated_at="2026-12-08T00:00:00+00:00",
        )

    assert plain.effective_type == "text"
    assert plain.type_source == "inferred"
    assert plain.original_inferred_type is None
    assert plain.type_updated_at is None

    assert overridden.effective_type == "date"
    assert overridden.inferred_type == "text"  # 推断类型永不改写（审计口径）
    assert overridden.type_source == "manual"
    assert overridden.original_inferred_type == "text"
    assert overridden.type_updated_at == "2026-12-08T00:00:00+00:00"

    reread = repository.list_dataset_fields(dataset.id)
    assert reread == [plain, overridden]


def test_null_effective_type_falls_back_to_inferred(database) -> None:
    """混合版本数据容错：旧代码写入的 NULL effective_type 读取时回落推断类型。"""
    conn, repository = database

    with transaction(conn):
        source = _create_source(repository)
        dataset = repository.create_dataset(
            source_file_id=source.id,
            name="订单数据",
            kind="business",
            status="ready",
            internal_table_name="ds_type_null_fallback",
        )
        field = repository.add_dataset_field(
            dataset.id,
            ordinal=0,
            source_name="下单日期",
            internal_name="f_0",
            inferred_type="text",
        )
    # 模拟旧版本代码写入：effective_type 未填
    conn.execute(
        "UPDATE dataset_fields SET effective_type = NULL WHERE id = ?", (field.id,)
    )
    conn.commit()

    reread = repository.list_dataset_fields(dataset.id)[0]
    assert reread.effective_type == "text"
    assert reread.inferred_type == "text"


def test_duplicate_internal_table_name_is_rejected(database) -> None:
    conn, repository = database

    with transaction(conn):
        source = _create_source(repository)
        repository.create_dataset(
            source_file_id=source.id,
            name="第一份",
            kind="business",
            status="ready",
            internal_table_name="ds_duplicate",
        )

        with pytest.raises(sqlite3.IntegrityError):
            repository.create_dataset(
                source_file_id=source.id,
                name="第二份",
                kind="business",
                status="ready",
                internal_table_name="ds_duplicate",
            )


def test_invalid_dataset_kind_is_rejected(database) -> None:
    conn, repository = database

    with transaction(conn):
        source = _create_source(repository)

        with pytest.raises(sqlite3.IntegrityError):
            repository.create_dataset(
                source_file_id=source.id,
                name="非法类型",
                kind="unknown",
                status="ready",
                internal_table_name="ds_invalid",
            )


def test_unknown_artifact_id_returns_none(database) -> None:
    _, repository = database

    assert repository.get_result_artifact("forged-artifact-id") is None
