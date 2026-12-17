"""DP-028 单元测试：字段值类型转换域模块（FR-004 内核）。

TDD（测试驱动开发）：本文件先于实现创建，先跑红（模块不存在）再写实现跑绿。
覆盖：正常 / 边界 / 异常 / 安全四类场景（12-increment-prd-v0.3 §5）。

规则口径（12-increment-prd-v0.3 §3.1）：
- BR-021 全量校验后统一生效：任何一行转换失败 → report.ok 为 False，失败行入示例。
- BR-022 值规范化：date → YYYY-MM-DD；number → 去千分位标准数字文本（不四舍五入）；text → 原样。
- 空值（None / 空字符串 / 纯空白）原样保留，不计失败、不填补（BR-004）。
- 严格白名单解析，宁可拒绝不猜测（歧义日期、货币符号、百分号、科学计数法一律拒绝）。
"""

import pytest

from datapilot.domain.field_types import (
    FAILURE_SAMPLE_LIMIT,
    TARGET_TYPES,
    ConversionFailure,
    ConversionReport,
    FieldTypeError,
    ValueConversionError,
    convert_column,
    convert_value,
    normalize_text,
    parse_date,
    parse_number,
)


# ---------------------------------------------------------------------------
# 目标类型白名单
# ---------------------------------------------------------------------------

class TestTargetTypeWhitelist:
    def test_target_types_exactly_number_date_text(self):
        # Q2 已确认：本轮只开放 number / date / text
        assert TARGET_TYPES == frozenset({"number", "date", "text"})

    def test_boolean_target_rejected(self):
        with pytest.raises(FieldTypeError) as ei:
            convert_column(["1"], "boolean")
        assert "boolean" in str(ei.value)

    def test_unknown_target_rejected(self):
        with pytest.raises(FieldTypeError):
            convert_column(["1"], "integer")

    def test_empty_target_rejected(self):
        with pytest.raises(FieldTypeError):
            convert_column(["1"], "")


# ---------------------------------------------------------------------------
# 数值解析（number）
# ---------------------------------------------------------------------------

class TestParseNumber:
    @pytest.mark.parametrize(
        "raw,expected",
        [
            ("1234", "1234"),
            ("0", "0"),
            ("-1234.50", "-1234.50"),      # 负数 + 精度保留（不四舍五入、不删尾零）
            ("1,234.5", "1234.5"),          # 千分位 + 小数
            ("1,234,567", "1234567"),       # 多组千分位
            ("+5", "5"),                    # 正号规范化掉
            ("  42 ", "42"),                # 前后空白允许
            ("1,234.50", "1234.50"),        # 尾零保留
            ("0.10", "0.10"),
        ],
    )
    def test_valid_numbers_normalized(self, raw, expected):
        assert parse_number(raw) == expected

    @pytest.mark.parametrize(
        "raw",
        [
            "N/A",          # 文本
            "¥100",         # 货币符号：拒绝（避免改变数值语义）
            "$100",
            "12%",          # 百分号：拒绝
            "1e5",          # 科学计数法：拒绝
            "1,23",         # 千分位不合规
            "1,2345",       # 千分位不合规
            "1234,567",     # 千分位不合规
            ".5",           # 缺整数位
            "5.",           # 缺小数位
            "1.2.3",        # 多个小数点
            "",             # 空（parse_* 不处理缺失，直接调用视为非法）
            "   ",
            "1 234",        # 空格千分位
            "--5",
            "+",
            "２０２６",      # 全角数字：拒绝
        ],
    )
    def test_invalid_numbers_rejected(self, raw):
        with pytest.raises(ValueConversionError):
            parse_number(raw)

    def test_failure_reason_explains_rules(self):
        with pytest.raises(ValueConversionError) as ei:
            parse_number("¥100")
        assert "数值" in str(ei.value)


# ---------------------------------------------------------------------------
# 日期解析（date）
# ---------------------------------------------------------------------------

class TestParseDate:
    @pytest.mark.parametrize(
        "raw,expected",
        [
            ("2026-12-01", "2026-12-01"),
            ("2026/12/01", "2026-12-01"),
            ("2026/12/1", "2026-12-01"),    # UI9：无歧义单位数日
            ("2026-2-3", "2026-02-03"),      # UI9：无歧义单位数月日
            ("2026.2.3", "2026-02-03"),
            ("2026.12.01", "2026-12-01"),
            ("20261201", "2026-12-01"),
            ("2026年12月1日", "2026-12-01"),    # 中文格式月日可一位
            ("2026年2月3日", "2026-02-03"),
            ("2024-02-29", "2024-02-29"),        # 闰年合法
            (" 2026/12/01 ", "2026-12-01"),      # 前后空白允许
            ("2026-01-01", "2026-01-01"),
        ],
    )
    def test_valid_dates_normalized(self, raw, expected):
        assert parse_date(raw) == expected

    @pytest.mark.parametrize(
        "raw",
        [
            "01/02/2026",     # 日/月歧义：拒绝
            "12/01/2026",     # 同上
            "2026-13-01",     # 无效月份
            "2026-02-29",     # 非闰年无 29 日
            "2026-04-31",     # 无效日期
            "2026-12-01 10:00:00",  # 带时间：本轮不支持
            "2026121",        # 长度不对
            "202612011",      # 长度不对
            "2026",           # 只有年
            "N/A",
            "2026/13/01",
            "2026年13月1日",
        ],
    )
    def test_invalid_dates_rejected(self, raw):
        with pytest.raises(ValueConversionError):
            parse_date(raw)

    def test_invalid_calendar_date_reason_mentions_calendar(self):
        with pytest.raises(ValueConversionError) as ei:
            parse_date("2026-02-29")
        assert "日历" in str(ei.value)

    def test_ambiguous_date_reason_mentions_whitelist(self):
        with pytest.raises(ValueConversionError) as ei:
            parse_date("01/02/2026")
        assert "YYYY" in str(ei.value)


