from __future__ import annotations

import csv
import hashlib
import json
import re
from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any

NUMERIC_PATTERN = re.compile(r"^[+-]?(?:\d+(?:\.\d*)?|\.\d+)$")
PAGE_ROWS = 500


@dataclass(frozen=True, slots=True)
class OracleResult:
    columns: list[str]
    rows: list[dict[str, Any]]
    total_row_count: int
    truncated: bool
    result_hash: str


def _is_null(value: str | None) -> bool:
    return value is None or value.strip() == ""


def _decimal(value: str | None) -> Decimal | None:
    if _is_null(value):
        return None
    text = value.strip()
    if not NUMERIC_PATTERN.fullmatch(text):
        return None
    return Decimal(text)


def _matches(row: dict[str, str], condition: dict[str, Any]) -> bool:
    field = condition["field"]
    op = condition["op"]
    value = row.get(field)

    if op == "eq":
        return value == str(condition["value"])
    if op == "neq":
        return value != str(condition["value"])
    if op == "contains":
        return value is not None and str(condition["value"]) in value
    if op == "is_null":
        return _is_null(value)
    if op == "not_null":
        return not _is_null(value)

    left = _decimal(value)
    right = _decimal(str(condition["value"]))
    if left is None or right is None:
        return False
    if op == "gte":
        return left >= right
    if op == "lte":
        return left <= right
    if op == "gt":
        return left > right
    if op == "lt":
        return left < right
    raise ValueError(f"不支持的过滤操作: {op}")


def _aggregate(
    rows: list[dict[str, str]], aggregation: str, field: str | None
) -> Any:
    if aggregation == "count":
        if field is None:
            return len(rows)
        return sum(1 for row in rows if not _is_null(row.get(field)))

    if aggregation == "count_distinct":
        return len(
            {
                row.get(field)
                for row in rows
                if not _is_null(row.get(field))
            }
        )

    if aggregation == "sum":
        total = Decimal("0")
        for row in rows:
            value = _decimal(row.get(field))
            if value is not None:
                total += value
        return f"{total:.2f}"

    raise ValueError(f"不支持的聚合方式: {aggregation}")


def _output_name(aggregation: str, field: str | None) -> str:
    if aggregation == "count":
        return "count"
    if aggregation == "count_distinct":
        return f"count_distinct_{field}"
    if aggregation == "sum":
        return f"sum_{field}"
    raise ValueError(f"不支持的聚合方式: {aggregation}")


def _hash_result(
    columns: list[str],
    rows: list[dict[str, Any]],
    total_row_count: int,
    truncated: bool,
) -> str:
    payload = {
        "columns": columns,
        "rows": rows,
        "total_row_count": total_row_count,
        "truncated": truncated,
    }
    encoded = json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def sum_numeric_field(rows: list[dict[str, Any]], field: str) -> str:
    total = Decimal("0")
    for row in rows:
        value = _decimal(row.get(field))
        if value is not None:
            total += value
    return f"{total:.2f}"


def calculate(case: dict[str, Any], fixture_dir: Path) -> OracleResult:
    query = case["query"]
    fixture_path = fixture_dir / case["fixture"]

    with fixture_path.open("r", encoding="utf-8", newline="") as handle:
        source_rows = list(csv.DictReader(handle))

    filters = query.get("filters", [])
    filtered = [
        row
        for row in source_rows
        if all(_matches(row, condition) for condition in filters)
    ]

    limit = int(query.get("limit", PAGE_ROWS))
    if limit <= 0:
        raise ValueError("limit 必须大于 0")

    aggregation = query.get("aggregation")
    if aggregation is None:
        columns = list(query["select"])
        total = len(filtered)
        page = filtered[:limit]
        rows = [
            {column: row.get(column, "") for column in columns}
            for row in page
        ]
        truncated = total > limit
    elif query.get("group_by"):
        group_field = query["group_by"]
        groups: dict[str, list[dict[str, str]]] = defaultdict(list)
        for row in filtered:
            groups[row.get(group_field, "")].append(row)

        output_name = _output_name(aggregation, query.get("field"))
        computed = [
            {
                group_field: key,
                output_name: _aggregate(
                    groups[key], aggregation, query.get("field")
                ),
            }
            for key in sorted(groups)
        ]
        total = len(computed)
        rows = computed[:limit]
        truncated = total > limit
        columns = [group_field, output_name]
    else:
        output_name = _output_name(aggregation, query.get("field"))
        rows = [
            {
                output_name: _aggregate(
                    filtered, aggregation, query.get("field")
                )
            }
        ]
        columns = [output_name]
        total = 1
        truncated = False

    return OracleResult(
        columns=columns,
        rows=rows,
        total_row_count=total,
        truncated=truncated,
        result_hash=_hash_result(columns, rows, total, truncated),
    )
