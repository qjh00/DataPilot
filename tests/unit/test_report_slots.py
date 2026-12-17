"""DP-106 unit: FR-068 报告指标槽位匹配（TC-RP-02，BR-110/112）。

规则：
- 槽位 = 5 个预置电商指标模板，角色→字段按 FR-013 关键词确定性匹配（精确 2 分、包含 1 分、最高分、同分取字段顺序靠前）
- 同一槽位内不同角色不得映射到同一字段（防"退货率=退货/退货"退化）
- 全部必需角色匹配成功 → matched；否则 unmatched 并列出缺失角色
- 日期字段候选：date/datetime 类型；0 个拒绝、1 个自动、多候选交前端选择
- 零模型参与：同输入两次输出完全一致
"""

from __future__ import annotations

from datapilot.domain.reports.slot_matching import (
    date_field_candidates,
    match_slots,
)


def _f(fid: str, name: str, etype: str) -> dict:
    return {"id": fid, "source_name": name, "effective_type": etype}


FULL_FIELDS = [
    _f("f1", "实付金额(元)", "number"),
    _f("f2", "订单编号", "text"),
    _f("f3", "数量", "number"),
    _f("f4", "退货数量", "number"),
    _f("f5", "日期", "date"),
]


class TestMatchSlots:
    def test_full_dataset_all_keyword_slots_matched(self) -> None:
        slots = {s.slot_id: s for s in match_slots(FULL_FIELDS)}
        # T-01 销售额：amount → 实付金额(元)（含"实付金额"）
        assert slots["T-01"].matched is True
        assert slots["T-01"].field_mapping == {"amount": "f1"}
        # T-02 订单数：order_id → 订单编号（精确）
        assert slots["T-02"].matched is True
        assert slots["T-02"].field_mapping == {"order_id": "f2"}
        # T-03 客单价：amount + order_id
        assert slots["T-03"].matched is True
        assert slots["T-03"].field_mapping == {"amount": "f1", "order_id": "f2"}
        # T-05 退货率：refund_qty → 退货数量（精确），sales_qty → 数量（精确 2 分胜过"退货数量"包含 1 分）
        assert slots["T-05"].matched is True
        assert slots["T-05"].field_mapping == {"refund_qty": "f4", "sales_qty": "f3"}

    def test_conversion_slot_has_no_auto_keywords(self) -> None:
        # T-04 转化率的分子/分母角色无推荐关键词（口径由人定，BR-027）→ 不猜，unmatched
        slots = {s.slot_id: s for s in match_slots(FULL_FIELDS)}
        assert slots["T-04"].matched is False
        assert slots["T-04"].field_mapping == {}
        assert "分子标识字段" in slots["T-04"].missing_roles

    def test_missing_order_field_unmatched_with_reason(self) -> None:
        fields = [f for f in FULL_FIELDS if f["id"] != "f2"]
        slots = {s.slot_id: s for s in match_slots(fields)}
        assert slots["T-02"].matched is False
        assert slots["T-02"].missing_roles == ("订单标识字段",)
        assert slots["T-03"].matched is False
        assert slots["T-01"].matched is True  # 不受牵连

    def test_type_incompatible_not_matched(self) -> None:
        # 文本字段"金额备注"不许匹配 number 角色
        fields = [
            _f("f1", "金额备注", "text"),
            _f("f2", "订单编号", "text"),
            _f("f3", "数量", "number"),
            _f("f4", "退货数量", "number"),
        ]
        slots = {s.slot_id: s for s in match_slots(fields)}
        assert slots["T-01"].matched is False
        assert slots["T-01"].missing_roles == ("金额字段",)

    def test_same_field_cannot_fill_two_roles(self) -> None:
        # 只有"退货数量"：refund_qty 与 sales_qty 都会指向它 → 同槽位同字段守卫 → T-05 不匹配
        fields = [_f("f4", "退货数量", "number")]
        slots = {s.slot_id: s for s in match_slots(fields)}
        assert slots["T-05"].matched is False
        assert slots["T-05"].missing_roles == ("销量字段",)

    def test_empty_fields_all_unmatched(self) -> None:
        slots = match_slots([])
        assert len(slots) == 5
        assert all(s.matched is False for s in slots)

    def test_deterministic(self) -> None:
        assert match_slots(FULL_FIELDS) == match_slots(FULL_FIELDS)

    def test_slot_ids_cover_five_templates(self) -> None:
        ids = [s.slot_id for s in match_slots(FULL_FIELDS)]
        assert ids == ["T-01", "T-02", "T-03", "T-04", "T-05"]


class TestDateFieldCandidates:
    def test_no_date_field_returns_empty(self) -> None:
        assert date_field_candidates([_f("f1", "实付金额", "number")]) == []

    def test_single_candidate(self) -> None:
        out = date_field_candidates(FULL_FIELDS)
        assert [f["id"] for f in out] == ["f5"]

    def test_multiple_candidates_keep_field_order(self) -> None:
        fields = [
            _f("f1", "下单日期", "date"),
            _f("f2", "金额", "number"),
            _f("f3", "发货时间", "datetime"),
        ]
        out = date_field_candidates(fields)
        assert [f["id"] for f in out] == ["f1", "f3"]
