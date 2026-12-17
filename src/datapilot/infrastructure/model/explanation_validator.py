"""DP-014 / UI10-T7：解释数字与数字—维度事实校验。

两道防线：

1. 原有数字白名单：文本中的每个数字必须来自原始数值或程序派生事实；
2. 对具备新事实结构的摘要，观察句若引用维度标签，还必须把数字绑定到
   该标签对应的行事实或程序极值事实。无法可靠建立映射时 fail closed。

旧摘要没有 ``dimension_facts`` / ``key_facts`` 时继续只执行第一道防线，
以兼容报告解读和既有直接调用方。
"""

from __future__ import annotations

import math
import re
from collections import defaultdict
from typing import Any, Iterable

# 匹配整数、小数、负数。允许 "1,234" 这种千分位但提取后会去掉逗号。
_NUMBER_RE = re.compile(r"-?\d+(?:,\d{3})*(?:\.\d+)?")
# 期间标签自身包含年、月、季度或日期数字。它们是维度名称，不是金额。
_PERIOD_LABEL_RE = re.compile(
    r"^\d{4}(?:"
    r"[-/]\d{1,2}(?:[-/]\d{1,2})?"
    r"|年\d{1,2}月(?:\d{1,2}日?)?"
    r"|年(?:Q[1-4])?"
    r"|[-/]Q[1-4]"
    r")(?:[T ]\d{2}:\d{2}(?::\d{2})?)?$",
    re.IGNORECASE,
)

# 浮点容差：小于此值视为同一个数
_TOLERANCE = 0.01

_TERMINAL_SPLIT_RE = re.compile(r"[。！？；;\n]+")
_COMMA_SPLIT_RE = re.compile(r"[，,]+")
_ALL_CLAUSE_SPLIT_RE = re.compile(r"[。！？；;\n，,]+")
_SUM_CLAUSE_RE = re.compile(
    r"合计|总计|总共|总和|总额|总金额|总体|"
    r"(?:整体|全渠道|全部渠道|所有渠道|全部|所有|总体|全量|总)"
    r"(?:的)?(?:销售金额|销售额|净销售额|实付金额|金额|数值|指标)"
)
_EXTREME_WORD_RE = re.compile(r"最高|最大|最多|最低|最小|最少|峰值|谷值")
_ROW_COUNT_CLAUSE_RE = re.compile(
    r"(?:共|共计|当前返回|返回|(?:符合条件|满足条件)(?:的)?(?:共|总计|有)?|"
    r"查询结果(?:行数|有)?|结果集(?:行数|有)?|本次全部|全部)\s*"
    r"\d+(?:\.\d+)?\s*(?:行|记录|条)"
)
_ROW_COUNT_METRIC_RE = re.compile(
    r"查询结果行数|结果集行数|返回行数|总行数|记录数|行数"
)
_AFFECTED_ROW_RE = re.compile(r"影响(?:的)?(?:行数|记录数)|影响\s*\d+(?:\.\d+)?\s*行")
_UNKNOWN_ASCII_ENTITY_RE = re.compile(
    r"(?<![A-Za-z0-9_])([A-Za-z][A-Za-z0-9_-]{1,})(?=\s*(?:的|：|:))"
)
_ANY_POSSESSIVE_ENTITY_RE = re.compile(
    r"([\u4e00-\u9fffA-Za-z0-9]{1,16})\s*的"
)
_DIMENSION_WORD_RE = re.compile(r"渠道|店铺|类别|地区|品类|城市|部门|维度")
_NON_DIMENSION_ENTITIES = {
    "本次",
    "结果",
    "整体",
    "全部",
    "所有",
    "全量",
    "全渠道",
    "各渠道",
    "所有渠道",
    "全部渠道",
    "渠道整体",
    "合计",
    "总计",
    "总共",
    "最大",
    "最小",
    "最高",
    "最低",
    "最多",
    "最少",
    "其中",
    "当前",
    "该结果",
    "此结果",
}
_DIMENSION_ENTITY_SUFFIX_RE = re.compile(r"(?:渠道|店铺|类别|地区|品类|城市|部门)$")
_MEASURE_ENTITY_RE = re.compile(
    r"(?:销售额|销售金额|净销售额|实付金额|金额|数值|数量|指标|总计|总和|总额|均值|平均)$"
)
_FULL_COVERAGE_CLAIM_RE = re.compile(
    r"(?:本次|结果)?(?:已)?(?:覆盖|涵盖|包含|涉及)?\s*"
    r"(?:全部|所有|全量)(?:\s*\d+(?:\.\d+)?\s*行)?"
    r"(?:的)?(?:渠道|店铺|类别|地区|品类|城市|部门|维度|结果|行)?"
)
_NEGATED_COVERAGE_PREFIX_RE = re.compile(
    r"(?:未|没有|并无|并非|不能|不可|无法|不足以|并不)$"
)
_OVERALL_ENTITY_PREFIX_RE = re.compile(
    r"^(?:全|各|所有|全部|整体|整个)(?:渠道|店铺|类别|地区|品类|城市|部门)?$"
)
_UNPROVIDED_RE = re.compile(r"其余|其他|剩余|未提供|未展示|未命名|未给出")
_OVERALL_WORDS = {
    "total",
    "sum",
    "overall",
    "aggregate",
    "count",
    "max",
    "min",
    "average",
    "avg",
}
_EXTREMA_PATTERNS = (
    ("max", re.compile(r"最大|最高|最多|峰值")),
    ("min", re.compile(r"最小|最低|最少|谷值")),
)
# FR-40：提示词之外的确定性兜底。只拦明确的因果归因和行动建议，
# 不拦“最高/最低/影响行数”等数据描述；复杂语义仍可能漏判，由评审保留限制。
_CAUSAL_OR_ADVICE_RE = re.compile(
    r"(?:因为|由于|因此|所以|导致|造成|归因于|究其原因"
    r"|建议|应当|应该|必须|最好|不妨|推荐(?:增加|减少|提升|降低|加大|收缩)"
    r"|有助于|带动(?:了)?|拉动(?:了)?|"
    r"受(?!影响(?:的)?(?:行数|记录数))[^。；]{0,24}影响)"
)
_VALUE_SUBJECT_RE = re.compile(
    r"(?:^|[，,；;。]\s*)([\u4e00-\u9fffA-Za-z0-9_ ]{1,24}?)"
    r"\s*(?:为|是)\s*(?=-?\d)"
)
_GENERIC_SUBJECT_WORDS_RE = re.compile(
    r"本次|该结果|此结果|查询结果|结果集|结果|整体|整个|全部|所有|全量|全渠道|各渠道|总体|峰值|谷值|"
    r"渠道|店铺|类别|地区|品类|城市|部门|维度|"
    r"销售额|销售金额|净销售额|实付金额|金额|数值|数量|指标|"
    r"合计|总计|总共|总和|总额|总金额|总销售额|总销售金额|总净销售额|总实付金额|均值|平均值|平均|"
    r"最大|最小|最高|最低|最多|最少|峰值|谷值|"
    r"受影响(?:的)?行数|受影响(?:的)?记录数|影响(?:的)?行数|影响(?:的)?记录数|"
    r"行数|记录数|行|数据|查询|返回|当前|符合条件|满足条件|查询结果|结果集|其中|有"
)
_CLAUSE_CONNECTIVE_RE = re.compile(
    r"且|并且|同时|其中|该|此|其|与|和|及|以及|为|是|有|达|至|约|共|"
    r"分别|各自|依次|均|也|还|影响|逐行|展示|前|后|以上|前述|所示|样例|提供|"
    r"其余|其他|剩余|未提供|未展示|未命名|未给出|"
    r"相同|一致|等于|相当于|占|较|比|上|下|中|的|了|在|为|是"
)
_SUBJECT_PUNCTUATION_RE = re.compile(
    r"[\s，,；;：:、（）()\[\]【】<>《》\-_/\\|·.]+"
)


