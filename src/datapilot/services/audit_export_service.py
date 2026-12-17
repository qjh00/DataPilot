"""DP-074：审计导出内核（FR-054 / BR-062~066）。

职责：按 started_at 闭区间汇总执行记录 + 事件时间线 + 结果反馈 + 指标变更记录，
生成 JSON（完整审计）+ CSV（一行一 run 摘要表）双文件，写入 exports/audit/。

确定性（BR-066）：不调用大模型、不改提示词、不改任何 run 状态；
同范围两次导出内容一致（除导出时间戳与文件名）。
脱敏（BR-064）：error_detail 截断 200 字符并剔除堆栈/密钥/绝对路径；
永不导出 intent_json、结果数据行、事件 payload。
"""

from __future__ import annotations

import csv
import io
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from datapilot.infrastructure.db.connection import connect_metadata
from datapilot.infrastructure.exports.csv_exporter import _safety_escape
from datapilot.repositories.metadata_repository import MetadataRepository
from datapilot.repositories.run_repository import RunRepository
from datapilot.services.export_service import write_file_atomically


class AuditExportError(Exception):
    """审计导出失败基类。"""


class AuditRangeError(AuditExportError):
    """时间范围非法（EX-054）。"""


class AuditEmptyRangeError(AuditExportError):
    """时间范围内无执行记录（EX-055）。"""


# 「1 年」按闰年年长 366 天容差（EX-054）
_MAX_SPAN = timedelta(days=366)

_ERROR_DETAIL_LIMIT = 200  # BR-064

# BR-064：导出内容永远剔除的敏感模式（堆栈 / 绝对路径 / 密钥）
_SENSITIVE_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"Traceback \(most recent call last\)"),
    re.compile(r"[A-Za-z]:[\\/][^\s\"']*"),  # Windows 绝对路径
    re.compile(r"(?:^|[\s\"'(])/(?:home|Users|usr|var|etc|tmp)/[^\s\"']*"),  # Unix 路径
    re.compile(r"sk-[A-Za-z0-9]{8,}"),  # API KEY 形态
)

# 事件时间线只导出状态迁移语义（BR-063），payload 不导出（BR-064）
_EVENT_FIELDS: tuple[str, ...] = (
    "sequence",
    "event_type",
    "from_state",
    "to_state",
    "message_code",
    "created_at",
)

# CSV 摘要表列（BR-063 执行记录主表口径，一行一 run）
_CSV_HEADER: tuple[str, ...] = (
    "run_id",
    "问题",
    "状态",
    "数据集",
    "数据版本",
    "开始时间",
    "完成时间",
    "耗时毫秒",
    "返回行数",
    "总行数",
    "截断",
    "错误码",
    "错误详情",
    "prompt_id",
    "prompt_version",
    "prompt_hash",
    "反馈",
    "反馈原因",
)


def _parse_ts(value: str) -> datetime:
    """解析 ISO 8601 时间；无时区视为 UTC（与库内 utc_now_iso 同口径）。"""
    if not isinstance(value, str) or not value.strip():
        raise AuditRangeError("起止时间必填")
    text = value.strip()
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError as exc:
        raise AuditRangeError(f"时间格式非法: {value!r}") from exc
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _norm_ts(dt: datetime) -> str:
    """统一为与 utc_now_iso 一致的格式，保证字符串比较 = 时间比较。"""
    return dt.isoformat(timespec="seconds")


def _sanitize_error_detail(text: str | None) -> str | None:
    """BR-064：剔除堆栈/密钥/绝对路径后截断 200 字符。"""
    if text is None:
        return None
    cleaned = text
    for pattern in _SENSITIVE_PATTERNS:
        cleaned = pattern.sub("[已脱敏]", cleaned)
    return cleaned[:_ERROR_DETAIL_LIMIT]


