from __future__ import annotations

from tests.conftest import make_test_client

import sqlite3
from pathlib import Path

from fastapi.testclient import TestClient

from datapilot.app import create_app
from datapilot.config import Settings
from datapilot.infrastructure.analytics.sqlite_catalog import AnalyticsCatalog
from tests.fixtures.build_fixtures import build_all


def _app(tmp_path: Path):
    return make_test_client(Settings(workspace_root=tmp_path))


def _upload(client: TestClient, path: Path, filename: str | None = None):
    return client.post(
        "/api/v1/uploads",
        files={
            "file": (
                filename or path.name,
                path.read_bytes(),
                "text/csv",
            )
        },
    )


def _confirm(client: TestClient, upload_id: str, name: str = "测试数据集"):
    return client.post(
        f"/api/v1/uploads/{upload_id}/confirm",
        json={"name": name},
    )


def test_upload_confirm_detail_and_preview(tmp_path: Path, built_fixtures) -> None:
    fixture_dir, _ = built_fixtures
    source = fixture_dir / "clean_small.csv"

    with _app(tmp_path) as client:
        response = _upload(client, source)
        assert response.status_code == 201, response.text
        upload = response.json()

        assert upload["status"] == "ready"
        assert upload["original_name"] == "clean_small.csv"
        assert upload["row_count"] == 8
        assert upload["column_count"] == 8
        assert len(upload["columns"]) == 8
        assert len(upload["preview"]["rows"]) == 8
        assert upload["preview"]["truncated"] is False

        upload_id = upload["upload_id"]
        status = client.get(f"/api/v1/uploads/{upload_id}")
        assert status.status_code == 200
        assert status.json()["status"] == "ready"

        confirmed = _confirm(client, upload_id, "订单数据")
        assert confirmed.status_code == 201, confirmed.text
        dataset = confirmed.json()
        dataset_id = dataset["dataset_id"]

        assert dataset["name"] == "订单数据"
        assert dataset["status"] == "ready"
        assert dataset["row_count"] == 8
        assert dataset["column_count"] == 8
        assert dataset["data_version"] == 1

        detail = client.get(f"/api/v1/datasets/{dataset_id}")
        assert detail.status_code == 200
        detail_body = detail.json()
        assert detail_body["source_file"]["original_name"] == "clean_small.csv"
        # DP-011 起暴露 internal_table_name 用于诊断（不再隐藏）

        preview = client.get(f"/api/v1/datasets/{dataset_id}/preview")
        assert preview.status_code == 200
        preview_body = preview.json()
        assert preview_body["total_row_count"] == 8
        assert preview_body["returned_row_count"] == 8
        assert preview_body["truncated"] is False
        assert preview_body["rows"][0]["order_id"] == "A001"

        listing = client.get("/api/v1/datasets")
        assert listing.status_code == 200
        assert any(item["dataset_id"] == dataset_id for item in listing.json()["datasets"])

        after = client.get(f"/api/v1/uploads/{upload_id}")
        assert after.json()["status"] == "confirmed"
        assert after.json()["dataset_id"] == dataset_id


def test_preview_limits_to_20_rows_and_reports_truncation(
    tmp_path: Path, built_fixtures
) -> None:
    fixture_dir, _ = built_fixtures

    with _app(tmp_path) as client:
        upload = _upload(client, fixture_dir / "boundary_501.csv").json()
        dataset_id = _confirm(client, upload["upload_id"]).json()["dataset_id"]

        preview = client.get(f"/api/v1/datasets/{dataset_id}/preview").json()

        assert preview["total_row_count"] == 501
        assert preview["returned_row_count"] == 20
        assert preview["truncated"] is True
        assert len(preview["rows"]) == 20


def test_invalid_files_do_not_create_datasets(tmp_path: Path, built_fixtures) -> None:
    fixture_dir, _ = built_fixtures

    with _app(tmp_path) as client:
        empty = _upload(client, fixture_dir / "empty.csv")
        assert empty.status_code == 422
        assert empty.json()["error"]["code"] == "EMPTY_FILE"

        duplicate_header = tmp_path / "duplicate.csv"
        duplicate_header.write_bytes(b"id,ID\n1,2\n")
        invalid = _upload(client, duplicate_header)
        assert invalid.status_code == 422
        assert invalid.json()["error"]["code"] == "INVALID_HEADER"

        fake = tmp_path / "fake.csv"
        fake.write_bytes(b"PK\x03\x04not a csv")
        unsupported = _upload(client, fake)
        assert unsupported.status_code == 400
        assert unsupported.json()["error"]["code"] == "UNSUPPORTED_FILE"

        bad_encoding = tmp_path / "bad.csv"
        bad_encoding.write_bytes(b"\xff\xfe\x00\x00id,amount\n")
        encoding = _upload(client, bad_encoding)
        assert encoding.status_code == 422
        assert encoding.json()["error"]["code"] == "CSV_ENCODING_ERROR"

        assert client.get("/api/v1/datasets").json()["datasets"] == []


def test_too_many_rows_is_rejected(tmp_path: Path) -> None:
    source = tmp_path / "rows_100001.csv"
    source.write_bytes(b"id,amount\n" + b"1,10\n" * 100_001)

    with _app(tmp_path) as client:
        response = _upload(client, source)

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "FILE_TOO_MANY_ROWS"


