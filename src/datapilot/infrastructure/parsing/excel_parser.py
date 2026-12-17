"""Excel (.xlsx / .xlsm) 解析与工作表枚举。

设计原则：
- 只读数据，不执行宏；pandas read_excel(engine=openpyxl)
- 安全：用 defusedxml 防护 ZIP 内 XML 炸弹；不支持 .xls 旧格式
- 规模限制沿用 CSV：20 MB、100000 行、20 行预览
- 类型推断 / 质量统计逻辑从 csv_parser 复用（同模块 import）
"""

from __future__ import annotations

import re
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterator

import pandas as pd
from defusedxml import ElementTree

from .csv_parser import (
    CHUNK_SIZE,
    MAX_BYTES,
    MAX_ROWS,
    PREVIEW_ROWS,
    ColumnProfile,
    NUMERIC_PATTERN,
    DATE_PATTERN,
    BOOLEAN_VALUES,
)


class ExcelInspectionError(ValueError):
    """Excel 校验或解析失败，code 用于 API 错误映射。"""

    def __init__(self, code: str, message: str, details: dict[str, Any] | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details or {}


@dataclass(frozen=True, slots=True)
class WorksheetInfo:
    name: str
    row_count: int
    column_count: int
    hidden: bool = False


@dataclass(frozen=True, slots=True)
class ExcelInspection:
    worksheet_name: str
    headers: list[str]
    row_count: int
    column_count: int
    duplicate_row_count: int
    columns: list[ColumnProfile]
    preview_rows: list[dict[str, str]]
    preview_truncated: bool


# ---------- 安全：枚举 ZIP 内的 XML 并拒绝炸弹 ----------

_ZIP_XML_BOMB_MAX_ENTRIES = 2000  # xlsx 内部正常远低于此


def _scan_xlsx_xmls(path: Path) -> None:
    """检查 ZIP 内是否存在 XML 炸弹或结构异常。

    正常 .xlsx 内部 XML 少于 ~50 个且每个 <10 MB。
    """
    try:
        with zipfile.ZipFile(path, "r") as zf:
            names = zf.namelist()
            if len(names) > _ZIP_XML_BOMB_MAX_ENTRIES:
                raise ExcelInspectionError(
                    "EXCEL_CORRUPTED", "Excel 文件内部结构异常"
                )
            for name in names:
                if name.lower().endswith(".xml") or name.lower().endswith(".rels"):
                    raw = zf.read(name)
                    if len(raw) > 50 * 1024 * 1024:
                        raise ExcelInspectionError(
                            "EXCEL_CORRUPTED",
                            "Excel 内部 XML 过大，疑似结构异常",
                        )
                    try:
                        ElementTree.fromstring(raw)
                    except Exception as exc:
                        raise ExcelInspectionError(
                            "EXCEL_PARSE_ERROR", "Excel 内部 XML 无法解析"
                        ) from exc
    except zipfile.BadZipFile as exc:
        raise ExcelInspectionError(
            "EXCEL_PARSE_ERROR", "文件不是有效的 Excel 格式"
        ) from exc


def _validate_extension(path: Path) -> None:
    suffix = path.suffix.lower()
    if suffix == ".xls":
        raise ExcelInspectionError(
            "UNSUPPORTED_FILE",
            "不支持 .xls 旧格式，请转存为 .xlsx",
        )
    if suffix not in (".xlsx", ".xlsm"):
        raise ExcelInspectionError(
            "UNSUPPORTED_FILE",
            "只支持 .xlsx 或 .xlsm 格式",
        )


def _validate_size(path: Path, max_bytes: int = MAX_BYTES) -> None:
    size = path.stat().st_size
    if size == 0:
        raise ExcelInspectionError("EMPTY_FILE", "文件为空")
    if size > max_bytes:
        raise ExcelInspectionError(
            "FILE_TOO_LARGE",
            "文件超过大小限制",
            {"limit_bytes": max_bytes, "actual_bytes": size},
        )


# ---------- 工作表枚举 ----------

def list_worksheets(path: Path) -> list[WorksheetInfo]:
    """列出 Excel 文件中所有工作表（含隐藏）。

    只读元数据，不加载数据行。
    """
    _validate_extension(path)
    _validate_size(path)
    _scan_xlsx_xmls(path)

    try:
        xls = pd.ExcelFile(path, engine="openpyxl")
    except Exception as exc:
        raise ExcelInspectionError(
            "EXCEL_PARSE_ERROR", "无法打开 Excel 文件"
        ) from exc

    info: list[WorksheetInfo] = []
    for name in xls.sheet_names:
        hidden = False
        try:
            ws = xls.book[name]
            # openpyxl Worksheet.sheet_state 返回 State 枚举对象
            hidden_value = str(getattr(ws, "sheet_state", ""))
            hidden = hidden_value != "visible"
        except Exception:
            pass
        # 只读前几行估算行列数（避免加载全部）；复用已打开的 ExcelFile，避免重复打开文件
        try:
            dims = pd.read_excel(
                xls, sheet_name=name, nrows=1, header=0
            )
            # 快速估算：扫一遍总行数用 usecols=None + header=None 太慢；
            # 用 openpyxl dimension
            row_count = getattr(ws, "max_row", 0) - 1  # 减表头
            col_count = getattr(ws, "max_column", 0)
        except Exception:
            row_count = 0
            col_count = 0
        info.append(
            WorksheetInfo(
                name=name,
                row_count=max(row_count, 0),
                column_count=max(col_count, 0),
                hidden=hidden,
            )
        )
    xls.close()
    return info


# ---------- 类型推断（与 CSV 一致） ----------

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


def _string_value(value: Any) -> str:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return ""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        # 数字转字符串（避免 Excel 读成 1000.0 → 统一格式）
        if isinstance(value, float) and value == int(value):
            return str(int(value))
        return str(value)
    return str(value)


# ---------- 主入口：inspect + iter ----------

def inspect_excel(
    path: Path,
    sheet_name: str,
    *,
    max_bytes: int = MAX_BYTES,
    max_rows: int = MAX_ROWS,
    preview_rows: int = PREVIEW_ROWS,
) -> ExcelInspection:
    """解析指定工作表，返回质量统计和前 20 行预览。"""
    _validate_extension(path)
    _validate_size(path, max_bytes=max_bytes)
    _scan_xlsx_xmls(path)

    # 先确认工作表存在
    try:
        xls = pd.ExcelFile(path, engine="openpyxl")
        if sheet_name not in xls.sheet_names:
            xls.close()
            raise ExcelInspectionError(
                "EXCEL_SHEET_NOT_FOUND",
                f"工作表 '{sheet_name}' 不存在",
                {"available_sheets": xls.sheet_names},
            )
        xls.close()
    except ExcelInspectionError:
        raise
    except Exception as exc:
        raise ExcelInspectionError(
            "EXCEL_PARSE_ERROR", "无法打开 Excel 文件"
        ) from exc

    try:
        # dtype=str 让 pandas 不做类型推断；read_excel 在 pandas 3.x 不支持 chunksize
        # 一次性加载（上限 10 万行 / 20 MB，可接受）
        df = pd.read_excel(
            path,
            sheet_name=sheet_name,
            engine="openpyxl",
            dtype=str,
            keep_default_na=False,
            na_filter=False,
        )
    except Exception as exc:
        raise ExcelInspectionError(
            "EXCEL_PARSE_ERROR", "Excel 工作表无法解析"
        ) from exc

    if df.empty or len(df.columns) == 0:
        raise ExcelInspectionError("EMPTY_FILE", "工作表没有数据行")

    headers = [str(h).strip() if h is not None else "" for h in df.columns]
    if any(not h for h in headers):
        raise ExcelInspectionError("INVALID_HEADER", "表头不能包含空列名")
    normalized = [h.casefold() for h in headers]
    if len(normalized) != len(set(normalized)):
        raise ExcelInspectionError("INVALID_HEADER", "表头不能包含重复列名")

    column_count = len(headers)
    total_rows = len(df)
    if total_rows > max_rows:
        raise ExcelInspectionError(
            "FILE_TOO_MANY_ROWS",
            "文件超过行数限制",
            {"limit_rows": max_rows, "actual_rows": total_rows},
        )
    if total_rows == 0:
        raise ExcelInspectionError("EMPTY_FILE", "工作表没有数据行")

    row_count = 0
    duplicate_count = 0
    seen_hashes: set[int] = set()
    missing = [0] * column_count
    non_null = [0] * column_count
    samples: list[list[str]] = [[] for _ in range(column_count)]
    type_samples: list[list[str]] = [[] for _ in range(column_count)]
    preview: list[dict[str, str]] = []

    try:
        for row in df.itertuples(index=False, name=None):
            row_count += 1
            values = [_string_value(v) for v in row]
            row_hash = hash(tuple(values))
            if row_hash in seen_hashes:
                duplicate_count += 1
            else:
                seen_hashes.add(row_hash)
            for idx, v in enumerate(values):
                if v.strip() == "":
                    missing[idx] += 1
                    continue
                non_null[idx] += 1
                if len(samples[idx]) < 3 and v not in samples[idx]:
                    samples[idx].append(v)
                if len(type_samples[idx]) < 100:
                    type_samples[idx].append(v)
            if len(preview) < preview_rows:
                preview.append(dict(zip(headers, values)))
    except ExcelInspectionError:
        raise
    except Exception as exc:
        raise ExcelInspectionError(
            "EXCEL_PARSE_ERROR", "Excel 数据读取中断"
        ) from exc

    columns = [
        ColumnProfile(
            name=headers[idx],
            inferred_type=_infer_type(type_samples[idx]),
            non_null_count=non_null[idx],
            missing_count=missing[idx],
            missing_rate=round(missing[idx] / row_count, 6),
            sample_values=samples[idx],
        )
        for idx in range(column_count)
    ]

    return ExcelInspection(
        worksheet_name=sheet_name,
        headers=headers,
        row_count=row_count,
        column_count=column_count,
        duplicate_row_count=duplicate_count,
        columns=columns,
        preview_rows=preview,
        preview_truncated=row_count > len(preview),
    )


def iter_excel_rows(
    path: Path,
    *,
    sheet_name: str,
    headers: list[str],
    chunk_size: int = 5_000,
) -> Iterator[list[tuple[str | None, ...]]]:
    """读取 Excel 数据行，空字符串转为 SQL NULL。

    pandas 3.x 不支持 read_excel 的 chunksize 参数，这里一次性加载后分块 yield。
    """
    df = pd.read_excel(
        path,
        sheet_name=sheet_name,
        engine="openpyxl",
        dtype=str,
        keep_default_na=False,
        na_filter=False,
    )
    all_values: list[tuple[str | None, ...]] = []
    for row in df.itertuples(index=False, name=None):
        values = [_string_value(v) for v in row]
        all_values.append(
            tuple(v if v != "" else None for v in values)
        )
    # 分块 yield（不改变数据量，只是分批交给调用方 insert）
    for i in range(0, len(all_values), chunk_size):
        yield all_values[i : i + chunk_size]
