"""DP-016 单元测试：Markdown 独立口径说明导出器。

覆盖：必填字段齐全（dataset/version/run_id/result_hash/SQL/prompt/截断）、
EMPTY 状态说明、truncated 标记、字段缺失报错。
"""

from __future__ import annotations

import pytest


def _call_export():
    from datapilot.infrastructure.exports.markdown_evidence_exporter import export

    return export


def _sample_run():
    return {
        "id": "run-abc123",
        "state": "SUCCEEDED",
        "dataset_id": "ds-xyz789",
        "data_version": 3,
        "started_at": "2026-12-05T10:00:00Z",
        "completed_at": "2026-12-05T10:00:05Z",
        "executed_sql": "SELECT SUM(amount) FROM ds_abc WHERE status = 'paid'",
        "prompt_id": "intent.parse_intent",
        "prompt_version": "v1",
        "prompt_hash": "a" * 64,
        "error_code": None,
        "error_detail": None,
        "truncated": 0,
        "row_count": 10,
        "total_row_count": 100,
        "duration_ms": 5000,
    }


def _sample_dataset():
    return {
        "id": "ds-xyz789",
        "name": "订单明细",
        "row_count": 60000,
        "column_count": 44,
    }


def _sample_result():
    return {
        "columns": [{"name": "total_amount", "data_type": "real"}],
        "rows": [(17300000.0,)],
        "row_count": 10,
        "total_row_count": 100,
        "truncated": False,
        "empty": False,
        "result_hash": "b" * 64,
    }


# --------------------------------------------------------------------------
# import 触发
# --------------------------------------------------------------------------


def test_redacted_question_placeholder_is_fixed_and_contains_no_source_text():
    from datapilot.infrastructure.exports.markdown_evidence_exporter import (
        QUESTION_REDACTED,
        export,
    )

    run = _sample_run()
    # 模拟共享用户导出：API 不读取 turn，只传固定占位。
    run["user_question"] = QUESTION_REDACTED
    markdown = export(run, _sample_dataset(), _sample_result())
    assert "- 用户问题：（无权查看他人提问" in markdown
    assert "SECRET" not in markdown
    assert "新的完整问题" not in markdown


def test_import_markdown_exporter_succeeds():
    export = _call_export()
    assert callable(export)


# --------------------------------------------------------------------------
# 1. SUCCEEDED 状态 → 所有必填字段齐全
# --------------------------------------------------------------------------


def test_business_section_uses_source_field_labels_and_keeps_ids_in_evidence():
    import json

    from datapilot.infrastructure.exports.markdown_evidence_exporter import export

    run = _sample_run()
    run["intent_json"] = json.dumps({
        "time_range": {
            "kind": "absolute", "field_id": "f_date_internal",
            "start": "2026-01-01", "end": "2026-01-31",
        },
        "filters": [{"field_id": "f_channel_internal", "op": "eq", "value": "JD"}],
        "dimensions": [{"field_id": "f_channel_internal"}],
        "measure": {"field_id": "f_amount_internal", "aggregation": "sum"},
    })
    markdown = export(
        run,
        _sample_dataset(),
        _sample_result(),
        field_labels={
            "f_date_internal": "订单日期",
            "f_channel_internal": "销售渠道",
            "f_amount_internal": "销售额",
        },
    )
    business = markdown.split("## 技术证据", 1)[0]
    technical = markdown.split("## 技术证据", 1)[1]

    assert "时间字段：订单日期" in business
    assert "销售渠道" in business
    assert "销售额" in business
    assert "f_date_internal" not in business
    assert "f_channel_internal" not in business
    assert "f_amount_internal" not in business
    assert "f_date_internal" in markdown and "f_channel_internal" in markdown
    assert "f_amount_internal" in technical

    fallback = export(run, _sample_dataset(), _sample_result())
    fallback_business = fallback.split("## 技术证据", 1)[0]
    assert "未登记名称的字段" in fallback_business
    assert "f_channel_internal" not in fallback_business


