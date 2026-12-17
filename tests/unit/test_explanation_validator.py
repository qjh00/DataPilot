"""DP-014 单元测试：数字溯源校验 ExplanationValidator。

校验规则：模型生成的解释文本中，所有数字必须能在 ResultSummary.numeric_values
里找到（浮点容差 ±0.01）。非法值（来源外数字）导致校验失败。
"""

from __future__ import annotations

import pytest

from datapilot.infrastructure.model.explanation_validator import (
    validate_explanation_grounded,
    validate_numbers_grounded,
)


class TestValidateNumbersGrounded:
    """数字溯源校验：正向 + 反向 + 边界。"""

    # ---- 正向 ---------------------------------------------------------------

    def test_exact_match_passes(self) -> None:
        numeric_values = [1234.56, 5000.0]
        text = "总销售额 1234.56 元，比上月增长 5000.0。"
        assert validate_numbers_grounded(text, numeric_values) is True

    def test_integer_match_from_float_values(self) -> None:
        """numeric_values 是 5000.0，文本写 5000（整数）也算匹配。"""
        assert validate_numbers_grounded("总共有 5000 条数据", [5000.0]) is True

    def test_text_without_numbers_passes(self) -> None:
        """没有数字的文本不需要校验。"""
        assert validate_numbers_grounded("销售趋势稳定，整体表现良好", [1234.56]) is True

    def test_numeric_values_overflow_allowed(self) -> None:
        """不强制覆盖所有数字——numeric_values 里有更多值但文本只提一部分，允许。"""
        assert validate_numbers_grounded(
            "其中最大金额 1234.56", [1234.56, 5000.0, 999.0]
        ) is True

    # ---- 容差 ---------------------------------------------------------------

    def test_float_tolerance_passes(self) -> None:
        """浮点容差 ±0.01 内视为匹配。"""
        numeric_values = [1234.56]
        # 1234.561 距 1234.56 差 0.001 < 0.01 → 匹配
        assert validate_numbers_grounded("销售额 1234.561", numeric_values) is True

    def test_float_outside_tolerance_fails(self) -> None:
        """容差外（±0.01 以上）算来源外数字。"""
        numeric_values = [1234.56]
        # 1234.60 距 1234.56 差 0.04 > 0.01
        assert validate_numbers_grounded("销售额 1234.60", numeric_values) is False

    # ---- 反向 ---------------------------------------------------------------

    def test_out_of_range_number_fails(self) -> None:
        numeric_values = [1234.56]
        text = "销售金额高达 200000 元"
        assert validate_numbers_grounded(text, numeric_values) is False

    def test_fake_number_mixed_with_real_fails(self) -> None:
        """正确数字 + 错误数字 → 整体拒绝（宁缺毋滥）。"""
        numeric_values = [1234.56, 5000.0]
        text = "真实数据 1234.56 和 5000，外加虚构 99999。"
        assert validate_numbers_grounded(text, numeric_values) is False

    # ---- 边界 ---------------------------------------------------------------

    def test_empty_numeric_values_rejects_any_number(self) -> None:
        """numeric_values 为空（0 行结果）但文本有数字 → 拒绝。"""
        assert validate_numbers_grounded("显示 1000 条", []) is False

    def test_empty_text_passes(self) -> None:
        """空文本 → 无数字 → 通过。"""
        assert validate_numbers_grounded("", [1234.56]) is True

    def test_negative_numbers_matched(self) -> None:
        """负数也要能匹配。"""
        assert validate_numbers_grounded("亏损 -500.0 元", [-500.0, 1234.0]) is True

    def test_negative_number_faked_fails(self) -> None:
        assert validate_numbers_grounded("亏损 -999.0 元", [-500.0, 1234.0]) is False

    def test_percentage_embedded_in_text_extracted(self) -> None:
        """百分比中的数字也会被提取。"""
        assert validate_numbers_grounded("增长 150%", [150.0]) is True


