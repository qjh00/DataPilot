"""DP-059 领域/服务层测试：FR-025 推荐问题生成（纯函数）。

SpecDD 规格：specs/19-increment-prd-fr025-suggested-questions.md §3.1/§3.2。
不连接数据库、不调模型、不读外部文件。
TDD：先红后绿（本文件先于实现创建）。
"""

from __future__ import annotations

from datapilot.domain.catalog import CatalogField, CatalogMetric, DatasetCatalog
from datapilot.services.suggestion_service import Suggestion, build_suggestions


def _catalog(
    metrics: list[tuple[str, str]],
    fields: list[tuple[str, str, str]],
) -> DatasetCatalog:
    """(metric_id, name) + (field_id, name, effective_type) → 目录快照。"""
    return DatasetCatalog(
        dataset_id="ds-1",
        fields=tuple(CatalogField(fid, name, ftype) for fid, name, ftype in fields),
        metrics=tuple(CatalogMetric(mid, name) for mid, name in metrics),
    )


def _texts(catalog: DatasetCatalog) -> list[str]:
    return [s.text for s in build_suggestions(catalog)]


# ---------------------------------------------------------------------------
# TC-059-01 全素材：T1～T4 模板输出（§3.1 模板表）
# ---------------------------------------------------------------------------


class TestFullCatalog:
    def test_all_four_templates(self):
        catalog = _catalog(
            metrics=[("m-1", "销售额")],
            fields=[
                ("f-date", "交易日期", "date"),
                ("f-dim1", "渠道", "text"),
                ("f-dim2", "品类", "text"),
                ("f-num", "实付金额", "number"),
            ],
        )
        assert _texts(catalog) == [
            "按月查看销售额的变化趋势",
            "各渠道的销售额合计",
            "销售额最高的5个品类",
            "销售额合计是多少",
        ]

    def test_suggestion_shape(self):
        catalog = _catalog(
            metrics=[("m-1", "销售额")],
            fields=[("f-date", "交易日期", "date")],
        )
        items = build_suggestions(catalog)
        assert all(isinstance(s, Suggestion) for s in items)
        assert [s.id for s in items] == [f"sug-{i + 1}" for i in range(len(items))]
        assert all(s.text for s in items)


# ---------------------------------------------------------------------------
# TC-059-02 无指标降级：数值字段替换 {指标}（Q3=A）
# ---------------------------------------------------------------------------


class TestNoMetricFallback:
    def test_number_field_fallback(self):
        catalog = _catalog(
            metrics=[],
            fields=[("f-num", "订单金额", "number"), ("f-date", "下单时间", "date")],
        )
        assert _texts(catalog) == [
            "按月查看订单金额的变化趋势",
            "订单金额合计是多少",
        ]

    def test_no_metric_and_no_number_returns_empty(self):
        catalog = _catalog(
            metrics=[],
            fields=[("f-dim", "渠道", "text"), ("f-date", "交易日期", "date")],
        )
        assert build_suggestions(catalog) == []


# ---------------------------------------------------------------------------
# TC-059-03 素材缺失裁剪：无日期不出现 T1，无文本维度不出现 T2/T3
# ---------------------------------------------------------------------------


class TestTemplateTrimming:
    def test_no_date_field_skips_t1(self):
        catalog = _catalog(
            metrics=[("m-1", "销售额")],
            fields=[("f-dim", "渠道", "text")],
        )
        texts = _texts(catalog)
        assert texts == [
            "各渠道的销售额合计",
            "销售额最高的5个渠道",
            "销售额合计是多少",
        ]

    def test_no_text_field_skips_t2_t3(self):
        catalog = _catalog(
            metrics=[("m-1", "销售额")],
            fields=[("f-date", "交易日期", "date")],
        )
        texts = _texts(catalog)
        assert texts == [
            "按月查看销售额的变化趋势",
            "销售额合计是多少",
        ]


# ---------------------------------------------------------------------------
# TC-059-04 空目录 / 空素材（EX-045）
# ---------------------------------------------------------------------------


class TestEmptyCatalog:
    def test_empty_catalog_returns_empty(self):
        catalog = _catalog(metrics=[], fields=[])
        assert build_suggestions(catalog) == []

    def test_empty_name_fields_ignored(self):
        catalog = _catalog(
            metrics=[("m-1", "")],
            fields=[("f-1", "", "number"), ("f-2", "", "text"), ("f-3", "", "date")],
        )
        assert build_suggestions(catalog) == []


