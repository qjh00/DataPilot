#!/usr/bin/env python3
"""DP-132：DP-096 固定数据、独立工作区与运行配置只读优先预检。

示例（PowerShell）：

    .\\.venv\\Scripts\\python.exe scripts\\dp096_preflight.py `
      --workspace-root ".dp096/workspace" `
      --csv-path "<带外准备的固定 source.csv>" `
      --base-url "http://127.0.0.1:5180" `
      --require-analyst "dp096_analyst" `
      --write-eval-config

边界：
- 不创建/迁移数据库，不修改数据集、账号或开发库；
- 不读取用户密码哈希、盐、会话令牌，不输出任何秘密；
- CSV 只做 stat 与流式 SHA-256，不解析完整内容；
- HTTP 只请求前端 /healthz 与 /，不登录、不提问、不调用模型；
- 防火墙、实际 LAN IP、可信 Origin 和真实模型连通性不能由本脚本证明，
  一律保留 pending；自动检查通过不等于 DP-096 完整验收通过。

退出码：0=自动检查通过（仍可能有人工 pending/警告）；1=预检不通过；
2=命令行/工作区/清单配置错误；4=SQLite 或分析库检查错误。
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import re
import shutil
import sqlite3
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlsplit

PROJECT_ROOT = Path(__file__).resolve().parents[1]
PROFILE_PATH = PROJECT_ROOT / "evals" / "cases" / "dp096_dataset_profile.json"
EVAL_CASES_PATH = PROJECT_ROOT / "evals" / "cases" / "eval_cases.json"

EXIT_OK = 0
EXIT_PREFLIGHT_FAILED = 1
EXIT_CONFIG = 2
EXIT_DATABASE_ERROR = 4

INTERNAL_TABLE_PATTERN = re.compile(r"^ds_[0-9a-f]{32}$")
SHA256_PATTERN = re.compile(r"^[0-9a-f]{64}$")
HTTP_TIMEOUT_SECONDS = 5
READ_LIMIT_BYTES = 64 * 1024
CHUNK_BYTES = 1024 * 1024


class PreflightConfigError(ValueError):
    """命令行、路径或清单配置错误；消息不得包含秘密。"""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class _SafeArgumentParser(argparse.ArgumentParser):
    def error(self, message: str) -> None:  # noqa: ARG002 - 不回显原始参数
        raise PreflightConfigError(
            "ARGUMENT_INVALID",
            "命令行参数无效；必须显式提供 --workspace-root，其他参数请查看 --help",
        )


def _emit(payload: dict[str, Any]) -> None:
    print(json.dumps(payload, ensure_ascii=False, sort_keys=True, indent=2))


def _issue(code: str, message: str, **details: Any) -> dict[str, Any]:
    return {"code": code, "message": message, **details}


def validate_workspace_root(
    raw_root: Path, *, project_root: Path = PROJECT_ROOT
) -> Path:
    """拒绝项目根、默认开发 data 目录、盘符根和文件路径。"""
    try:
        root = raw_root.expanduser().resolve()
        project = project_root.resolve()
        development_data = (project / "data").resolve()
        target_db = (root / "data" / "metadata.db").resolve()
        development_db = (development_data / "metadata.db").resolve()
    except (OSError, RuntimeError) as exc:
        raise PreflightConfigError(
            "WORKSPACE_PATH_INVALID", "工作区路径无法解析，请检查 --workspace-root"
        ) from exc

    forbidden = (
        root == project
        or root == development_data
        or root.is_relative_to(development_data)
        or target_db == development_db
        or root == Path(root.anchor)
    )
    if forbidden:
        raise PreflightConfigError(
            "WORKSPACE_FORBIDDEN",
            "拒绝使用项目根、默认开发 data 目录或盘符根作为 DP-096 工作区；"
            "请使用独立目录，例如 .dp096/workspace",
        )
    if root.exists() and not root.is_dir():
        raise PreflightConfigError(
            "WORKSPACE_PATH_INVALID", "--workspace-root 必须是目录路径"
        )

    expected_db = root / "data" / "metadata.db"
    if expected_db.exists() and not target_db.is_relative_to(root):
        raise PreflightConfigError(
            "WORKSPACE_PATH_ESCAPE", "元数据库路径经符号链接解析后越出指定工作区"
        )
    return root


def load_profile(path: Path = PROFILE_PATH) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise PreflightConfigError(
            "PROFILE_INVALID", "无法读取 DP-096 固定数据清单；请检查清单文件"
        ) from exc

    if not isinstance(payload, dict):
        raise PreflightConfigError("PROFILE_INVALID", "固定数据清单顶层必须是对象")
    source = payload.get("source")
    fields = payload.get("fields")
    metrics = payload.get("metrics")
    if not isinstance(source, dict) or not isinstance(fields, list) or not isinstance(metrics, list):
        raise PreflightConfigError(
            "PROFILE_INVALID", "固定数据清单必须包含 source 对象、fields 与 metrics 列表"
        )
    sha256 = str(source.get("sha256", "")).lower()
    if not SHA256_PATTERN.fullmatch(sha256):
        raise PreflightConfigError("PROFILE_INVALID", "清单中的 SHA-256 格式无效")
    source["sha256"] = sha256
    return payload


def verify_csv(csv_path: Path | None, source: dict[str, Any]) -> dict[str, Any]:
    """只校验文件类型、大小和流式 SHA-256；不读取/解析 CSV 行。"""
    if csv_path is None:
        return {
            "status": "skipped",
            "reason": "未提供 --csv-path；仍会核对已导入元数据中的指纹",
        }

    try:
        path = csv_path.expanduser().resolve()
        if not path.exists():
            return {"status": "failed", "reason": "CSV_NOT_FOUND"}
        if not path.is_file():
            return {"status": "failed", "reason": "CSV_NOT_FILE"}

        actual_size = path.stat().st_size
        expected_size = int(source["size_bytes"])
        if actual_size != expected_size:
            return {
                "status": "failed",
                "reason": "CSV_SIZE_MISMATCH",
                "expected_size_bytes": expected_size,
                "actual_size_bytes": actual_size,
            }

        digest = hashlib.sha256()
        with path.open("rb") as handle:
            while chunk := handle.read(CHUNK_BYTES):
                digest.update(chunk)
        actual_hash = digest.hexdigest()
        expected_hash = source["sha256"]
        if actual_hash != expected_hash:
            return {
                "status": "failed",
                "reason": "CSV_SHA256_MISMATCH",
                "expected_sha256": expected_hash,
                "actual_sha256": actual_hash,
                "size_bytes": actual_size,
            }
        return {
            "status": "passed",
            "size_bytes": actual_size,
            "sha256": actual_hash,
            "hash_method": "streaming_sha256",
            "row_and_column_binding": (
                "SHA-256 唯一绑定清单中的行数/列数；另核对数据集行列元数据，"
                "预检不解析完整 CSV"
            ),
        }
    except (OSError, ValueError):
        return {"status": "failed", "reason": "CSV_UNREADABLE"}


def _open_readonly_sqlite(path: Path) -> sqlite3.Connection:
    uri = path.resolve().as_uri() + "?mode=ro"
    connection = sqlite3.connect(uri, uri=True, timeout=5.0)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA query_only = ON")
    connection.execute("PRAGMA busy_timeout = 5000")
    return connection


def _integrity_ok(connection: sqlite3.Connection) -> bool:
    rows = connection.execute("PRAGMA integrity_check").fetchall()
    return len(rows) == 1 and str(rows[0][0]).lower() == "ok"


def _check_metadata_migrations(
    connection: sqlite3.Connection,
    *,
    report: dict[str, Any],
) -> None:
    """只读比较已应用迁移与项目迁移文件；不自动应用或备份。"""
    migrations_dir = PROJECT_ROOT / "src" / "datapilot" / "infrastructure" / "db" / "migrations"
    files: dict[str, tuple[str, str]] = {}
    try:
        for path in sorted(migrations_dir.glob("*.sql")):
            version = path.name.split("_", 1)[0]
            if version.isdigit():
                files[version] = (
                    path.name,
                    hashlib.sha256(path.read_bytes()).hexdigest(),
                )
    except OSError:
        report["issues"].append(
            _issue("MIGRATION_MANIFEST_UNAVAILABLE", "无法读取项目迁移清单")
        )
        return

    table = connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='schema_migrations'"
    ).fetchone()
    if table is None:
        report["issues"].append(
            _issue("METADATA_MIGRATION_MISSING", "schema_migrations 不存在，工作区尚未初始化")
        )
        return

    applied = {
        str(row["version"]): str(row["checksum"])
        for row in connection.execute("SELECT version, checksum FROM schema_migrations")
    }
    for version, (filename, checksum) in files.items():
        if version not in applied:
            report["issues"].append(
                _issue(
                    "METADATA_MIGRATION_PENDING",
                    "工作区存在尚未应用的迁移；请先通过正常启动/初始化流程处理，预检不会自动迁移",
                    version=version,
                    migration_file=filename,
                )
            )
        elif applied[version] != checksum:
            report["issues"].append(
                _issue(
                    "METADATA_MIGRATION_CHECKSUM_MISMATCH",
                    "已应用迁移校验和与当前项目文件不一致，拒绝继续宣称环境可重复",
                    version=version,
                    migration_file=filename,
                )
            )
    unknown = sorted(set(applied) - set(files))
    for version in unknown:
        report["issues"].append(
            _issue(
                "METADATA_MIGRATION_UNKNOWN",
                "工作区包含当前项目不存在的迁移版本，可能误用了其他版本/开发库",
                version=version,
            )
        )


def _check_dataset_and_fields(
    connection: sqlite3.Connection,
    *,
    profile: dict[str, Any],
    report: dict[str, Any],
) -> sqlite3.Row | None:
    issues: list[dict[str, Any]] = report["issues"]
    source = profile["source"]
    rows = connection.execute(
        """
        SELECT d.id, d.status, d.row_count, d.column_count, d.data_version,
               d.internal_table_name, sf.size_bytes AS source_size_bytes,
               sf.sha256 AS source_sha256
        FROM datasets d
        JOIN source_files sf ON sf.id = d.source_file_id
        WHERE sf.sha256 = ?
        ORDER BY d.created_at, d.id
        """,
        (source["sha256"],),
    ).fetchall()

    if not rows:
        issues.append(
            _issue(
                "DATASET_NOT_FOUND",
                "未找到通过 source_files.sha256 绑定固定 CSV 的已导入数据集；"
                "请先在独立工作区导入，不能套用其他 CSV 的答案",
            )
        )
        report["checks"]["dataset"] = {"status": "failed", "discovery": "source_files.sha256"}
        return None
    if len(rows) > 1:
        issues.append(
            _issue(
                "DATASET_AMBIGUOUS",
                "同一 SHA-256 对应多个数据集；为避免答案串集，请在独立工作区只保留一个目标数据集",
                candidate_count=len(rows),
            )
        )
        report["checks"]["dataset"] = {"status": "failed", "discovery": "source_files.sha256"}
        return None

    dataset = rows[0]
    dataset_id = dataset["id"]
    report["dataset_id"] = dataset_id
    dataset_errors_before = len(issues)

    if dataset["status"] != "ready":
        issues.append(_issue("DATASET_NOT_READY", "目标数据集不是 ready 状态", status=dataset["status"]))
    comparisons = (
        ("row_count", "row_count", "DATASET_ROW_COUNT_MISMATCH", "行数"),
        ("column_count", "column_count", "DATASET_COLUMN_COUNT_MISMATCH", "列数"),
        ("data_version", "data_version", "DATASET_VERSION_MISMATCH", "数据版本"),
    )
    for key, expected_key, code, label in comparisons:
        expected = source.get(expected_key)
        actual = dataset[key]
        if expected is not None and actual != expected:
            issues.append(
                _issue(
                    code,
                    f"数据集{label}与固定清单不一致",
                    expected=expected,
                    actual=actual,
                )
            )
    if dataset["source_size_bytes"] != source["size_bytes"]:
        issues.append(
            _issue(
                "SOURCE_SIZE_MISMATCH",
                "source_files 登记的文件大小与固定清单不一致",
                expected=source["size_bytes"],
                actual=dataset["source_size_bytes"],
            )
        )

    expected_fields = profile["fields"]
    actual_fields = connection.execute(
        "SELECT ordinal, source_name, inferred_type, effective_type,"
        " missing_count, non_null_count, is_queryable"
        " FROM dataset_fields WHERE dataset_id = ? ORDER BY ordinal",
        (dataset_id,),
    ).fetchall()
    actual_by_ordinal = {int(row["ordinal"]): row for row in actual_fields}
    if len(actual_fields) != len(expected_fields):
        issues.append(
            _issue(
                "FIELD_COUNT_MISMATCH",
                "字段数量与固定清单不一致",
                expected=len(expected_fields),
                actual=len(actual_fields),
            )
        )

    for expected in expected_fields:
        ordinal = int(expected["ordinal"])
        source_name = expected["source_name"]
        actual = actual_by_ordinal.get(ordinal)
        if actual is None:
            issues.append(
                _issue(
                    "FIELD_MISSING",
                    "缺少清单要求的字段",
                    ordinal=ordinal,
                    source_name=source_name,
                )
            )
            continue
        if actual["source_name"] != source_name:
            issues.append(
                _issue(
                    "FIELD_NAME_MISMATCH",
                    "字段序号对应的源列名不一致",
                    ordinal=ordinal,
                    expected_source_name=source_name,
                    actual_source_name=actual["source_name"],
                )
            )
        if actual["inferred_type"] != expected["inferred_type"]:
            issues.append(
                _issue(
                    "FIELD_INFERRED_TYPE_MISMATCH",
                    "字段初始推断类型与清单不一致",
                    ordinal=ordinal,
                    source_name=source_name,
                    expected_inferred_type=expected["inferred_type"],
                    actual_inferred_type=actual["inferred_type"],
                )
            )
        if actual["effective_type"] != expected["effective_type"]:
            issues.append(
                _issue(
                    "FIELD_TYPE_MISMATCH",
                    "字段生效类型与清单不一致；如需修正，必须先更新并复核答案适用范围",
                    ordinal=ordinal,
                    source_name=source_name,
                    expected_effective_type=expected["effective_type"],
                    actual_effective_type=actual["effective_type"],
                )
            )
        for count_key in ("missing_count", "non_null_count"):
            if count_key in expected and actual[count_key] != expected[count_key]:
                issues.append(
                    _issue(
                        "FIELD_QUALITY_COUNT_MISMATCH",
                        "字段缺失/非空统计与清单不一致",
                        ordinal=ordinal,
                        source_name=source_name,
                        count=count_key,
                        expected=expected[count_key],
                        actual=actual[count_key],
                    )
                )
        expected_queryable = expected.get("is_queryable", True)
        if bool(actual["is_queryable"]) != bool(expected_queryable):
            issues.append(
                _issue(
                    "FIELD_QUERYABLE_MISMATCH",
                    "字段可查询状态与清单不一致",
                    ordinal=ordinal,
                    source_name=source_name,
                    expected=expected_queryable,
                    actual=bool(actual["is_queryable"]),
                )
            )

    expected_ordinals = {int(field["ordinal"]) for field in expected_fields}
    for ordinal in sorted(set(actual_by_ordinal) - expected_ordinals):
        issues.append(
            _issue(
                "FIELD_UNEXPECTED",
                "存在清单之外的额外字段",
                ordinal=ordinal,
                source_name=actual_by_ordinal[ordinal]["source_name"],
            )
        )

    report["checks"]["dataset"] = {
        "status": "passed" if len(issues) == dataset_errors_before else "failed",
        "discovery": "source_files.sha256",
        "row_count": dataset["row_count"],
        "column_count": dataset["column_count"],
        "data_version": dataset["data_version"],
        "field_count": len(actual_fields),
    }
    return dataset


def _check_metrics(
    connection: sqlite3.Connection,
    *,
    dataset_id: str,
    expected_metrics: list[dict[str, Any]],
    report: dict[str, Any],
) -> None:
    if not expected_metrics:
        report["checks"]["metrics"] = {
            "status": "skipped",
            "required_count": 0,
            "reason": "profile.metrics 为空；跳过指定指标/版本核验，不把其他指标视为已核验",
        }
        return

    rows = connection.execute(
        "SELECT id, name, aggregation, status, definition_json"
        " FROM metrics WHERE dataset_id = ? ORDER BY name",
        (dataset_id,),
    ).fetchall()
    by_name = {row["name"]: row for row in rows}
    revisions = {
        row["metric_id"]: int(row["revision"])
        for row in connection.execute(
            "SELECT metric_id, MAX(revision) AS revision"
            " FROM metric_revisions WHERE dataset_id = ? GROUP BY metric_id",
            (dataset_id,),
        ).fetchall()
    }
    before = len(report["issues"])

    for expected in expected_metrics:
        name = str(expected.get("name", ""))
        metric = by_name.get(name)
        if metric is None:
            report["issues"].append(
                _issue("METRIC_MISSING", "缺少清单要求的指标", metric_name=name)
            )
            continue
        expected_status = expected.get("status", "active")
        if metric["status"] != expected_status:
            report["issues"].append(
                _issue(
                    "METRIC_STATUS_MISMATCH",
                    "指标状态不符合清单",
                    metric_name=name,
                    expected=expected_status,
                    actual=metric["status"],
                )
            )
        if "aggregation" in expected and metric["aggregation"] != expected["aggregation"]:
            report["issues"].append(
                _issue(
                    "METRIC_AGGREGATION_MISMATCH",
                    "指标聚合方式不符合清单",
                    metric_name=name,
                    expected=expected["aggregation"],
                    actual=metric["aggregation"],
                )
            )
        expected_revision = expected.get("revision")
        actual_revision = revisions.get(metric["id"])
        if expected_revision is not None and actual_revision != expected_revision:
            report["issues"].append(
                _issue(
                    "METRIC_REVISION_MISMATCH",
                    "指标当前版本不符合清单",
                    metric_name=name,
                    expected=expected_revision,
                    actual=actual_revision,
                )
            )
        if "definition" in expected:
            try:
                actual_definition = json.loads(metric["definition_json"])
            except (TypeError, json.JSONDecodeError):
                actual_definition = None
            if actual_definition != expected["definition"]:
                report["issues"].append(
                    _issue(
                        "METRIC_DEFINITION_MISMATCH",
                        "指标定义不符合清单；为避免泄露内部标识，不输出实际定义",
                        metric_name=name,
                    )
                )

    report["checks"]["metrics"] = {
        "status": "passed" if len(report["issues"]) == before else "failed",
        "required_count": len(expected_metrics),
    }


def _parse_datetime(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _check_analyst(
    connection: sqlite3.Connection,
    *,
    username: str | None,
    report: dict[str, Any],
) -> None:
    if not username:
        report["checks"]["analyst"] = {
            "status": "skipped",
            "reason": "未提供 --require-analyst",
        }
        return

    # 显式列名，绝不读取 password_hash / salt / failed_login_count 之外的秘密。
    row = connection.execute(
        "SELECT username, role, status, must_change_password, locked_until"
        " FROM users WHERE username = ?",
        (username,),
    ).fetchone()
    if row is None:
        report["issues"].append(
            _issue("ANALYST_NOT_FOUND", "指定的专用测试账号不存在", username=username)
        )
        report["checks"]["analyst"] = {"status": "failed", "username": username}
        return

    before = len(report["issues"])
    if row["role"] != "analyst":
        report["issues"].append(
            _issue(
                "ANALYST_ROLE_INVALID",
                "指定账号不是 analyst；不得使用 admin 或负责人个人账号替代",
                username=username,
                actual_role=row["role"],
            )
        )
    if row["status"] != "active":
        report["issues"].append(
            _issue(
                "ANALYST_INACTIVE",
                "指定测试账号不是 active",
                username=username,
                actual_status=row["status"],
            )
        )
    locked_until = _parse_datetime(row["locked_until"])
    if locked_until is not None and locked_until > datetime.now(timezone.utc):
        report["issues"].append(
            _issue("ANALYST_LOCKED", "指定测试账号仍处于登录锁定状态", username=username)
        )

    must_change = bool(row["must_change_password"])
    report["checks"]["analyst"] = {
        "status": (
            "failed"
            if len(report["issues"]) != before
            else "warning"
            if must_change
            else "passed"
        ),
        "username": username,
        "role": row["role"],
        "active": row["status"] == "active",
        "must_change_password": must_change,
        "must_change_password_note": (
            "仅报告状态，不读取/输出口令；建议正式计时任务前由组织者完成首登改密"
            if must_change
            else "无强制改密标记"
        ),
    }


def _check_analytics(
    workspace: Path,
    *,
    dataset: sqlite3.Row,
    profile: dict[str, Any],
    report: dict[str, Any],
) -> None:
    db_path = workspace / "data" / "analytics.db"
    if not db_path.is_file():
        report["issues"].append(
            _issue("ANALYTICS_DB_NOT_FOUND", "分析库不存在，无法验证固定数据可查询")
        )
        report["checks"]["analytics"] = {"status": "failed"}
        return

    table = dataset["internal_table_name"]
    if not table or not INTERNAL_TABLE_PATTERN.fullmatch(table):
        report["issues"].append(
            _issue("ANALYTICS_TABLE_INVALID", "数据集内部表名不符合安全格式，拒绝拼接 SQL")
        )
        report["checks"]["analytics"] = {"status": "failed"}
        return

    connection: sqlite3.Connection | None = None
    try:
        connection = _open_readonly_sqlite(db_path)
        if not _integrity_ok(connection):
            report["issues"].append(
                _issue("SQLITE_ANALYTICS_INTEGRITY_FAILED", "分析库 integrity_check 未通过")
            )
            report["checks"]["analytics"] = {"status": "failed"}
            return

        actual_rows = int(connection.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0])
        columns = connection.execute(f'PRAGMA table_info("{table}")').fetchall()
        actual_columns = len(columns)
        expected_rows = profile["source"]["row_count"]
        expected_columns = profile["source"]["column_count"]
        before = len(report["issues"])
        if actual_rows != expected_rows:
            report["issues"].append(
                _issue(
                    "ANALYTICS_ROW_COUNT_MISMATCH",
                    "分析库实际行数与固定清单不一致",
                    expected=expected_rows,
                    actual=actual_rows,
                )
            )
        if actual_columns != expected_columns:
            report["issues"].append(
                _issue(
                    "ANALYTICS_COLUMN_COUNT_MISMATCH",
                    "分析库实际列数与固定清单不一致",
                    expected=expected_columns,
                    actual=actual_columns,
                )
            )
        report["checks"]["analytics"] = {
            "status": "passed" if len(report["issues"]) == before else "failed",
            "row_count": actual_rows,
            "column_count": actual_columns,
            "integrity": "ok",
        }
    except sqlite3.Error:
        report["issues"].append(
            _issue("SQLITE_ANALYTICS_ERROR", "分析库只读连接、完整性或表检查失败")
        )
        report["checks"]["analytics"] = {"status": "failed"}
    finally:
        if connection is not None:
            connection.close()


def _check_disk_and_backup(workspace: Path, report: dict[str, Any]) -> None:
    try:
        target = workspace if workspace.exists() else workspace.parent
        usage = shutil.disk_usage(target)
        report["checks"]["disk"] = {
            "status": "observed",
            "free_bytes": usage.free,
            "note": "仅读取剩余空间；是否满足整场导出、日志和备份由组织者按实际规模确认",
        }
    except OSError:
        report["checks"]["disk"] = {"status": "warning", "reason": "DISK_USAGE_UNAVAILABLE"}

    backup_dir = workspace / "backup"
    resolved = backup_dir.resolve()
    if backup_dir.is_dir() and resolved.is_relative_to(workspace.resolve()):
        report["checks"]["backup_directory"] = {"status": "passed", "inside_workspace": True}
    else:
        report["checks"]["backup_directory"] = {
            "status": "warning",
            "inside_workspace": False,
            "note": "backup/ 尚不存在或路径越界；初始化/迁移流程应创建，正式测试前需人工确认",
        }


def _check_model_presence(report: dict[str, Any]) -> None:
    # 只看当前进程环境是否存在值，不加载/打印 .env，也不发起请求。
    provider = os.environ.get("DATAPILOT_MODEL_PROVIDER", "dashscope").strip().lower()
    env_name = "DEEPSEEK_API_KEY" if provider == "deepseek" else "DASHSCOPE_API_KEY"
    configured = bool(os.environ.get(env_name, "").strip())
    report["checks"]["model_channel"] = {
        "status": "observed",
        "provider": provider,
        "api_key_present_in_process_env": configured,
        "secret_value_output": False,
        "real_model_request": "NOT_ATTEMPTED",
        "note": "仅检查当前进程环境变量是否存在密钥；不代表运行中服务配置或模型连通性",
    }


def validate_base_url(raw: str) -> str:
    try:
        parsed = urlsplit(raw.strip())
        port = parsed.port
    except ValueError as exc:
        raise PreflightConfigError("BASE_URL_INVALID", "base-url 端口或 URL 格式无效") from exc
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
        or parsed.path not in {"", "/"}
    ):
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            raise PreflightConfigError("BASE_URL_INVALID", "base-url 必须是 http(s) 前端源地址")
        if parsed.username is not None or parsed.password is not None or parsed.query or parsed.fragment:
            raise PreflightConfigError("BASE_URL_INVALID", "base-url 不得包含用户信息、查询或片段")
        if parsed.path not in {"", "/"}:
            raise PreflightConfigError("BASE_URL_INVALID", "base-url 只能是前端源地址，不能带路径")
    return f"{parsed.scheme}://{parsed.netloc}"


def _fetch_limited(
    opener: Callable[..., Any], url: str, *, accept: str
) -> tuple[int, str, bytes]:
    request = urllib.request.Request(url, headers={"Accept": accept, "User-Agent": "dp096-preflight/1"})
    with opener(request, timeout=HTTP_TIMEOUT_SECONDS) as response:
        body = response.read(READ_LIMIT_BYTES)
        content_type = response.headers.get("Content-Type", "")
        return int(response.status), content_type, body


def check_base_url(
    base_url: str,
    *,
    opener: Callable[..., Any] | None = None,
) -> dict[str, Any]:
    """经同一前端源检查 /healthz 与首页；不访问登录、分析或模型接口。"""
    open_url = opener or urllib.request.urlopen
    base = base_url.rstrip("/")
    result: dict[str, Any] = {"status": "failed", "base_url": base}

    try:
        health_status, health_type, health_body = _fetch_limited(
            open_url, f"{base}/healthz", accept="application/json"
        )
        health_ok = health_status == 200
        if health_ok:
            try:
                health_payload = json.loads(health_body.decode("utf-8"))
                health_ok = (
                    isinstance(health_payload, dict)
                    and health_payload.get("status") == "ok"
                    and health_payload.get("workspace_ready") is True
                )
            except (UnicodeDecodeError, json.JSONDecodeError):
                health_ok = False
        result["health"] = {"status": "passed" if health_ok else "failed", "http_status": health_status}

        page_status, page_type, page_body = _fetch_limited(
            open_url, f"{base}/", accept="text/html"
        )
        looks_like_app = b'id="app"' in page_body or b"id='app'" in page_body
        frontend_ok = page_status == 200 and (
            "text/html" in page_type.lower() or looks_like_app
        )
        result["frontend"] = {
            "status": "passed" if frontend_ok else "failed",
            "http_status": page_status,
        }
        result["api_proxy"] = {
            "status": "passed" if health_ok else "failed",
            "evidence": "same-origin /healthz through the supplied frontend base URL",
        }
        result["status"] = "passed" if health_ok and frontend_ok else "failed"
    except urllib.error.HTTPError as exc:
        # HTTPError 也是响应；只记录状态码，不回显响应体或请求头。
        result["status"] = "failed"
        result["http_status"] = int(exc.code)
        result["reason"] = "HTTP_ERROR"
    except (urllib.error.URLError, TimeoutError, OSError, ValueError):
        result["status"] = "failed"
        result["reason"] = "FRONTEND_OR_HEALTH_UNREACHABLE"
    return result


def _manual_checks(base_url: str | None) -> list[dict[str, Any]]:
    return [
        {
            "id": "firewall",
            "status": "pending",
            "required_evidence": "由组织者读取实际防火墙规则，确认仅允许测试设备 IP 访问所选前端端口；不得关闭全局防火墙",
        },
        {
            "id": "lan_ip",
            "status": "pending",
            "required_evidence": "测试当天复核服务器 IP、测试电脑 IP、网络类别与最小放行来源；当前 IP 尚未提供",
        },
        {
            "id": "trusted_origin",
            "status": "pending",
            "expected_origin": base_url,
            "required_evidence": "用测试浏览器实际 Origin 核对运行中服务的 DATAPILOT_TRUSTED_ORIGINS；本进程环境不等于服务进程配置",
        },
        {
            "id": "local_url_matrix",
            "status": "pending",
            "required_evidence": "分别记录服务器本机 localhost、127.0.0.1 与局域网 URL 的实际结果；后端回环端口不可从其他电脑直达属于预期",
        },
        {
            "id": "real_model_reachability",
            "status": "pending",
            "required_evidence": "本轮未获真实模型预演批准；不得把密钥存在或离线测试通过当作模型可用",
        },
    ]


def validate_eval_cases(
    document: dict[str, Any],
    *,
    expected_count: int | None = None,
    expected_sha256: str | None = None,
    raw_bytes: bytes | None = None,
) -> list[dict[str, Any]]:
    """在生成运行配置前拦截缺失/被截断/被改预期的案例。"""
    problems: list[dict[str, Any]] = []
    cases = document.get("cases")
    if not isinstance(cases, list) or not cases:
        return [_issue("EVAL_CASES_INVALID", "黄金案例文件没有 cases 列表")]

    if expected_count is not None and len(cases) != expected_count:
        problems.append(
            _issue(
                "EVAL_CASE_COUNT_MISMATCH",
                "黄金案例数量与固定清单不一致；不得静默增删题目",
                expected=expected_count,
                actual=len(cases),
            )
        )
    if expected_sha256 is not None and raw_bytes is not None:
        actual_hash = hashlib.sha256(raw_bytes).hexdigest()
        if actual_hash != expected_sha256:
            problems.append(
                _issue(
                    "EVAL_CASE_FILE_CHANGED",
                    "黄金案例文件 SHA-256 与清单不一致；如为经批准的修改，需先更新清单并重新核验",
                    expected_sha256=expected_sha256,
                    actual_sha256=actual_hash,
                )
            )

    seen: set[str] = set()
    for case_index, case in enumerate(cases):
        if not isinstance(case, dict):
            problems.append(_issue("EVAL_CASES_INVALID", "案例必须是对象", case_index=case_index))
            continue
        case_id = str(case.get("id", f"index-{case_index}"))
        if case_id in seen:
            problems.append(_issue("EVAL_CASE_DUPLICATE_ID", "案例 ID 重复", case_id=case_id))
        seen.add(case_id)
        turns = case.get("turns")
        if not isinstance(turns, list) or not turns:
            problems.append(_issue("EVAL_CASE_INVALID", "案例没有 turns", case_id=case_id))
            continue
        for turn_index, turn in enumerate(turns, 1):
            if not isinstance(turn, dict) or not turn.get("question"):
                problems.append(
                    _issue("EVAL_CASE_INVALID", "轮次缺少问题", case_id=case_id, turn=turn_index)
                )
                continue
            if not turn.get("expected_state"):
                problems.append(
                    _issue(
                        "EVAL_EXPECTED_STATE_MISSING",
                        "轮次缺少 expected_state",
                        case_id=case_id,
                        turn=turn_index,
                    )
                )
            check = turn.get("check")
            if not isinstance(check, dict):
                problems.append(
                    _issue(
                        "EVAL_EXPECTATION_MISSING",
                        "轮次缺少 check 对象",
                        case_id=case_id,
                        turn=turn_index,
                    )
                )
                continue
            check_type = check.get("type", "state_only")
            if check_type == "value" and "value" not in check:
                problems.append(
                    _issue(
                        "EVAL_EXPECTATION_MISSING",
                        "value 核验缺少期望 value，不能按通过处理",
                        case_id=case_id,
                        turn=turn_index,
                    )
                )
            if check_type == "table":
                expected_rows = check.get("expected_rows")
                if not isinstance(expected_rows, list) or not expected_rows:
                    problems.append(
                        _issue(
                            "EVAL_EXPECTATION_MISSING",
                            "table 核验缺少非空 expected_rows，不能把空预期当成通过",
                            case_id=case_id,
                            turn=turn_index,
                        )
                    )
    return problems


def check_independent_answers(csv_path: Path | None) -> dict[str, Any]:
    """可选的标准库独立答案核验；未显式给 CSV 时不解析文件。"""
    if csv_path is None:
        return {
            "status": "skipped",
            "reason": "未提供 --independent-csv；固定答案需另行运行 dp096_independent_check.py",
            "real_model_calls": 0,
        }
    script = PROJECT_ROOT / "scripts" / "dp096_independent_check.py"
    if not script.is_file():
        return {"status": "failed", "reason": "INDEPENDENT_CHECK_SCRIPT_MISSING"}
    try:
        spec = importlib.util.spec_from_file_location("dp096_independent_check", script)
        if spec is None or spec.loader is None:
            return {"status": "failed", "reason": "INDEPENDENT_CHECK_LOAD_FAILED"}
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        profile = load_profile()
        source = profile["source"]
        rows = module.load_fixed_csv(
            csv_path,
            expected_sha256=source["sha256"],
            expected_columns=[field["source_name"] for field in profile["fields"]],
            expected_row_count=source["row_count"],
        )
        document = json.loads(EVAL_CASES_PATH.read_text(encoding="utf-8"))
        results = module.verify_machine_cases(rows, document)
        supported = [item for item in results if item["passed"] is not None]
        failed = [item["case_id"] for item in supported if item["passed"] is False]
        expected_ids = set(module.SUPPORTED_CASE_IDS)
        supported_ids = {item["case_id"] for item in supported}
        missing = sorted(
            (expected_ids - supported_ids)
            | {item["case_id"] for item in results if item.get("missing") is True}
        )
        complete = len(supported) == len(expected_ids) and not missing
        return {
            "status": "passed" if not failed and complete else "failed",
            "supported": len(supported),
            "expected_supported": len(expected_ids),
            "passed": sum(1 for item in supported if item["passed"] is True),
            "failed_case_ids": failed,
            "missing_supported_case_ids": missing,
            "not_independently_verified": sum(
                1 for item in results if item["passed"] is None
            ),
            "comparison_note": (
                "TC011 全部返回渠道分组有序等长比较；"
                "TC012～016 仅 Top 3 返回行有序等长比较，不是全部分组等价"
            ),
            "real_model_calls": 0,
        }
    except (OSError, json.JSONDecodeError, ValueError, KeyError) as exc:
        return {
            "status": "failed",
            "reason": "INDEPENDENT_ANSWER_CHECK_FAILED",
            "error_type": type(exc).__name__,
            "real_model_calls": 0,
        }


def _load_eval_document() -> tuple[dict[str, Any], bytes]:
    try:
        raw = EVAL_CASES_PATH.read_bytes()
        document = json.loads(raw.decode("utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise PreflightConfigError(
            "EVAL_CASES_INVALID", "无法读取现有 16 题黄金案例；未修改原文件"
        ) from exc
    if not isinstance(document, dict):
        raise PreflightConfigError("EVAL_CASES_INVALID", "黄金案例顶层必须是对象")
    return document, raw


def _invalidate_stale_eval_config(workspace: Path) -> bool:
    """删除本工具生成的旧运行配置；失败预检后不得继续复用旧 dataset_id。"""
    target = workspace / "runtime" / "eval_config.json"
    if not target.exists() and not target.is_symlink():
        return False
    resolved = target.resolve()
    if not resolved.is_relative_to(workspace.resolve()):
        raise PreflightConfigError("RUNTIME_PATH_ESCAPE", "eval_config.json 路径越出工作区")
    target.unlink()
    return True


FORBIDDEN_EVAL_CONFIG_KEYS = frozenset({
    "password", "password_hash", "token", "access_token", "api_key", "secret",
})


def find_forbidden_config_keys(value: Any, path: str = "") -> list[str]:
    """递归查找配置中的凭证字段；只返回字段路径，不返回字段值。"""
    found: list[str] = []
    if isinstance(value, dict):
        for key, child in value.items():
            child_path = f"{path}.{key}" if path else str(key)
            if str(key).lower() in FORBIDDEN_EVAL_CONFIG_KEYS:
                found.append(child_path)
            found.extend(find_forbidden_config_keys(child, child_path))
    elif isinstance(value, list):
        for index, child in enumerate(value):
            found.extend(find_forbidden_config_keys(child, f"{path}[{index}]"))
    return found


def _write_eval_config(
    workspace: Path,
    *,
    dataset_id: str,
    base_url: str,
    document: dict[str, Any],
    source_sha256: str,
) -> Path:
    runtime_dir = workspace / "runtime"
    resolved_runtime = runtime_dir.resolve()
    if not resolved_runtime.is_relative_to(workspace.resolve()):
        raise PreflightConfigError("RUNTIME_PATH_ESCAPE", "runtime 目录越出工作区")
    runtime_dir.mkdir(parents=True, exist_ok=True)
    target = runtime_dir / "eval_config.json"
    payload = {
        "base_url": base_url,
        "dataset_id": dataset_id,
        "timeout_per_turn": document.get("timeout_per_turn", 120),
        "cases": document["cases"],
        "generated_by": "scripts/dp096_preflight.py",
        "source_sha256": source_sha256,
        "answer_source": "evals/cases/eval_cases.json",
        "credentials_source": "evaluator environment variables only; no credentials are written here",
    }
    temporary = target.with_suffix(".json.tmp")
    temporary.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    temporary.replace(target)
    return target


def run_preflight(args: argparse.Namespace, profile: dict[str, Any]) -> dict[str, Any]:
    workspace = validate_workspace_root(args.workspace_root)
    report: dict[str, Any] = {
        "ok": False,
        "overall_status": "FAIL",
        "workspace_root": str(workspace),
        "profile_id": profile.get("profile_id", "unknown"),
        "dataset_id": None,
        "checks": {},
        "issues": [],
        "manual_checks": [],
        "real_model_calls": 0,
        "summary": "",
    }

    if args.write_eval_config:
        try:
            invalidated = _invalidate_stale_eval_config(workspace)
            report["checks"]["stale_eval_config"] = {
                "status": "removed" if invalidated else "absent"
            }
        except OSError:
            report["issues"].append(
                _issue(
                    "STALE_EVAL_CONFIG_REMOVE_FAILED",
                    "无法移除旧 eval_config.json；为避免误用旧 dataset_id，本次不生成新配置",
                )
            )

    csv_result = verify_csv(args.csv_path, profile["source"])
    report["checks"]["csv"] = csv_result
    if csv_result["status"] == "failed":
        reason = csv_result.get("reason", "CSV_CHECK_FAILED")
        messages = {
            "CSV_NOT_FOUND": "指定的 CSV 不存在",
            "CSV_NOT_FILE": "指定的 CSV 不是普通文件",
            "CSV_SIZE_MISMATCH": "CSV 大小与固定清单不一致，禁止套用旧答案",
            "CSV_SHA256_MISMATCH": "CSV SHA-256 与固定清单不一致，禁止套用旧答案",
            "CSV_UNREADABLE": "CSV 无法读取",
        }
        report["issues"].append(_issue(reason, messages.get(reason, "CSV 校验失败")))

    independent_result = check_independent_answers(args.independent_csv)
    report["checks"]["independent_answers"] = independent_result
    if independent_result["status"] == "failed":
        report["issues"].append(
            _issue(
                "INDEPENDENT_ANSWER_CHECK_FAILED",
                "独立答案核验失败；不得把该数据集用于本轮固定答案验收",
                failed_case_ids=independent_result.get("failed_case_ids", []),
                reason=independent_result.get("reason"),
            )
        )

    db_path = workspace / "data" / "metadata.db"
    dataset: sqlite3.Row | None = None
    connection: sqlite3.Connection | None = None
    if not db_path.is_file():
        report["issues"].append(
            _issue("METADATA_DB_NOT_FOUND", "工作区元数据库不存在；请先初始化独立工作区")
        )
        report["checks"]["metadata"] = {"status": "failed"}
    else:
        try:
            connection = _open_readonly_sqlite(db_path)
            if not _integrity_ok(connection):
                report["issues"].append(
                    _issue("SQLITE_INTEGRITY_FAILED", "元数据库 integrity_check 未通过")
                )
                report["checks"]["metadata"] = {"status": "failed", "integrity": "failed"}
            else:
                report["checks"]["metadata"] = {"status": "passed", "integrity": "ok"}
                _check_metadata_migrations(connection, report=report)
                dataset = _check_dataset_and_fields(
                    connection, profile=profile, report=report
                )
                if dataset is not None:
                    _check_metrics(
                        connection,
                        dataset_id=dataset["id"],
                        expected_metrics=profile["metrics"],
                        report=report,
                    )
                _check_analyst(connection, username=args.require_analyst, report=report)
        except sqlite3.Error:
            report["issues"].append(
                _issue(
                    "SQLITE_ERROR",
                    "元数据库只读检查失败；可能损坏、不是 SQLite 或当前无法一致读取",
                )
            )
            report["checks"]["metadata"] = {"status": "failed"}
        finally:
            if connection is not None:
                connection.close()

    if dataset is not None and report["checks"]["metadata"].get("integrity") == "ok":
        _check_analytics(workspace, dataset=dataset, profile=profile, report=report)

    _check_disk_and_backup(workspace, report)
    _check_model_presence(report)

    base_url: str | None = None
    if args.base_url:
        base_url = validate_base_url(args.base_url)
        http_result = check_base_url(base_url)
        report["checks"]["http"] = http_result
        if http_result["status"] != "passed":
            report["issues"].append(
                _issue(
                    "BASE_URL_CHECK_FAILED",
                    "经 base-url 的健康检查或前端页面检查失败；不发起模型请求",
                )
            )
    else:
        report["checks"]["http"] = {"status": "skipped", "reason": "未提供 --base-url"}

    eval_document: dict[str, Any] | None = None
    eval_raw: bytes | None = None
    if args.write_eval_config:
        if not base_url:
            raise PreflightConfigError(
                "EVAL_CONFIG_BASE_URL_REQUIRED", "--write-eval-config 必须同时提供 --base-url"
            )
        eval_document, eval_raw = _load_eval_document()
        applicability = profile.get("answer_applicability", {})
        eval_problems = validate_eval_cases(
            eval_document,
            expected_count=applicability.get("golden_case_count"),
            expected_sha256=applicability.get("golden_case_file_sha256"),
            raw_bytes=eval_raw,
        )
        report["issues"].extend(eval_problems)

    database_failure = any(
        str(issue["code"]).startswith("SQLITE_") for issue in report["issues"]
    )
    if not report["issues"] and dataset is not None and eval_document is not None:
        try:
            config_path = _write_eval_config(
                workspace,
                dataset_id=dataset["id"],
                base_url=base_url,  # type: ignore[arg-type]
                document=eval_document,
                source_sha256=profile["source"]["sha256"],
            )
            # 生成后重新读取并做结构化敏感键检查；不能仅凭写入意图宣称无秘密。
            written_config = json.loads(config_path.read_text(encoding="utf-8"))
            found_keys = find_forbidden_config_keys(written_config)
            if found_keys:
                config_path.unlink(missing_ok=True)
                raise PreflightConfigError(
                    "EVAL_CONFIG_SECRET_KEY",
                    "评测配置出现禁止的凭证字段：" + ", ".join(found_keys[:5]),
                )
            report["checks"]["eval_config"] = {
                "status": "written",
                "path": str(config_path),
                "contains_secret_material": False,
                "secret_key_scan": "passed",
            }
        except PreflightConfigError as exc:
            report["issues"].append(_issue(exc.code, str(exc)))
        except (OSError, json.JSONDecodeError):
            report["issues"].append(
                _issue("EVAL_CONFIG_WRITE_FAILED", "无法写入或复核 runtime/eval_config.json")
            )

    report["manual_checks"] = _manual_checks(base_url)
    if report["issues"]:
        report["overall_status"] = "FAIL"
        report["summary"] = "存在阻断项；不得继续宣称固定数据、答案或环境有效"
    else:
        report["ok"] = True
        report["overall_status"] = "AUTOMATED_CHECKS_PASS_MANUAL_PENDING"
        report["summary"] = (
            "自动阻断项通过；防火墙、实际 LAN IP/Origin、真实模型连通性等仍为 pending，"
            "不是完整验收通过，也不是真实用户/模型实测结果"
        )

    report["exit_code"] = (
        EXIT_DATABASE_ERROR
        if database_failure
        else EXIT_PREFLIGHT_FAILED
        if report["issues"]
        else EXIT_OK
    )
    return report


def _build_parser() -> argparse.ArgumentParser:
    parser = _SafeArgumentParser(description="DP-096 只读优先预检；不调用模型")
    parser.add_argument("--workspace-root", type=Path, required=True)
    parser.add_argument("--csv-path", type=Path)
    parser.add_argument(
        "--independent-csv",
        type=Path,
        help="显式指定后用标准库独立重算支持的固定案例；不传则跳过且不解析完整 CSV",
    )
    parser.add_argument("--base-url")
    parser.add_argument("--require-analyst")
    parser.add_argument("--write-eval-config", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    try:
        args = _build_parser().parse_args(argv)
        profile = load_profile()
        report = run_preflight(args, profile)
    except PreflightConfigError as exc:
        _emit(
            {
                "ok": False,
                "overall_status": "CONFIG_ERROR",
                "issues": [_issue(exc.code, str(exc))],
                "real_model_calls": 0,
            }
        )
        return EXIT_CONFIG

    _emit(report)
    return int(report["exit_code"])


if __name__ == "__main__":
    raise SystemExit(main())
