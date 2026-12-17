"""Excel 解析器单元测试（TDD 绿灯）。"""

from __future__ import annotations

from pathlib import Path

import pytest

from datapilot.infrastructure.parsing.excel_parser import (
    ExcelInspectionError,
    inspect_excel,
    iter_excel_rows,
    list_worksheets,
)

FIXTURES = Path(__file__).parent.parent / "fixtures" / "generated"


def _require_excel_fixtures() -> None:
    multi = FIXTURES / "multi_sheet.xlsx"
    if not multi.exists():
        pytest.skip("运行 build_fixtures.py 生成 Excel 夹具")


class TestListWorksheets:
    def test_multi_sheet_lists_all(self) -> None:
        _require_excel_fixtures()
        sheets = list_worksheets(FIXTURES / "multi_sheet.xlsx")
        names = {s.name for s in sheets}
        assert names == {"Orders", "Refunds", "HiddenData"}

    def test_hidden_sheet_flag(self) -> None:
        _require_excel_fixtures()
        sheets = list_worksheets(FIXTURES / "multi_sheet.xlsx")
        hidden = {s.name for s in sheets if s.hidden}
        assert hidden == {"HiddenData"}

    def test_single_sheet(self) -> None:
        _require_excel_fixtures()
        sheets = list_worksheets(FIXTURES / "single_sheet.xlsx")
        assert len(sheets) == 1
        assert sheets[0].name == "Data"

    def test_fake_excel_rejected(self) -> None:
        _require_excel_fixtures()
        with pytest.raises(ExcelInspectionError) as excinfo:
            list_worksheets(FIXTURES / "fake_excel.xlsx")
        assert excinfo.value.code in ("EXCEL_PARSE_ERROR", "EXCEL_CORRUPTED")

    def test_xls_old_format_rejected(self, tmp_path: Path) -> None:
        xls = tmp_path / "old.xls"
        xls.write_bytes(b"fake OLE")
        with pytest.raises(ExcelInspectionError) as excinfo:
            list_worksheets(xls)
        assert excinfo.value.code == "UNSUPPORTED_FILE"


class TestInspectExcel:
    def test_headers_detected(self) -> None:
        _require_excel_fixtures()
        result = inspect_excel(FIXTURES / "multi_sheet.xlsx", "Orders")
        assert result.headers == [
            "order_id", "order_date", "channel", "amount", "status",
        ]
        assert result.row_count == 5
        assert result.column_count == 5

    def test_quality_stats(self) -> None:
        _require_excel_fixtures()
        result = inspect_excel(FIXTURES / "multi_sheet.xlsx", "Orders")
        # amount 列第 4 行是空 → missing_count=1
        amount_col = next(c for c in result.columns if c.name == "amount")
        assert amount_col.missing_count == 1
        assert amount_col.non_null_count == 4

    def test_invalid_sheet_name(self) -> None:
        _require_excel_fixtures()
        with pytest.raises(ExcelInspectionError) as excinfo:
            inspect_excel(FIXTURES / "multi_sheet.xlsx", "DoesNotExist")
        assert excinfo.value.code == "EXCEL_SHEET_NOT_FOUND"
        assert "available_sheets" in (excinfo.value.details or {})


class TestIterExcelRows:
    def test_iter_yields_rows(self) -> None:
        _require_excel_fixtures()
        headers = ["order_id", "order_date", "channel", "amount", "status"]
        all_rows: list[tuple[str | None, ...]] = []
        for chunk in iter_excel_rows(
            FIXTURES / "multi_sheet.xlsx", sheet_name="Orders", headers=headers,
        ):
            all_rows.extend(chunk)
        assert len(all_rows) == 5
        # 第 4 行 amount 应为 None
        row4 = all_rows[3]
        assert row4[3] is None  # amount
