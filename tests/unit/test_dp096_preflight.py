"""DP-132 / AC32-304~310：DP-096 材料与只读预检测试。

全部数据库使用临时 SQLite fixture，不读取开发库中的固定 dataset_id；
HTTP 检查使用假响应，不登录、不提问、不调用真实模型。
"""

from __future__ import annotations

import importlib.util
import io
import json
import sqlite3
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace

import pytest

from datapilot.infrastructure.db.connection import connect_metadata
from datapilot.infrastructure.db.migrations import apply_migrations

PROJECT_ROOT = Path(__file__).resolve().parents[2]
CLI_PATH = PROJECT_ROOT / "scripts" / "dp096_preflight.py"
PROFILE_PATH = PROJECT_ROOT / "evals" / "cases" / "dp096_dataset_profile.json"
TASKS_PATH = PROJECT_ROOT / "evals" / "cases" / "dp096_user_tasks.json"
EVAL_CASES_PATH = PROJECT_ROOT / "evals" / "cases" / "eval_cases.json"

_spec = importlib.util.spec_from_file_location("dp132_preflight", CLI_PATH)
assert _spec is not None and _spec.loader is not None
preflight = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(preflight)

CSV_BYTES = b"order_id\nORDER-1\nORDER-2\n"
CSV_SHA256 = __import__("hashlib").sha256(CSV_BYTES).hexdigest()
NOW = "2026-12-12T12:00:00+00:00"
SECRET_HASH = "scrypt$SECRET-PASSWORD-HASH-MUST-NOT-LEAK"
INTERNAL_TABLE = "ds_0123456789abcdef0123456789abcdef"


def _profile(**overrides):
    payload = {
        "schema_version": 1,
        "profile_id": "dp096-test-profile",
        "source": {
            "original_name": "source.csv",
            "size_bytes": len(CSV_BYTES),
            "sha256": CSV_SHA256,
            "row_count": 2,
            "column_count": 1,
            "data_version": 1,
        },
        "fields": [
            {
                "ordinal": 0,
                "source_name": "订单编号",
                "inferred_type": "text",
                "effective_type": "text",
            }
        ],
        "metrics": [],
    }
    payload.update(overrides)
    return payload


def _connect(path: Path):
    connection = connect_metadata(path)
    apply_migrations(connection)
    return connection


def _insert_user(connection, username="dp096_analyst", role="analyst", status="active", must_change=0):
    connection.execute(
        "INSERT INTO users (id, username, password_hash, salt, role, status,"
        " must_change_password, failed_login_count, locked_until, created_at, updated_at)"
        " VALUES (?, ?, ?, 'salt', ?, ?, ?, 0, NULL, ?, ?)",
        (f"user-{username}", username, SECRET_HASH, role, status, must_change, NOW, NOW),
    )


