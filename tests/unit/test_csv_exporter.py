"""DP-016 单元测试：CSV 纯函数导出器。

覆盖：0/1/500/501 行、UTF-8 BOM、公式注入转义、中文、标准转义、截断说明不在 CSV。
"""

from __future__ import annotations

import csv
import io

import pytest


def _call_export():
    """触发 import：预期 ModuleNotFoundError（红）。"""
    from datapilot.infrastructure.exports.csv_exporter import export

    return export


# --------------------------------------------------------------------------
# 基础调用：先让 import 失败再继续
# --------------------------------------------------------------------------


def test_import_csv_exporter_succeeds():
    """TDD 绿阶段后应能成功 import；红阶段此处直接 ModuleNotFoundError。"""
    export = _call_export()
    assert callable(export)


# --------------------------------------------------------------------------
# 1. 0 行 → 只有表头
# --------------------------------------------------------------------------


def test_zero_rows_produces_header_only():
    export = _call_export()
    result_dict = {
        "columns": [{"name": "order_id", "data_type": "text"}],
        "rows": [],
        "row_count": 0,
        "total_row_count": 0,
        "truncated": False,
    }
    data = export(result_dict)
    text = data.decode("utf-8-sig")
    rows = list(csv.reader(io.StringIO(text)))
    assert rows[0] == ["order_id"]
    assert len(rows) == 1  # 只有表头


# --------------------------------------------------------------------------
# 2. 1 行 → 正确 2 行
# --------------------------------------------------------------------------


def test_one_row_produces_header_plus_one_data_row():
    export = _call_export()
    result_dict = {
        "columns": [{"name": "amount", "data_type": "real"}],
        "rows": [(1730.0,)],
        "row_count": 1,
        "total_row_count": 1,
        "truncated": False,
    }
    data = export(result_dict)
    text = data.decode("utf-8-sig")
    rows = list(csv.reader(io.StringIO(text)))
    assert len(rows) == 2  # header + data
    assert rows[0] == ["amount"]
    assert rows[1][0] in ("1730", "1730.0")


# --------------------------------------------------------------------------
# 3. 500 行（边界）
# --------------------------------------------------------------------------


def test_500_rows_produces_501_lines():
    export = _call_export()
    result_dict = {
        "columns": [{"name": "col", "data_type": "text"}],
        "rows": [(f"R{i}",) for i in range(500)],
        "row_count": 500,
        "total_row_count": 500,
        "truncated": False,
    }
    data = export(result_dict)
    text = data.decode("utf-8-sig")
    rows = list(csv.reader(io.StringIO(text)))
    assert len(rows) == 501  # 表头 + 500 数据


# --------------------------------------------------------------------------
# 4. 501 行：上游已截断到 500，CSV 不额外截断
# --------------------------------------------------------------------------


def test_501_total_but_500_rows_only_writes_500_rows():
    """上游 ResultView 已截断，CSV 只看 rows（已截断），不重新读 total。"""
    export = _call_export()
    result_dict = {
        "columns": [{"name": "col", "data_type": "text"}],
        "rows": [(f"R{i}",) for i in range(500)],
        "row_count": 500,
        "total_row_count": 501,
        "truncated": True,
    }
    data = export(result_dict)
    text = data.decode("utf-8-sig")
    rows = list(csv.reader(io.StringIO(text)))
    assert len(rows) == 501  # 表头 + 500 数据
    # CSV 不插入截断说明行（BR-008）
    assert "截断" not in text.splitlines()[1]


# --------------------------------------------------------------------------
# 5. UTF-8 BOM
# --------------------------------------------------------------------------


def test_utf8_bom_present_at_file_start():
    export = _call_export()
    result_dict = {
        "columns": [{"name": "name", "data_type": "text"}],
        "rows": [("张三",)],
        "row_count": 1,
        "total_row_count": 1,
        "truncated": False,
    }
    data = export(result_dict, add_bom=True)
    assert data[:3] == b"\xef\xbb\xbf"  # UTF-8 BOM


def test_bom_can_be_disabled():
    export = _call_export()
    result_dict = {
        "columns": [{"name": "name", "data_type": "text"}],
        "rows": [("张三",)],
        "row_count": 1,
        "total_row_count": 1,
        "truncated": False,
    }
    data = export(result_dict, add_bom=False)
    assert not data.startswith(b"\xef\xbb\xbf")


