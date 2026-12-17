"""DP-012 服务层测试：MetricValidationService 校验逻辑。

不连接元数据库，测试通过构造字段列表模拟。真正的仓储交互在集成测试。
"""

import pytest

from datapilot.domain.metrics.metric_definition import MetricDefinitionV1
from datapilot.services.metric_validation_service import (
    MetricValidationError,
    validate_for_save,
)


def _fields():
    """构造一个典型的 DatasetField 模拟列表。"""
    return [
        {"id": "f_amount", "source_name": "order_amount", "effective_type": "number"},
        {"id": "f_order_id", "source_name": "order_id", "effective_type": "text"},
        {"id": "f_count", "source_name": "item_count", "effective_type": "integer"},
        {"id": "f_date", "source_name": "order_date", "effective_type": "date"},
        {"id": "f_name", "source_name": "product_name", "effective_type": "text"},
    ]


# ---------------------------------------------------------------------------
# 名称校验
# ---------------------------------------------------------------------------

class TestMetricNameValidation:
    def test_empty_rejected(self):
        with pytest.raises(MetricValidationError) as ei:
            validate_for_save(
                dataset_id="ds1",
                name="",
                definition=MetricDefinitionV1(field_id="f_amount", aggregation="sum"),
                time_field_id=None,
                existing_fields=_fields(),
                existing_names=set(),
            )
        assert "名称" in str(ei.value)

    def test_whitespace_only_rejected(self):
        with pytest.raises(MetricValidationError):
            validate_for_save(
                dataset_id="ds1",
                name="   ",
                definition=MetricDefinitionV1(field_id="f_amount", aggregation="sum"),
                time_field_id=None,
                existing_fields=_fields(),
                existing_names=set(),
            )

    def test_existing_name_rejected(self):
        with pytest.raises(MetricValidationError) as ei:
            validate_for_save(
                dataset_id="ds1",
                name="销售金额",
                definition=MetricDefinitionV1(field_id="f_amount", aggregation="sum"),
                time_field_id=None,
                existing_fields=_fields(),
                existing_names={"销售金额"},
            )
        assert "重复" in str(ei.value) or "已存在" in str(ei.value)

    def test_64_chars_accepted(self):
        name = "甲" * 64
        validate_for_save(
            dataset_id="ds1",
            name=name,
            definition=MetricDefinitionV1(field_id="f_amount", aggregation="sum"),
            time_field_id=None,
            existing_fields=_fields(),
            existing_names=set(),
        )

    def test_65_chars_rejected(self):
        with pytest.raises(MetricValidationError):
            validate_for_save(
                dataset_id="ds1",
                name="甲" * 65,
                definition=MetricDefinitionV1(field_id="f_amount", aggregation="sum"),
                time_field_id=None,
                existing_fields=_fields(),
                existing_names=set(),
            )

    def test_normal_name_passes(self):
        validate_for_save(
            dataset_id="ds1",
            name="销售金额",
            definition=MetricDefinitionV1(field_id="f_amount", aggregation="sum"),
            time_field_id=None,
            existing_fields=_fields(),
            existing_names=set(),
        )


# ---------------------------------------------------------------------------
# field_id 校验
# ---------------------------------------------------------------------------

class TestMetricFieldIdValidation:
    def test_unknown_field_id_rejected(self):
        with pytest.raises(MetricValidationError) as ei:
            validate_for_save(
                dataset_id="ds1",
                name="X",
                definition=MetricDefinitionV1(field_id="not_exist", aggregation="sum"),
                time_field_id=None,
                existing_fields=_fields(),
                existing_names=set(),
            )
        assert "field_id" in str(ei.value) or "不存在" in str(ei.value)

    def test_existing_field_id_accepted(self):
        validate_for_save(
            dataset_id="ds1",
            name="X",
            definition=MetricDefinitionV1(field_id="f_amount", aggregation="sum"),
            time_field_id=None,
            existing_fields=_fields(),
            existing_names=set(),
        )


# ---------------------------------------------------------------------------
# aggregation 与 field 类型匹配校验
# ---------------------------------------------------------------------------