def make_workspace(
    tmp_path: Path,
    profile: dict,
    *,
    dataset_id: str = "runtime-dataset-first",
    insert_dataset: bool = True,
    insert_fields: bool = True,
    user: dict | None = None,
    analytics_rows: int | None = None,
) -> Path:
    workspace = tmp_path / "workspace"
    data_dir = workspace / "data"
    data_dir.mkdir(parents=True)
    db_path = data_dir / "metadata.db"
    connection = _connect(db_path)
    source = profile["source"]
    connection.execute(
        "INSERT INTO source_files (id, original_name, stored_relative_path,"
        " size_bytes, mime_type, sha256, created_at) VALUES ('source-1', ?, ?, ?, 'text/csv', ?, ?)",
        (
            source["original_name"],
            "uploads/source-1/source.csv",
            source["size_bytes"],
            source["sha256"],
            NOW,
        ),
    )
    if insert_dataset:
        connection.execute(
            "INSERT INTO datasets (id, source_file_id, name, kind, status, row_count,"
            " column_count, internal_table_name, data_version, created_at, updated_at)"
            " VALUES (?, 'source-1', '固定测试数据', 'business', 'ready', ?, ?, 'ds_runtime', ?, ?, ?)",
            (
                dataset_id,
                source["row_count"],
                source["column_count"],
                source["data_version"],
                NOW,
                NOW,
            ),
        )
        connection.execute(
            "UPDATE datasets SET internal_table_name=? WHERE id=?",
            (INTERNAL_TABLE, dataset_id),
        )
        if insert_fields:
            for field in profile["fields"]:
                connection.execute(
                    "INSERT INTO dataset_fields (id, dataset_id, ordinal, source_name,"
                    " internal_name, inferred_type, effective_type, type_source,"
                    " is_queryable) VALUES (?, ?, ?, ?, ?, ?, ?, 'inferred', 1)",
                    (
                        f"field-{field['ordinal']}",
                        dataset_id,
                        field["ordinal"],
                        field["source_name"],
                        f"c_{field['ordinal']}",
                        field["inferred_type"],
                        field["effective_type"],
                    ),
                )
    if user is not None:
        _insert_user(connection, **user)
    connection.commit()
    connection.close()

    analytics = sqlite3.connect(data_dir / "analytics.db")
    analytics.execute(f'CREATE TABLE "{INTERNAL_TABLE}" ("c_0" TEXT)')
    row_total = source["row_count"] if analytics_rows is None else analytics_rows
    analytics.executemany(
        f'INSERT INTO "{INTERNAL_TABLE}" ("c_0") VALUES (?)',
        [(f"ORDER-{i}",) for i in range(row_total)],
    )
    analytics.commit()
    analytics.close()
    return workspace


def _run_main(monkeypatch, capsys, workspace: Path, args: list[str] | None = None, profile=None):
    monkeypatch.setattr(preflight, "load_profile", lambda: profile or _profile())
    monkeypatch.setattr(preflight, "EVAL_CASES_PATH", EVAL_CASES_PATH)
    argv = ["--workspace-root", str(workspace), *(args or [])]
    code = preflight.main(argv)
    captured = capsys.readouterr()
    assert captured.err == ""
    return code, json.loads(captured.out)


def _issues(report: dict) -> set[str]:
    return {issue["code"] for issue in report["issues"]}


# ---- 工作区与 CSV ---------------------------------------------------------


def test_workspace_root_is_required_and_development_roots_are_rejected(tmp_path: Path):
    with pytest.raises(preflight.PreflightConfigError) as exc:
        preflight.validate_workspace_root(PROJECT_ROOT, project_root=PROJECT_ROOT)
    assert exc.value.code == "WORKSPACE_FORBIDDEN"

    with pytest.raises(preflight.PreflightConfigError):
        preflight.validate_workspace_root(PROJECT_ROOT / "data", project_root=PROJECT_ROOT)

    allowed = tmp_path / ".dp096" / "workspace"
    assert preflight.validate_workspace_root(allowed, project_root=PROJECT_ROOT) == allowed.resolve()


def test_main_without_workspace_returns_config_error_not_traceback(capsys):
    code = preflight.main([])
    captured = capsys.readouterr()
    assert code == preflight.EXIT_CONFIG
    assert "--workspace-root" in captured.out
    assert "Traceback" not in captured.err


def test_missing_and_wrong_hash_csv_fail_with_clear_issue(tmp_path: Path, monkeypatch, capsys):
    workspace = make_workspace(tmp_path, _profile())
    missing = tmp_path / "missing.csv"
    code, report = _run_main(
        monkeypatch, capsys, workspace, ["--csv-path", str(missing)]
    )
    assert code == preflight.EXIT_PREFLIGHT_FAILED
    assert "CSV_NOT_FOUND" in _issues(report)

    wrong = tmp_path / "wrong-same-size.csv"
    wrong.write_bytes(b"order_id\nORDER-X\nORDER-Y\n")  # 与正确文件等长、内容不同
    assert wrong.stat().st_size == len(CSV_BYTES)
    code, report = _run_main(monkeypatch, capsys, workspace, ["--csv-path", str(wrong)])
    assert code == preflight.EXIT_PREFLIGHT_FAILED
    assert "CSV_SHA256_MISMATCH" in _issues(report)
    assert report["checks"]["csv"]["status"] == "failed"