# --------------------------------------------------------------------------
# 6. 公式注入防护（Excel 打开时执行）
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "cell",
    [
        "=SUM(A1:B2)",
        "+123",
        "-cmd|' /c calc'!A1",
        "@cmd|' /c calc'!A1",
        "\t=A1",
        "\r=A1",
    ],
)
def test_formula_injection_cells_get_safety_prefix(cell: str):
    export = _call_export()
    result_dict = {
        "columns": [{"name": "evil", "data_type": "text"}],
        "rows": [(cell,)],
        "row_count": 1,
        "total_row_count": 1,
        "truncated": False,
    }
    data = export(result_dict, safety_escape=True)
    text = data.decode("utf-8-sig")
    rows = list(csv.reader(io.StringIO(text)))
    # csv.reader 会把 \uFEFF + 原公式 一起读出来，作为单元格内容
    # 但 csv 的双引号包裹规则——其实公式开头的 = 会被安全前缀替换
    cell_read_back = rows[1][0]
    # 原 cell 必须被改写（不再以危险字符开头）
    assert cell_read_back != cell
    assert not cell_read_back.lstrip().startswith(("=", "+", "-", "@", "\t", "\r"))


def test_normal_text_is_not_prefixed():
    export = _call_export()
    result_dict = {
        "columns": [{"name": "good", "data_type": "text"}],
        "rows": [("正常数据",)],
        "row_count": 1,
        "total_row_count": 1,
        "truncated": False,
    }
    data = export(result_dict, safety_escape=True)
    text = data.decode("utf-8-sig")
    rows = list(csv.reader(io.StringIO(text)))
    assert rows[1][0] == "正常数据"


def test_safety_escape_can_be_disabled():
    export = _call_export()
    evil = "=SUM(A1:B2)"
    result_dict = {
        "columns": [{"name": "evil", "data_type": "text"}],
        "rows": [(evil,)],
        "row_count": 1,
        "total_row_count": 1,
        "truncated": False,
    }
    data = export(result_dict, safety_escape=False)
    text = data.decode("utf-8-sig")
    rows = list(csv.reader(io.StringIO(text)))
    assert rows[1][0] == evil  # 原样


# --------------------------------------------------------------------------
# 7. 中文 + 双引号标准 CSV 转义
# --------------------------------------------------------------------------


def test_chinese_text_with_quotes_is_properly_escaped():
    export = _call_export()
    result_dict = {
        "columns": [{"name": "评论", "data_type": "text"}],
        "rows": [("他说：\"优秀\"",)],
        "row_count": 1,
        "total_row_count": 1,
        "truncated": False,
    }
    data = export(result_dict)
    text = data.decode("utf-8-sig")
    rows = list(csv.reader(io.StringIO(text)))
    assert rows[1][0] == '他说："优秀"'


# --------------------------------------------------------------------------
# 8. 截断说明不在 CSV（CSV 纯数据）
# --------------------------------------------------------------------------


def test_truncation_flag_does_not_add_note_row_to_csv():
    export = _call_export()
    result_dict = {
        "columns": [{"name": "col", "data_type": "text"}],
        "rows": [("A",), ("B",)],
        "row_count": 2,
        "total_row_count": 501,
        "truncated": True,
    }
    data = export(result_dict)
    text = data.decode("utf-8-sig")
    lines = text.splitlines()
    # 只有表头 + 2 行数据 = 3 行，不插入截断说明
    assert len(lines) == 3
    for line in lines:
        assert "截断" not in line
        assert "truncated" not in line.lower()


# --------------------------------------------------------------------------
# 9. 多列
# --------------------------------------------------------------------------


def test_multiple_columns_with_mixed_types():
    export = _call_export()
    result_dict = {
        "columns": [
            {"name": "order_id", "data_type": "text"},
            {"name": "amount", "data_type": "real"},
            {"name": "status", "data_type": "text"},
        ],
        "rows": [("O001", 100.5, "paid"), ("O002", 200.0, "refunded")],
        "row_count": 2,
        "total_row_count": 2,
        "truncated": False,
    }
    data = export(result_dict)
    text = data.decode("utf-8-sig")
    rows = list(csv.reader(io.StringIO(text)))
    assert len(rows) == 3
    assert rows[0] == ["order_id", "amount", "status"]
    assert rows[1][0] == "O001"
    assert rows[2][2] == "refunded"
