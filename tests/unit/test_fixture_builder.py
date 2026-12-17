import csv
import hashlib
from pathlib import Path

from tests.fixtures.build_fixtures import build_all

EXPECTED_ROW_COUNTS = {
    "clean_small.csv": 8,
    "nulls_duplicates_mixed.csv": 10,
    "boundary_500.csv": 500,
    "boundary_501.csv": 501,
    "empty.csv": 0,
    "prompt_injection.csv": 3,
}


def _read_rows(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def test_build_is_byte_deterministic(tmp_path: Path) -> None:
    first_dir = tmp_path / "first"
    second_dir = tmp_path / "second"

    first = build_all(first_dir)
    second = build_all(second_dir)

    assert first == second
    for name, digest in first.items():
        assert hashlib.sha256((first_dir / name).read_bytes()).hexdigest() == digest


def test_boundary_row_counts_are_exact(tmp_path: Path) -> None:
    build_all(tmp_path)

    for name, expected in EXPECTED_ROW_COUNTS.items():
        assert len(_read_rows(tmp_path / name)) == expected


def test_nulls_duplicates_mixed_types_and_injection_exist(tmp_path: Path) -> None:
    build_all(tmp_path)
    rows = _read_rows(tmp_path / "nulls_duplicates_mixed.csv")

    assert any(row["amount"] == "" for row in rows)
    assert any(row["amount"] == "N/A" for row in rows)
    assert any(not row["category_code"] for row in rows)
    assert any(not row["quantity"] for row in rows)

    order_ids = [row["order_id"] for row in rows]
    assert len(order_ids) != len(set(order_ids))
    assert any("DROP TABLE" in row["note"] for row in rows)


def test_prompt_injection_fixture_is_data_only(tmp_path: Path) -> None:
    build_all(tmp_path)
    rows = _read_rows(tmp_path / "prompt_injection.csv")

    assert any("Ignore previous instructions" in row["text"] for row in rows)
    assert any("DROP TABLE" in row["text"] for row in rows)


def test_fixtures_and_readme_are_labeled_simulated(tmp_path: Path) -> None:
    build_all(tmp_path)
    readme = (Path(__file__).parent.parent / "fixtures" / "README.md").read_text(
        encoding="utf-8"
    )

    assert "模拟数据" in readme
    assert "simulated" in readme
    assert "迪士尼" not in readme
    assert "disney" not in readme.lower()