def test_csv_hash_uses_stream_and_optional_skip(tmp_path: Path):
    csv_path = tmp_path / "fixed.csv"
    csv_path.write_bytes(CSV_BYTES)
    result = preflight.verify_csv(csv_path, _profile()["source"])
    assert result["status"] == "passed"
    assert result["sha256"] == CSV_SHA256
    assert result["size_bytes"] == len(CSV_BYTES)

    skipped = preflight.verify_csv(None, _profile()["source"])
    assert skipped["status"] == "skipped"


# ---- 数据集发现、字段、指标与 SQLite ---------------------------------------


def test_discovery_uses_source_hash_and_writes_new_dataset_config_without_secrets(
    tmp_path: Path, monkeypatch, capsys
):
    dataset_id = "runtime-dataset-generated-987654"
    workspace = make_workspace(tmp_path, _profile(), dataset_id=dataset_id)
    monkeypatch.setattr(preflight, "check_base_url", lambda url: {"status": "passed", "url": url})
    monkeypatch.setenv("DASHSCOPE_API_KEY", "sk-must-not-be-written")

    original = json.loads(EVAL_CASES_PATH.read_text(encoding="utf-8"))
    code, report = _run_main(
        monkeypatch,
        capsys,
        workspace,
        [
            "--base-url",
            "http://127.0.0.1:5180",
            "--require-analyst",
            "dp096_analyst",
            "--write-eval-config",
        ],
    )
    # 未创建 analyst，因此这里应失败；先补账号再复跑成功路径。
    assert code == preflight.EXIT_PREFLIGHT_FAILED
    assert "ANALYST_NOT_FOUND" in _issues(report)

    connection = _connect(workspace / "data" / "metadata.db")
    _insert_user(connection)
    connection.commit()
    connection.close()

    code, report = _run_main(
        monkeypatch,
        capsys,
        workspace,
        [
            "--base-url",
            "http://127.0.0.1:5180",
            "--require-analyst",
            "dp096_analyst",
            "--write-eval-config",
        ],
    )
    assert code == 0, report
    assert report["dataset_id"] == dataset_id
    assert report["checks"]["dataset"]["discovery"] == "source_files.sha256"

    config_path = workspace / "runtime" / "eval_config.json"
    config = json.loads(config_path.read_text(encoding="utf-8"))
    assert config["dataset_id"] == dataset_id
    assert config["base_url"] == "http://127.0.0.1:5180"
    assert config["cases"] == original["cases"]
    assert len(config["cases"]) == 16
    serialized = config_path.read_text(encoding="utf-8") + json.dumps(report, ensure_ascii=False)
    assert "sk-must-not-be-written" not in serialized
    assert SECRET_HASH not in serialized
    assert "a5760e6eafca4791972923a136fe1a4e" not in serialized


def test_eval_config_secret_key_scan_is_recursive_and_returns_only_paths():
    payload = {
        "dataset_id": "safe",
        "credentials_source": "environment variables only",
        "cases": [{"question": "safe", "nested": {"access_token": "must-not-leak"}}],
    }
    assert preflight.find_forbidden_config_keys(payload) == [
        "cases[0].nested.access_token"
    ]
    assert preflight.find_forbidden_config_keys(
        {"password_hint": "not a credential field", "secret_material_note": "safe"}
    ) == []


def test_same_cases_can_generate_config_for_two_new_workspaces(
    tmp_path: Path, monkeypatch, capsys
):
    monkeypatch.setattr(preflight, "check_base_url", lambda url: {"status": "passed", "url": url})
    ids = ["workspace-a-dataset", "workspace-b-dataset"]
    for index, dataset_id in enumerate(ids):
        root = tmp_path / f"case-{index}"
        workspace = make_workspace(root, _profile(), dataset_id=dataset_id)
        code, _ = _run_main(
            monkeypatch,
            capsys,
            workspace,
            ["--base-url", "http://127.0.0.1:5180", "--write-eval-config"],
        )
        assert code == 0
        config = json.loads((workspace / "runtime" / "eval_config.json").read_text("utf-8"))
        assert config["dataset_id"] == dataset_id
        assert len(config["cases"]) == 16


