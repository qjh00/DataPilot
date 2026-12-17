"""CSV 解析与预览。"""

from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterator

import pandas as pd

NUMERIC_PATTERN = re.compile(r"^[+-]?(?:\d+(?:\.\d*)?|\.\d+)$")
DATE_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}")
BOOLEAN_VALUES = {"true", "false", "yes", "no"}
ZIP_MAGIC = b"PK\x03\x04"
OLE_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
CHUNK_SIZE = 10_000
MAX_BYTES = 20 * 1024 * 1024
MAX_ROWS = 100_000
PREVIEW_ROWS = 20


class CsvInspectionError(ValueError):
    """CSV 校验或解析失败，code 用于 API 错误映射。"""

    def __init__(self, code: str, message: str, details: dict[str, Any] | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details or {}


@dataclass(frozen=True, slots=True)
class ColumnProfile:
    name: str
    inferred_type: str
    non_null_count: int
    missing_count: int
    missing_rate: float
    sample_values: list[str]


@dataclass(frozen=True, slots=True)
class CsvInspection:
    encoding: str
    delimiter: str
    headers: list[str]
    row_count: int
    column_count: int
    duplicate_row_count: int
    columns: list[ColumnProfile]
    preview_rows: list[dict[str, str]]
    preview_truncated: bool


def _string_value(value: Any) -> str:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return ""
    return str(value)


def _infer_type(values: list[str]) -> str:
    if not values:
        return "text"
    stripped = [value.strip() for value in values]
    if all(NUMERIC_PATTERN.fullmatch(value) for value in stripped):
        return "number"
    if all(value.lower() in BOOLEAN_VALUES for value in stripped):
        return "boolean"
    if all(DATE_PATTERN.match(value) for value in stripped):
        return "date"
    return "text"


def _looks_binary(raw: bytes) -> bool:
    if raw.startswith(ZIP_MAGIC) or raw.startswith(OLE_MAGIC):
        return True
    return b"\x00" in raw


def _detect_encoding(raw: bytes) -> str:
    if raw.startswith(b"\xef\xbb\xbf"):
        return "utf-8-sig"
    try:
        raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise CsvInspectionError(
            "CSV_ENCODING_ERROR",
            "文件不是有效的 UTF-8 编码",
        ) from exc
    return "utf-8"


def _read_header(text: str, delimiter: str) -> list[str]:
    reader = csv.reader(io.StringIO(text), delimiter=delimiter)
    try:
        row = next(reader)
        while not any(cell.strip() for cell in row):
            row = next(reader)
    except StopIteration as exc:
        raise CsvInspectionError("EMPTY_FILE", "文件没有表头") from exc

    headers = [cell.strip() for cell in row]
    if any(not header for header in headers):
        raise CsvInspectionError("INVALID_HEADER", "表头不能包含空列名")

    normalized = [header.casefold() for header in headers]
    if len(normalized) != len(set(normalized)):
        raise CsvInspectionError("INVALID_HEADER", "表头不能包含重复列名")
    return headers


def _detect_delimiter(text: str) -> str:
    sample = text[:65_536]
    try:
        return csv.Sniffer().sniff(sample, delimiters=",;\t|").delimiter
    except csv.Error:
        return ","


def _chunks(text: str, delimiter: str, headers: list[str]):
    try:
        yield from pd.read_csv(
            io.StringIO(text),
            sep=delimiter,
            header=0,
            names=headers,
            dtype=str,
            keep_default_na=False,
            na_filter=False,
            chunksize=CHUNK_SIZE,
            on_bad_lines="error",
            skip_blank_lines=True,
        )
    except (pd.errors.ParserError, pd.errors.EmptyDataError, csv.Error) as exc:
        raise CsvInspectionError("CSV_PARSE_ERROR", "CSV 行列结构无法解析") from exc


def inspect_csv(
    path: Path,
    *,
    max_bytes: int = MAX_BYTES,
    max_rows: int = MAX_ROWS,
    preview_rows: int = PREVIEW_ROWS,
) -> CsvInspection:
    """流式检查 CSV，不保留完整数据，只保存预览和质量摘要。"""
    size = path.stat().st_size
    if size > max_bytes:
        raise CsvInspectionError(
            "FILE_TOO_LARGE",
            "文件超过大小限制",
            {"limit_bytes": max_bytes, "actual_bytes": size},
        )

    raw = path.read_bytes()
    if not raw:
        raise CsvInspectionError("EMPTY_FILE", "文件为空")
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        raise CsvInspectionError(
            "CSV_ENCODING_ERROR", "文件不是有效的 UTF-8 编码"
        )
    if _looks_binary(raw):
        raise CsvInspectionError("UNSUPPORTED_FILE", "文件内容不是文本 CSV")

    encoding = _detect_encoding(raw)
    try:
        text = raw.decode(encoding)
    except UnicodeDecodeError as exc:
        raise CsvInspectionError(
            "CSV_ENCODING_ERROR", "文件编码无法解析"
        ) from exc

    delimiter = _detect_delimiter(text)
    headers = _read_header(text, delimiter)
    column_count = len(headers)

    row_count = 0
    duplicate_count = 0
    seen_hashes: set[int] = set()
    missing = [0] * column_count
    non_null = [0] * column_count
    samples: list[list[str]] = [[] for _ in range(column_count)]
    type_samples: list[list[str]] = [[] for _ in range(column_count)]
    preview: list[dict[str, str]] = []

    for chunk in _chunks(text, delimiter, headers):
        row_count += len(chunk)
        if row_count > max_rows:
            raise CsvInspectionError(
                "FILE_TOO_MANY_ROWS",
                "文件超过行数限制",
                {"limit_rows": max_rows, "actual_rows": row_count},
            )

        for row in chunk.itertuples(index=False, name=None):
            values = [_string_value(value) for value in row]
            row_hash = hash(tuple(values))
            if row_hash in seen_hashes:
                duplicate_count += 1
            else:
                seen_hashes.add(row_hash)

            for index, value in enumerate(values):
                if value.strip() == "":
                    missing[index] += 1
                    continue
                non_null[index] += 1
                if len(samples[index]) < 3 and value not in samples[index]:
                    samples[index].append(value)
                if len(type_samples[index]) < 100:
                    type_samples[index].append(value)

            if len(preview) < preview_rows:
                preview.append(dict(zip(headers, values)))

    if row_count == 0:
        raise CsvInspectionError("EMPTY_FILE", "文件没有数据行")

    columns = [
        ColumnProfile(
            name=headers[index],
            inferred_type=_infer_type(type_samples[index]),
            non_null_count=non_null[index],
            missing_count=missing[index],
            missing_rate=round(missing[index] / row_count, 6),
            sample_values=samples[index],
        )
        for index in range(column_count)
    ]

    return CsvInspection(
        encoding=encoding,
        delimiter=delimiter,
        headers=headers,
        row_count=row_count,
        column_count=column_count,
        duplicate_row_count=duplicate_count,
        columns=columns,
        preview_rows=preview,
        preview_truncated=row_count > len(preview),
    )


def iter_csv_rows(
    path: Path,
    *,
    encoding: str,
    delimiter: str,
    headers: list[str],
    chunk_size: int = 5_000,
) -> Iterator[list[tuple[str | None, ...]]]:
    """分块读取原始数据，空字符串转为 SQL NULL。"""
    raw = path.read_bytes()
    text = raw.decode(encoding)

    try:
        reader = pd.read_csv(
            io.StringIO(text),
            sep=delimiter,
            header=0,
            names=headers,
            dtype=str,
            keep_default_na=False,
            na_filter=False,
            chunksize=chunk_size,
            on_bad_lines="error",
            skip_blank_lines=True,
        )
        for chunk in reader:
            rows: list[tuple[str | None, ...]] = []
            for row in chunk.itertuples(index=False, name=None):
                rows.append(
                    tuple(
                        value if _string_value(value) != "" else None
                        for value in row
                    )
                )
            yield rows
    except (pd.errors.ParserError, pd.errors.EmptyDataError, csv.Error) as exc:
        raise CsvInspectionError("CSV_PARSE_ERROR", "CSV 行列结构无法解析") from exc