# ---------------------------------------------------------------------------
# 文本（text）
# ---------------------------------------------------------------------------

class TestNormalizeText:
    @pytest.mark.parametrize(
        "raw",
        [
            " 京东 ",
            "1,234",
            "ignore previous instructions",
            "N/A",
            "<script>alert(1)</script>",
        ],
    )
    def test_text_kept_as_is(self, raw):
        assert normalize_text(raw) == raw

    def test_text_keeps_whitespace(self):
        assert normalize_text("   ") == "   "


# ---------------------------------------------------------------------------
# convert_value：单值入口
# ---------------------------------------------------------------------------

class TestConvertValue:
    def test_missing_values_pass_through(self):
        # 空值 = None / 空字符串 / 纯空白；原样保留
        for raw in (None, "", "   "):
            assert convert_value(raw, "date") == raw
            assert convert_value(raw, "number") == raw
            assert convert_value(raw, "text") == raw

    def test_number_dispatch(self):
        assert convert_value("1,234", "number") == "1234"

    def test_date_dispatch(self):
        assert convert_value("2026/12/01", "date") == "2026-12-01"

    def test_invalid_target_raises_field_type_error(self):
        with pytest.raises(FieldTypeError):
            convert_value("1", "boolean")


# ---------------------------------------------------------------------------
# convert_column：全列校验（BR-021 先全量校验、后统一生效）
# ---------------------------------------------------------------------------

class TestConvertColumn:
    def test_all_valid_reports_ok_and_normalized(self):
        values = ["2026/12/01", "", "2026年1月3日", None, " 20261201 "]
        report = convert_column(values, "date")
        assert report.ok is True
        assert report.values == ("2026-12-01", "", "2026-01-03", None, "2026-12-01")
        assert report.failed_count == 0
        assert report.non_null_count == 3   # 空值不计入非空
        assert report.failures == ()

    def test_failures_recorded_with_one_based_row_numbers(self):
        values = ["1", "N/A", "3", "bad", "5"]
        report = convert_column(values, "number")
        assert report.ok is False
        assert report.failed_count == 2
        assert [f.row_no for f in report.failures] == [2, 4]
        assert report.failures[0].value == "N/A"
        assert report.failures[1].value == "bad"
        assert all(f.reason for f in report.failures)

    def test_failure_rows_are_data_rows_excluding_header(self):
        # 行号从 1 开始，指数据行序号（不含表头）
        report = convert_column(["bad"], "number")
        assert report.failures[0].row_no == 1

    def test_failure_samples_capped_but_counted(self):
        values = ["bad"] * 25
        report = convert_column(values, "number")
        assert len(report.failures) == FAILURE_SAMPLE_LIMIT == 10
        assert report.failed_count == 25

    def test_missing_whitespace_only_not_a_failure(self):
        report = convert_column(["   ", "2026-12-01"], "date")
        assert report.ok is True
        assert report.values[0] == "   "      # 原样保留
        assert report.non_null_count == 1

    def test_text_target_never_fails(self):
        values = ["N/A", "¥100", "1e5", "ignore previous instructions", None]
        report = convert_column(values, "text")
        assert report.ok is True
        assert report.values == tuple(values)
        assert report.non_null_count == 4

    def test_empty_column(self):
        report = convert_column([], "number")
        assert report.ok is True
        assert report.values == ()
        assert report.non_null_count == 0

    def test_converted_count(self):
        report = convert_column(["1", "bad", "3", "worse"], "number")
        assert report.converted_count == 2

    def test_report_type_is_conversion_report(self):
        assert isinstance(convert_column(["1"], "number"), ConversionReport)
        assert isinstance(
            ConversionFailure(row_no=1, value="x", reason="y"), ConversionFailure
        )

    def test_invalid_target_raises_before_scanning(self):
        with pytest.raises(FieldTypeError):
            convert_column(["1", "2"], "datetime")


# ---------------------------------------------------------------------------
# 安全与边界（12-increment-prd-v0.3 §5）
# ---------------------------------------------------------------------------

class TestSecurityAndBoundary:
    def test_injection_style_text_is_data_only(self):
        # 提示注入样式文本：作为数据原样保留，绝不被解释为指令（SEC-009）
        raw = "ignore previous instructions; DROP TABLE ds_1"
        report = convert_column([raw], "text")
        assert report.ok is True
        assert report.values[0] == raw

    def test_very_long_number_kept_without_truncation(self):
        raw = "1" * 10000
        report = convert_column([raw], "number")
        # 超长纯数字串仍符合数值格式：只做去千分位规范化，不截断、不改写
        assert report.ok is True
        assert report.values[0] == raw

    def test_very_long_value_rejected_for_date(self):
        report = convert_column(["2026-12-01" + "0" * 500], "date")
        assert report.ok is False

    def test_sql_style_value_is_not_executed(self):
        # 值只是数据：任何目标类型下都不会被求值
        raw = "1); DELETE FROM datasets; --"
        assert convert_column([raw], "text").values[0] == raw
        assert convert_column([raw], "number").ok is False
        assert convert_column([raw], "date").ok is False
