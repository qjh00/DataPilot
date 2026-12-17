"""DP-023(a) Excel 解析 pandas 弃用告警回归测试（TDD：先红后绿）。

SpecDD 依据：specs/11-increment-prd-v0.2.md DP-023(a)。
目标：Excel 工作表检查路径不得触发 Pandas4Warning 等 pandas 弃用告警，
行为（工作表信息、隐藏表标记、行列估算）保持不变。
"""
from __future__ import annotations

import warnings
from pathlib import Path

import pytest

from datapilot.infrastructure.parsing.excel_parser import list_worksheets

FIXTURES = Path(__file__).parent.parent / "fixtures" / "generated"


def _require_excel_fixtures() -> None:
    if not (FIXTURES / "multi_sheet.xlsx").exists():
        pytest.skip("运行 build_fixtures.py 生成 Excel 夹具")


def _pandas_warnings(caught):
    return [
        w
        for w in caught
        if "Pandas" in getattr(w.category, "__name__", "")
        or "pandas" in getattr(w.category, "__module__", "")
    ]


def test_list_worksheets_emits_no_pandas_deprecation_warning():
    _require_excel_fixtures()
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        infos = list_worksheets(FIXTURES / "multi_sheet.xlsx")

    assert _pandas_warnings(caught) == []
    assert len(infos) >= 2


def test_single_sheet_list_worksheets_no_warnings():
    _require_excel_fixtures()
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        infos = list_worksheets(FIXTURES / "single_sheet.xlsx")

    assert _pandas_warnings(caught) == []
    assert len(infos) == 1
