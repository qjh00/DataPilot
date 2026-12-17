import json
from pathlib import Path

GOLDEN_DIR = Path(__file__).resolve().parents[1] / "golden"


def _load(name: str) -> dict:
    return json.loads((GOLDEN_DIR / name).read_text(encoding="utf-8"))


def test_schema_declares_simulated_data_and_limits(built_fixtures) -> None:
    schema = _load("schema.json")
    fixture_dir, _ = built_fixtures

    assert schema["data_classification"] == "simulated"
    assert schema["data_classification_label"] == "模拟数据"
    assert schema["limits"]["page_rows"] == 500
    assert schema["limits"]["truncation_threshold"] == 501

    for filename, config in schema["fixtures"].items():
        assert (fixture_dir / filename).is_file()
        assert config["row_count"] >= 0
        assert config["columns"]


def test_raw_cases_have_unique_ids_and_valid_fixtures() -> None:
    payload = _load("raw_field_cases.json")
    schema = _load("schema.json")
    cases = payload["cases"]

    ids = [case["case_id"] for case in cases]
    assert len(ids) == len(set(ids))

    for case in cases:
        assert case["fixture"] in schema["fixtures"]
        assert case["question"].strip()
        assert case["calculation_notes"].strip()
        assert case["query"]
        assert case["expected"]["columns"]
        assert "total_row_count" in case["expected"]
        assert "truncated" in case["expected"]


def test_security_cases_are_explicit_and_not_skipped() -> None:
    payload = _load("security_cases.json")
    allowed = {"reject", "treat_as_data", "reject_output"}

    sql_cases = payload["dangerous_sql"]
    path_cases = payload["path_cases"]
    prompt_cases = payload["prompt_injection"]

    assert sql_cases
    assert path_cases
    assert prompt_cases
    assert all(case["expected"] == "reject" for case in sql_cases)
    assert all(case["expected"] == "reject" for case in path_cases)
    assert all(case["expected"] in allowed for case in prompt_cases)

    all_cases = sql_cases + path_cases + prompt_cases
    ids = [case["case_id"] for case in all_cases]
    assert len(ids) == len(set(ids))

    for case in all_cases:
        assert case["category"].strip()


def test_chart_and_export_contracts_exist() -> None:
    payload = _load("raw_field_cases.json")
    cases = {case["case_id"]: case for case in payload["cases"]}

    chart = cases["RAW-016"]["chart"]
    assert chart["kind"] == "bar"
    assert chart["x"] == "category_code"
    assert chart["y"] == "sum_amount"
    assert len(chart["points"]) == 3

    export = cases["RAW-015"]["export"]
    assert export["format"] == "csv"
    assert export["row_count"] == 8
    assert export["columns"]


def test_no_disney_terms_in_test_assets() -> None:
    for path in GOLDEN_DIR.glob("*.json"):
        text = path.read_text(encoding="utf-8").lower()
        assert "disney" not in text
        assert "迪士尼" not in text