def _extract_numbers(text: str) -> list[float]:
    """从文本里提取所有数字，返回 float 列表。

    处理：去掉千分位逗号 → float() 转换 → 过滤 NaN/Inf。
    """
    raw: list[float] = []
    for m in _NUMBER_RE.findall(text or ""):
        cleaned = m.replace(",", "")
        try:
            val = float(cleaned)
        except ValueError:
            continue
        if not math.isfinite(val):
            continue
        raw.append(val)
    return raw


def _finite_source(values: Iterable[float | int]) -> set[float]:
    source: set[float] = set()
    for value in values:
        try:
            number = float(value)
        except (TypeError, ValueError):
            continue
        if math.isfinite(number):
            source.add(number)
    return source


def validate_numbers_grounded(
    text: str, numeric_values: Iterable[float | int]
) -> bool:
    """校验文本中的所有数字是否都能在 numeric_values 里找到来源。

    Args:
        text: 模型生成的解释文本
        numeric_values: 结果摘要里的所有数值（去重后的集合）

    Returns:
        True  = 所有数字都有来源（或文本无数字）
        False = 存在来源外数字（模型编了数字）
    """
    extracted = _extract_numbers(text)
    if not extracted:
        return True

    source = _finite_source(numeric_values)
    for num in extracted:
        if _find_grounding(num, source):
            continue
        return False
    return True


def ungrounded_numbers(text: str, numeric_values: Iterable[float | int]) -> list[float]:
    """返回文本中无法溯源的数字（仅用于受控诊断，不写入普通日志）。"""
    source = _finite_source(numeric_values)
    return [num for num in _extract_numbers(text) if not _find_grounding(num, source)]


def _find_grounding(value: float, source: set[float]) -> bool:
    """在 source 集合里找是否有元素与 value 差值 < _TOLERANCE。"""
    for s in source:
        if abs(value - s) < _TOLERANCE:
            return True
    return False


def _facts_enabled(summary: dict[str, Any]) -> bool:
    return "dimension_facts" in summary or "key_facts" in summary


def _allowed_numbers(summary: dict[str, Any]) -> list[float | int]:
    """原白名单 + 明确登记的派生事实，不接受任意嵌套数字。"""
    allowed: list[float | int] = list(summary.get("numeric_values") or [])
    if not _facts_enabled(summary):
        return allowed

    coverage = summary.get("coverage")
    if isinstance(coverage, dict):
        for key in ("total_rows", "provided_rows", "omitted_rows"):
            value = coverage.get(key)
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                allowed.append(value)

    facts = summary.get("key_facts")
    if isinstance(facts, dict):
        for key in ("row_count", "total_row_count", "sum"):
            value = facts.get(key)
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                allowed.append(value)
        for key in ("max", "min"):
            fact = facts.get(key)
            if isinstance(fact, dict):
                value = fact.get("value")
                if isinstance(value, (int, float)) and not isinstance(value, bool):
                    allowed.append(value)
    return allowed


def _label_pattern(label: str) -> re.Pattern[str]:
    escaped = re.escape(label)
    if label.isascii() and label and (label[0].isalnum() or label[0] == "_"):
        return re.compile(rf"(?<![A-Za-z0-9_]){escaped}(?![A-Za-z0-9_])")
    return re.compile(escaped)


def _label_occurrences(
    text: str, labels: list[str]
) -> list[tuple[int, int, str]]:
    occurrences: list[tuple[int, int, str]] = []
    for label in labels:
        for match in _label_pattern(label).finditer(text):
            occurrences.append((match.start(), match.end(), label))
    occurrences.sort(key=lambda item: (item[0], -(item[1] - item[0])))

    # 若标签互相包含，保留最长匹配，避免同一文本被重复计数。
    deduped: list[tuple[int, int, str]] = []
    for start, end, label in occurrences:
        if deduped and start < deduped[-1][1]:
            previous = deduped[-1]
            if end - start > previous[1] - previous[0]:
                deduped[-1] = (start, end, label)
            continue
        deduped.append((start, end, label))
    return deduped


