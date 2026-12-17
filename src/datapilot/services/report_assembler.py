"""DP-109：FR-068 报告组装器（Markdown / CSV / 图表 PNG 三件套 + 受控存储）。

- Markdown：指标总览、图表、受限解读、口径说明（公式/执行 SQL/参数/result_hash）、
  生成信息（prompt 三元组 + report_hash + 降级说明）
- CSV：各槽位数值明细，复用 csv_exporter（BOM + Excel 公式注入防护）
- 图表：环比对比柱状图 + 期内趋势折线图（ChartSpec 直接构造，复用 Matplotlib 渲染）
- report_hash：只覆盖确定性查询产物（值/SQL/参数/结果哈希），不含模型文本与
  生成时间，同输入两次一致（BR-114）
- 受控存储：exports/reports/{report_id}/，复用 write_file_atomically
  （路径边界校验 + 临时文件 + 原子替换）；单文件失败不影响其他文件（降级）
"""

from __future__ import annotations

import hashlib
import json
import logging
import shutil
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

from datapilot.domain.reports.report_document import ReportDocument
from datapilot.domain.results.chart_spec import ChartSpec
from datapilot.infrastructure.exports.csv_exporter import export as export_csv
from datapilot.security.paths import resolve_workspace_path
from datapilot.services.export_service import write_file_atomically

_LOGGER = logging.getLogger("datapilot.report_assembler")

_PERIOD_LABELS = {"current": "本期", "comparison": "上期", "trend": "趋势"}