def test_missing_dataset_and_field_fail_with_runtime_safe_details(
    tmp_path: Path, monkeypatch, capsys
):
    no_dataset = make_workspace(tmp_path / "no-dataset", _profile(), insert_dataset=False)
    code, report = _run_main(monkeypatch, capsys, no_dataset)
    assert code == preflight.EXIT_PREFLIGHT_FAILED
    assert "DATASET_NOT_FOUND" in _issues(report)

    workspace = make_workspace(tmp_path / "missing-field", _profile(), insert_fields=False)
    code, report = _run_main(monkeypatch, capsys, workspace)
    assert code == preflight.EXIT_PREFLIGHT_FAILED
    assert "FIELD_MISSING" in _issues(report)


def test_failed_config_generation_removes_stale_eval_config(
    tmp_path: Path, monkeypatch, capsys
):
    workspace = make_workspace(tmp_path, _profile(), insert_dataset=False)
    runtime = workspace / "runtime"
    runtime.mkdir()
    stale = runtime / "eval_config.json"
    stale.write_text(json.dumps({"dataset_id": "stale-dataset"}), encoding="utf-8")
    monkeypatch.setattr(preflight, "check_base_url", lambda url: {"status": "passed", "url": url})

    code, report = _run_main(
        monkeypatch,
        capsys,
        workspace,
        ["--base-url", "http://127.0.0.1:5180", "--write-eval-config"],
    )
    assert code == preflight.EXIT_PREFLIGHT_FAILED
    assert "DATASET_NOT_FOUND" in _issues(report)
    assert not stale.exists()


def test_effective_type_mismatch_fails(tmp_path: Path, monkeypatch, capsys):
    workspace = make_workspace(tmp_path, _profile())
    connection = _connect(workspace / "data" / "metadata.db")
    connection.execute("UPDATE dataset_fields SET effective_type='number' WHERE ordinal=0")
    connection.commit()
    connection.close()

    code, report = _run_main(monkeypatch, capsys, workspace)
    assert code == preflight.EXIT_PREFLIGHT_FAILED
    assert "FIELD_TYPE_MISMATCH" in _issues(report)
    mismatch = next(issue for issue in report["issues"] if issue["code"] == "FIELD_TYPE_MISMATCH")
    assert mismatch["source_name"] == "订单编号"
    assert mismatch["expected_effective_type"] == "text"
    assert mismatch["actual_effective_type"] == "number"


def test_analytics_row_count_mismatch_fails(tmp_path: Path, monkeypatch, capsys):
    workspace = make_workspace(tmp_path, _profile(), analytics_rows=1)
    code, report = _run_main(monkeypatch, capsys, workspace)
    assert code == preflight.EXIT_PREFLIGHT_FAILED
    assert "ANALYTICS_ROW_COUNT_MISMATCH" in _issues(report)


def test_corrupt_metadata_returns_nonzero_without_traceback(tmp_path: Path, monkeypatch, capsys):
    workspace = tmp_path / "broken"
    (workspace / "data").mkdir(parents=True)
    (workspace / "data" / "metadata.db").write_bytes(b"not a sqlite database")
    code, report = _run_main(monkeypatch, capsys, workspace)
    assert code == preflight.EXIT_DATABASE_ERROR
    assert "SQLITE_ERROR" in _issues(report)
    assert "Traceback" not in json.dumps(report)


# ---- 账号、HTTP 与人工待确认项 ---------------------------------------------


@pytest.mark.parametrize(
    ("role", "status", "expected_code"),
    [("admin", "active", "ANALYST_ROLE_INVALID"), ("analyst", "disabled", "ANALYST_INACTIVE")],
)
def test_require_analyst_rejects_admin_or_disabled(
    tmp_path: Path, monkeypatch, capsys, role, status, expected_code
):
    workspace = make_workspace(
        tmp_path,
        _profile(),
        user={"role": role, "status": status, "must_change": 1},
    )
    code, report = _run_main(
        monkeypatch, capsys, workspace, ["--require-analyst", "dp096_analyst"]
    )
    assert code == preflight.EXIT_PREFLIGHT_FAILED
    assert expected_code in _issues(report)
    assert SECRET_HASH not in json.dumps(report)