class AuditExportService:
    def __init__(self, *, metadata_db_path: Path, workspace_root: Path) -> None:
        self._db = metadata_db_path
        self._root = workspace_root

    def export(self, *, start: str, end: str) -> dict[str, Any]:
        """按 [start, end] 闭区间导出审计双文件。

        Returns:
            {"json_file", "csv_file", "run_count", "metric_revision_count", "range"}
            文件名（不含目录），落盘于 exports/audit/。
        """
        start_dt, end_dt = _parse_ts(start), _parse_ts(end)
        if start_dt > end_dt:
            raise AuditRangeError("开始时间不能晚于结束时间")
        if end_dt - start_dt > _MAX_SPAN:
            raise AuditRangeError("时间跨度不能超过 1 年")
        start_s, end_s = _norm_ts(start_dt), _norm_ts(end_dt)

        with connect_metadata(self._db) as conn:
            run_repo = RunRepository(conn)
            meta = MetadataRepository(conn)

            rows = run_repo.list_runs_for_audit(start=start_s, end=end_s)
            if not rows:
                # EX-055：空范围不生成文件
                raise AuditEmptyRangeError("所选时间范围内无执行记录")

            runs: list[dict[str, Any]] = []
            dataset_ids: set[str] = set()
            for row in rows:
                record = {
                    "run_id": row["run_id"],
                    "question": row["question"],
                    "state": row["state"],
                    "dataset_id": row["dataset_id"],
                    "dataset_name": row["dataset_name"],
                    "data_version": row["data_version"],
                    "started_at": row["started_at"],
                    "completed_at": row["completed_at"],
                    "duration_ms": row["duration_ms"],
                    "row_count": row["row_count"],
                    "total_row_count": row["total_row_count"],
                    "truncated": bool(row["truncated"]),
                    "error_code": row["error_code"],
                    "error_detail": _sanitize_error_detail(row["error_detail"]),
                    "executed_sql": row["executed_sql"],  # Q3=A：完整保留
                    "prompt_id": row["prompt_id"],
                    "prompt_version": row["prompt_version"],
                    "prompt_hash": row["prompt_hash"],
                    "feedback_rating": row["feedback_rating"],
                    "feedback_reason": row["feedback_reason"],
                    "events": [
                        {k: event.get(k) for k in _EVENT_FIELDS}
                        for event in run_repo.list_events(row["run_id"])
                    ],
                }
                runs.append(record)
                dataset_ids.add(row["dataset_id"])

            # Q2=A：指标变更记录（按数据集 + 生效时间范围，BR-063）
            rev_rows = meta.list_metric_revisions_in_range(
                dataset_ids=sorted(dataset_ids), start=start_s, end=end_s
            )
            metric_revisions: list[dict[str, Any]] = []
            for rev in rev_rows:
                try:
                    name = json.loads(rev["snapshot_json"]).get("name")
                except Exception:
                    name = None
                metric_revisions.append(
                    {
                        "metric_id": rev["metric_id"],
                        "metric_name": name,
                        "dataset_id": rev["dataset_id"],
                        "revision": rev["revision"],
                        "change_type": rev["change_type"],
                        "change_summary": rev["change_summary"],
                        "operator": rev["operator"],
                        "effective_at": rev["effective_at"],
                    }
                )

        payload = {
            "exported_at": _norm_ts(datetime.now(timezone.utc)),
            "range": {"start": start_s, "end": end_s},
            "run_count": len(runs),
            "runs": runs,
            "metric_revisions": metric_revisions,
        }

        stem = self._pick_stem()
        json_bytes = json.dumps(
            payload, ensure_ascii=False, indent=2
        ).encode("utf-8")
        csv_bytes = self._build_csv(runs)

        # EX-056：写入失败（原子写入不留残留）→ 异常上抛，调用方提示重试
        write_file_atomically(self._root, f"exports/audit/{stem}.json", json_bytes)
        write_file_atomically(self._root, f"exports/audit/{stem}.csv", csv_bytes)

        return {
            "json_file": f"{stem}.json",
            "csv_file": f"{stem}.csv",
            "run_count": len(runs),
            "metric_revision_count": len(metric_revisions),
            "range": {"start": start_s, "end": end_s},
        }

    # ------------------------------------------------------------------
    # 辅助
    # ------------------------------------------------------------------

    def _pick_stem(self) -> str:
        """文件名主干 audit_YYYYmmdd_HHMMSS；同秒重复导出加序号（EX-058 不覆盖）。"""
        base = datetime.now().strftime("audit_%Y%m%d_%H%M%S")
        audit_dir = self._root / "exports" / "audit"
        stem = base
        n = 1
        while (audit_dir / f"{stem}.json").exists() or (audit_dir / f"{stem}.csv").exists():
            stem = f"{base}_{n}"
            n += 1
        return stem

    @staticmethod
    def _build_csv(runs: list[dict[str, Any]]) -> bytes:
        """一行一 run 摘要表：UTF-8 BOM + 公式注入防护（与 FR-044 CSV 同口径）。"""
        output = io.StringIO(newline="")
        writer = csv.writer(output, quoting=csv.QUOTE_ALL)
        writer.writerow([_safety_escape(h) for h in _CSV_HEADER])
        for run in runs:
            writer.writerow(
                [
                    _safety_escape(v)
                    for v in (
                        run["run_id"],
                        run["question"],
                        run["state"],
                        run["dataset_name"] or run["dataset_id"],
                        run["data_version"],
                        run["started_at"],
                        run["completed_at"],
                        run["duration_ms"],
                        run["row_count"],
                        run["total_row_count"],
                        "是" if run["truncated"] else "否",
                        run["error_code"],
                        run["error_detail"],
                        run["prompt_id"],
                        run["prompt_version"],
                        run["prompt_hash"],
                        run["feedback_rating"],
                        run["feedback_reason"],
                    )
                ]
            )
        return b"\xef\xbb\xbf" + output.getvalue().encode("utf-8")
