from __future__ import annotations

import ast
import hashlib
import importlib.util
import json
import os
from decimal import Decimal
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
MODULE_PATH = ROOT / "scripts" / "dp096_independent_check.py"
PROFILE_PATH = ROOT / "evals" / "cases" / "dp096_dataset_profile.json"
CASES_PATH = ROOT / "evals" / "cases" / "eval_cases.json"

spec = importlib.util.spec_from_file_location("dp096_independent_check", MODULE_PATH)
assert spec and spec.loader
check = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check)


def _write_csv(path: Path, rows: list[dict[str, str]], fields: list[str]) -> Path:
    import csv

    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    return path


def _profile() -> dict:
    return json.loads(PROFILE_PATH.read_text(encoding="utf-8"))


def test_wrong_source_hash_is_rejected_before_analysis(tmp_path: Path):
    path = _write_csv(tmp_path / "source.csv", [{"渠道": "天猫"}], ["渠道"])
    with pytest.raises(check.DataBindingError, match="SHA-256"):
        check.load_fixed_csv(path, expected_sha256="0" * 64, expected_columns=["渠道"])


def test_unknown_field_and_missing_filter_cannot_be_silent(tmp_path: Path):
    fields = ["交易日期", "渠道", "商品名称", "商品净销售额(元)", "实付金额(元)"]
    rows = [
        {"交易日期": "2026-08-01", "渠道": "天猫", "商品名称": "A", "商品净销售额(元)": "10.00", "实付金额(元)": "99.00"},
        {"交易日期": "2026-08-02", "渠道": "京东", "商品名称": "B", "商品净销售额(元)": "20.00", "实付金额(元)": "20.00"},
        {"交易日期": "2026-09-01", "渠道": "天猫", "商品名称": "C", "商品净销售额(元)": "40.00", "实付金额(元)": "40.00"},
    ]
    path = _write_csv(tmp_path / "source.csv", rows, fields)
    loaded = check.read_csv(path, expected_columns=fields)

    with pytest.raises(check.DataBindingError, match="字段"):
        check.sum_field(loaded, "不存在的字段", filters=[])

    filtered = check.filters_for(channel="天猫", month="2026-08")
    assert check.sum_field(loaded, "商品净销售额(元)", filters=filtered) == Decimal("10.00")
    without_month = check.filters_for(channel="天猫", month=None)
    assert check.sum_field(loaded, "商品净销售额(元)", filters=without_month) == Decimal("50.00")
    assert check.sum_field(loaded, "商品净销售额(元)", filters=[]) == Decimal("70.00")

    actual = check.sum_field(loaded, "商品净销售额(元)", filters=filtered)
    omitted_filter = check.sum_field(loaded, "商品净销售额(元)", filters=without_month)
    assert not check.decimal_matches(omitted_filter, actual, tolerance=Decimal("0.01"))


def test_wrong_value_field_does_not_match_net_sales_expected(tmp_path: Path):
    fields = ["商品净销售额(元)", "实付金额(元)"]
    path = _write_csv(
        tmp_path / "source.csv",
        [{"商品净销售额(元)": "10.00", "实付金额(元)": "99.00"}],
        fields,
    )
    rows = check.read_csv(path, expected_columns=fields)
    net = check.sum_field(rows, "商品净销售额(元)", filters=[])
    paid = check.sum_field(rows, "实付金额(元)", filters=[])
    assert net == Decimal("10.00")
    assert paid == Decimal("99.00")
    assert not check.decimal_matches(paid, net, tolerance=Decimal("0.01"))


def _synthetic_mapping_rows() -> list[dict[str, str]]:
    return [
        {"交易日期": "2026-08-01", "渠道": "天猫", "商品名称": "A", "商品净销售额(元)": "10.00", "实付金额(元)": "100.00"},
        {"交易日期": "2026-08-02", "渠道": "天猫", "商品名称": "A", "商品净销售额(元)": "20.00", "实付金额(元)": "50.00"},
        {"交易日期": "2026-08-03", "渠道": "天猫", "商品名称": "B", "商品净销售额(元)": "30.00", "实付金额(元)": "90.00"},
        {"交易日期": "2026-08-04", "渠道": "京东", "商品名称": "C", "商品净销售额(元)": "40.00", "实付金额(元)": "1000.00"},
        {"交易日期": "2026-09-01", "渠道": "天猫", "商品名称": "D", "商品净销售额(元)": "50.00", "实付金额(元)": "900.00"},
        {"交易日期": "2026-08-05", "渠道": "天猫", "商品名称": "E", "商品净销售额(元)": "60.00", "实付金额(元)": "80.00"},
    ]


def _controlled_mapping_document() -> dict:
    original = json.loads(CASES_PATH.read_text(encoding="utf-8"))
    selected = set(check.SUPPORTED_CASE_IDS)
    cases = []
    for source_case in original["cases"]:
        if source_case["id"] not in selected:
            continue
        case = json.loads(json.dumps(source_case))
        turn_check = case["turns"][0]["check"]
        if case["id"] == "TC001":
            turn_check["value"] = 6
        elif case["id"] == "TC002":
            turn_check["value"] = 210
        elif case["id"] == "TC011":
            turn_check["expected_rows"] = [["天猫", 170], ["京东", 40]]
        else:
            turn_check["expected_rows"] = [["A", 150], ["B", 90], ["E", 80]]
        cases.append(case)
    assert len(cases) == 8
    return {"cases": cases}