# ---------------------------------------------------------------------------
# TC-059-05 指标轮转、去重、上限 4 条（BR-047）
# ---------------------------------------------------------------------------


class TestRotationAndCap:
    def test_metric_rotation_prefers_distinct_metrics(self):
        catalog = _catalog(
            metrics=[("m-1", "销售额"), ("m-2", "销量")],
            fields=[("f-date", "交易日期", "date")],
        )
        assert _texts(catalog) == [
            "按月查看销售额的变化趋势",
            "销量合计是多少",
        ]

    def test_max_four_and_dedup(self):
        catalog = _catalog(
            metrics=[(f"m-{i}", f"指标{i}") for i in range(6)],
            fields=[
                ("f-date", "交易日期", "date"),
                ("f-dim", "渠道", "text"),
            ],
        )
        items = build_suggestions(catalog)
        assert len(items) == 4
        assert len({s.text for s in items}) == 4

    def test_duplicate_metric_names_keep_two_templates(self):
        catalog = _catalog(
            metrics=[("m-1", "销售额"), ("m-2", "销售额")],
            fields=[("f-date", "交易日期", "date")],
        )
        texts = _texts(catalog)
        assert texts == ["按月查看销售额的变化趋势", "销售额合计是多少"]


# ---------------------------------------------------------------------------
# TC-059-06 BR-050：输出禁止内部标识符（field_id/metric_id/hash）
# ---------------------------------------------------------------------------


class TestNoInternalIdentifiers:
    def test_texts_carry_no_ids(self):
        catalog = _catalog(
            metrics=[("m-hash123", "销售额")],
            fields=[
                ("f-hash456", "交易日期", "date"),
                ("f-hash789", "渠道", "text"),
                ("f-hash000", "实付金额", "number"),
            ],
        )
        for text in _texts(catalog):
            for token in ("m-hash123", "f-hash456", "f-hash789", "f-hash000"):
                assert token not in text

    def test_texts_only_names_and_template_words(self):
        catalog = _catalog(
            metrics=[("m-1", "销售额")],
            fields=[("f-1", "渠道", "text"), ("f-2", "交易日期", "date")],
        )
        names = {"销售额", "渠道", "交易日期"}
        template_words = {"按月查看", "的变化趋势", "各", "的", "合计", "最高的5个", "是多少"}
        for text in _texts(catalog):
            rest = text
            for token in sorted(names | template_words, key=len, reverse=True):
                rest = rest.replace(token, "")
            assert rest == "", f"文案含模板/名称之外的内容: {text!r}"


# ---------------------------------------------------------------------------
# TC-059-07 确定性：同输入两次调用完全一致（BR-047）
# ---------------------------------------------------------------------------


class TestDeterminism:
    def test_same_catalog_same_output(self):
        catalog = _catalog(
            metrics=[("m-1", "销售额"), ("m-2", "销量")],
            fields=[
                ("f-date", "交易日期", "date"),
                ("f-dim1", "渠道", "text"),
                ("f-dim2", "品类", "text"),
                ("f-num", "实付金额", "number"),
            ],
        )
        assert build_suggestions(catalog) == build_suggestions(catalog)


# ---------------------------------------------------------------------------
# TC-059-08 黄金集 S 用例与生成器输出同步（防考题与模板漂移，DP-062）
# ---------------------------------------------------------------------------


class TestGoldenCaseSync:
    def test_s_cases_match_generator_output(self):
        import json
        from pathlib import Path

        payload = json.loads(
            (Path(__file__).resolve().parents[1] / "golden" / "model_cases.json")
            .read_text(encoding="utf-8")
        )
        s_cases = [c for c in payload["cases"] if c["case_id"].startswith("S-")]
        assert s_cases, "黄金集应包含 S- 前缀的 FR-025 推荐问题用例"
        for case in s_cases:
            catalog = case["catalog"]
            ds = DatasetCatalog(
                dataset_id=catalog["dataset_id"],
                fields=tuple(
                    CatalogField(f["field_id"], f["name"], f["type"])
                    for f in catalog["fields"]
                ),
                metrics=tuple(
                    CatalogMetric(m["metric_id"], m["name"])
                    for m in catalog["metrics"]
                ),
            )
            assert case["question"] in _texts(ds), (
                f"{case['case_id']} 的问题不是生成器输出: {case['question']!r}"
            )
