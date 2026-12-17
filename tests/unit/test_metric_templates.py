"""DP-033 领域层测试：指标模板注册表 + 字段角色映射（纯函数）。

不连接数据库、不调模型、不读外部文件（模板是代码常量）。
TDD：先红后绿（本文件先于实现创建）。
"""

import dataclasses
import json

import pytest

from datapilot.domain.metrics.metric_definition import (
    MetricDefinitionV1,
    MetricDefinitionV2,
    RatioPart,
)
from datapilot.domain.metrics.metric_templates import (
    METRIC_TEMPLATES,
    FieldRole,
    MetricTemplate,
    TemplateMappingError,
    build_definition,
    build_formula_text,
    get_template,
    resolve_mapping,
    suggest_field_id,
    type_compatible,
)


def _fields():
    """模拟数据集字段（dict 契约与 api/metrics._load_fields 一致）。"""
    return [
        {"id": "f_amount", "source_name": "实付金额(元)", "effective_type": "number"},
        {"id": "f_total", "source_name": "总价(元)", "effective_type": "number"},
        {"id": "f_order", "source_name": "订单编号", "effective_type": "text"},
        {"id": "f_qty", "source_name": "数量", "effective_type": "number"},
        {"id": "f_refund", "source_name": "退货数量", "effective_type": "number"},
        {"id": "f_date", "source_name": "交易日期", "effective_type": "date"},
        {"id": "f_name", "source_name": "商品名称", "effective_type": "text"},
    ]


# ---------------------------------------------------------------------------
# 注册表结构（对齐 13 号规格 §3.1 模板表）
# ---------------------------------------------------------------------------

class TestRegistry:
    def test_exactly_five_templates(self):
        assert len(METRIC_TEMPLATES) == 5

    def test_template_ids_and_names(self):
        got = [(t.template_id, t.name) for t in METRIC_TEMPLATES]
        assert got == [
            ("T-01", "销售额"),
            ("T-02", "订单数"),
            ("T-03", "客单价"),
            ("T-04", "计数比值（同一筛选范围）"),  # 旧报告槽位 ID；API 目录见 public_templates
            ("T-05", "退货率"),
        ]

    def test_ids_and_names_unique(self):
        ids = [t.template_id for t in METRIC_TEMPLATES]
        names = [t.name for t in METRIC_TEMPLATES]
        assert len(set(ids)) == len(ids)
        assert len(set(names)) == len(names)

    def test_role_ids_unique_within_template(self):
        for t in METRIC_TEMPLATES:
            role_ids = [r.role_id for r in t.roles]
            assert len(set(role_ids)) == len(role_ids), t.template_id

    def test_kinds_and_scale(self):
        by_id = {t.template_id: t for t in METRIC_TEMPLATES}
        assert by_id["T-01"].kind == "simple"
        assert by_id["T-02"].kind == "simple"
        assert by_id["T-03"].kind == "ratio"
        assert by_id["T-03"].scale == 1
        assert by_id["T-04"].kind == "ratio"
        assert by_id["T-04"].scale == 100
        assert by_id["T-05"].kind == "ratio"
        assert by_id["T-05"].scale == 100

    def test_roles_shape(self):
        for t in METRIC_TEMPLATES:
            assert len(t.roles) >= 1, t.template_id
            for r in t.roles:
                assert isinstance(r, FieldRole)
                assert r.role_id
                assert r.label
                assert r.expected_type in {"number", "text", "date"}
                assert r.default_aggregation in {"sum", "avg", "count", "count_distinct"}
                assert isinstance(r.suggest_keywords, tuple)

    def test_simple_templates_single_role(self):
        for t in METRIC_TEMPLATES:
            if t.kind == "simple":
                assert len(t.roles) == 1, t.template_id

    def test_registry_is_json_serializable_constant(self):
        """安全断言：模板是纯常量（可序列化），不含外部读取内容。"""
        payload = json.dumps(
            [dataclasses.asdict(t) for t in METRIC_TEMPLATES], ensure_ascii=False
        )
        assert "T-01" in payload

    def test_get_template(self):
        assert get_template("T-03").name == "客单价"
        assert get_template("T-99") is None

    def test_transformation_templates_role_keys(self):
        """规格 §3.1：T-03 金额+订单标识；T-04 分子/分母标识；T-05 退货+销量。"""
        by_id = {t.template_id: t for t in METRIC_TEMPLATES}
        assert [r.role_id for r in by_id["T-03"].roles] == ["amount", "order_id"]
        assert [r.role_id for r in by_id["T-04"].roles] == ["numerator_id", "denominator_id"]
        assert [r.role_id for r in by_id["T-05"].roles] == ["refund_qty", "sales_qty"]

    def test_ui10_count_ratio_semantics_and_stable_id(self):
        from datapilot.domain.metrics.metric_templates import public_templates

        t = get_template("conversion_rate")
        assert t is not None
        assert t.template_id == "conversion_rate"
        assert t.name == "计数比值（同一筛选范围）"
        assert "同一时间与过滤条件" in t.description
        assert "分别计数" in t.description
        assert "不是带独立转化条件的转化率" in t.description
        assert [x.template_id for x in public_templates()] == [
            "T-01", "T-02", "T-03", "conversion_rate", "T-05",
        ]
        # 本仓库旧报告槽位/调用仍使用 T-04；同一公式和角色继续可解析。
        legacy = get_template("T-04")
        assert legacy is not None
        assert legacy.template_id == "T-04"
        assert legacy.roles == t.roles
        assert legacy.kind == t.kind
        assert legacy.scale == t.scale


