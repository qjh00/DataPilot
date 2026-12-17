"""DP-028 字段值类型转换域模块（FR-004 内核，纯函数，无 IO）。

用途：字段类型手动修正时，把某一列的原始文本值按目标类型做「校验 + 规范化」。
输入来自分析库内部表（全部以 TEXT 存储的单元格字符串），不接受模型输出、不执行 SQL。

规则口径（12-increment-prd-v0.3-field-type.md §3.1）：
1. BR-021 先全量校验、后统一生效：convert_column 收集全部失败行，调用方必须在
   report.ok 为真时才落库，杜绝部分转换 / 静默跳过坏行。
2. BR-022 值规范化：date → YYYY-MM-DD；number → 去千分位的标准数字文本
   （保留原始精度，不四舍五入、不删尾零）；text → 原样。
3. 空值（None / 空字符串 / 纯空白）原样保留，不计失败、不填补（BR-004）。
4. 严格白名单解析，宁可拒绝不猜测：歧义日期（如 01/02/2026）、货币符号、百分号、
   科学计数法、不合规千分位一律拒绝，并给出用户可读的失败原因。

失败行示例上限见 FAILURE_SAMPLE_LIMIT；失败总数（failed_count）不受上限影响。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from typing import Sequence

# 本轮开放的目标类型（Q2 已确认：number / date / text；boolean 暂不开放）
TARGET_TYPES = frozenset({"number", "date", "text"})

# 失败行示例上限（响应中最多展示多少条；失败总数另行统计）
FAILURE_SAMPLE_LIMIT = 10

# 数值白名单：可选正负号 +（1~3 位 + 三位一组千分位 | 纯数字）+ 至多一个小数点
# 注意用 [0-9] 而非 \d：Python 的 \d 会匹配全角数字（如 ２０２６），必须排除
_NUMBER_RE = re.compile(r"[+-]?(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)(?:\.[0-9]+)?")

# 日期白名单（逐格式独立匹配，禁止混用分隔符；年份必须四位，月日 1～2 位）
_DATE_RES: tuple[re.Pattern[str], ...] = (
    re.compile(r"(?P<y>[0-9]{4})-(?P<m>[0-9]{1,2})-(?P<d>[0-9]{1,2})"),
    re.compile(r"(?P<y>[0-9]{4})/(?P<m>[0-9]{1,2})/(?P<d>[0-9]{1,2})"),
    re.compile(r"(?P<y>[0-9]{4})\.(?P<m>[0-9]{1,2})\.(?P<d>[0-9]{1,2})"),
    re.compile(r"(?P<y>[0-9]{4})(?P<m>[0-9]{2})(?P<d>[0-9]{2})"),
    re.compile(r"(?P<y>[0-9]{4})年(?P<m>[0-9]{1,2})月(?P<d>[0-9]{1,2})日"),
)

_NUMBER_REASON = (
    "无法解析为数值：只支持纯数字（可选正负号、可选千分位逗号且必须三位一组、"
    "至多一个小数点），不支持货币符号、百分号、科学计数法"
)
_DATE_REASON = (
    "无法解析为日期：支持 YYYY-M-D / YYYY/M/D / YYYY.M.D（月、日可 1～2 位）"
    " / YYYYMMDD / YYYY年M月D日；日/月歧义写法（如 01/02/2026）不接受"
)
_CALENDAR_REASON = "无效日期：不是真实存在的日历日期"


class FieldTypeError(ValueError):
    """目标类型非法（请求或编程错误），与单值转换失败区分。"""


class ValueConversionError(ValueError):
    """单个值无法转换为目标类型，message 为用户可读的失败原因。"""


@dataclass(frozen=True, slots=True)
class ConversionFailure:
    """一条转换失败记录：数据行序号（从 1 开始，不含表头）、原始值、原因。"""

    row_no: int
    value: str
    reason: str


@dataclass(frozen=True, slots=True)
class ConversionReport:
    """整列转换报告：ok 为假时调用方必须零改动生效（BR-021）。"""

    target_type: str
    values: tuple[str | None, ...]  # 与输入等长；缺失值原样保留
    failures: tuple[ConversionFailure, ...]  # 最多 FAILURE_SAMPLE_LIMIT 条
    failed_count: int  # 失败总数（不受示例上限影响）
    non_null_count: int  # 非空（可转换候选）总数

    @property
    def ok(self) -> bool:
        return self.failed_count == 0

    @property
    def converted_count(self) -> int:
        return self.non_null_count - self.failed_count


def _check_target_type(target_type: str) -> None:
    if target_type not in TARGET_TYPES:
        raise FieldTypeError(
            f"不支持的目标类型: {target_type!r}（只支持 number / date / text）"
        )


def _is_missing(raw: str | None) -> bool:
    """缺失值 = None / 空字符串 / 纯空白；原样保留，不计失败、不填补（BR-004）。"""
    return raw is None or raw.strip() == ""


def parse_number(raw: str) -> str:
    """数值解析与规范化：去千分位、去正号；保留原始精度。

    前后空白允许。不接受货币符号 / 百分号 / 科学计数法 / 非合规千分位。
    空值不在此处理（见 convert_value）。
    """
    text = raw.strip()
    if not _NUMBER_RE.fullmatch(text):
        raise ValueConversionError(_NUMBER_REASON)
    normalized = text.replace(",", "")
    if normalized.startswith("+"):
        normalized = normalized[1:]
    return normalized


def parse_date(raw: str) -> str:
    """日期解析与规范化：白名单格式 → YYYY-MM-DD（ISO，保证 SQLite date() 可解析）。"""
    text = raw.strip()
    for pattern in _DATE_RES:
        match = pattern.fullmatch(text)
        if match is None:
            continue
        try:
            parsed = date(
                int(match.group("y")), int(match.group("m")), int(match.group("d"))
            )
        except ValueError:
            raise ValueConversionError(f"{_CALENDAR_REASON}: {text}") from None
        return parsed.isoformat()
    raise ValueConversionError(_DATE_REASON)


def normalize_text(raw: str) -> str:
    """文本目标：原样保留（含空白），只作为数据，不解释、不清洗。"""
    return raw


def convert_value(raw: str | None, target_type: str) -> str | None:
    """单值转换；缺失值原样返回；无法转换抛 ValueConversionError。"""
    _check_target_type(target_type)
    if _is_missing(raw):
        return raw
    assert raw is not None
    if target_type == "number":
        return parse_number(raw)
    if target_type == "date":
        return parse_date(raw)
    return normalize_text(raw)


def convert_column(
    values: Sequence[str | None], target_type: str
) -> ConversionReport:
    """整列转换：全量扫描收集失败行，不做部分转换（BR-021）。"""
    _check_target_type(target_type)
    converted: list[str | None] = []
    failures: list[ConversionFailure] = []
    failed_count = 0
    non_null_count = 0

    for row_no, raw in enumerate(values, start=1):
        if _is_missing(raw):
            converted.append(raw)
            continue
        non_null_count += 1
        try:
            converted.append(convert_value(raw, target_type))
        except ValueConversionError as exc:
            failed_count += 1
            if len(failures) < FAILURE_SAMPLE_LIMIT:
                failures.append(
                    ConversionFailure(row_no=row_no, value=str(raw), reason=str(exc))
                )

    return ConversionReport(
        target_type=target_type,
        values=tuple(converted),
        failures=tuple(failures),
        failed_count=failed_count,
        non_null_count=non_null_count,
    )