class TestAggregationTypeMatch:
    @pytest.mark.parametrize("agg", ["sum", "avg"])
    def test_numeric_sum_avg_rejected_on_text(self, agg):
        with pytest.raises(MetricValidationError) as ei:
            validate_for_save(
                dataset_id="ds1",
                name="X",
                definition=MetricDefinitionV1(field_id="f_name", aggregation=agg),
                time_field_id=None,
                existing_fields=_fields(),
                existing_names=set(),
            )
        assert "文本" in str(ei.value) or "不支持" in str(ei.value)

    @pytest.mark.parametrize("agg", ["sum", "avg"])
    def test_numeric_sum_avg_accepted_on_numeric(self, agg):
        validate_for_save(
            dataset_id="ds1",
            name="X",
            definition=MetricDefinitionV1(field_id="f_amount", aggregation=agg),
            time_field_id=None,
            existing_fields=_fields(),
            existing_names=set(),
        )

    def test_count_accepted_on_text(self):
        validate_for_save(
            dataset_id="ds1",
            name="X",
            definition=MetricDefinitionV1(field_id="f_name", aggregation="count"),
            time_field_id=None,
            existing_fields=_fields(),
            existing_names=set(),
        )

    def test_count_distinct_accepted_on_text(self):
        validate_for_save(
            dataset_id="ds1",
            name="X",
            definition=MetricDefinitionV1(field_id="f_name", aggregation="count_distinct"),
            time_field_id=None,
            existing_fields=_fields(),
            existing_names=set(),
        )

    @pytest.mark.parametrize("agg", ["min", "max"])
    def test_min_max_accepted_on_text_num_date(self, agg):
        for fid in ("f_name", "f_amount", "f_date"):
            validate_for_save(
                dataset_id="ds1",
                name="X",
                definition=MetricDefinitionV1(field_id=fid, aggregation=agg),
                time_field_id=None,
                existing_fields=_fields(),
                existing_names=set(),
            )


# ---------------------------------------------------------------------------
# time_field_id 校验
# ---------------------------------------------------------------------------

class TestTimeFieldIdValidation:
    def test_none_time_accepted(self):
        validate_for_save(
            dataset_id="ds1",
            name="X",
            definition=MetricDefinitionV1(field_id="f_amount", aggregation="sum"),
            time_field_id=None,
            existing_fields=_fields(),
            existing_names=set(),
        )

    def test_unknown_time_field_rejected(self):
        with pytest.raises(MetricValidationError) as ei:
            validate_for_save(
                dataset_id="ds1",
                name="X",
                definition=MetricDefinitionV1(field_id="f_amount", aggregation="sum"),
                time_field_id="not_exist",
                existing_fields=_fields(),
                existing_names=set(),
            )
        assert "time_field" in str(ei.value) or "不存在" in str(ei.value)

    def test_non_date_time_field_rejected(self):
        with pytest.raises(MetricValidationError) as ei:
            validate_for_save(
                dataset_id="ds1",
                name="X",
                definition=MetricDefinitionV1(field_id="f_amount", aggregation="sum"),
                time_field_id="f_amount",
                existing_fields=_fields(),
                existing_names=set(),
            )
        assert "日期" in str(ei.value) or "time_field" in str(ei.value)

    def test_date_time_field_accepted(self):
        validate_for_save(
            dataset_id="ds1",
            name="X",
            definition=MetricDefinitionV1(field_id="f_amount", aggregation="sum"),
            time_field_id="f_date",
            existing_fields=_fields(),
            existing_names=set(),
        )


# ---------------------------------------------------------------------------
# 综合：一次调用多个校验同时报错 → 只抛第一个受控异常
# ---------------------------------------------------------------------------

class TestMultiError:
    def test_unknown_field_and_duplicate_name_first_error_captured(self):
        # 两个错误同时存在：field 不存在 + name 重复
        # 函数逐个校验，抛第一个错误
        with pytest.raises(MetricValidationError):
            validate_for_save(
                dataset_id="ds1",
                name="销售金额",
                definition=MetricDefinitionV1(field_id="bad", aggregation="sum"),
                time_field_id=None,
                existing_fields=_fields(),
                existing_names={"销售金额"},
            )

    def test_all_pass_valid_case(self):
        """全部合法场景：不抛异常。"""
        validate_for_save(
            dataset_id="ds1",
            name="销售金额",
            definition=MetricDefinitionV1(field_id="f_amount", aggregation="sum"),
            time_field_id="f_date",
            existing_fields=_fields(),
            existing_names=set(),
        )


# ---------------------------------------------------------------------------
# DP-034：v2 比值定义校验（分子/分母各走「字段存在 + 聚合-类型匹配」）
# ---------------------------------------------------------------------------