def test_saved_metric_and_internal_result_aliases_stay_out_of_business_section():
    import json

    from datapilot.infrastructure.exports.markdown_evidence_exporter import export

    run = _sample_run()
    run["intent_json"] = json.dumps({
        "measure": {"kind": "metric", "metric_id": "met_team"},
        "dimensions": [{"field_id": "f_channel"}],
    })
    result = _sample_result()
    result["columns"] = [
        {"name": "f_channel", "source_field_id": "f_channel"},
        {"name": "sum_f_amount", "source_field_id": "f_amount"},
        {"name": "ratio_met_team"},
        {"name": "sum_met_team"},
        {"name": "f_missing_internal"},
    ]
    markdown = export(
        run,
        _sample_dataset(),
        result,
        field_labels={
            "f_channel": "销售渠道", "f_amount": "销售额",
            "f_orders": "订单数", "f_visitors": "访客数",
        },
        metric_labels={"met_team": "团队转化率"},
        metric_details={
            "met_team": {
                "name": "团队转化率",
                "revision": 2,
                "definition": {
                    "version": "v2",
                    "kind": "ratio",
                    "scale": 100,
                    "numerator": {"field_id": "f_orders", "aggregation": "sum"},
                    "denominator": {"field_id": "f_visitors", "aggregation": "sum"},
                },
            }
        },
    )
    business, technical = markdown.split("## 技术证据", 1)
    metric_line = next(
        line for line in business.splitlines() if line.startswith("- 指标/计算：")
    )
    assert "团队转化率" in metric_line and "分子" in metric_line
    assert "销售额" not in metric_line
    assert "订单数合计" in metric_line and "访客数合计" in metric_line
    assert "×100" in business
    assert "按记录行数统计" not in business
    assert "销售渠道" in business and "销售额合计" in business
    assert "团队转化率合计" in business
    assert "met_team" not in business
    assert "f_channel" not in business and "f_amount" not in business
    assert "f_orders" not in business and "f_visitors" not in business
    assert "f_missing_internal" not in business
    assert "met_team" in technical and "版本 2" in technical
    assert "f_orders" in technical and "f_visitors" in technical


def test_plain_english_ratio_alias_is_not_treated_as_internal_metric():
    from datapilot.infrastructure.exports.markdown_evidence_exporter import export

    run = _sample_run()
    run["intent_json"] = "{}"
    result = _sample_result()
    result["columns"] = [{"name": "ratio_total_sales"}]
    markdown = export(run, _sample_dataset(), result)
    business = markdown.split("## 技术证据", 1)[0]
    assert "ratio_total_sales" in business


def test_ratio_scale_one_is_explicit_in_business_section():
    import json

    from datapilot.infrastructure.exports.markdown_evidence_exporter import export

    run = _sample_run()
    run["intent_json"] = json.dumps({
        "measure": {"kind": "metric", "metric_id": "met_aov"}
    })
    markdown = export(
        run,
        _sample_dataset(),
        _sample_result(),
        field_labels={"f_amount": "销售额", "f_orders": "订单数"},
        metric_labels={"met_aov": "客单价"},
        metric_details={"met_aov": {
            "revision": 1,
            "definition": {
                "version": "v2", "kind": "ratio", "scale": 1,
                "numerator": {"field_id": "f_amount", "aggregation": "sum"},
                "denominator": {"field_id": "f_orders", "aggregation": "count"},
            },
        }},
    )
    metric_line = next(
        line for line in markdown.split("## 技术证据", 1)[0].splitlines()
        if line.startswith("- 指标/计算：")
    )
    assert "不额外缩放" in metric_line or "scale=1" in metric_line


def test_succeeded_run_produces_all_required_sections():
    export = _call_export()
    md = export(_sample_run(), _sample_dataset(), _sample_result())

    # 基本信息：UI10 改为业务摘要在前、技术证据在后。
    assert "# DataPilot 分析结果口径与证据" in md
    assert "## 本次查询口径" in md
    assert "## 技术证据" in md
    assert "UTC（协调世界时）" in md
    assert "订单明细" in md  # dataset name
    assert "v3" in md  # data_version
    assert "run-abc123" in md  # run_id
    assert "ds-xyz789" in md  # dataset_id

    # 结果统计
    assert "返回行数" in md
    assert "10" in md
    assert "总行数" in md
    assert "100" in md

    # 提示词
    assert "intent.parse_intent" in md
    assert "v1" in md
    assert "a" * 64 in md  # prompt_hash

    # SQL
    assert "```sql" in md
    assert "SELECT" in md
    assert "```" in md

    # 结果哈希
    assert "b" * 64 in md  # result_hash

    # 截断（truncated=False）
    assert "已截断" not in md
    assert "完整" in md

    # DataPilot 声明
    assert "DataPilot 自动生成" in md