def _by_case(results: list[dict]) -> dict[str, dict]:
    return {item["case_id"]: item for item in results}


def test_supported_cases_declare_exact_comparison_and_top3_scope():
    results = check.verify_machine_cases(
        _synthetic_mapping_rows(), _controlled_mapping_document()
    )
    assert all(item["passed"] is True for item in results)
    assert all(item["comparison"] == "exact_ordered_rows" for item in results if "expected_rows" in item)
    by_id = _by_case(results)
    assert by_id["TC011"]["equivalence_scope"] == "all_returned_groups"
    for case_id in ("TC012", "TC013", "TC014", "TC015", "TC016"):
        assert by_id[case_id]["equivalence_scope"] == "top3_returned_rows_only"


@pytest.mark.parametrize("expected_rows", [[], [["天猫", 170]]])
def test_empty_or_partial_expected_rows_cannot_pass_at_real_entry(expected_rows):
    document = _controlled_mapping_document()
    document["cases"][2]["turns"][0]["check"]["expected_rows"] = expected_rows
    results = check.verify_machine_cases(_synthetic_mapping_rows(), document)
    assert _by_case(results)["TC011"]["passed"] is False


def test_extra_actual_row_cannot_pass_as_prefix_match():
    rows = _synthetic_mapping_rows() + [
        {"交易日期": "2026-08-06", "渠道": "拼多多", "商品名称": "F", "商品净销售额(元)": "5.00", "实付金额(元)": "5.00"}
    ]
    results = check.verify_machine_cases(rows, _controlled_mapping_document())
    assert _by_case(results)["TC011"]["passed"] is False


@pytest.mark.parametrize("mutation", ["wrong_field", "omit_month", "omit_channel"])
def test_tc012_to_tc016_mapping_mutations_fail_real_entry(monkeypatch, mutation: str):
    original_filters = check.filters_for
    if mutation == "wrong_field":
        monkeypatch.setattr(check, "PAID_FIELD", check.NET_SALES_FIELD)
    elif mutation == "omit_month":
        monkeypatch.setattr(
            check,
            "filters_for",
            lambda *, channel=None, month=None: original_filters(channel=channel, month=None),
        )
    else:
        monkeypatch.setattr(
            check,
            "filters_for",
            lambda *, channel=None, month=None: original_filters(channel=None, month=month),
        )

    results = check.verify_machine_cases(
        _synthetic_mapping_rows(), _controlled_mapping_document()
    )
    by_id = _by_case(results)
    for case_id in ("TC012", "TC013", "TC014", "TC015", "TC016"):
        assert by_id[case_id]["passed"] is False, (mutation, case_id)


def test_missing_supported_cases_are_failures_not_zero_supported_success():
    results = check.verify_machine_cases(_synthetic_mapping_rows(), {"cases": []})
    assert len(results) == len(check.SUPPORTED_CASE_IDS)
    assert {item["case_id"] for item in results} == set(check.SUPPORTED_CASE_IDS)
    assert all(item["passed"] is False for item in results)
    assert all("缺少" in item["reason"] for item in results)
    assert all(item["missing"] is True for item in results)
    assert all(item.get("comparison") is None for item in results)


def test_independent_calculator_does_not_import_production_or_sql_stack():
    tree = ast.parse(MODULE_PATH.read_text(encoding="utf-8"))
    imported: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.append(node.module)
    forbidden = [
        name for name in imported
        if name == "datapilot" or name.startswith("datapilot.")
        or name in {"pandas", "sqlalchemy"}
        or name.startswith("datapilot.infrastructure")
    ]
    assert forbidden == []


def _fixed_csv_from_environment() -> Path | None:
    value = os.environ.get("DP096_CSV_PATH")
    if not value:
        return None
    path = Path(value)
    if not path.is_absolute():
        path = ROOT / path
    return path if path.is_file() else None


@pytest.mark.skipif(
    _fixed_csv_from_environment() is None,
    reason="未提供 DP096_CSV_PATH；固定 CSV 不入 Git，真实数据核验需组织者显式提供路径",
)
def test_real_fixed_csv_matches_original_machine_case_expectations():
    profile = _profile()
    source = profile["source"]
    path = _fixed_csv_from_environment()
    assert path is not None
    assert hashlib.sha256(path.read_bytes()).hexdigest() == source["sha256"]

    rows = check.load_fixed_csv(
        path,
        expected_sha256=source["sha256"],
        expected_columns=[field["source_name"] for field in profile["fields"]],
        expected_row_count=source["row_count"],
    )
    assert len(rows) == 10_000

    document = json.loads(CASES_PATH.read_text(encoding="utf-8"))
    results = check.verify_machine_cases(rows, document)
    failed = [item for item in results if item["passed"] is False]
    assert failed == []
    by_id = {item["case_id"]: item for item in results}
    assert len(by_id) == 16
    assert by_id["TC003"]["passed"] is None
    assert "不支持" in by_id["TC003"]["reason"]
    assert by_id["TC001"]["actual"] == 10_000
    assert Decimal(str(by_id["TC002"]["actual"])) == Decimal("1764498.46")
    assert [row["渠道"] for row in by_id["TC011"]["actual_rows"]] == [
        "淘宝", "天猫", "京东", "抖音商城", "拼多多", "自营商城",
    ]
    assert [row["商品名称"] for row in by_id["TC012"]["actual_rows"]] == [
        "轻薄羽绒服", "纯棉四件套", "机械键盘",
    ]
