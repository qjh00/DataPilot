import json
from pathlib import Path

from tests.oracle.independent_calculator import calculate, sum_numeric_field

GOLDEN_DIR = Path(__file__).resolve().parents[1] / "golden"


def _cases() -> list[dict]:
    payload = json.loads(
        (GOLDEN_DIR / "raw_field_cases.json").read_text(encoding="utf-8")
    )
    return payload["cases"]


def test_all_golden_answers_match_independent_calculator(built_fixtures) -> None:
    fixture_dir, _ = built_fixtures

    for case in _cases():
        result = calculate(case, fixture_dir)
        expected = case["expected"]

        assert result.columns == expected["columns"], case["case_id"]
        assert result.total_row_count == expected["total_row_count"], case["case_id"]
        assert result.truncated is expected["truncated"], case["case_id"]

        if "rows" in expected:
            assert result.rows == expected["rows"], case["case_id"]

        if "row_count" in expected:
            assert len(result.rows) == expected["row_count"], case["case_id"]

        if "first_row" in expected:
            assert result.rows[0] == expected["first_row"], case["case_id"]

        if "last_row" in expected:
            assert result.rows[-1] == expected["last_row"], case["case_id"]

        if "page_sum" in expected:
            assert (
                sum_numeric_field(result.rows, "amount")
                == expected["page_sum"]
            ), case["case_id"]

        if "chart" in case:
            chart = case["chart"]
            points = [
                {"x": row[chart["x"]], "y": row[chart["y"]]}
                for row in result.rows
            ]
            assert points == chart["points"], case["case_id"]

        if "export" in case:
            export = case["export"]
            assert result.columns == export["columns"], case["case_id"]
            assert len(result.rows) == export["row_count"], case["case_id"]