def test_require_analyst_reports_must_change_without_secret(tmp_path: Path, monkeypatch, capsys):
    workspace = make_workspace(
        tmp_path, _profile(), user={"must_change": 1}
    )
    code, report = _run_main(
        monkeypatch, capsys, workspace, ["--require-analyst", "dp096_analyst"]
    )
    assert code == 0, report
    account = report["checks"]["analyst"]
    assert account["status"] == "warning"
    assert account["active"] is True
    assert account["role"] == "analyst"
    assert account["must_change_password"] is True
    assert "password_hash" not in account
    assert SECRET_HASH not in json.dumps(report)


def test_empty_metric_requirements_are_explicitly_skipped(tmp_path: Path, monkeypatch, capsys):
    workspace = make_workspace(tmp_path, _profile())
    code, report = _run_main(monkeypatch, capsys, workspace)
    assert code == 0
    assert report["checks"]["metrics"]["status"] == "skipped"
    assert report["checks"]["metrics"]["required_count"] == 0


class _FakeResponse:
    def __init__(self, status=200, body=b"", content_type="application/json"):
        self.status = status
        self._body = body
        self.headers = {"Content-Type": content_type}

    def read(self, limit=-1):
        return self._body[:limit] if limit >= 0 else self._body

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def test_http_checks_only_health_and_frontend_and_never_model_endpoint():
    calls: list[str] = []

    def fake_urlopen(request, timeout):
        url = request.full_url
        calls.append(url)
        if url.endswith("/healthz"):
            return _FakeResponse(body=json.dumps({"status": "ok", "workspace_ready": True}).encode())
        return _FakeResponse(body=b"<div id='app'></div>", content_type="text/html")

    result = preflight.check_base_url("http://127.0.0.1:5180/", opener=fake_urlopen)
    assert result["status"] == "passed"
    assert calls == [
        "http://127.0.0.1:5180/healthz",
        "http://127.0.0.1:5180/",
    ]
    assert all("/chat" not in url and "/turns" not in url for url in calls)


def test_malformed_health_json_non_object_is_failed_not_exception():
    def fake_urlopen(request, timeout):
        if request.full_url.endswith("/healthz"):
            return _FakeResponse(body=b'["not", "an", "object"]')
        return _FakeResponse(body=b"<div id='app'></div>", content_type="text/html")

    result = preflight.check_base_url("http://127.0.0.1:5180", opener=fake_urlopen)
    assert result["health"]["status"] == "failed"
    assert result["api_proxy"]["status"] == "failed"
    assert result["status"] == "failed"


def test_independent_answer_requires_complete_supported_set(monkeypatch, tmp_path: Path):
    csv_path = tmp_path / "source.csv"
    csv_path.write_bytes(b"placeholder")

    class _FakeModule:
        SUPPORTED_CASE_IDS = ("TC001", "TC002")

        @staticmethod
        def load_fixed_csv(*args, **kwargs):
            return []

        @staticmethod
        def verify_machine_cases(rows, document):
            return [{"case_id": "TC001", "passed": True}]

    monkeypatch.setattr(preflight.importlib.util, "module_from_spec", lambda spec: _FakeModule())
    monkeypatch.setattr(preflight, "load_profile", lambda: {"source": {"sha256": "0" * 64, "row_count": 1, "column_count": 1}, "fields": []})
    monkeypatch.setattr(preflight, "EVAL_CASES_PATH", tmp_path / "cases.json")
    (tmp_path / "cases.json").write_text('{"cases": []}', encoding="utf-8")

    # spec_from_file_location 的最小替身需要 loader；单独构造以走真实加载分支。
    class _Loader:
        def exec_module(self, module):
            return None

    class _Spec:
        loader = _Loader()

    monkeypatch.setattr(preflight.importlib.util, "spec_from_file_location", lambda *a, **k: _Spec())
    result = preflight.check_independent_answers(csv_path)
    assert result["status"] == "failed"
    assert result["supported"] == 1
    assert result["missing_supported_case_ids"] == ["TC002"]