def _numbers_with_positions(text: str) -> list[tuple[float, int, int]]:
    numbers: list[tuple[float, int, int]] = []
    for match in _NUMBER_RE.finditer(text):
        try:
            value = float(match.group(0).replace(",", ""))
        except ValueError:
            continue
        if math.isfinite(value):
            numbers.append((value, match.start(), match.end()))
    return numbers


def _fact_map(summary: dict[str, Any]) -> dict[str, list[float]]:
    mapped: dict[str, list[float]] = defaultdict(list)
    for fact in summary.get("dimension_facts") or []:
        if not isinstance(fact, dict):
            continue
        label = fact.get("label")
        value = fact.get("value")
        if not isinstance(label, str) or not label:
            continue
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            number = float(value)
            if math.isfinite(number):
                mapped[label].append(number)
    return mapped


def _matches_any(value: float, candidates: Iterable[float]) -> bool:
    return any(abs(value - candidate) < _TOLERANCE for candidate in candidates)


def _extreme_allows(
    text: str,
    label: str,
    value: float,
    key_facts: dict[str, Any],
) -> bool | None:
    """若句子在说最大/最小，按程序极值事实校验；否则返回 None。"""
    for fact_name, pattern in _EXTREMA_PATTERNS:
        if not pattern.search(text):
            continue
        fact = key_facts.get(fact_name)
        if fact is None:
            return None
        if not isinstance(fact, dict):
            return False
        fact_value = fact.get("value")
        if not isinstance(fact_value, (int, float)) or isinstance(fact_value, bool):
            # 与 sum=None 相同：旧摘要未计算该派生事实，不能把“未计算”
            # 当成错误的极值声明；仍由维度事实和数字白名单兜底。
            return None
        if not _same_period_label(fact.get("label"), label) and fact.get("label") != label:
            return False
        return abs(value - float(fact_value)) < _TOLERANCE
    return None


def _extreme_label_allows(
    text: str, label: str, key_facts: dict[str, Any]
) -> bool | None:
    """无数字的“JD 最高”也必须匹配程序极值标签。"""
    for fact_name, pattern in _EXTREMA_PATTERNS:
        if not pattern.search(text):
            continue
        fact = key_facts.get(fact_name)
        if fact is None:
            return None
        if not isinstance(fact, dict):
            return False
        fact_value = fact.get("value")
        if not isinstance(fact_value, (int, float)) or isinstance(fact_value, bool):
            return None
        return _same_period_label(fact.get("label"), label)
    return None


def _inherited_extreme_allows(
    fact_name: str, label: str, value: float, key_facts: dict[str, Any]
) -> bool:
    """校验跨逗号继承的“PDD 最高，金额为 300”。"""
    fact = key_facts.get(fact_name)
    if fact is None:
        return True
    if not isinstance(fact, dict):
        return False
    fact_value = fact.get("value")
    if not isinstance(fact_value, (int, float)) or isinstance(fact_value, bool):
        # 未计算极值：不做跨句继承的额外比较，沿用原映射/白名单契约。
        return True
    return (
        _same_period_label(fact.get("label"), label)
        and abs(value - float(fact_value)) < _TOLERANCE
    )


def _validate_single_label_clause(
    text: str,
    label: str,
    numbers: list[tuple[float, int, int]],
    fact_map: dict[str, list[float]],
    key_facts: dict[str, Any],
) -> bool:
    if not numbers:
        return True

    # 一个片段里同时出现多个数字时，无法确定哪个数字在描述该维度；
    # 保守拒绝。整体合计与维度值必须用逗号/分号拆成不同片段。
    if len(numbers) != 1:
        return False
    value = numbers[0][0]

    extreme = _extreme_allows(text, label, value, key_facts)
    if extreme is not None:
        return extreme

    candidates = fact_map.get(label, [])
    # 重复维度标签对应多个不同值时，单独说“该标签为 X”存在歧义。
    distinct = {round(item, 8) for item in candidates}
    if len(distinct) != 1:
        return False
    return _matches_any(value, candidates)


def _validate_respectively(
    text: str,
    occurrences: list[tuple[int, int, str]],
    numbers: list[tuple[float, int, int]],
    fact_map: dict[str, list[float]],
    key_facts: dict[str, Any],
) -> bool | None:
    if "分别" not in text:
        return None
    labels = [item[2] for item in occurrences]
    if len(labels) != len(set(labels)) or len(labels) != len(numbers):
        return False
    for label, (value, _, _) in zip(labels, numbers):
        # “分别”句中若出现最大/最小，仍必须命中程序极值事实。
        extreme = _extreme_allows(text, label, value, key_facts)
        if extreme is not None:
            if not extreme:
                return False
            continue
        candidates = fact_map.get(label, [])
        distinct = {round(item, 8) for item in candidates}
        if len(distinct) != 1 or not _matches_any(value, candidates):
            return False
    return True


def _is_coverage_row_count(
    text: str,
    start: int,
    end: int,
    value: float,
    coverage: dict[str, Any],
) -> bool:
    """识别“前 3 行样例”“其余 18 行未提供”等程序化行数口径。"""
    count_keys = ("total_rows", "provided_rows", "omitted_rows")
    matches_count = False
    for key in count_keys:
        candidate = coverage.get(key)
        if isinstance(candidate, (int, float)) and not isinstance(candidate, bool):
            if abs(value - float(candidate)) < _TOLERANCE:
                matches_count = True
                break
    if not matches_count:
        return False

    prefix = text[max(0, start - 12):start]
    suffix = text[end:end + 12]
    if not re.match(r"\s*行", suffix):
        return False
    return bool(
        re.search(r"(?:前|其余|其他|剩余|共|全部|提供|省略|未提供|未展示).{0,12}$", prefix)
    )


