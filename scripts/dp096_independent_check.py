"""DP-096 固定 CSV 独立答案计算器。

只使用 Python 标准库直接读取 CSV，不导入 datapilot、QueryBuilder、查询工作进程
或生产结果归一化代码。支持范围仅限于显式实现的 TC001/TC002/TC011～016；
其他黄金案例返回 passed=null（未独立核验），绝不算作通过。

命令示例：
    python scripts/dp096_independent_check.py --csv-path <固定CSV>
    python scripts/dp096_independent_check.py --csv-path <CSV> \
        --filters-json '{"channel":"天猫","month":"2026-08"}' \
        --field "商品净销售额(元)"

默认只向 stdout 输出小摘要；--output 可写 JSON 报告，但不输出完整 CSV 行。
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import sys
from collections import defaultdict
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path
from typing import Any, Sequence

ROOT = Path(__file__).resolve().parents[1]
PROFILE_PATH = ROOT / "evals" / "cases" / "dp096_dataset_profile.json"
CASES_PATH = ROOT / "evals" / "cases" / "eval_cases.json"

ORDER_COUNT_FIELD = "订单编号"
NET_SALES_FIELD = "商品净销售额(元)"
PAID_FIELD = "实付金额(元)"
CHANNEL_FIELD = "渠道"
DATE_FIELD = "交易日期"
PRODUCT_FIELD = "商品名称"
CENT = Decimal("0.01")
NUMBER_RE = re.compile(r"^[+-]?(?:\d+(?:\.\d*)?|\.\d+)$")
VALUE_CASE_IDS = ("TC001", "TC002")
CHANNEL_CASE_ID = "TC011"
TOP_PRODUCT_CASE_IDS = ("TC012", "TC013", "TC014", "TC015", "TC016")
SUPPORTED_CASE_IDS = VALUE_CASE_IDS + (CHANNEL_CASE_ID,) + TOP_PRODUCT_CASE_IDS


class DataBindingError(ValueError):
    """CSV 哈希、字段、行数或过滤条件不符合已声明口径。"""


def decimal_value(row: dict[str, str], field: str) -> Decimal | None:
    raw = row.get(field)
    if raw is None or not raw.strip():
        return None
    text = raw.strip()
    if not NUMBER_RE.fullmatch(text):
        return None
    try:
        return Decimal(text)
    except InvalidOperation as exc:  # pragma: no cover - 正则已排除大多数输入
        raise DataBindingError(f"字段 {field} 含无法解析的数字") from exc


def read_csv(path: Path, *, expected_columns: Sequence[str]) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        actual = reader.fieldnames or []
        missing = [name for name in expected_columns if name not in actual]
        if missing:
            raise DataBindingError("CSV 缺少必需字段：" + ", ".join(missing))
        if len(actual) != len(expected_columns):
            raise DataBindingError(
                f"CSV 列数不符：期望 {len(expected_columns)}，实际 {len(actual)}"
            )
        return list(reader)


def load_fixed_csv(
    path: Path,
    *,
    expected_sha256: str,
    expected_columns: Sequence[str],
    expected_row_count: int | None = None,
) -> list[dict[str, str]]:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    if digest.hexdigest().lower() != expected_sha256.lower():
        raise DataBindingError(
            "CSV SHA-256 与固定画像不一致；拒绝套用旧答案。"
            f" actual={digest.hexdigest()} expected={expected_sha256}"
        )
    rows = read_csv(path, expected_columns=expected_columns)
    if expected_row_count is not None and len(rows) != expected_row_count:
        raise DataBindingError(
            f"CSV 数据行数不符：期望 {expected_row_count}，实际 {len(rows)}"
        )
    return rows


def filters_for(*, channel: str | None = None, month: str | None = None) -> list[dict[str, str]]:
    filters: list[dict[str, str]] = []
    if channel is not None:
        filters.append({"field": CHANNEL_FIELD, "op": "eq", "value": channel})
    if month is not None:
        if not re.fullmatch(r"\d{4}-\d{2}", month):
            raise DataBindingError("month 必须为 YYYY-MM")
        filters.append({"field": DATE_FIELD, "op": "month", "value": month})
    return filters


def apply_filters(
    rows: list[dict[str, str]], filters: Sequence[dict[str, str]]
) -> list[dict[str, str]]:
    filtered = rows
    for condition in filters:
        field = condition["field"]
        op = condition.get("op", "eq")
        value = condition["value"]
        if field not in (filtered[0].keys() if filtered else {field}):
            # 空表不能从首行推断字段；调用方通常已通过 read_csv 校验字段。
            raise DataBindingError(f"未知过滤字段：{field}")
        if op == "eq":
            filtered = [row for row in filtered if row.get(field) == value]
        elif op == "month":
            filtered = [row for row in filtered if (row.get(field) or "").startswith(value + "-")]
        else:
            raise DataBindingError(f"独立计算器不支持过滤操作：{op}")
    return filtered


def sum_field(
    rows: list[dict[str, str]], field: str, *, filters: Sequence[dict[str, str]]
) -> Decimal:
    if rows and field not in rows[0]:
        raise DataBindingError(f"未知数值字段：{field}")
    if not rows and field not in {NET_SALES_FIELD, PAID_FIELD}:
        # 空过滤结果仍允许已声明的标准字段；自定义字段由 read_csv 字段清单约束。
        raise DataBindingError(f"未知数值字段：{field}")
    total = Decimal("0")
    for row in apply_filters(rows, filters):
        value = decimal_value(row, field)
        if value is not None:
            total += value
    return total.quantize(CENT, rounding=ROUND_HALF_UP)


def decimal_matches(actual: Any, expected: Any, *, tolerance: Decimal | float = CENT) -> bool:
    try:
        left = Decimal(str(actual))
        right = Decimal(str(expected))
        bound = Decimal(str(tolerance))
    except (InvalidOperation, ValueError):
        return False
    return abs(left - right) <= bound


def _expected_value(case: dict[str, Any]) -> tuple[Any, Decimal]:
    check = case["turns"][0]["check"]
    return check["value"], Decimal(str(check.get("tolerance", "0.01")))


def _group_sum(
    rows: list[dict[str, str]], group_field: str, value_field: str,
    *, filters: Sequence[dict[str, str]], limit: int | None = None,
) -> list[dict[str, Any]]:
    groups: dict[str, Decimal] = defaultdict(lambda: Decimal("0"))
    for row in apply_filters(rows, filters):
        value = decimal_value(row, value_field)
        if value is not None:
            groups[row.get(group_field, "")] += value
    ordered = sorted(
        ((key, amount.quantize(CENT, rounding=ROUND_HALF_UP)) for key, amount in groups.items()),
        key=lambda item: (-item[1], item[0]),
    )
    if limit is not None:
        ordered = ordered[:limit]
    return [{group_field: key, value_field: amount} for key, amount in ordered]


def _compare_rows(
    actual: list[dict[str, Any]], expected_rows: list[list[Any]], *, tolerance: Decimal
) -> bool:
    # 不允许空预期、缺少预期行或额外实际行被当成“前缀匹配通过”。
    if not expected_rows or len(actual) != len(expected_rows):
        return False
    for index, expected in enumerate(expected_rows):
        row = actual[index]
        values = list(row.values())
        if len(values) != len(expected):
            return False
        for actual_value, expected_value in zip(values, expected):
            if isinstance(expected_value, (int, float)) and not isinstance(expected_value, bool):
                if not decimal_matches(actual_value, expected_value, tolerance=tolerance):
                    return False
            elif str(actual_value) != str(expected_value):
                return False
    return True


def verify_machine_cases(
    rows: list[dict[str, str]], document: dict[str, Any]
) -> list[dict[str, Any]]:
    """独立核验可明确映射的案例；不支持的案例返回 null，而不是 true。"""
    raw_cases = document.get("cases")
    if not isinstance(raw_cases, list):
        raise DataBindingError("黄金案例文档的 cases 必须是数组")
    seen_ids: set[str] = set()
    for case in raw_cases:
        if not isinstance(case, dict) or not isinstance(case.get("id"), str):
            raise DataBindingError("黄金案例必须包含字符串 id")
        if case["id"] in seen_ids:
            raise DataBindingError(f"黄金案例 ID 重复：{case['id']}")
        seen_ids.add(case["id"])

    results: list[dict[str, Any]] = []
    for case in raw_cases:
        case_id = case["id"]
        result: dict[str, Any] = {"case_id": case_id, "passed": None, "reason": "未独立核验"}
        try:
            if case_id == "TC001":
                expected, tolerance = _expected_value(case)
                actual = len(apply_filters(rows, []))
                result.update(actual=actual, expected=expected, comparison="exact_value")
                result["passed"] = actual == expected
            elif case_id == "TC002":
                expected, tolerance = _expected_value(case)
                actual = sum_field(rows, NET_SALES_FIELD, filters=[])
                result.update(
                    actual=str(actual), expected=expected,
                    comparison="numeric_value_with_tolerance",
                )
                result["passed"] = decimal_matches(actual, expected, tolerance=tolerance)
            elif case_id == "TC011":
                check = case["turns"][0]["check"]
                tolerance = Decimal(str(check.get("tolerance", "0.01")))
                actual_rows = _group_sum(rows, CHANNEL_FIELD, NET_SALES_FIELD, filters=[])
                result.update(
                    actual_rows=[
                        {CHANNEL_FIELD: row[CHANNEL_FIELD], "amount": str(row[NET_SALES_FIELD])}
                        for row in actual_rows
                    ],
                    expected_rows=check["expected_rows"],
                    comparison="exact_ordered_rows",
                    equivalence_scope="all_returned_groups",
                )
                result["passed"] = _compare_rows(
                    actual_rows, check["expected_rows"], tolerance=tolerance
                )
            elif case_id in {"TC012", "TC013", "TC014", "TC015", "TC016"}:
                check = case["turns"][0]["check"]
                tolerance = Decimal(str(check.get("tolerance", "0.01")))
                # 这五题原 SQL 口径均为“2026 年 8 月、天猫、按商品汇总实付金额 Top 3”。
                actual_rows = _group_sum(
                    rows, PRODUCT_FIELD, PAID_FIELD,
                    filters=filters_for(channel="天猫", month="2026-08"), limit=3,
                )
                result.update(
                    actual_rows=[
                        {PRODUCT_FIELD: row[PRODUCT_FIELD], "amount": str(row[PAID_FIELD])}
                        for row in actual_rows
                    ],
                    expected_rows=check["expected_rows"],
                    filters={"channel": "天猫", "month": "2026-08"},
                    field=PAID_FIELD,
                    comparison="exact_ordered_rows",
                    equivalence_scope="top3_returned_rows_only",
                )
                result["passed"] = _compare_rows(
                    actual_rows, check["expected_rows"], tolerance=tolerance
                )
            else:
                result["reason"] = "当前独立计算器不支持该案例的语义/状态核验；需另行人工或专用 oracle"
        except (DataBindingError, KeyError, ValueError) as exc:
            result["passed"] = False
            result["reason"] = str(exc)
        results.append(result)

    existing = {item["case_id"] for item in results}
    for case_id in SUPPORTED_CASE_IDS:
        if case_id not in existing:
            results.append({
                "case_id": case_id,
                "passed": False,
                "missing": True,
                "reason": "黄金案例文档缺少该受支持案例；不能按零失败或零题目宣称通过",
            })
    return results


def _load_profile() -> dict[str, Any]:
    return json.loads(PROFILE_PATH.read_text(encoding="utf-8"))


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="DP-096 固定 CSV 独立答案核验（零模型调用）")
    parser.add_argument("--csv-path", required=True, type=Path)
    parser.add_argument("--cases", type=Path, default=CASES_PATH)
    parser.add_argument("--field", default=NET_SALES_FIELD)
    parser.add_argument("--channel")
    parser.add_argument("--month")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)

    try:
        profile = _load_profile()
        source = profile["source"]
        rows = load_fixed_csv(
            args.csv_path,
            expected_sha256=source["sha256"],
            expected_columns=[field["source_name"] for field in profile["fields"]],
            expected_row_count=source["row_count"],
        )
        filters = filters_for(channel=args.channel, month=args.month)
        total = sum_field(rows, args.field, filters=filters)
        document = json.loads(args.cases.read_text(encoding="utf-8"))
        cases = verify_machine_cases(rows, document)
        supported = [item for item in cases if item["passed"] is not None]
        failed = [item for item in supported if item["passed"] is False]
        missing = [
            item["case_id"] for item in cases if item.get("missing") is True
        ]
        complete_supported_set = len(supported) == len(SUPPORTED_CASE_IDS) and not missing
        report = {
            "ok": not failed and complete_supported_set,
            "source_sha256": source["sha256"],
            "row_count": len(rows),
            "summary": {
                "supported": len(supported),
                "passed": sum(1 for item in supported if item["passed"]),
                "failed": len(failed),
                "missing_supported_case_ids": missing,
                "complete_supported_set": complete_supported_set,
                "not_independently_verified": sum(
                    1 for item in cases if item["passed"] is None
                ),
            },
            "custom_sum": {
                "field": args.field,
                "filters": filters,
                "value": str(total),
            },
            "cases": cases,
            "real_model_calls": 0,
            "note": (
                "passed=null 表示未独立核验，不得计为通过；不比较自然语言问题与实际运行意图。"
                "TC011 为全部返回渠道分组的逐行、有序、等长比较；"
                "TC012～016 仅为 Top 3 返回行的逐行、有序、等长比较，不是全部商品分组等价。"
            ),
        }
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(
                json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
            )
        print(json.dumps({
            key: value for key, value in report.items() if key != "cases"
        }, ensure_ascii=False, indent=2))
        return 1 if failed or not complete_supported_set else 0
    except (OSError, json.JSONDecodeError, DataBindingError) as exc:
        print(json.dumps({
            "ok": False,
            "error": type(exc).__name__,
            "message": str(exc),
            "real_model_calls": 0,
        }, ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