def test_too_large_file_is_rejected(tmp_path: Path) -> None:
    source = tmp_path / "too_large.csv"
    source.write_bytes(b"id,amount\n" + b"x" * (20 * 1024 * 1024))

    with _app(tmp_path) as client:
        response = _upload(client, source)

    assert response.status_code == 413
    assert response.json()["error"]["code"] == "FILE_TOO_LARGE"


def test_original_filename_cannot_escape_storage(tmp_path: Path, built_fixtures) -> None:
    fixture_dir, _ = built_fixtures

    with _app(tmp_path) as client:
        upload = _upload(
            client,
            fixture_dir / "clean_small.csv",
            filename="../../evil.csv",
        )
        assert upload.status_code == 201
        assert upload.json()["original_name"] == "evil.csv"

        dataset_id = _confirm(client, upload.json()["upload_id"]).json()["dataset_id"]
        assert client.get(f"/api/v1/datasets/{dataset_id}").status_code == 200

    assert not (tmp_path.parent / "evil.csv").exists()
    uploads = list((tmp_path / "data" / "uploads").rglob("source.csv"))
    assert len(uploads) == 1
    assert uploads[0].is_relative_to(tmp_path)


def test_upload_state_survives_restart(tmp_path: Path, built_fixtures) -> None:
    fixture_dir, _ = built_fixtures

    with _app(tmp_path) as client:
        upload = _upload(client, fixture_dir / "clean_small.csv").json()
        upload_id = upload["upload_id"]

    with _app(tmp_path) as client:
        restored = client.get(f"/api/v1/uploads/{upload_id}")
        assert restored.status_code == 200
        assert restored.json()["status"] == "ready"

        confirmed = _confirm(client, upload_id, "重启后确认")
        assert confirmed.status_code == 201


def test_confirm_errors_for_unknown_failed_and_duplicate(tmp_path: Path, built_fixtures) -> None:
    fixture_dir, _ = built_fixtures

    with _app(tmp_path) as client:
        unknown = _confirm(client, "missing-upload")
        assert unknown.status_code == 404
        assert unknown.json()["error"]["code"] == "UPLOAD_NOT_FOUND"

        failed = _upload(client, fixture_dir / "empty.csv").json()
        failed_confirm = _confirm(
            client, failed["error"]["details"]["upload_id"]
        )
        assert failed_confirm.status_code == 409
        assert failed_confirm.json()["error"]["code"] == "UPLOAD_NOT_READY"

        ready = _upload(client, fixture_dir / "clean_small.csv").json()
        first = _confirm(client, ready["upload_id"])
        assert first.status_code == 201

        duplicate = _confirm(client, ready["upload_id"])
        assert duplicate.status_code == 409
        assert duplicate.json()["error"]["code"] == "UPLOAD_ALREADY_CONFIRMED"


def test_import_failure_rolls_back_dataset_and_table(
    tmp_path: Path, built_fixtures, monkeypatch
) -> None:
    fixture_dir, _ = built_fixtures

    def fail_insert(self, *args, **kwargs):
        raise RuntimeError("simulated import failure")

    monkeypatch.setattr(AnalyticsCatalog, "insert_rows", fail_insert)

    with _app(tmp_path) as client:
        upload = _upload(client, fixture_dir / "clean_small.csv").json()
        response = _confirm(client, upload["upload_id"])

        assert response.status_code == 500
        assert response.json()["error"]["code"] == "INTERNAL_ERROR"
        assert client.get("/api/v1/datasets").json()["datasets"] == []

        status = client.get(f"/api/v1/uploads/{upload['upload_id']}").json()
        assert status["status"] == "failed"

    analytics_db = tmp_path / "data" / "analytics.db"
    assert analytics_db.exists()
    connection = sqlite3.connect(analytics_db)
    try:
        tables = [
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        ]
    finally:
        connection.close()
    assert not any(name.startswith("ds_") for name in tables)


def test_error_payload_has_request_id_and_no_absolute_path(
    tmp_path: Path, built_fixtures
) -> None:
    fixture_dir, _ = built_fixtures
    source = tmp_path / "bad_header.csv"
    source.write_bytes(b",b\n1,2\n")

    with _app(tmp_path) as client:
        response = _upload(client, source)

    body = response.json()
    assert response.status_code == 422
    assert body["error"]["code"] == "INVALID_HEADER"
    assert body["error"]["request_id"]
    assert str(tmp_path) not in response.text
    assert "Traceback" not in response.text


def test_internal_identifiers_are_not_taken_from_user(
    tmp_path: Path, built_fixtures
) -> None:
    fixture_dir, _ = built_fixtures
    source = tmp_path / "custom_headers.csv"
    source.write_bytes(b"c_0,c_1\nalpha,beta\n")

    with _app(tmp_path) as client:
        upload = _upload(client, source).json()
        dataset_id = _confirm(client, upload["upload_id"]).json()["dataset_id"]
        detail = client.get(f"/api/v1/datasets/{dataset_id}").json()

    assert [column["name"] for column in detail["quality"]["columns"]] == ["c_0", "c_1"]

    metadata = sqlite3.connect(tmp_path / "data" / "metadata.db")
    try:
        row = metadata.execute(
            "SELECT internal_table_name FROM datasets WHERE id = ?", (dataset_id,)
        ).fetchone()
        internal_table = row[0]
    finally:
        metadata.close()

    assert internal_table.startswith("ds_")
    assert internal_table != "c_0"