def _unprovided_assignment_allowed(
    text: str,
    numbers: list[tuple[float, int, int]],
    coverage: dict[str, Any],
) -> bool:
    """允许覆盖行数说明，拒绝给未提供维度/行分配金额或合计。"""
    if not _UNPROVIDED_RE.search(text) or not numbers:
        return True
    for value, start, end in numbers:
        if _is_coverage_row_count(text, start, end, value, coverage):
            continue
        # 非行数数字与“其余/未提供”同句时，无法建立合法映射，保守拒绝。
        return False
    return True


def _is_overall_entity(prefix: str) -> bool:
    if re.fullmatch(r"受影响", prefix.strip()):
        # “受影响的行数/记录数”是查询影响范围，不是“某渠道的金额”。
        return True
    if any(prefix.endswith(word) for word in _NON_DIMENSION_ENTITIES):
        return True
    if _OVERALL_ENTITY_PREFIX_RE.fullmatch(prefix):
        return True
    # “全渠道的总金额”中的“全渠道”已由上面识别；普通“渠道的金额”
    # 是列/类别泛称，“销售额的合计”是指标口径，均不指向具体未登记标签。
    return bool(
        _DIMENSION_ENTITY_SUFFIX_RE.fullmatch(prefix)
        or _MEASURE_ENTITY_RE.search(prefix)
    )


def _is_subject_label_occurrence(text: str, start: int, end: int) -> bool:
    clause_prefix = re.split(r"[，,；;。！？\n]", text[:start])[-1]
    # 对含数字的期间标签采用保守边界：只有位于分句开头、作为被说明的
    # 主体时才豁免。只要前面已有“销售额/最高/达到/为/人民币”等内容，
    # 就仍按值位置处理，避免通过“达/高达/为人民币”等动词变体绕过。
    return not clause_prefix.strip()


def _is_period_label(label: str) -> bool:
    return bool(_PERIOD_LABEL_RE.fullmatch(label.strip()))


def _period_key(label: str) -> tuple[str, int, int, int] | None:
    """把同一期间的 ISO/中文写法规范化；无法识别时返回 None。"""
    text = label.strip()
    match = re.fullmatch(r"(\d{4})[-/](\d{1,2})", text)
    if match:
        return ("month", int(match[1]), int(match[2]), 0)
    match = re.fullmatch(r"(\d{4})年(\d{1,2})月", text)
    if match:
        return ("month", int(match[1]), int(match[2]), 0)
    match = re.fullmatch(r"(\d{4})[-/](\d{1,2})[-/](\d{1,2})", text)
    if match:
        return ("date", int(match[1]), int(match[2]), int(match[3]))
    match = re.fullmatch(r"(\d{4})年(\d{1,2})月(\d{1,2})日?", text)
    if match:
        return ("date", int(match[1]), int(match[2]), int(match[3]))
    match = re.fullmatch(r"(\d{4})[-/]Q([1-4])", text, re.IGNORECASE)
    if match:
        return ("quarter", int(match[1]), int(match[2]), 0)
    match = re.fullmatch(r"(\d{4})年(?:Q|第)([1-4])(?:季度)?", text, re.IGNORECASE)
    if match:
        return ("quarter", int(match[1]), int(match[2]), 0)
    return None


def _period_aliases(label: str) -> set[str]:
    key = _period_key(label)
    if key is None:
        return set()
    kind, year, second, third = key
    if kind == "month":
        return {
            f"{year:04d}-{second:02d}",
            f"{year:04d}-{second}",
            f"{year}年{second}月",
        }
    if kind == "date":
        return {
            f"{year:04d}-{second:02d}-{third:02d}",
            f"{year}/{second}/{third}",
            f"{year}年{second}月{third}日",
            f"{year}年{second}月{third}",
        }
    return {
        f"{year:04d}-Q{second}",
        f"{year}年Q{second}",
        f"{year}年第{second}季度",
    }


def _same_period_label(left: Any, right: Any) -> bool:
    if left == right:
        return True
    if not isinstance(left, str) or not isinstance(right, str):
        return False
    left_key, right_key = _period_key(left), _period_key(right)
    return left_key is not None and left_key == right_key


def _mapping_occurrences(
    text: str, labels: list[str]
) -> list[tuple[int, int, str]]:
    occurrences = _label_occurrences(text, labels)
    result: list[tuple[int, int, str]] = []
    for start, end, label in occurrences:
        if _is_period_label(label):
            # 期间只有在主语位置才是维度名称；“销售额为 2026-08”中的
            # 同形字符串处于值位置，必须继续作为数字接受白名单校验。
            if _is_subject_label_occurrence(text, start, end):
                result.append((start, end, label))
            continue
        if not _NUMBER_RE.fullmatch(label):
            result.append((start, end, label))
            continue
        if _is_subject_label_occurrence(text, start, end):
            result.append((start, end, label))
            continue
        # “其中 100 为 200”中的纯数字标签不是金额；但“TM 的金额为 618”
        # 中位于数值谓词后的同形数字仍必须当作金额，不能被识别为标签。
        suffix = text[end:end + 12]
        if re.match(r"\s*(?:为|是|最高|最低|最大|最小|相同|一致)", suffix):
            result.append((start, end, label))
    return result


def _numbers_outside_coverage_counts(
    text: str,
    numbers: list[tuple[float, int, int]],
    coverage: dict[str, Any],
) -> list[tuple[float, int, int]]:
    return [
        number
        for number in numbers
        if not _is_coverage_row_count(text, number[1], number[2], number[0], coverage)
    ]


def _numbers_outside_labels(
    text: str,
    numbers: list[tuple[float, int, int]],
    occurrences: list[tuple[int, int, str]],
) -> list[tuple[float, int, int]]:
    """主语位置的数字标签（如“618 的金额”）不是该句引用的数值。"""
    subject_spans = [
        (start, end)
        for start, end, label in occurrences
        if _is_subject_label_occurrence(text, start, end)
        or (bool(re.search(r"\d", label)) and not _is_period_label(label))
    ]
    return [
        number
        for number in numbers
        if not any(
            start <= number_start and number_end <= end
            for start, end in subject_spans
            for _value, number_start, number_end in [number]
        )
    ]


