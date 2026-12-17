import csv
import json
from pathlib import Path

from tests.oracle.independent_calculator import calculate, sum_numeric_field

GOLDEN_DIR = Path(__file__).resolve().parents[1] / "golden"


def _cases() -> dict[str, dict]:
    payload = json.loads(
        (GOLDEN_DIR / "raw_field_cases.json").read_text(encoding="utf-8")
    )
    return {case["case_id"]: case for case in payload["cases"]}


def test_clean_small_hand_calculated_sum(built_fixtures) -> None:
    fixture_dir, _ = built_fixtures
    result = calculate(_cases()["RAW-001"], fixture_dir)

    assert result.columns == ["sum_amount"]
    assert result.rows == [{"sum_amount": "1730.00"}]
    assert result.total_row_count == 1
    assert result.truncated is False


def test_null_amounts_are_excluded_from_sum(built_fixtures) -> None:
    fixture_dir, _ = built_fixtures
    result = calculate(_cases()["RAW-006"], fixture_dir)

    assert result.rows == [{"sum_amount": "2050.50"}]


def test_duplicate_order_ids_are_kept_but_distinct_count_differs(
    built_fixtures,
) -> None:
    fixture_dir, _ = built_fixtures
    cases = _cases()

    rows = calculate(cases["RAW-007"], fixture_dir).rows
    distinct = calculate(cases["RAW-008"], fixture_dir).rows

    assert rows == [{"count": 9}]
    assert distinct == [{"count_distinct_order_id": 9}]


def test_boundary_500_is_not_truncated(built_fixtures) -> None:
    fixture_dir, _ = built_fixtures
    result = calculate(_cases()["RAW-011"], fixture_dir)

    assert len(result.rows) == 500
    assert result.total_row_count == 500
    assert result.truncated is False
    assert sum_numeric_field(result.rows, "amount") == "125250.00"


def test_boundary_501_returns_only_500_rows(built_fixtures) -> None:
    fixture_dir, _ = built_fixtures
    result = calculate(_cases()["RAW-012"], fixture_dir)

    assert len(result.rows) == 500
    assert result.total_row_count == 501
    assert result.truncated is True
    assert sum_numeric_field(result.rows, "amount") == "125250.00"


def test_mutating_one_row_changes_answer_and_hash(built_fixtures, tmp_path: Path) -> None:
    fixture_dir, _ = built_fixtures
    case = _cases()["RAW-001"]
    original = calculate(case, fixture_dir)

    mutated_dir = tmp_path / "mutated"
    mutated_dir.mkdir()
    source = fixture_dir / "clean_small.csv"
    target = mutated_dir / "clean_small.csv"

    with source.open("r", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        fieldnames = reader.fieldnames or []
        rows = list(reader)

    for row in rows:
        if row["order_id"] == "A001":
            row["amount"] = "201.00"

    with target.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)

    mutated = calculate(case, mutated_dir)

    assert mutated.rows == [{"sum_amount": "1731.00"}]
    assert mutated.result_hash != original.result_hash


def test_calculator_does_not_import_production_modules() -> None:
    source = (
        Path(__file__).resolve().parents[1] / "oracle" / "independent_calculator.py"
    ).read_text(encoding="utf-8")

    assert "datapilot" not in source
    assert "pandas" not in source
    assert "sqlalchemy" not in source
    assert "QueryBuilder" not in source
    assert "QueryWorker" not in source
