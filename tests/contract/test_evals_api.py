"""DP-081 契约测试：评估登记 API（FR-065 / BR-070 / EX-061）。

POST /api/v1/evals/import 导入登记；GET /api/v1/evals 只读列表；
dashboard 的 eval_summary 填充（含发布门槛对比，验收 3/4）。
TDD 先红后绿。
"""

from __future__ import annotations

from tests.conftest import make_test_client

from pathlib import Path

from fastapi.testclient import TestClient

from datapilot.app import create_app
from datapilot.config import Settings

_SHA = "60907f6cb1773b05587f8073c85af9d5440e85524c27e9db75c258a79277ad5d"


def _app(tmp_path: Path) -> TestClient:
    return make_test_client(Settings(workspace_root=tmp_path))


def _payload(**overrides) -> dict:
    payload = {
        "eval_run_id": "eval-1",
        "generated_at": "2026-12-08T06:53:53Z",
        "environment": {"model_id": "qwen3.8-flash"},
        "prompt": {"prompt_id": "intent.parse_intent", "version": "v7",
                   "sha256": _SHA},
        "dataset": {"test_set": "tests/golden/model_cases.json", "total_cases": 25},
        "metrics": {"overall_match_rate": 1.0, "struct_failure_count": 0,
                    "match_count": 25, "token_total": 93649,
                    "elapsed_total_ms": 172168.4},
        "outcome_breakdown": {
            "analysis": {"total": 10, "match": 10},
            "clarification": {"total": 7, "match": 7},
            "refusal": {"total": 8, "match": 8},
        },
    }
    payload.update(overrides)
    return payload


def test_import_list_and_dashboard_summary(tmp_path: Path) -> None:
    """验收 3：导入合法产物 → 列表/看板展示门槛达成对比与可追溯口径。"""
    with _app(tmp_path) as client:
        r = client.post("/api/v1/evals/import", json=_payload())
        assert r.status_code == 201, r.text
        body = r.json()
        assert body["eval_run_id"] == "eval-1"
        assert body["imported_at"]

        # GET /evals：只读列表
        r = client.get("/api/v1/evals")
        assert r.status_code == 200
        data = r.json()
        assert data["total"] == 1
        item = data["items"][0]
        assert item["eval_run_id"] == "eval-1"
        assert item["prompt"] == {
            "prompt_id": "intent.parse_intent",
            "version": "v7",
            "sha256_prefix": _SHA[:8],
        }
        assert item["model_id"] == "qwen3.8-flash"
        assert item["test_set"] == "tests/golden/model_cases.json"
        assert item["total_cases"] == 25
        assert item["overall_match_rate"] == 1.0
        assert item["struct_failure_count"] == 0
        assert item["refusal"] == {"total": 8, "match": 8}
        assert item["thresholds"] == {"struct": 1.0, "refusal": 1.0, "overall": 0.95}
        assert item["pass"] is True
        assert item["generated_at"] == "2026-12-08T06:53:53+00:00"

        # dashboard eval_summary 填充（全部历史口径）
        r = client.get("/api/v1/evaluations/dashboard")
        assert r.status_code == 200
        summary = r.json()["eval_summary"]
        assert summary["history_count"] == 1
        latest = summary["latest"]
        assert latest["eval_run_id"] == "eval-1"
        assert latest["prompt"]["sha256_prefix"] == _SHA[:8]
        assert latest["pass"] is True

        # 门槛未达成：overall 0.5 < 0.95 → pass=false（门槛对比可见）
        r = client.post(
            "/api/v1/evals/import",
            json=_payload(
                eval_run_id="eval-2",
                generated_at="2026-12-09T00:00:00Z",
                metrics={"overall_match_rate": 0.5, "struct_failure_count": 2,
                         "match_count": 12},
            ),
        )
        assert r.status_code == 201, r.text
        r = client.get("/api/v1/evaluations/dashboard")
        summary = r.json()["eval_summary"]
        assert summary["history_count"] == 2
        # 最新一条 = generated_at 最大
        assert summary["latest"]["eval_run_id"] == "eval-2"
        assert summary["latest"]["pass"] is False


def test_import_missing_fields_400_and_zero_rows(tmp_path: Path) -> None:
    """验收 4 / EX-061：缺字段 → 400 列缺失项，零残留。"""
    with _app(tmp_path) as client:
        payload = _payload()
        del payload["prompt"]["version"]
        del payload["metrics"]["match_count"]

        r = client.post("/api/v1/evals/import", json=payload)
        assert r.status_code == 400, r.text
        err = r.json()["error"]
        assert err["code"] == "EVAL_IMPORT_INVALID"
        assert sorted(err["details"]["missing"]) == [
            "metrics.match_count",
            "prompt.version",
        ]

        # 单事务零残留：表里没有半行数据
        r = client.get("/api/v1/evals")
        assert r.status_code == 200
        assert r.json()["total"] == 0


def test_import_duplicate_409(tmp_path: Path) -> None:
    """BR-070：重复 eval_run_id → 409 已存在，零新增行。"""
    with _app(tmp_path) as client:
        r = client.post("/api/v1/evals/import", json=_payload())
        assert r.status_code == 201

        r = client.post("/api/v1/evals/import", json=_payload())
        assert r.status_code == 409, r.text
        err = r.json()["error"]
        assert err["code"] == "EVAL_ALREADY_EXISTS"
        assert "eval-1" in err["message"]

        r = client.get("/api/v1/evals")
        assert r.json()["total"] == 1


def test_evals_list_pagination(tmp_path: Path) -> None:
    with _app(tmp_path) as client:
        for i in range(3):
            r = client.post(
                "/api/v1/evals/import",
                json=_payload(eval_run_id=f"eval-{i}",
                              generated_at=f"2026-12-0{i + 1}T00:00:00Z"),
            )
            assert r.status_code == 201

        r = client.get("/api/v1/evals", params={"limit": 2, "offset": 0})
        data = r.json()
        assert data["total"] == 3
        assert len(data["items"]) == 2
        # generated_at 倒序
        assert data["items"][0]["eval_run_id"] == "eval-2"

        r = client.get("/api/v1/evals", params={"limit": 2, "offset": 2})
        assert len(r.json()["items"]) == 1