def _whitelist_text_without_subject_labels(text: str, labels: list[str]) -> str:
    """全局数字白名单忽略作主语的数字标签；金额位置的同形数字不忽略。"""
    occurrences = _mapping_occurrences(text, labels)
    if not occurrences:
        return text
    chars = list(text)
    for start, end, label in occurrences:
        if not any(char.isdigit() for char in label):
            continue
        # occurrences 已按位置筛选：纯数字/期间只保留主语或明确的标签位置。
        # 后置的同形金额若被误当成值，不会进入 occurrences，仍须过白名单。
        for index in range(start, end):
            if chars[index].isdigit() or chars[index] in ",.":
                chars[index] = " "
    return "".join(chars)


def _validate_unknown_possessive_entities(
    text: str,
    *,
    labels: list[str],
    known_columns: set[str],
    has_numbers: bool,
) -> bool:
    """检查没有已知标签的“X 的金额/数值为 …”具体归属句。"""
    if has_numbers and _DIMENSION_WORD_RE.search(text):
        # 含“合计/总体/总金额”等明确总体口径的句子不属于某个维度；
        # “全部渠道合计”同样是总体句。单纯“渠道金额为 X”无法映射。
        if not (
            _SUM_CLAUSE_RE.search(text)
            or _EXTREME_WORD_RE.search(text)
            or re.search(r"行数|记录数|全部|全渠道|整体", text)
        ):
            return False

    for match in _ANY_POSSESSIVE_ENTITY_RE.finditer(text):
        prefix = match.group(1)
        if _is_overall_entity(prefix):
            continue
        if any(label in prefix for label in labels):
            continue
        if prefix in known_columns or prefix.lower() in _OVERALL_WORDS:
            continue
        if re.search(
            r"(?:金额|销售额|数值|数量|合计|为|是)", text[match.end():]
        ):
            return False
    return True


def _known_column_aliases(
    known_columns: set[str], primary_numeric: Any = None
) -> set[str]:
    """从真实结果列派生保守指标简称，不引入模型提供的新主体。

    例如“商品净销售额(元)合计”可接受“商品净销售额”；“amount_sum”只保留
    原列名，不做中英翻译。过短或纯通用词不参与，避免吞掉未知实体。
    """
    aliases: set[str] = set()
    generic = _GENERIC_SUBJECT_WORDS_RE
    for column in known_columns:
        if primary_numeric and column != str(primary_numeric):
            continue
        # 只去掉明确的单位括号和末尾聚合词；不能删除任意业务限定括号。
        stripped = re.sub(
            r"[（(]\s*(?:元|万元|人民币)\s*[）)]", "", column.strip()
        ).strip()
        stripped = re.sub(r"(?:合计|总计|总和|汇总)$", "", stripped).strip()
        stripped = re.sub(r"\s+", "", stripped)
        if (
            len(stripped) >= 3
            and stripped != column
            and not generic.fullmatch(stripped)
            and not _is_period_label(stripped)
        ):
            aliases.add(stripped)
    return aliases


def _validate_unlabeled_value_subjects(
    text: str, *, labels: list[str], known_columns: set[str]
) -> bool:
    """拒绝“未登记具体主体 + 为/是 + 数字”的归属句。

    已知维度交给后续逐标签数字映射；整体合计、指标名、行列数等通用主体
    不属于某个维度。只去除明确通用词，剩余中文/英文实体无法识别时失败关闭。
    """
    for match in _VALUE_SUBJECT_RE.finditer(text):
        subject = match.group(1).strip()
        if not subject:
            continue
        residue = subject
        # 不能因“Fake JD”“拼多多销售额”包含一个已知词就整句豁免。
        # 逐个剥离可识别标签/列名及通用指标词，剩余具体实体即失败关闭。
        for known in sorted(
            [item for item in [*labels, *known_columns] if item],
            key=len,
            reverse=True,
        ):
            residue = residue.replace(known, "")
        residue = _GENERIC_SUBJECT_WORDS_RE.sub("", residue)
        residue = re.sub(r"[\s的之其该各]+", "", residue)
        if residue:
            return False
    return True


def _validate_subject_residue(
    text: str,
    numbers: list[tuple[float, int, int]],
    *,
    labels: list[str],
    known_columns: set[str],
) -> bool:
    """数字前的主体只能由已知标签/列、通用指标词和连接词构成。

    与“句子包含已知词即可放行”不同，这里逐段剥离已知词；`Fake JD`、
    `Fake-JD`、`Fake（JD）` 都会留下 Fake。只检查最近的子句边界，避免
    把前一渠道或整段的所有文字误当成当前数字的主体。
    """
    if not numbers:
        return True
    known = sorted(
        [item for item in [*labels, *known_columns] if item],
        key=len,
        reverse=True,
    )
    for _value, start, _end in numbers:
        boundary = max(
            text.rfind(mark, 0, start)
            for mark in ("。", "！", "？", "\n")
        )
        prefix = text[boundary + 1:start]
        # 必须先移除完整已知标签，再移除此前数值；否则 C01/618 这类
        # 数字标签会先被数字正则截断，留下无意义的 C 或空字符串。
        residue = prefix
        for item in known:
            residue = residue.replace(item, "")
        # “JD、TM 分别为 100 和 200”中，第二个数字前的 100 是前一个值，
        # 不是新的主体；同一句内此前的数字均从主体窗口移除。
        residue = re.sub(r"-?\d[\d,]*(?:\.\d+)?", " ", residue)
        residue = _GENERIC_SUBJECT_WORDS_RE.sub("", residue)
        residue = _CLAUSE_CONNECTIVE_RE.sub("", residue)
        residue = _SUBJECT_PUNCTUATION_RE.sub("", residue)
        if residue:
            return False
    return True