# ---------------------------------------------------------------------------
# 类型兼容
# ---------------------------------------------------------------------------

class TestTypeCompatible:
    @pytest.mark.parametrize("eff", ["number", "integer", "real", "numeric", "float"])
    def test_number_role_accepts_numeric_family(self, eff):
        assert type_compatible("number", eff)

    def test_number_role_rejects_text(self):
        assert not type_compatible("number", "text")

    def test_text_role_accepts_text(self):
        assert type_compatible("text", "text")

    def test_text_role_rejects_number(self):
        assert not type_compatible("text", "number")

    def test_date_role_accepts_date_family(self):
        assert type_compatible("date", "date")
        assert type_compatible("date", "datetime")


# ---------------------------------------------------------------------------
# 推荐关键词（只推荐、不自动生效）
# ---------------------------------------------------------------------------

class TestSuggestField:
    def test_exact_match_beats_substring(self):
        """「销量字段」关键词"数量"必须精确命中"数量"，不得命中"退货数量"。"""
        t = get_template("T-05")
        role = next(r for r in t.roles if r.role_id == "sales_qty")
        assert suggest_field_id(role, _fields()) == "f_qty"

    def test_substring_match(self):
        t = get_template("T-01")
        role = t.roles[0]
        assert suggest_field_id(role, _fields()) == "f_amount"

    def test_no_match_returns_none(self):
        t = get_template("T-01")
        role = t.roles[0]
        fields = [{"id": "f_x", "source_name": "商品名称", "effective_type": "text"}]
        assert suggest_field_id(role, fields) is None

    def test_empty_keywords_returns_none(self):
        """转化率角色无推荐关键词（演示数据缺访客字段），不得瞎猜。"""
        t = get_template("T-04")
        assert suggest_field_id(t.roles[0], _fields()) is None

    def test_type_incompatible_field_not_suggested(self):
        role = FieldRole(
            role_id="amount", label="金额字段", expected_type="number",
            required=True, suggest_keywords=("商品名称",), default_aggregation="sum",
        )
        assert suggest_field_id(role, _fields()) is None


# ---------------------------------------------------------------------------
# 角色映射校验（BR-027/BR-029、EX-024/EX-028）
# ---------------------------------------------------------------------------