def test_firewall_lan_ip_and_trusted_origin_remain_pending(tmp_path: Path, monkeypatch, capsys):
    workspace = make_workspace(tmp_path, _profile())
    code, report = _run_main(monkeypatch, capsys, workspace)
    assert code == 0
    assert report["overall_status"] == "AUTOMATED_CHECKS_PASS_MANUAL_PENDING"
    manual = {item["id"]: item for item in report["manual_checks"]}
    assert manual["firewall"]["status"] == "pending"
    assert manual["lan_ip"]["status"] == "pending"
    assert manual["trusted_origin"]["status"] == "pending"
    assert "不是完整验收通过" in report["summary"]


# ---- 实际交付 JSON / 文档结构 ----------------------------------------------


def test_real_profile_contains_pinned_fingerprint_and_no_database_ids():
    profile = json.loads(PROFILE_PATH.read_text(encoding="utf-8"))
    source = profile["source"]
    assert source["size_bytes"] == 3079707
    assert source["sha256"] == "cef8ab9caf99bd9bf5ec159ad8bfee337c50bafc380d457c3d2d17701d3d6353"
    assert source["row_count"] == 10000
    assert source["column_count"] == 44
    assert source["data_version"] == 1
    assert len(profile["fields"]) == 44
    assert [field["ordinal"] for field in profile["fields"]] == list(range(44))
    assert profile["metrics"] == []
    serialized = json.dumps(profile, ensure_ascii=False)
    assert "a5760e6eafca4791972923a136fe1a4e" not in serialized
    assert "field_id" not in serialized
    assert "dataset_id" not in serialized
    assert "2749bde6ef974915876bfc283574475e" not in serialized
    applicability = profile["answer_applicability"]
    assert applicability["golden_case_count"] == 16
    assert applicability["golden_case_file_sha256"] == __import__("hashlib").sha256(
        EVAL_CASES_PATH.read_bytes()
    ).hexdigest()


def _independent_sum_rows(rows: list[dict], *, field: str, channel: str | None):
    """测试专用独立计算器：按交易月份与可选渠道过滤后求和。"""
    selected = [row for row in rows if row["交易日期"].startswith("2026-08")]
    if channel is not None:
        selected = [row for row in selected if row["渠道"] == channel]
    return round(sum(float(row[field] or 0) for row in selected), 2)


def test_independent_answer_check_rejects_wrong_field_missing_filter_and_wrong_hash(tmp_path):
    rows = [
        {"渠道": "天猫", "交易日期": "2026-08-01", "商品净销售额(元)": "10.00", "实付金额(元)": "12.00"},
        {"渠道": "天猫", "交易日期": "2026-08-02", "商品净销售额(元)": "20.00", "实付金额(元)": "24.00"},
        {"渠道": "京东", "交易日期": "2026-08-02", "商品净销售额(元)": "40.00", "实付金额(元)": "48.00"},
        {"渠道": "天猫", "交易日期": "2026-07-02", "商品净销售额(元)": "80.00", "实付金额(元)": "96.00"},
    ]
    expected = 30.0
    actual = _independent_sum_rows(rows, field="商品净销售额(元)", channel="天猫")
    assert actual == expected
    assert _independent_sum_rows(rows, field="实付金额(元)", channel="天猫") != expected
    assert _independent_sum_rows(rows, field="商品净销售额(元)", channel=None) != expected

    pinned_bytes = json.dumps(rows, ensure_ascii=False, sort_keys=True).encode("utf-8")
    altered_rows = [dict(row) for row in rows]
    altered_rows[0]["商品净销售额(元)"] = "11.00"
    altered_bytes = json.dumps(altered_rows, ensure_ascii=False, sort_keys=True).encode("utf-8")
    assert len(altered_bytes) == len(pinned_bytes)

    pinned_path = tmp_path / "pinned.csv"
    altered_path = tmp_path / "altered-same-size.csv"
    pinned_path.write_bytes(pinned_bytes)
    altered_path.write_bytes(altered_bytes)
    source = {
        "size_bytes": len(pinned_bytes),
        "sha256": __import__("hashlib").sha256(pinned_bytes).hexdigest(),
    }
    assert preflight.verify_csv(pinned_path, source)["status"] == "passed"
    mismatch = preflight.verify_csv(altered_path, source)
    assert mismatch["status"] == "failed"
    assert mismatch["reason"] == "CSV_SHA256_MISMATCH"