def _validate_postposed_possessive_subjects(
    text: str, *, labels: list[str], known_columns: set[str]
) -> bool:
    """检查“100 是 Fake JD 的销售额”这类数字在前的归属倒装。"""
    known = sorted(
        [item for item in [*labels, *known_columns] if item],
        key=len,
        reverse=True,
    )
    for match in re.finditer(
        r"的\s*(?:销售额|销售金额|净销售额|实付金额|金额|数值|数量|合计|总计)",
        text,
    ):
        clause_start = max(text.rfind(mark, 0, match.start()) for mark in ("，", ",", "；", ";", "。", "！", "？", "\n"))
        prefix = text[clause_start + 1:match.start()]
        # 只检查含数字的归属句；无数字的纯趋势/覆盖描述由此前规则处理。
        if not _NUMBER_RE.search(prefix):
            continue
        residue = prefix
        for item in known:
            residue = residue.replace(item, "")
        residue = re.sub(r"-?\d[\d,]*(?:\.\d+)?", " ", residue)
        residue = _GENERIC_SUBJECT_WORDS_RE.sub("", residue)
        residue = _CLAUSE_CONNECTIVE_RE.sub("", residue)
        residue = _SUBJECT_PUNCTUATION_RE.sub("", residue)
        if residue:
            return False
    return True


def _is_overall_or_row_count_clause(text: str) -> bool:
    """无渠道数字句只允许明确的整体/极值或行数口径。"""
    return bool(
        _SUM_CLAUSE_RE.search(text)
        or _EXTREME_WORD_RE.search(text)
        or _ROW_COUNT_CLAUSE_RE.search(text)
        or _ROW_COUNT_METRIC_RE.search(text)
        or re.search(
            r"(?:受影响|查询影响|该查询影响|影响)(?:的)?(?:行数|记录数|\d+(?:\.\d+)?\s*行)?",
            text,
        )
    )


def _validate_row_count_claim(
    text: str,
    numbers: list[tuple[float, int, int]],
    key_facts: dict[str, Any],
    coverage: dict[str, Any],
) -> bool | None:
    """行数不是任意白名单金额：明确共/返回 N 行时必须匹配已知行数。"""
    if _AFFECTED_ROW_RE.search(text):
        return None
    if not _ROW_COUNT_CLAUSE_RE.search(text) and not (
        _ROW_COUNT_METRIC_RE.search(text) and len(numbers) == 1
    ):
        return None
    if len(numbers) != 1:
        return None
    if re.search(r"符合条件|满足条件", text):
        expected = key_facts.get("total_row_count")
        if expected is None:
            expected = key_facts.get("row_count")
    else:
        expected = key_facts.get("row_count")
    if not isinstance(expected, (int, float)) or isinstance(expected, bool):
        expected = coverage.get("provided_rows")
    if not isinstance(expected, (int, float)) or isinstance(expected, bool):
        return None
    return abs(numbers[0][0] - float(expected)) < _TOLERANCE


def _validate_overall_derived_claim(
    text: str,
    numbers: list[tuple[float, int, int]],
    key_facts: dict[str, Any],
    *,
    has_dimension_label: bool,
) -> bool | None:
    """校验不带维度标签的合计/极值句；无此类声明时返回 None。"""
    if not numbers:
        return None
    # 整体合计即使夹带“与 JD 相同”“（JD）”也仍是在声称 sum，不能因
    # 出现渠道标签而跳过。带标签的最高/最低由 _extreme_allows 另行校验。
    if has_dimension_label and not _SUM_CLAUSE_RE.search(text):
        return None
    if has_dimension_label and _SUM_CLAUSE_RE.search(text):
        # “整体合计为600（JD）/与JD相同”同时声称总体和单渠道口径，
        # 即使数值碰巧等于该渠道值也有歧义。总体与渠道必须用逗号分句。
        return False
    # 同一句多个数字时无法确定哪个对应合计/极值，交给保守拒绝。
    if len(numbers) != 1:
        return False

    value = numbers[0][0]
    if _SUM_CLAUSE_RE.search(text):
        expected = key_facts.get("sum")
        if expected is None:
            # 非全量/无法映射的旧结果没有计算整体合计；沿用原数字白名单
            # 契约，不把“未计算”误判成“声明错误”。
            return None
        if not isinstance(expected, (int, float)) or isinstance(expected, bool):
            return None
        return abs(value - float(expected)) < _TOLERANCE

    for fact_name, pattern in _EXTREMA_PATTERNS:
        if not pattern.search(text):
            continue
        fact = key_facts.get(fact_name)
        if fact is None:
            return None
        if not isinstance(fact, dict):
            return None
        expected = fact.get("value")
        if not isinstance(expected, (int, float)) or isinstance(expected, bool):
            return None
        return abs(value - float(expected)) < _TOLERANCE
    return None