class TestResolveMapping:
    def test_simple_mapping_ok(self):
        t = get_template("T-01")
        resolved = resolve_mapping(t, {"amount": "f_amount"}, _fields())
        assert resolved["amount"]["id"] == "f_amount"

    def test_ratio_mapping_ok(self):
        t = get_template("T-03")
        resolved = resolve_mapping(
            t, {"amount": "f_amount", "order_id": "f_order"}, _fields()
        )
        assert resolved["order_id"]["source_name"] == "订单编号"

    def test_unknown_role_rejected(self):
        t = get_template("T-01")
        with pytest.raises(TemplateMappingError) as ei:
            resolve_mapping(t, {"amount": "f_amount", "evil": "f_x"}, _fields())
        assert "角色" in str(ei.value)

    def test_missing_required_role_rejected(self):
        t = get_template("T-03")
        with pytest.raises(TemplateMappingError) as ei:
            resolve_mapping(t, {"amount": "f_amount"}, _fields())
        assert "缺少" in str(ei.value)

    def test_field_not_exist_rejected(self):
        t = get_template("T-01")
        with pytest.raises(TemplateMappingError) as ei:
            resolve_mapping(t, {"amount": "f_nope"}, _fields())
        assert "不存在" in str(ei.value)

    def test_type_mismatch_rejected(self):
        t = get_template("T-01")
        with pytest.raises(TemplateMappingError) as ei:
            resolve_mapping(t, {"amount": "f_name"}, _fields())
        assert "类型" in str(ei.value)

    def test_error_message_contains_role_label(self):
        t = get_template("T-01")
        with pytest.raises(TemplateMappingError) as ei:
            resolve_mapping(t, {"amount": "f_name"}, _fields())
        assert "金额字段" in str(ei.value)


# ---------------------------------------------------------------------------
# 定义生成（BR-028）
# ---------------------------------------------------------------------------

class TestBuildDefinition:
    def _resolved(self, tid, mapping):
        return resolve_mapping(get_template(tid), mapping, _fields())

    def test_t01_builds_v1_sum(self):
        d = build_definition(get_template("T-01"), self._resolved("T-01", {"amount": "f_amount"}))
        assert isinstance(d, MetricDefinitionV1)
        assert d.field_id == "f_amount"
        assert d.aggregation == "sum"

    def test_t02_builds_v1_count_distinct(self):
        d = build_definition(get_template("T-02"), self._resolved("T-02", {"order_id": "f_order"}))
        assert isinstance(d, MetricDefinitionV1)
        assert d.aggregation == "count_distinct"

    def test_t03_builds_v2_ratio_scale_1(self):
        d = build_definition(
            get_template("T-03"),
            self._resolved("T-03", {"amount": "f_amount", "order_id": "f_order"}),
        )
        assert isinstance(d, MetricDefinitionV2)
        assert d.kind == "ratio"
        assert d.scale == 1
        assert d.numerator == RatioPart(field_id="f_amount", aggregation="sum")
        assert d.denominator == RatioPart(field_id="f_order", aggregation="count_distinct")

    def test_t04_builds_v2_ratio_scale_100(self):
        d = build_definition(
            get_template("T-04"),
            self._resolved("T-04", {"numerator_id": "f_order", "denominator_id": "f_name"}),
        )
        assert isinstance(d, MetricDefinitionV2)
        assert d.scale == 100
        assert d.numerator.aggregation == "count_distinct"
        assert d.denominator.aggregation == "count_distinct"

    def test_t05_builds_v2_ratio_scale_100(self):
        d = build_definition(
            get_template("T-05"),
            self._resolved("T-05", {"refund_qty": "f_refund", "sales_qty": "f_qty"}),
        )
        assert isinstance(d, MetricDefinitionV2)
        assert d.scale == 100
        assert d.numerator == RatioPart(field_id="f_refund", aggregation="sum")
        assert d.denominator == RatioPart(field_id="f_qty", aggregation="sum")


# ---------------------------------------------------------------------------
# 口径公式文本（BR-030）
# ---------------------------------------------------------------------------

class TestFormulaText:
    def _resolved(self, tid, mapping):
        return resolve_mapping(get_template(tid), mapping, _fields())

    def test_simple_formula_uses_source_name(self):
        text = build_formula_text(
            get_template("T-01"), self._resolved("T-01", {"amount": "f_amount"})
        )
        assert text == "SUM(实付金额(元))"

    def test_ratio_formula(self):
        text = build_formula_text(
            get_template("T-03"),
            self._resolved("T-03", {"amount": "f_amount", "order_id": "f_order"}),
        )
        assert text == "SUM(实付金额(元)) ÷ COUNT_DISTINCT(订单编号)"

    def test_ratio_formula_scale_100(self):
        text = build_formula_text(
            get_template("T-05"),
            self._resolved("T-05", {"refund_qty": "f_refund", "sales_qty": "f_qty"}),
        )
        assert text == "SUM(退货数量) ÷ SUM(数量) × 100%"