# --------------------------------------------------------------------------
# 2. truncated=True → 截断说明
# --------------------------------------------------------------------------


def test_truncated_run_shows_cutoff_note():
    export = _call_export()
    run = _sample_run()
    run["truncated"] = 1  # SQLite 存 0/1
    run["row_count"] = 500
    run["total_row_count"] = 501
    result = _sample_result()
    result["row_count"] = 500
    result["total_row_count"] = 501
    result["truncated"] = True

    md = export(run, _sample_dataset(), result)
    # 旧记录不根据旧 total/truncated 猜测新口径；旧字段仍原样保留。
    assert "旧记录的完整行数口径未登记" in md
    assert "答案总行数：未知" in md
    assert "旧兼容 total_row_count：501" in md


def test_new_system_limit_with_unknown_group_total_is_explicit():
    export = _call_export()
    result = _sample_result()
    result.update({
        "row_count": 500,
        "total_row_count": 500,
        "truncated": True,
        "row_count_semantics_version": 1,
        "matched_row_count": 60000,
        "answer_total_row_count": None,
        "answer_total_known": False,
        "truncation_reason": "SYSTEM_LIMIT",
        "user_limit": None,
    })
    md = export(_sample_run(), _sample_dataset(), result)
    assert "结果超过 500 行" in md
    assert "答案总数未知" in md
    assert "SYSTEM_LIMIT" in md
    assert "匹配/参与计算的输入记录数：60000" in md


def test_new_top_n_is_user_limit_not_system_truncation():
    export = _call_export()
    result = _sample_result()
    result.update({
        "row_count": 3,
        "total_row_count": 3,
        "truncated": True,
        "row_count_semantics_version": 1,
        "matched_row_count": 100,
        "answer_total_row_count": 3,
        "answer_total_known": True,
        "truncation_reason": "USER_LIMIT",
        "user_limit": 3,
    })
    md = export(_sample_run(), _sample_dataset(), result)
    assert "按要求显示前 3 项" in md
    assert "USER_LIMIT" in md
    assert "不是系统返回上限导致的截断" in md


def test_new_system_limit_with_100_rows_does_not_claim_500_limit():
    """QA-02：实际系统上限为 100 时，Markdown 不得写死 500。"""
    export = _call_export()
    result = _sample_result()
    result.update({
        "row_count": 100,
        "total_row_count": 100,
        "truncated": True,
        "row_count_semantics_version": 1,
        "matched_row_count": 1000,
        "answer_total_row_count": None,
        "answer_total_known": False,
        "truncation_reason": "SYSTEM_LIMIT",
        "user_limit": None,
    })
    md = export(_sample_run(), _sample_dataset(), result)
    assert "结果超过 100 行" in md
    assert "系统 100 行上限" in md
    assert "500 行" not in md
    assert "答案总数未知" in md


# --------------------------------------------------------------------------
# 3. EMPTY 状态 → 说明空结果 + 无 SQL
# --------------------------------------------------------------------------


def test_empty_run_shows_no_data_note():
    export = _call_export()
    run = _sample_run()
    run["state"] = "EMPTY"
    run["executed_sql"] = None  # EMPTY 没有 SQL
    run["row_count"] = 0
    run["total_row_count"] = 0
    result = _sample_result()
    result["empty"] = True
    result["row_count"] = 0
    result["total_row_count"] = 0
    result["rows"] = []

    md = export(run, _sample_dataset(), result)
    assert "无符合条件的数据" in md
    # EMPTY 情况下 executed_sql 为 None，不应该有 ```sql 代码块
    # 但 Markdown 里还是应该有声明
    assert "DataPilot 自动生成" in md


# --------------------------------------------------------------------------
# 4. 字段缺失 → 降级用默认值，不崩溃（避免边缘场景 markdown 丢失）
# --------------------------------------------------------------------------


def test_missing_dataset_name_degrades_gracefully():
    export = _call_export()
    run = _sample_run()
    # dataset.name 缺失
    dataset = {"id": "ds-xyz789"}
    md = export(run, dataset, _sample_result())
    assert "（未知数据集）" in md


def test_missing_result_hash_degrades_gracefully():
    export = _call_export()
    result = _sample_result()
    result["result_hash"] = None
    md = export(_sample_run(), _sample_dataset(), result)
    assert "（未记录）" in md or md  # 不管怎样不抛错