def _validate_mapping_text(text: str, summary: dict[str, Any]) -> bool:
    if not text.strip():
        return True

    raw_fact_map = _fact_map(summary)
    fact_map = defaultdict(list)
    for raw_label, values in raw_fact_map.items():
        aliases = {raw_label, *_period_aliases(raw_label)}
        for alias in aliases:
            fact_map[alias].extend(values)
    labels = sorted(fact_map, key=len, reverse=True)
    key_facts = summary.get("key_facts") or {}
    coverage = summary.get("coverage") if isinstance(summary.get("coverage"), dict) else {}
    primary_dimension = summary.get("primary_dimension")
    primary_numeric = summary.get("primary_numeric_column")
    known_columns = {
        str(item)
        for item in (
            summary.get("columns") or [primary_dimension, primary_numeric]
        )
        if item is not None
    }
    known_columns.update(_known_column_aliases(known_columns, primary_numeric))
    # 中文期间写法是已登记维度的别名，不是未知主体。
    for raw_label in raw_fact_map:
        known_columns.update(_period_aliases(raw_label))

    # 相等关系的指代可跨逗号、分号或句号；没有独立数字时不能借另一子句
    # 的整体值虚构“与某渠道相同”。先于数字分支统一检查，避免 continue 跳过。
    for relation_clause in _ALL_CLAUSE_SPLIT_RE.split(text):
        relation_occurrences = _mapping_occurrences(relation_clause, labels)
        relation_values = _numbers_outside_labels(
            relation_clause,
            _numbers_with_positions(relation_clause),
            relation_occurrences,
        )
        if (
            not relation_values
            and re.search(r"相同|一致|等于|相当于", relation_clause)
            and re.search(r"与|和|及|以及", relation_clause)
            and relation_occurrences
        ):
            return False

    for terminal in _TERMINAL_SPLIT_RE.split(text):
        if not terminal.strip():
            continue
        if coverage.get("mode") == "sample_rows":
            for claim in _FULL_COVERAGE_CLAIM_RE.finditer(terminal):
                prefix = terminal[max(0, claim.start() - 12):claim.start()]
                if _NEGATED_COVERAGE_PREFIX_RE.search(prefix):
                    continue
                claim_text = claim.group(0)
                # “以上/前面/已提供的全部 3 行”只限定所给样例，不声称
                # 覆盖整个结果；“全部渠道/全部结果/全部 21 行”仍然拒绝。
                if re.search(r"前|以上|前述|所示|样例|提供", prefix + claim_text):
                    if re.search(r"\d+(?:\.\d+)?\s*行", claim_text):
                        continue
                if re.search(r"全部\s*\d+(?:\.\d+)?\s*行", claim_text):
                    number_text = re.search(
                        r"全部\s*(\d+(?:\.\d+)?)\s*行", claim_text
                    )
                    provided = coverage.get("provided_rows")
                    if (
                        number_text
                        and isinstance(provided, (int, float))
                        and abs(float(number_text.group(1)) - float(provided))
                        < _TOLERANCE
                        and re.search(r"以上|前|提供|样例", prefix)
                    ):
                        continue
                return False
        if not _unprovided_assignment_allowed(
            terminal, _numbers_with_positions(terminal), coverage
        ):
            return False
        if not _validate_unlabeled_value_subjects(
            terminal, labels=labels, known_columns=known_columns
        ):
            return False
        if not _validate_postposed_possessive_subjects(
            terminal, labels=labels, known_columns=known_columns
        ):
            return False

        occurrences = _mapping_occurrences(terminal, labels)
        numbers = _numbers_outside_coverage_counts(
            terminal, _numbers_with_positions(terminal), coverage
        )
        if not occurrences:
            if not _validate_subject_residue(
                terminal, numbers, labels=labels, known_columns=known_columns
            ):
                return False
            # 无维度标签不代表可以随意引用合计/最高/最低：按逗号拆分后
            # 逐个子句核对程序派生事实，避免“最高300，最低100”被多数值误伤。
            for clause in _COMMA_SPLIT_RE.split(terminal):
                clause_numbers = _numbers_outside_coverage_counts(
                    clause, _numbers_with_positions(clause), coverage
                )
                if clause_numbers and not _is_overall_or_row_count_clause(clause):
                    return False
                row_claim = _validate_row_count_claim(
                    clause, clause_numbers, key_facts, coverage
                )
                if row_claim is not None and not row_claim:
                    return False
                overall = _validate_overall_derived_claim(
                    clause,
                    clause_numbers,
                    key_facts,
                    has_dimension_label=False,
                )
                if overall is not None and not overall:
                    return False
            # 未知英文实体 + “的”通常是未登记的维度标签，不能因其数字
            # 恰好出现在其他渠道上就放行；列名和整体口径词除外。
            for match in _UNKNOWN_ASCII_ENTITY_RE.finditer(terminal):
                token = match.group(1)
                if token in known_columns or token.lower() in _OVERALL_WORDS:
                    continue
                if token not in labels:
                    return False
            if numbers:
                if not _validate_unknown_possessive_entities(
                    terminal,
                    labels=labels,
                    known_columns=known_columns,
                    has_numbers=bool(numbers),
                ):
                    return False
            continue

        numbers = _numbers_outside_labels(terminal, numbers, occurrences)
        if not _validate_subject_residue(
            terminal, numbers, labels=labels, known_columns=known_columns
        ):
            return False
        # 合计/极值按逗号子句绑定，避免“整体合计600，JD为100”被当成
        # 一个多数值句，也避免“分别”分支跳过整体事实校验。
        for overall_clause in _COMMA_SPLIT_RE.split(terminal):
            if not overall_clause.strip():
                continue
            clause_occurrences = _mapping_occurrences(overall_clause, labels)
            clause_numbers = _numbers_outside_labels(
                overall_clause,
                _numbers_outside_coverage_counts(
                    overall_clause,
                    _numbers_with_positions(overall_clause),
                    coverage,
                ),
                clause_occurrences,
            )
            row_claim = _validate_row_count_claim(
                overall_clause, clause_numbers, key_facts, coverage
            )
            if row_claim is not None and not row_claim:
                return False
            overall_claim = _validate_overall_derived_claim(
                overall_clause,
                clause_numbers,
                key_facts,
                has_dimension_label=bool(clause_occurrences),
            )
            if overall_claim is not None and not overall_claim:
                return False
        if not numbers:
            # 没有数字仍可能错误声称“JD 最高/最低”，逐子句核对极值主体。
            for label_clause in _COMMA_SPLIT_RE.split(terminal):
                label_occurrences = _mapping_occurrences(label_clause, labels)
                if len(label_occurrences) != 1:
                    if len(label_occurrences) > 1 and re.search(
                        r"最高|最大|最多|最低|最小|最少", label_clause
                    ):
                        return False
                    continue
                label = label_occurrences[0][2]
                extreme_label = _extreme_label_allows(
                    label_clause, label, key_facts
                )
                if extreme_label is not None and not extreme_label:
                    return False
            continue

        respectively = _validate_respectively(
            terminal, occurrences, numbers, fact_map, key_facts
        )
        if respectively is not None:
            if not respectively:
                return False
            continue

        clauses = [item for item in _COMMA_SPLIT_RE.split(terminal) if item.strip()]
        pending_label: str | None = None
        pending_extreme: str | None = None
        for clause in clauses:
            clause_occurrences = _mapping_occurrences(clause, labels)
            clause_numbers = _numbers_outside_labels(
                clause,
                _numbers_outside_coverage_counts(
                    clause, _numbers_with_positions(clause), coverage
                ),
                clause_occurrences,
            )
            if (
                not clause_numbers
                and re.search(r"相同|一致|等于|相当于", clause)
                and re.search(r"与|和|及|以及", clause)
            ):
                # “整体合计为600，且与JD相同”没有独立给出 JD=600，
                # 不能借关系词虚构未展示的渠道事实；若同时给出数字，
                # 则继续由渠道映射和派生事实规则校验。
                return False
            if not clause_occurrences:
                row_claim = _validate_row_count_claim(
                    clause, clause_numbers, key_facts, coverage
                )
                if row_claim is not None and not row_claim:
                    return False
                if _AFFECTED_ROW_RE.search(clause) or (
                    _ROW_COUNT_CLAUSE_RE.search(clause)
                    or _ROW_COUNT_METRIC_RE.search(clause)
                ):
                    # 行数/影响行数是查询级事实，不是上一渠道的金额续写。
                    pending_label = None
                    pending_extreme = None
                    continue
                is_overall_clause = bool(
                    _SUM_CLAUSE_RE.search(clause)
                    or _EXTREME_WORD_RE.search(clause)
                    or re.search(r"整体|全部渠道|全渠道|全部", clause)
                )
                if is_overall_clause:
                    pending_label = None
                    pending_extreme = None
                elif pending_label and clause_numbers:
                    if len(clause_numbers) != 1:
                        return False
                    inherited_value = clause_numbers[0][0]
                    # 无论 max/min 是否已计算，后续数字都必须属于该渠道；
                    # null 只跳过额外的极值事实比较，不跳过维度映射。
                    if not _matches_any(
                        inherited_value, fact_map.get(pending_label, [])
                    ):
                        return False
                    if pending_extreme and not _inherited_extreme_allows(
                        pending_extreme,
                        pending_label,
                        inherited_value,
                        key_facts,
                    ):
                        return False
                    # 同一渠道可连续用多个“金额为 X”补充同一事实；保留
                    # pending，直到出现新标签或显式整体子句。
                if (
                    clause_numbers
                    and not pending_label
                    and not _is_overall_or_row_count_clause(clause)
                ):
                    # 没有渠道主体，也不是整体/极值或行数事实，
                    # “销售额为100”无法确定属于谁，不能只凭白名单放行。
                    return False
                row_claim = _validate_row_count_claim(
                    clause, clause_numbers, key_facts, coverage
                )
                if row_claim is not None and not row_claim:
                    return False
                clause_overall = _validate_overall_derived_claim(
                    clause,
                    clause_numbers,
                    key_facts,
                    has_dimension_label=False,
                )
                if clause_overall is not None and not clause_overall:
                    return False
                if clause_numbers:
                    if not _validate_unknown_possessive_entities(
                        clause,
                        labels=labels,
                        known_columns=known_columns,
                        has_numbers=bool(clause_numbers),
                    ):
                        return False
                continue
            if len(clause_occurrences) != 1:
                return False
            label = clause_occurrences[0][2]
            # 同一标签在一个片段中重复出现时无法可靠定位。
            if sum(1 for item in clause_occurrences if item[2] == label) != 1:
                return False
            if not _validate_single_label_clause(
                clause, label, clause_numbers, fact_map, key_facts
            ):
                return False
            if not clause_numbers:
                extreme_label = _extreme_label_allows(clause, label, key_facts)
                if extreme_label is not None and not extreme_label:
                    return False
            extreme_match = None
            for fact_name, pattern in _EXTREMA_PATTERNS:
                if pattern.search(clause):
                    extreme_match = fact_name
                    break
            # “JD，销售额为200”中前面的 JD 虽无数字，仍是后一子句的主体。
            # 只传播当前这个已知标签；遇到新标签或整体子句会覆盖/清除。
            pending_label = label
            pending_extreme = extreme_match

    return True