class TestV2RatioValidation:
    def _v2(self, num_field="f_amount", num_agg="sum",
            den_field="f_order_id", den_agg="count_distinct"):
        from datapilot.domain.metrics.metric_definition import (
            MetricDefinitionV2,
            RatioPart,
        )
        return MetricDefinitionV2(
            numerator=RatioPart(field_id=num_field, aggregation=num_agg),
            denominator=RatioPart(field_id=den_field, aggregation=den_agg),
        )

    def test_v2_valid_passes(self):
        validate_for_save(
            dataset_id="ds1",
            name="客单价",
            definition=self._v2(),
            time_field_id=None,
            existing_fields=_fields(),
            existing_names=set(),
        )

    def test_v2_sum_on_text_numerator_rejected(self):
        with pytest.raises(MetricValidationError) as ei:
            validate_for_save(
                dataset_id="ds1",
                name="X",
                definition=self._v2(num_field="f_name"),
                time_field_id=None,
                existing_fields=_fields(),
                existing_names=set(),
            )
        assert "分子" in str(ei.value)

    def test_v2_sum_on_text_denominator_rejected(self):
        with pytest.raises(MetricValidationError) as ei:
            validate_for_save(
                dataset_id="ds1",
                name="X",
                definition=self._v2(den_field="f_name", den_agg="sum"),
                time_field_id=None,
                existing_fields=_fields(),
                existing_names=set(),
            )
        assert "分母" in str(ei.value)

    def test_v2_unknown_denominator_field_rejected(self):
        with pytest.raises(MetricValidationError) as ei:
            validate_for_save(
                dataset_id="ds1",
                name="X",
                definition=self._v2(den_field="not_exist"),
                time_field_id=None,
                existing_fields=_fields(),
                existing_names=set(),
            )
        assert "分母" in str(ei.value) or "不存在" in str(ei.value)

    def test_v2_count_distinct_on_text_ok(self):
        validate_for_save(
            dataset_id="ds1",
            name="X",
            definition=self._v2(
                num_field="f_order_id",
                den_field="f_name",
                num_agg="count_distinct",
            ),
            time_field_id=None,
            existing_fields=_fields(),
            existing_names=set(),
        )

    def test_v2_name_rules_still_apply(self):
        with pytest.raises(MetricValidationError):
            validate_for_save(
                dataset_id="ds1",
                name="销售金额",
                definition=self._v2(),
                time_field_id=None,
                existing_fields=_fields(),
                existing_names={"销售金额"},
            )

    def test_v2_time_field_rules_still_apply(self):
        validate_for_save(
            dataset_id="ds1",
            name="客单价",
            definition=self._v2(),
            time_field_id="f_date",
            existing_fields=_fields(),
            existing_names=set(),
        )


class TestUI10SameFieldRatioValidation:
    """FR-14：同字段或同一内部列的新比值必须在共用校验中拒绝。"""

    def _v2(self, num_field: str, den_field: str):
        from datapilot.domain.metrics.metric_definition import (
            MetricDefinitionV2,
            RatioPart,
        )
        return MetricDefinitionV2(
            numerator=RatioPart(field_id=num_field, aggregation="count_distinct"),
            denominator=RatioPart(field_id=den_field, aggregation="count_distinct"),
        )

    def test_same_field_id_rejected_with_specific_message(self):
        with pytest.raises(MetricValidationError, match="分子和分母不能使用同一字段"):
            validate_for_save(
                dataset_id="ds1",
                name="伪转化率",
                definition=self._v2("f_order_id", "f_order_id"),
                time_field_id=None,
                existing_fields=_fields(),
                existing_names=set(),
            )

    def test_distinct_field_ids_resolving_to_same_internal_name_rejected(self):
        fields = _fields()
        fields.extend([
            {"id": "f_alias_a", "source_name": "订单编号别名A", "effective_type": "text", "internal_name": "c_1"},
            {"id": "f_alias_b", "source_name": "订单编号别名B", "effective_type": "text", "internal_name": "C_1"},
        ])
        with pytest.raises(MetricValidationError, match="分子和分母不能使用同一字段"):
            validate_for_save(
                dataset_id="ds1",
                name="同内部字段",
                definition=self._v2("f_alias_a", "f_alias_b"),
                time_field_id=None,
                existing_fields=fields,
                existing_names=set(),
            )

    def test_two_distinct_fields_remain_legal(self):
        validate_for_save(
            dataset_id="ds1",
            name="计数比值",
            definition=self._v2("f_order_id", "f_name"),
            time_field_id=None,
            existing_fields=_fields(),
            existing_names=set(),
        )
