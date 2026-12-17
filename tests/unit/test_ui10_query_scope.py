from __future__ import annotations

import json
from types import SimpleNamespace

from datapilot.services.evidence_service import EvidenceService


def test_query_scope_uses_business_labels_and_no_internal_ids():
    intent = {
        "time_range": {
            "kind": "absolute",
            "field_id": "f-date",
            "start": "2020-01-01",
            "end": "2020-01-31",
        },
        "filters": [
            {"field_id": "f-channel", "op": "eq", "value": "淘宝"},
            {"field_id": "f-missing", "op": "in", "value": ["京东", "天猫"]},
        ],
    }
    run = {"intent_json": json.dumps(intent, ensure_ascii=False)}
    fields = [
        SimpleNamespace(id="f-date", source_name="订单日期", internal_name="c_0"),
        SimpleNamespace(id="f-channel", source_name="渠道", internal_name="c_12"),
    ]

    scope = EvidenceService.build_query_scope(run, fields)

    assert scope["available"] is True
    assert scope["time_range"]["field"] == {"field_label": "订单日期"}
    assert scope["time_range"]["start"] == "2020-01-01"
    assert scope["filters"][0] == {
        "field": {"field_label": "渠道"},
        "op": "eq",
        "value": "淘宝",
    }
    assert scope["filters"][1]["field"] == {"field_label": "查询字段"}
    serialized = json.dumps(scope, ensure_ascii=False)
    assert "f-date" not in serialized
    assert "f-channel" not in serialized
    assert "f-missing" not in serialized
    assert "c_0" not in serialized
    assert "c_12" not in serialized


def test_query_scope_without_time_means_explicit_all_time():
    scope = EvidenceService.build_query_scope({"intent_json": "{}"})
    assert scope == {"time_range": None, "filters": [], "available": True}


def test_query_scope_missing_or_corrupt_intent_is_not_inferred():
    assert EvidenceService.build_query_scope({}) == {
        "time_range": None,
        "filters": [],
        "available": False,
    }
    assert EvidenceService.build_query_scope({"intent_json": "{bad"})["available"] is False
    assert EvidenceService.build_query_scope({"intent_json": "[]"})["available"] is False