def _small_summary(**overrides):
    summary = {
        "row_count": 3,
        "numeric_values": [3.0, 100.0, 200.0, 300.0, 600.0],
        "coverage": {"mode": "all_rows", "total_rows": 3, "provided_rows": 3},
        "primary_dimension": "shop",
        "primary_numeric_column": "amount",
        "dimension_facts": [
            {"label": "JD", "value": 100.0},
            {"label": "TM", "value": 200.0},
            {"label": "PDD", "value": 300.0},
        ],
        "key_facts": {
            "row_count": 3,
            "sum": 600.0,
            "max": {"label": "PDD", "value": 300.0},
            "min": {"label": "JD", "value": 100.0},
            "sort_direction": None,
        },
    }
    summary.update(overrides)
    return summary


class TestUI10Task7ObservationMapping:
    def test_correct_dimension_value_pair_passes(self) -> None:
        summary = _small_summary()
        assert validate_explanation_grounded(
            summary=summary,
            observations=["JD 的金额为 100", "TM 的金额为 200"],
        ) is True

    def test_cross_channel_swap_with_an_existing_number_fails(self) -> None:
        summary = _small_summary()
        assert validate_explanation_grounded(
            summary=summary,
            observations=["JD 的金额为 300"],
        ) is False
        assert validate_explanation_grounded(
            summary=summary,
            observations=["TM 的金额为 100"],
        ) is False

    def test_total_sentence_without_dimension_label_is_not_overmatched(self) -> None:
        summary = _small_summary()
        assert validate_explanation_grounded(
            summary=summary,
            summary_text="本次全部 3 行，金额合计 600。",
            observations=["整体金额合计为 600，共 3 行。"],
        ) is True

    def test_max_min_fact_labels_match_programmatic_extrema(self) -> None:
        summary = _small_summary()
        assert validate_explanation_grounded(
            summary=summary,
            observations=["最大金额为 PDD 的 300，最小金额为 JD 的 100。"],
        ) is True
        assert validate_explanation_grounded(
            summary=summary,
            observations=["最大金额为 JD 的 300。"],
        ) is False

    @pytest.mark.parametrize("text", [
        "JD 最高。",
        "PDD 最低。",
        "JD 的销售额最高。",
    ])
    def test_extreme_label_is_checked_even_without_a_number(
        self, text: str
    ) -> None:
        assert validate_explanation_grounded(
            summary=_small_summary(), observations=[text]
        ) is False

    @pytest.mark.parametrize("text", [
        "PDD 最高。",
        "JD 最低。",
        "PDD 的销售额最高。",
    ])
    def test_correct_extreme_label_without_a_number_passes(
        self, text: str
    ) -> None:
        assert validate_explanation_grounded(
            summary=_small_summary(), observations=[text]
        ) is True

    def test_multiple_labels_without_reliable_pairing_fail_closed(self) -> None:
        summary = _small_summary()
        # 同一句出现多个标签和数值，但没有逐标签绑定结构；不得靠集合巧合通过。
        assert validate_explanation_grounded(
            summary=summary,
            observations=["JD、TM 的金额分别为 100 和 200。"],
        ) is True
        assert validate_explanation_grounded(
            summary=summary,
            observations=["JD、TM 的金额为 200 和 100。"],
        ) is False
        assert validate_explanation_grounded(
            summary=summary,
            observations=["JD 和 TM 合计 300。"],
        ) is False

    def test_unknown_dimension_label_with_number_fails_closed(self) -> None:
        summary = _small_summary()
        assert validate_explanation_grounded(
            summary=summary,
            observations=["UNKNOWN 的金额为 100。"],
        ) is False

    def test_dimension_sentence_without_number_still_passes(self) -> None:
        summary = _small_summary()
        assert validate_explanation_grounded(
            summary=summary,
            observations=["结果包含 JD、TM 和 PDD。"],
        ) is True

    def test_invalid_arithmetic_derivation_is_not_allowed(self) -> None:
        summary = _small_summary()
        # 600 是合法合计，但 “JD + TM = 600” 不是程序给出的 JD/TM 合计事实。
        assert validate_explanation_grounded(
            summary=summary,
            observations=["JD 与 TM 的金额合计为 600。"],
        ) is False

    def test_sample_rows_reject_assigning_unprovided_dimension_values(self) -> None:
        summary = _small_summary(
            coverage={
                "mode": "sample_rows",
                "total_rows": 21,
                "provided_rows": 3,
                "omitted_rows": 18,
            },
            dimension_facts=[
                {"label": "JD", "value": 100.0},
                {"label": "TM", "value": 200.0},
                {"label": "PDD", "value": 300.0},
            ],
            key_facts={"row_count": 21, "sum": None, "max": None, "min": None},
        )
        assert validate_explanation_grounded(
            summary=summary,
            observations=["JD 的金额为 100。"],
        ) is True
        assert validate_explanation_grounded(
            summary=summary,
            observations=["其余渠道金额为 200。"],
        ) is False

    def test_sample_notice_with_real_row_counts_is_not_treated_as_amount(self) -> None:
        summary = _small_summary(
            coverage={
                "mode": "sample_rows",
                "total_rows": 21,
                "provided_rows": 3,
                "omitted_rows": 18,
            },
            key_facts={"row_count": 21, "sum": None, "max": None, "min": None},
        )
        assert validate_explanation_grounded(
            summary=summary,
            observations=[
                "仅依据前 3 行样例，其余 18 行未逐行解读；"
                "未提供行的维度—数值对应关系不可推断。"
            ],
        ) is True

    def test_unknown_chinese_dimension_label_with_existing_value_fails(self) -> None:
        summary = _small_summary()
        assert validate_explanation_grounded(
            summary=summary,
            observations=["未知渠道的金额为 300。"],
        ) is False
        assert validate_explanation_grounded(
            summary=summary,
            observations=["JD 的金额为 100，未知渠道的金额为 300。"],
        ) is False

    def test_unlabeled_chinese_entity_cannot_borrow_another_dimensions_number(
        self,
    ) -> None:
        summary = _small_summary()
        # 100 属于 JD，但“拼多多”不在本次事实表中；不能因为数字在白名单
        # 内就绕过实体—数值归属校验。
        assert validate_explanation_grounded(
            summary=summary, observations=["拼多多为 100。"]
        ) is False
        assert validate_explanation_grounded(
            summary=summary, observations=["JD 为 100。"]
        ) is True
        assert validate_explanation_grounded(
            summary=summary, observations=["销售额合计为 600。"]
        ) is True

    @pytest.mark.parametrize("text", [
        "拼多多销售额为 100。",
        "Fake JD 为 100。",
        "Amazon sales 为 100。",
    ])
    def test_unknown_entity_cannot_hide_behind_known_column_or_label(
        self, text: str
    ) -> None:
        summary = _small_summary()
        assert validate_explanation_grounded(
            summary=summary, observations=[text]
        ) is False

    def test_known_label_with_measure_word_still_maps_to_its_value(self) -> None:
        summary = _small_summary()
        assert validate_explanation_grounded(
            summary=summary, observations=["JD 销售额为 100。"]
        ) is True
        assert validate_explanation_grounded(
            summary=summary, observations=["TM 的销售金额为 200。"]
        ) is True

    def test_overall_sum_and_extreme_values_match_program_facts(self) -> None:
        summary = _small_summary()
        assert validate_explanation_grounded(
            summary=summary, observations=["整体合计为 100。"]
        ) is False
        assert validate_explanation_grounded(
            summary=summary, observations=["最高销售额为 100。"]
        ) is False
        assert validate_explanation_grounded(
            summary=summary, observations=["最低销售额为 300。"]
        ) is False
        assert validate_explanation_grounded(
            summary=summary, observations=["整体合计为 600。"]
        ) is True
        assert validate_explanation_grounded(
            summary=summary, observations=["最高销售额为 300。"]
        ) is True
        assert validate_explanation_grounded(
            summary=summary, observations=["最低销售额为 100。"]
        ) is True

    @pytest.mark.parametrize("text", [
        "Fake JD 的金额：100。",
        "Fake JD，销售额为 100。",
        "Fake-JD 为 100。",
        "Fake（JD）为 100。",
        "100 是 Fake JD 的销售额。",
    ])
    def test_r3_unknown_entities_with_punctuation_and_possessives_fail(
        self, text: str
    ) -> None:
        assert validate_explanation_grounded(
            summary=_small_summary(), observations=[text]
        ) is False

    @pytest.mark.parametrize("text", [
        "JD 的金额：100。",
        "100 是 JD 的销售额。",
        "JD，销售额为 100。",
        "PDD最高，金额为 300。",
        "整体合计为 600。",
        "整体合计为 600，其中 JD 为 100。",
    ])
    def test_r3_known_subjects_and_overall_context_still_pass(
        self, text: str
    ) -> None:
        assert validate_explanation_grounded(
            summary=_small_summary(), observations=[text]
        ) is True

    @pytest.mark.parametrize("text", [
        "整体合计为 600（JD）。",
        "整体合计为 100（JD）。",
        "整体合计为 100 且与 JD 相同。",
        "整体合计为 100，其中 JD 为 100。",
        "PDD 最高，金额为 100。",
    ])
    def test_r3_overall_facts_cannot_hide_behind_known_labels(
        self, text: str
    ) -> None:
        assert validate_explanation_grounded(
            summary=_small_summary(), observations=[text]
        ) is False

    @pytest.mark.parametrize("text", [
        "JD 为 100，销售额为 200。",
        "JD 为 100，金额为 200。",
        "PDD 为 300，金额为 100。",
        "JD，销售额为 200。",
        "JD，金额为 300。",
    ])
    def test_cross_clause_value_cannot_change_subject_to_another_fact(
        self, text: str
    ) -> None:
        assert validate_explanation_grounded(
            summary=_small_summary(), observations=[text]
        ) is False

    def test_cross_clause_value_can_continue_same_known_subject(self) -> None:
        assert validate_explanation_grounded(
            summary=_small_summary(),
            observations=["JD 为 100，销售额为 100。"],
        ) is True

    @pytest.mark.parametrize("text", [
        "C01 最高为 1。",
        "C01 最高，金额为 1。",
        "C01 最高。",
    ])
    def test_uncomputed_extrema_keep_legacy_whitelist_contract(
        self, text: str
    ) -> None:
        summary = _small_summary()
        summary["dimension_facts"] = [{"label": "C01", "value": 1.0}]
        summary["key_facts"]["max"] = None
        summary["key_facts"]["min"] = None
        summary["numeric_values"].append(1.0)
        assert validate_explanation_grounded(
            summary=summary, observations=[text]
        ) is True

    @pytest.mark.parametrize("text", [
        "C01 最高，金额为 2。",
        "TM 最高，金额为 1。",
    ])
    def test_null_extrema_still_require_channel_value_match(
        self, text: str
    ) -> None:
        summary = _small_summary()
        summary["dimension_facts"] = [
            {"label": "C01", "value": 1.0},
            {"label": "TM", "value": 2.0},
        ]
        summary["key_facts"]["max"] = None
        summary["key_facts"]["min"] = None
        summary["numeric_values"].extend([1.0, 2.0])
        assert validate_explanation_grounded(
            summary=summary, observations=[text]
        ) is False

    @pytest.mark.parametrize("text", [
        "JD，销售额为 100，金额为 200。",
        "JD 为 100，销售额为 100，金额为 300。",
    ])
    def test_every_continuing_clause_matches_the_same_channel(
        self, text: str
    ) -> None:
        assert validate_explanation_grounded(
            summary=_small_summary(), observations=[text]
        ) is False

    @pytest.mark.parametrize("text", [
        "整体合计为 600，且与 JD 相同。",
        "整体合计为 600，与 JD 相同。",
    ])
    def test_overall_equality_relation_without_independent_value_fails(
        self, text: str
    ) -> None:
        assert validate_explanation_grounded(
            summary=_small_summary(), observations=[text]
        ) is False

    @pytest.mark.parametrize("text", [
        "整体合计为 600，销售额为 100。",
        "整体合计为 600，销售额为 600。",
    ])
    def test_unbound_metric_after_overall_clause_fails(
        self, text: str
    ) -> None:
        assert validate_explanation_grounded(
            summary=_small_summary(), observations=[text]
        ) is False

    @pytest.mark.parametrize("text", [
        "全渠道总金额为 100。",
        "总金额为 100。",
        "全渠道总金额为 100（JD）。",
    ])
    def test_total_amount_alias_uses_sum_and_ambiguity_rules(
        self, text: str
    ) -> None:
        assert validate_explanation_grounded(
            summary=_small_summary(), observations=[text]
        ) is False

    @pytest.mark.parametrize("text", [
        "整体合计为 600；与 JD 相同。",
        "整体合计为 600。与 JD 相同。",
        "整体合计为 600；且与 JD 一致。",
    ])
    def test_terminal_punctuation_does_not_hide_unsupported_equality(
        self, text: str
    ) -> None:
        assert validate_explanation_grounded(
            summary=_small_summary(), observations=[text]
        ) is False

    @pytest.mark.parametrize("text", [
        "JD 为 100，最高为 300。",
        "JD 为 100，总金额为 600。",
    ])
    def test_explicit_overall_clause_does_not_inherit_channel(
        self, text: str
    ) -> None:
        assert validate_explanation_grounded(
            summary=_small_summary(), observations=[text]
        ) is True

    @pytest.mark.parametrize("text", [
        "整体合计为 1218，与 618渠道相同。",
        "整体合计为 1218。与 618渠道相同。",
    ])
    def test_numeric_label_does_not_supply_independent_equality_value(
        self, text: str
    ) -> None:
        summary = _small_summary()
        summary["dimension_facts"] = [
            {"label": "618渠道", "value": 618.0},
            {"label": "JD", "value": 600.0},
        ]
        summary["key_facts"]["sum"] = 1218.0
        summary["numeric_values"].extend([600.0, 618.0, 1218.0])
        assert validate_explanation_grounded(
            summary=summary, observations=[text]
        ) is False

    @pytest.mark.parametrize("text", [
        "整体合计为 1218，其中 618渠道为 618。",
        "整体合计为 600，其中 C01 为 1。",
    ])
    def test_numeric_labels_with_independent_values_remain_valid(
        self, text: str
    ) -> None:
        summary = _small_summary()
        summary["numeric_values"].extend([1.0, 600.0, 618.0, 1218.0])
        if "618" in text:
            summary["dimension_facts"] = [
                {"label": "618渠道", "value": 618.0},
                {"label": "JD", "value": 600.0},
            ]
            summary["key_facts"]["sum"] = 1218.0
        else:
            summary["dimension_facts"] = [{"label": "C01", "value": 1.0}]
        assert validate_explanation_grounded(
            summary=summary, observations=[text]
        ) is True

    @pytest.mark.parametrize("text", [
        "共 100 行。",
        "整体合计为 600，该行销售额为 100。",
    ])
    def test_row_word_does_not_exempt_unbound_numbers(
        self, text: str
    ) -> None:
        assert validate_explanation_grounded(
            summary=_small_summary(), observations=[text]
        ) is False

    @pytest.mark.parametrize("text", [
        "整体销售额为 100（JD）。",
        "全渠道销售额为 100 且与 JD 相同。",
    ])
    def test_overall_sales_aliases_use_sum_and_ambiguity_rules(
        self, text: str
    ) -> None:
        assert validate_explanation_grounded(
            summary=_small_summary(), observations=[text]
        ) is False

    @pytest.mark.parametrize("text", [
        "整体销售额为 600。",
        "JD 为 100，总销售额为 600。",
        "总体为 600。",
        "峰值为 300。",
    ])
    def test_overall_and_peak_aliases_have_consistent_fact_semantics(
        self, text: str
    ) -> None:
        assert validate_explanation_grounded(
            summary=_small_summary(), observations=[text]
        ) is True

    @pytest.mark.parametrize("text", [
        "整体合计为 600，其中 C01 为 100。",
        "整体合计为 600，其中 618渠道为 600。",
    ])
    def test_numeric_label_after_wherein_is_not_whitelist_number(
        self, text: str
    ) -> None:
        summary = _small_summary()
        if "C01" in text:
            summary["dimension_facts"] = [{"label": "C01", "value": 100.0}]
        else:
            summary["dimension_facts"] = [{"label": "618渠道", "value": 600.0}]
        assert validate_explanation_grounded(
            summary=summary, observations=[text]
        ) is True

    @pytest.mark.parametrize("text", [
        "JD 为 100，查询结果行数为 100。",
        "符合条件的有 100 行。",
    ])
    def test_row_count_claims_cannot_borrow_amounts(
        self, text: str
    ) -> None:
        summary = _small_summary()
        summary["key_facts"]["total_row_count"] = 1634
        assert validate_explanation_grounded(
            summary=summary, observations=[text]
        ) is False

    @pytest.mark.parametrize("text", [
        "JD 为 100，行数为 3。",
        "JD 为 100，该查询影响 3 行。",
        "查询结果行数为 3。",
        "结果集有 3 行。",
        "JD 为 100，查询结果有 3 行。",
    ])
    def test_row_and_affected_count_take_priority_over_channel_inheritance(
        self, text: str
    ) -> None:
        assert validate_explanation_grounded(
            summary=_small_summary(), observations=[text]
        ) is True

    @pytest.mark.parametrize("text", [
        "全部销售额为 100（JD）。",
    ])
    def test_all_sales_alias_participates_in_sum_ambiguity(self, text: str) -> None:
        assert validate_explanation_grounded(
            summary=_small_summary(), observations=[text]
        ) is False

    @pytest.mark.parametrize("text", [
        "全部销售额为 600。",
        "全渠道销售额为 600。",
    ])
    def test_all_sales_alias_positive_contract(self, text: str) -> None:
        assert validate_explanation_grounded(
            summary=_small_summary(), observations=[text]
        ) is True

    @pytest.mark.parametrize("text", [
        "JD 为 100，查询结果有 100 行。",
    ])
    def test_query_result_has_row_count_predicate(self, text: str) -> None:
        assert validate_explanation_grounded(
            summary=_small_summary(), observations=[text]
        ) is False

    def test_query_result_has_correct_row_count_without_label(self) -> None:
        assert validate_explanation_grounded(
            summary=_small_summary(), observations=["查询结果有 3 行。"]
        ) is True

    @pytest.mark.parametrize("text", [
        "所有渠道销售额为 100（JD）。",
        "全量销售额为 100（JD）。",
    ])
    def test_all_channels_and_full_amount_aliases_reject_ambiguity(
        self, text: str
    ) -> None:
        assert validate_explanation_grounded(
            summary=_small_summary(), observations=[text]
        ) is False

    @pytest.mark.parametrize("text", [
        "所有渠道销售额为 600。",
        "全量销售额为 600。",
    ])
    def test_all_channels_and_full_amount_aliases_positive(self, text: str) -> None:
        assert validate_explanation_grounded(
            summary=_small_summary(), observations=[text]
        ) is True

    def test_pure_numeric_label_after_wherein_is_recognized(self) -> None:
        summary = _small_summary(
            dimension_facts=[
                {"label": "JD", "value": 100.0},
                {"label": "100", "value": 200.0},
                {"label": "PDD", "value": 300.0},
            ]
        )
        assert validate_explanation_grounded(
            summary=summary, observations=["其中 100 为 200。"]
        ) is True

    def test_overall_ambiguity_fails_even_when_channel_value_equals_sum(self) -> None:
        summary = _small_summary()
        summary["dimension_facts"] = [
            {"label": "JD", "value": 600.0},
            {"label": "TM", "value": 0.0},
        ]
        summary["key_facts"]["sum"] = 600.0
        summary["key_facts"]["max"] = {"label": "JD", "value": 600.0}
        summary["key_facts"]["min"] = {"label": "TM", "value": 0.0}
        for text in (
            "整体合计为 600（JD）。",
            "整体合计为 600 且与 JD 相同。",
        ):
            assert validate_explanation_grounded(
                summary=summary, observations=[text]
            ) is False

    def test_uncomputed_overall_fact_keeps_legacy_whitelist_contract(self) -> None:
        summary = _small_summary()
        summary["key_facts"]["sum"] = None
        summary["key_facts"]["max"] = None
        summary["key_facts"]["min"] = None
        # 1730 已在该真实结果的 numeric_values 中，但此摘要未计算整体
        # sum/max/min（例如非全量或无法唯一映射），不得把“未计算”当错误。
        summary["numeric_values"].append(1730.0)
        assert validate_explanation_grounded(
            summary=summary, summary_text="销售金额合计为 1730", observations=[]
        ) is True

    def test_numeric_like_known_label_is_not_counted_as_a_second_value(self) -> None:
        summary = _small_summary(
            dimension_facts=[
                {"label": "618", "value": 100.0},
                {"label": "TM", "value": 200.0},
                {"label": "PDD", "value": 300.0},
            ]
        )
        assert validate_explanation_grounded(
            summary=summary,
            observations=["618 的金额为 100。"],
        ) is True

    def test_numeric_label_does_not_hijack_another_rows_amount(self) -> None:
        summary = _small_summary(
            dimension_facts=[
                {"label": "JD", "value": 100.0},
                {"label": "100", "value": 200.0},
                {"label": "PDD", "value": 300.0},
            ]
        )
        assert validate_explanation_grounded(
            summary=summary, observations=["JD 的金额为 100。"]
        ) is True

    def test_numeric_label_cannot_be_reused_as_amount_at_value_position(self) -> None:
        summary = _small_summary(
            numeric_values=[3.0, 100.0, 200.0, 300.0, 600.0],
            dimension_facts=[
                {"label": "618", "value": 100.0},
                {"label": "TM", "value": 200.0},
                {"label": "PDD", "value": 300.0},
            ],
        )
        # 618 是标签而非金额，且不在数值白名单；即使作为标签出现过，
        # 写到金额位置也必须被原有数字校验拒绝。
        assert validate_explanation_grounded(
            summary=summary, observations=["TM 的金额为 618。"]
        ) is False

    def test_coverage_count_in_same_clause_does_not_count_as_dimension_value(self) -> None:
        summary = _small_summary()
        assert validate_explanation_grounded(
            summary=summary, observations=["前 3 行中，JD 的金额为 100。"]
        ) is True

    def test_all_channels_total_without_specific_label_passes(self) -> None:
        summary = _small_summary()
        assert validate_explanation_grounded(
            summary=summary,
            observations=["全渠道的总金额为 600。"],
        ) is True

    def test_row_count_is_allowed_for_sample_and_all_modes(self) -> None:
        summary = _small_summary(
            coverage={
                "mode": "sample_rows",
                "total_rows": 21,
                "provided_rows": 3,
                "omitted_rows": 18,
            },
            key_facts={"row_count": 21, "sum": None, "max": None, "min": None},
        )
        assert validate_explanation_grounded(
            summary=summary, observations=["本次结果共 21 行，当前提供 3 行样例。"]
        ) is True

    def test_sample_mode_rejects_claim_of_full_dimension_coverage(self) -> None:
        summary = _small_summary(
            coverage={
                "mode": "sample_rows",
                "total_rows": 21,
                "provided_rows": 3,
                "omitted_rows": 18,
            },
            key_facts={"row_count": 21, "sum": None, "max": None, "min": None},
        )
        assert validate_explanation_grounded(
            summary=summary, observations=["本次已覆盖全部渠道。"]
        ) is False
        assert validate_explanation_grounded(
            summary=summary, observations=["以上全部 3 行均已逐行展示。"]
        ) is True

    def test_generic_channel_value_without_any_label_fails_closed(self) -> None:
        summary = _small_summary()
        assert validate_explanation_grounded(
            summary=summary, observations=["渠道金额为 300。"]
        ) is False
        assert validate_explanation_grounded(
            summary=summary, observations=["全部渠道合计为 600。"]
        ) is True

    def test_measure_possessive_without_specific_label_passes(self) -> None:
        summary = _small_summary()
        assert validate_explanation_grounded(
            summary=summary, observations=["销售额的合计为 600。"]
        ) is True

    @pytest.mark.parametrize("text", [
        "JD 金额较高，因为渠道活动带来了增长。",
        "销售额下降导致了整体波动。",
        "建议增加 JD 的投放。",
        "应该优先提升 TM 的销售额。",
        "JD 的下降受渠道活动影响。",
        "该变化有助于提升销售额。",
        "平台补贴带动了 JD 增长。",
    ])
    def test_causal_and_business_advice_text_is_rejected(self, text: str) -> None:
        summary = _small_summary()
        assert validate_explanation_grounded(
            summary=summary, observations=[text]
        ) is False

    def test_descriptive_extrema_and_coverage_are_not_business_advice(self) -> None:
        summary = _small_summary()
        assert validate_explanation_grounded(
            summary=summary,
            observations=[
                "最大金额为 PDD 的 300，最小金额为 JD 的 100。",
                "本次全部 3 行均已逐行展示。",
                "该查询影响 3 行。",
                "受影响行数为 3。",
                "受影响的行数为 3。",
                "受影响的记录数为 3。",
            ],
        ) is True

    @pytest.mark.parametrize(
        ("label", "sentence"),
        [
            ("2026-07", "2026-07 的商品净销售额为 100。"),
            ("2026年7月", "2026年7月的商品净销售额为100元。"),
            ("2026-Q3", "2026-Q3 的商品净销售额为 100。"),
            ("2026-08-03", "2026-08-03 的商品净销售额为 100。"),
        ],
    )
    def test_period_label_digits_are_not_metric_numbers(
        self, label: str, sentence: str
    ) -> None:
        summary = {
            "columns": ["交易日期·按月汇总", "商品净销售额(元)合计"],
            "numeric_values": [3.0, 100.0, 200.0, 300.0, 600.0],
            "dimension_facts": [{"label": label, "value": 100.0}],
            "key_facts": {
                "row_count": 3,
                "sum": 600.0,
                "max": None,
                "min": None,
            },
            "coverage": {
                "mode": "all_rows",
                "total_rows": 3,
                "provided_rows": 3,
            },
            "primary_dimension": "交易日期·按月汇总",
            "primary_numeric_column": "商品净销售额(元)合计",
        }

        assert validate_explanation_grounded(
            summary=summary, observations=[sentence]
        ) is True
        # 日期数字被豁免不代表可以编造同一主体的金额。
        forged = sentence.replace("100", "999")
        assert validate_explanation_grounded(
            summary=summary, observations=[forged]
        ) is False

    @pytest.mark.parametrize(
        "sentence",
        [
            "2026-07 的商品净销售额为 2026-08。",
            "商品净销售额为 2026-07。",
            "2026-07 的商品净销售额为 2026年8月。",
            "净销售额为2026-07 的日期。",
            "净销售额为2026-08：待定。",
            "净销售额达2026-08：待定。",
            "净销售额高达2026-07 的日期。",
            "净销售额为人民币2026-07。",
        ],
    )
    def test_period_label_in_value_position_cannot_be_forged_as_number(
        self, sentence: str
    ) -> None:
        summary = {
            "columns": ["month", "amount"],
            "numeric_values": [100.0, 200.0],
            "dimension_facts": [
                {"label": "2026-07", "value": 100.0},
                {"label": "2026-08", "value": 200.0},
            ],
            "key_facts": {"row_count": 2, "sum": 300.0},
            "coverage": {"mode": "all_rows", "total_rows": 2, "provided_rows": 2},
            "primary_dimension": "month",
            "primary_numeric_column": "amount",
        }
        assert validate_explanation_grounded(
            summary=summary, observations=[sentence]
        ) is False

    def test_unknown_period_label_cannot_borrow_known_value(self) -> None:
        summary = {
            "columns": ["month", "amount"],
            "numeric_values": [100.0],
            "dimension_facts": [{"label": "2026-07", "value": 100.0}],
            "key_facts": {"row_count": 1, "sum": 100.0},
            "coverage": {"mode": "all_rows", "total_rows": 1, "provided_rows": 1},
        }
        assert validate_explanation_grounded(
            summary=summary,
            observations=["2099-01 的金额为 100。"],
        ) is False

    def test_legacy_summary_without_dimension_facts_keeps_global_check(self) -> None:
        # 既有直接调用方/旧事件没有新字段时，不改变“每个数字必须出现”的契约。
        assert validate_explanation_grounded(
            summary={"numeric_values": [1234.0, 5000.0]},
            summary_text="总销售额 1234",
            observations=["另一个数字 5000"],
        ) is True
        assert validate_explanation_grounded(
            summary={"numeric_values": [1234.0, 5000.0]},
            observations=["另一个数字 999"],
        ) is False

    def test_original_function_signature_is_unchanged(self) -> None:
        # 原函数仍是纯数字白名单入口，供报告等既有调用方复用。
        assert validate_numbers_grounded("JD 的金额为 300", [100.0, 300.0]) is True