def validate_explanation_grounded(
    *,
    summary: dict[str, Any],
    summary_text: str = "",
    observations: Iterable[str] = (),
    citation_values: Iterable[float | int] = (),
) -> bool:
    """校验完整解释：数字白名单 + 新摘要的逐句维度映射。"""
    observation_list = [str(item) for item in observations or []]
    all_text = " ".join([summary_text or "", *observation_list])
    allowed = _allowed_numbers(summary)
    whitelist_text = all_text
    if _facts_enabled(summary):
        labels = [
            str(fact.get("label"))
            for fact in summary.get("dimension_facts") or []
            if isinstance(fact, dict) and fact.get("label") is not None
        ]
        labels.extend(
            alias
            for label in labels
            for alias in _period_aliases(label)
            if alias not in labels
        )
        whitelist_text = _whitelist_text_without_subject_labels(all_text, labels)

    if not validate_numbers_grounded(whitelist_text, allowed):
        return False
    if not validate_numbers_grounded(
        " ".join(str(value) for value in citation_values), allowed
    ):
        return False

    # 旧摘要没有新增事实结构：保持原有“数字必须出现”契约。
    if not _facts_enabled(summary):
        return True

    if _CAUSAL_OR_ADVICE_RE.search(all_text):
        return False

    # summary 通常是总体概述；若明确引用标签，也执行同样的配对校验。
    if summary_text and not _validate_mapping_text(summary_text, summary):
        return False
    return all(_validate_mapping_text(item, summary) for item in observation_list)
