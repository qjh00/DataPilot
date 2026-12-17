from pathlib import Path

import pytest

from datapilot.infrastructure.parsing.csv_parser import (
    CsvInspectionError,
    inspect_csv,
)

MAX_BYTES = 20 * 1024 * 1024
MAX_ROWS = 100_000


def _write(path: Path, content: bytes) -> Path:
    path.write_bytes(content)
    return path


def _inspect(path: Path, **overrides):
    options = {
        "max_bytes": MAX_BYTES,
        "max_rows": MAX_ROWS,
        "preview_rows": 20,
    }
    options.update(overrides)
    return inspect_csv(path, **options)


def test_valid_csv_with_bom(tmp_path: Path) -> None:
    path = _write(
        tmp_path / "bom.csv",
        b"\xef\xbb\xbfid,amount\n1,10.00\n2,20.00\n",
    )

    result = _inspect(path)

    assert result.headers == ["id", "amount"]
    assert result.row_count == 2
    assert result.column_count == 2
    assert result.encoding.lower() == "utf-8-sig"
    assert result.preview_rows == [
        {"id": "1", "amount": "10.00"},
        {"id": "2", "amount": "20.00"},
    ]
    assert result.duplicate_row_count == 0


def test_semicolon_delimiter_is_detected(tmp_path: Path) -> None:
    path = _write(tmp_path / "semi.csv", b"id;amount\n1;10\n2;20\n")

    result = _inspect(path)

    assert result.delimiter == ";"
    assert result.headers == ["id", "amount"]
    assert result.row_count == 2


def test_empty_and_header_only_files_are_rejected(tmp_path: Path) -> None:
    empty = _write(tmp_path / "empty.csv", b"")
    header_only = _write(tmp_path / "header.csv", b"id,amount\n")

    with pytest.raises(CsvInspectionError) as empty_error:
        _inspect(empty)
    assert empty_error.value.code == "EMPTY_FILE"

    with pytest.raises(CsvInspectionError) as header_error:
        _inspect(header_only)
    assert header_error.value.code == "EMPTY_FILE"


def test_empty_and_duplicate_headers_are_rejected(tmp_path: Path) -> None:
    empty_header = _write(tmp_path / "empty_header.csv", b",b\n1,2\n")
    duplicate = _write(tmp_path / "duplicate_header.csv", b"id,ID\n1,2\n")

    with pytest.raises(CsvInspectionError) as empty_error:
        _inspect(empty_header)
    assert empty_error.value.code == "INVALID_HEADER"

    with pytest.raises(CsvInspectionError) as duplicate_error:
        _inspect(duplicate)
    assert duplicate_error.value.code == "INVALID_HEADER"


def test_row_limit_accepts_100000_and_rejects_100001(tmp_path: Path) -> None:
    accepted = _write(
        tmp_path / "rows_100000.csv",
        b"id,amount\n" + b"1,10\n" * 100_000,
    )
    rejected = _write(
        tmp_path / "rows_100001.csv",
        b"id,amount\n" + b"1,10\n" * 100_001,
    )

    assert _inspect(accepted).row_count == 100_000

    with pytest.raises(CsvInspectionError) as error:
        _inspect(rejected)
    assert error.value.code == "FILE_TOO_MANY_ROWS"


def _write_sized_csv(path: Path, size: int) -> Path:
    header = b"id,payload\n"
    rows = 100_000
    payload = b"x" * 190
    lines = [header]
    lines.extend(f"{index},".encode() + payload + b"\n" for index in range(rows))
    current = sum(len(line) for line in lines)
    padding = size - current
    if padding < 0:
        raise AssertionError("目标尺寸小于基础文件尺寸")

    last = lines[-1]
    lines[-1] = last[:-1] + b"x" * padding + b"\n"
    path.write_bytes(b"".join(lines))
    assert path.stat().st_size == size
    return path


def test_size_limit_accepts_exact_20mb_and_rejects_plus_one(tmp_path: Path) -> None:
    accepted = _write_sized_csv(tmp_path / "exact_20mb.csv", MAX_BYTES)
    rejected = _write_sized_csv(tmp_path / "over_20mb.csv", MAX_BYTES + 1)

    result = _inspect(accepted)
    assert result.row_count == 100_000

    with pytest.raises(CsvInspectionError) as error:
        _inspect(rejected)
    assert error.value.code == "FILE_TOO_LARGE"


@pytest.mark.parametrize(
    "content",
    [
        b"PK\x03\x04not a real csv",
        b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1",
        b"id,amount\n1,\x00bad\n",
    ],
)
def test_disguised_binary_files_are_rejected(tmp_path: Path, content: bytes) -> None:
    path = _write(tmp_path / "fake.csv", content)

    with pytest.raises(CsvInspectionError) as error:
        _inspect(path)
    assert error.value.code == "UNSUPPORTED_FILE"


def test_invalid_encoding_is_rejected(tmp_path: Path) -> None:
    path = _write(tmp_path / "bad_encoding.csv", b"\xff\xfe\x00\x00id,amount\n")

    with pytest.raises(CsvInspectionError) as error:
        _inspect(path)
    assert error.value.code == "CSV_ENCODING_ERROR"


def test_quality_counts_nulls_and_duplicates(tmp_path: Path) -> None:
    path = _write(
        tmp_path / "quality.csv",
        b"id,amount\n1,10\n1,10\n2,\n",
    )

    result = _inspect(path)
    amount = next(column for column in result.columns if column.name == "amount")

    assert result.row_count == 3
    assert result.duplicate_row_count == 1
    assert amount.non_null_count == 2
    assert amount.missing_count == 1
    assert amount.missing_rate == pytest.approx(1 / 3)
    assert amount.sample_values == ["10"]


def test_preview_is_limited_to_20_rows(built_fixtures) -> None:
    fixture_dir, _ = built_fixtures
    result = _inspect(fixture_dir / "boundary_501.csv")

    assert result.row_count == 501
    assert len(result.preview_rows) == 20
    assert result.preview_truncated is True