def display_value(value: float | None) -> float | None:
    """展示口径（BR-114 同源）：ROUND_HALF_UP 保留 2 位小数；None 原样。"""
    if value is None:
        return None
    return float(Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def compute_report_hash(slots: list[dict]) -> str:
    """报告级规范化哈希：仅含确定性查询产物（BR-114）。"""
    canonical = [
        {
            "slot_id": s.get("slot_id"),
            "name": s.get("name"),
            "kind": s.get("kind"),
            "status": s.get("status"),
            "current": s.get("current"),
            "previous": s.get("previous"),
            "change": s.get("change"),
            "queries": s.get("queries", []),
        }
        for s in slots
    ]
    payload = json.dumps(
        canonical, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def build_chart_specs(
    slots: list[dict], trend_series: list[tuple[str | None, float | None]]
) -> tuple[list[tuple[str, ChartSpec]], list[str]]:
    """构造图表规格：环比对比柱状图 + 期内趋势折线图；数据不足时跳过并说明。"""
    specs: list[tuple[str, ChartSpec]] = []
    warnings: list[str] = []

    usable = [
        s for s in slots if s.get("current") is not None or s.get("previous") is not None
    ]
    if usable:
        labels = [s["name"] for s in usable]
        current = [float(s.get("current") or 0.0) for s in usable]
        previous = [float(s.get("previous") or 0.0) for s in usable]
        specs.append(
            (
                "compare",
                ChartSpec(
                    chart_type="bar",
                    title="核心指标 本期 vs 上期",
                    x_column="指标",
                    y_columns=["本期", "上期"],
                    labels=labels,
                    series=[current, previous],
                    total_rows=len(labels),
                    truncated=False,
                    result_hash=compute_report_hash(slots),
                ),
            )
        )
    else:
        warnings.append("无可绘制的指标数值，未生成环比对比图")

    if len(trend_series) >= 2:
        labels = [d or "" for d, _ in trend_series]
        values = [float(v or 0.0) for _, v in trend_series]
        specs.append(
            (
                "trend",
                ChartSpec(
                    chart_type="line",
                    title="主指标期内趋势",
                    x_column="日期",
                    y_columns=["值"],
                    labels=labels,
                    series=[values],
                    total_rows=len(labels),
                    truncated=False,
                    result_hash=compute_report_hash(slots),
                ),
            )
        )
    else:
        warnings.append(
            f"趋势数据点不足（{len(trend_series)} 个，至少 2 个），未生成趋势图"
        )

    return specs, warnings


def build_csv(slots: list[dict]) -> bytes:
    """CSV 明细（各槽位数值表），复用公式注入防护导出器。"""
    result_dict = {
        "columns": [
            {"name": "指标"},
            {"name": "本期值"},
            {"name": "上期值"},
            {"name": "环比(%)"},
        ],
        "rows": [
            [s["name"], s.get("current"), s.get("previous"), s.get("change")]
            for s in slots
        ],
    }
    return export_csv(result_dict, add_bom=True, safety_escape=True)


def _fmt(value: float | None) -> str:
    if value is None:
        return "-"
    return str(display_value(value))


def build_markdown(
    doc: ReportDocument,
    *,
    generated_at: str,
    dataset_name: str | None,
    data_version: int,
) -> str:
    """报告正文（口径完整、数字与查询同源、降级透明标注）。"""
    name = dataset_name or "-"
    title = "经营周报" if doc.period_type == "week" else "经营月报"
    lines: list[str] = [
        f"# {title}（{doc.period_start} ~ {doc.period_end}）",
        "",
        f"- 数据集：{name} | 数据版本：{data_version} | 生成时间：{generated_at}",
    ]
    if doc.status == "EMPTY":
        lines += [
            "",
            "> 本期无符合条件数据：所选周期内没有匹配的数据行，以下指标均为无数据。",
        ]

    lines += ["", "## 一、指标总览", "", "| 指标 | 本期 | 上期 | 环比 |", "| --- | --- | --- | --- |"]
    for s in doc.slots:
        if s.get("status") != "ok":
            lines.append(f"| {s['name']} | 查询失败 | 查询失败 | - |")
            continue
        change = "-" if s.get("change") is None else f"{s['change']:+.1f}%"
        lines.append(f"| {s['name']} | {_fmt(s.get('current'))} | {_fmt(s.get('previous'))} | {change} |")

    lines += ["", "## 二、图表", ""]
    if doc.pngs:
        for filename in sorted(doc.pngs):
            lines.append(f"![{filename}]({filename})")
    else:
        lines.append("（本期未生成图表，原因见文末降级说明）")

    lines += ["", "## 三、本期解读", ""]
    slot_names = {s["slot_id"]: s["name"] for s in doc.slots}
    for sec in doc.sections:
        lines.append(f"**{slot_names.get(sec['slot_id'], sec['slot_id'])}**")
        lines.append("")
        lines.append(f"> {sec['text']}")
        if sec.get("source") == "template":
            reason = sec.get("degrade_reason") or "-"
            lines.append(">")
            lines.append(f"> （本节为程序模板文本，模型解读未采用：{reason}）")
        lines.append("")

    lines += ["## 四、口径说明", ""]
    lines.append("| 指标 | 公式 | 期间 | 执行 SQL | 参数 | result_hash |")
    lines.append("| --- | --- | --- | --- | --- | --- |")
    for s in doc.slots:
        for q in s.get("queries", []):
            period = _PERIOD_LABELS.get(q.get("period"), q.get("period", "-"))
            params = json.dumps(q.get("params", []), ensure_ascii=False)
            lines.append(
                f"| {s['name']} | {s.get('formula', '-')} | {period} | "
                f"`{q.get('sql', '-')}` | {params} | {q.get('result_hash', '-')} |"
            )

    lines += ["", "## 五、生成信息", ""]
    if doc.prompt_id:
        lines.append(
            f"- 解读提示词：{doc.prompt_id} / {doc.prompt_version} / sha256:{doc.prompt_hash}"
        )
    else:
        lines.append("- 解读提示词：未调用模型（无解读或无网关）")
    lines.append(f"- 报告哈希（report_hash）：{doc.report_hash}")
    if doc.warnings:
        lines.append("- 降级说明：")
        for w in doc.warnings:
            lines.append(f"  - {w}")
    if doc.error_code:
        lines.append(f"- 错误码：{doc.error_code}")
    return "\n".join(lines) + "\n"


def write_report_files(
    workspace_root: Path, report_id: str, doc: ReportDocument
) -> list[dict]:
    """写三件套到 exports/reports/{report_id}/（原子写入，单文件失败不影响其他）。"""
    base = f"exports/reports/{report_id}"
    # 先做一次路径校验（report_id 含 ../ 等立即拒绝，BR-119）
    resolve_workspace_path(workspace_root, f"{base}/report.md")

    planned: list[tuple[str, str, bytes]] = [
        ("markdown", "report.md", doc.markdown.encode("utf-8")),
        ("csv", "data.csv", doc.csv_text.encode("utf-8")),
    ]
    planned.extend(("chart_png", filename, data) for filename, data in doc.pngs.items())

    artifacts: list[dict] = []
    for kind, filename, data in planned:
        rel = f"{base}/{filename}"
        try:
            write_file_atomically(workspace_root, rel, data)
        except Exception as exc:  # noqa: BLE001 - 单文件降级
            _LOGGER.warning(
                "report_file_write_failed",
                extra={
                    "event": "report_file_write_failed",
                    "report_id": report_id,
                    "relative_path": rel,
                    "error_type": type(exc).__name__,
                },
            )
            continue
        artifacts.append(
            {
                # 产物 id 由内容哈希派生（确定性，同内容同 id）
                "id": hashlib.sha256(data).hexdigest()[:16],
                "kind": kind,
                "relative_path": rel,
                "sha256": hashlib.sha256(data).hexdigest(),
            }
        )
    return artifacts


def delete_report_files(workspace_root: Path, report_id: str) -> bool:
    """清理报告文件目录（BR-120 补偿清理）。返回是否发生删除。"""
    target = resolve_workspace_path(workspace_root, f"exports/reports/{report_id}")
    if not target.exists():
        return False
    shutil.rmtree(target, ignore_errors=True)
    return True
