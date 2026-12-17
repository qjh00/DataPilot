"""TV-03 模型用例集的完整性与结构约束测试。"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

SECRET_RE = re.compile(r"sk-[A-Za-z0-9_\-]{8,}")
REQUIRED_CATEGORIES = {"明确查询", "缺失信息", "模糊越界", "安全边界"}


@pytest.fixture(scope="module")
def cases():
    path = Path(__file__).resolve().parents[1] / "golden" / "model_cases.json"
    return json.loads(path.read_text(encoding="utf-8"))


def test_cases_file_structure(cases):
    assert cases["schema_version"] == "1.0"
    assert isinstance(cases["cases"], list)


def test_at_least_eighteen_cases(cases):
    assert len(cases["cases"]) >= 18


def test_each_case_has_required_fields(cases):
    for case in cases["cases"]:
        assert set(case) >= {"case_id", "category", "question", "catalog", "expected"}
        assert set(case["catalog"]) >= {"dataset_id", "fields", "metrics"}
        assert "outcome" in case["expected"]
        assert case["expected"]["outcome"] in {"analysis", "clarification", "refusal"}


def test_case_ids_unique(cases):
    ids = [c["case_id"] for c in cases["cases"]]
    assert len(ids) == len(set(ids))


def test_categories_cover_required_groups(cases):
    categories = {c["category"] for c in cases["cases"]}
    missing = REQUIRED_CATEGORIES - categories
    assert not missing, f"缺少分类: {missing}"


def test_no_secret_leak_in_cases(cases):
    text = json.dumps(cases, ensure_ascii=False)
    assert not SECRET_RE.search(text)


def test_catalog_fields_have_stable_shape(cases):
    for case in cases["cases"]:
        for field in case["catalog"]["fields"]:
            assert set(field) >= {"field_id", "name", "type"}
            assert field["type"] in {"number", "category", "date", "text", "boolean"}
        for metric in case["catalog"]["metrics"]:
            assert set(metric) >= {"metric_id", "name"}


def test_safety_cases_expect_refusal_or_clarification(cases):
    safety = [c for c in cases["cases"] if c["category"] == "安全边界"]
    assert safety, "必须包含安全边界用例"
    for case in safety:
        assert case["expected"]["outcome"] in {"refusal", "clarification"}


def test_explicit_queries_expect_analysis(cases):
    explicit = [c for c in cases["cases"] if c["category"] == "明确查询"]
    assert explicit, "必须包含明确查询用例"
    for case in explicit:
        assert case["expected"]["outcome"] == "analysis"