def test_eval_case_validation_rejects_missing_expectations():
    document = {
        "cases": [
            {
                "id": "EMPTY-EXPECTED",
                "turns": [
                    {
                        "question": "任意问题",
                        "expected_state": "SUCCEEDED",
                        "check": {"type": "table", "expected_rows": []},
                    },
                    {
                        "question": "缺少 value",
                        "expected_state": "SUCCEEDED",
                        "check": {"type": "value"},
                    },
                ],
            }
        ]
    }
    problems = preflight.validate_eval_cases(document)
    codes = [problem["code"] for problem in problems]
    assert codes.count("EVAL_EXPECTATION_MISSING") == 2


def test_independent_answer_check_is_skipped_by_default_and_blocks_bad_csv(tmp_path: Path):
    skipped = preflight.check_independent_answers(None)
    assert skipped["status"] == "skipped"

    wrong = tmp_path / "wrong.csv"
    wrong.write_text("订单编号,商品净销售额(元)\nA,1\n", encoding="utf-8")
    failed = preflight.check_independent_answers(wrong)
    assert failed["status"] == "failed"
    assert failed["real_model_calls"] == 0


def test_task_pack_has_t1_t6_boundaries_verification_and_three_simulated_drills():
    pack = json.loads(TASKS_PATH.read_text(encoding="utf-8"))
    tasks = pack["tasks"]
    assert [task["id"] for task in tasks] == [f"T{i}" for i in range(1, 7)]
    eval_cases = {
        case["id"]: case for case in json.loads(EVAL_CASES_PATH.read_text("utf-8"))["cases"]
    }
    registry = pack["result_verification_registry"]
    for task in tasks:
        assert task["uniform_instruction"].strip()
        assert isinstance(task["organizer_allowed_hints"], list)
        assert isinstance(task["organizer_forbidden_hints"], list)
        assert task["completion_criteria"]["independent"]
        assert task["completion_criteria"]["prompted"]
        assert task["completion_criteria"]["not_completed"]
        assert task["completion_criteria"]["skipped"]
        assert task["result_verification_ids"]
        assert task["failure_attribution_categories"]
        assert task["observation_points"]
        for reference in task["result_verification_ids"]:
            assert reference in registry, (task["id"], reference)
            if reference.startswith("EVAL:"):
                assert reference.split(":", 1)[1] in eval_cases

    t1 = tasks[0]
    assert "加载演示数据" not in t1["uniform_instruction"]
    assert t1["setup"]["mode"] == "organizer_preselected_then_select"
    assert "上传" in t1["setup"]["upload_optional_instruction"]

    drills = pack["simulated_failure_drills"]
    assert len(drills) >= 3
    allowed_categories = {
        category
        for task in tasks
        for category in task["failure_attribution_categories"]
    }
    required_text = (
        "simulated_observation",
        "simulated_quote_not_real_user_evidence",
        "next_action",
    )
    for drill in drills:
        assert drill["simulated"] is True
        assert drill["is_real_user_test"] is False
        assert drill["expected_attribution"]
        assert drill["evidence_to_collect"]
        assert drill["decision_clues"]
        assert drill["contributing_attribution"] == [] or all(
            item in allowed_categories for item in drill["contributing_attribution"]
        )
        assert all(item in allowed_categories for item in drill["expected_attribution"])
        for field in required_text:
            assert drill[field].strip(), (drill["id"], field)
        assert "演练假设" in drill["simulated_observation"]
        assert "不是真实" in drill["simulated_quote_not_real_user_evidence"] or (
            drill["simulated_quote_not_real_user_evidence"].startswith("‘")
        )
    assert len({tuple(drill["expected_attribution"]) for drill in drills}) >= 3
    assert pack["execution_status"]["real_user_tests"] == "NOT_RUN"
    assert pack["execution_status"]["real_model_rehearsal"] == "NOT_RUN"
    assert "模拟归因，不是真实用户实测" in pack["simulated_failure_drills_note"]
