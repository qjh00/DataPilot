"""DP-107：FR-068 报告查询编排（确定性程序，零模型，BR-110/113/114/117）。

- 槽位查询意图由程序按预置模板构造：simple 槽位 1 条聚合查询；
  ratio 槽位 2 条（分子/分母）聚合查询，比值由本模块程序计算
- 所有查询完整走既有安全链：QueryBuilder（参数化）→ QueryPolicy（AST 白名单）
  → QueryWorker（只读子进程、超时、行数上限），报告功能无旁路
- 环比 =（本期 − 上期）÷ 上期 × 100%，ROUND_HALF_UP 保留 1 位小数；
  除零/缺值 → None（界面显示"-"）
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

from datapilot.domain.metrics.metric_templates import FieldRole, get_template
from datapilot.domain.query.query_plan import (
    ExecutionCatalog,
    QueryBuildError,
    QueryPolicyViolation,
)
from datapilot.domain.reports.period import comparison_period, validate_period
from datapilot.domain.reports.slot_matching import ReportSlot, match_slots
from datapilot.domain.results.result_view import ResultView
from datapilot.domain.schemas.analysis_intent import (
    AbsoluteTimeRange,
    AnalysisIntent,
    FieldMeasure,
    FieldRef,
    OrderBy,
)
from datapilot.services.query_builder import build_query
from datapilot.services.query_policy import validate_plan
from datapilot.services.report_assembler import display_value
from datapilot.worker.worker_client import WorkerError, run_query

_LOGGER = logging.getLogger("datapilot.report")

__all__ = [
    "QueryBuildError",
    "QueryOutcome",
    "QueryPolicyViolation",
    "ReportQueryError",
    "SlotQuery",
    "WorkerError",
    "build_slot_queries",
    "build_trend_queries",
    "change_pct",
    "compute_ratio",
    "compute_slot_value",
    "display_value",
    "execute_scalar",
    "execute_series",
    "generate_report_document",
    "run_slot_query",
]


class ReportQueryError(ValueError):
    """报告查询编排错误（受控，带可读消息与错误码）。"""

    def __init__(self, message: str, *, code: str = "REPORT_QUERY_ERROR") -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True, slots=True)
class SlotQuery:
    """一条确定性的槽位查询意图。"""

    slot_id: str
    slot_name: str
    part: str        # "value" | "numerator" | "denominator"
    period: str      # "current" | "comparison" | "trend"
    intent: AnalysisIntent


# ---------------------------------------------------------------------------
# 意图构造（纯函数）
# ---------------------------------------------------------------------------


def _slot_parts(slot: ReportSlot) -> list[tuple[str, FieldRole]]:
    """槽位拆解为查询部件：simple=value；ratio=分子/分母（模板 roles[0]=分子）。"""
    template = get_template(slot.slot_id)
    if template is None:
        raise ReportQueryError(f"未知指标槽位: {slot.slot_id!r}", code="SLOT_UNKNOWN")
    if template.kind == "ratio":
        return [("numerator", template.roles[0]), ("denominator", template.roles[1])]
    return [("value", template.roles[0])]


def _base_intent(
    dataset_id: str,
    measure: FieldMeasure,
    time_field_id: str,
    period_start: date,
    period_end: date,
    *,
    dimensions: list[FieldRef] | None = None,
    order_by: list[OrderBy] | None = None,
) -> AnalysisIntent:
    validate_period(period_start, period_end)
    return AnalysisIntent(
        dataset_id=dataset_id,
        measure=measure,
        dimensions=dimensions or [],
        time_range=AbsoluteTimeRange(
            kind="absolute",
            field_id=time_field_id,
            start=period_start.isoformat(),
            end=period_end.isoformat(),
        ),
        filters=[],
        order_by=order_by or [],
        comparison=None,
        limit=None,
    )


def build_slot_queries(
    slot: ReportSlot,
    dataset_id: str,
    time_field_id: str,
    period_start: date,
    period_end: date,
    *,
    period: str = "current",
) -> list[SlotQuery]:
    """构造槽位在指定期间的聚合查询（simple 1 条 / ratio 2 条）。"""
    queries: list[SlotQuery] = []
    for part, role in _slot_parts(slot):
        field_id = slot.field_mapping.get(role.role_id)
        if not field_id:
            raise ReportQueryError(
                f"槽位「{slot.name}」缺少角色「{role.label}」的字段映射",
                code="SLOT_FIELD_MISSING",
            )
        intent = _base_intent(
            dataset_id,
            FieldMeasure(
                kind="field", field_id=field_id, aggregation=role.default_aggregation
            ),
            time_field_id,
            period_start,
            period_end,
        )
        queries.append(
            SlotQuery(
                slot_id=slot.slot_id,
                slot_name=slot.name,
                part=part,
                period=period,
                intent=intent,
            )
        )
    return queries


def build_trend_queries(
    slot: ReportSlot,
    dataset_id: str,
    time_field_id: str,
    period_start: date,
    period_end: date,
) -> list[SlotQuery]:
    """构造槽位期内按天趋势查询（dimensions=[日期字段]，日期升序）。"""
    queries: list[SlotQuery] = []
    for part, role in _slot_parts(slot):
        field_id = slot.field_mapping.get(role.role_id)
        if not field_id:
            raise ReportQueryError(
                f"槽位「{slot.name}」缺少角色「{role.label}」的字段映射",
                code="SLOT_FIELD_MISSING",
            )
        intent = _base_intent(
            dataset_id,
            FieldMeasure(
                kind="field", field_id=field_id, aggregation=role.default_aggregation
            ),
            time_field_id,
            period_start,
            period_end,
            dimensions=[FieldRef(field_id=time_field_id)],
            order_by=[
                OrderBy(target="dimension", field_id=time_field_id, direction="asc")
            ],
        )
        queries.append(
            SlotQuery(
                slot_id=slot.slot_id,
                slot_name=slot.name,
                part=part,
                period="trend",
                intent=intent,
            )
        )
    return queries


# ---------------------------------------------------------------------------
# 执行（全安全链：build_query → validate_plan → run_query）
# ---------------------------------------------------------------------------


def _run_plan(
    catalog: ExecutionCatalog,
    db_path: Path,
    intent: AnalysisIntent,
    *,
    timeout_seconds: int,
    max_result_rows: int,
) -> ResultView:
    plan = build_query(intent, catalog)
    validate_plan(plan, catalog)
    return run_query(
        db_path,
        plan,
        timeout_seconds=timeout_seconds,
        max_result_rows=max_result_rows,
        user_limit=intent.limit,
    )


def execute_scalar(
    catalog: ExecutionCatalog,
    db_path: Path,
    intent: AnalysisIntent,
    *,
    timeout_seconds: int,
    max_result_rows: int,
) -> float | None:
    """执行单值聚合查询，返回标量（空结果/NULL → None）。"""
    return run_slot_query(
        catalog, db_path, intent,
        timeout_seconds=timeout_seconds, max_result_rows=max_result_rows,
    ).value


@dataclass(frozen=True, slots=True)
class QueryOutcome:
    """单条查询的结果 + 证据（BR-114：executed_sql + result_hash 留痕）。"""

    value: float | None
    executed_sql: str
    params: tuple
    result_hash: str


def run_slot_query(
    catalog: ExecutionCatalog,
    db_path: Path,
    intent: AnalysisIntent,
    *,
    timeout_seconds: int,
    max_result_rows: int,
) -> QueryOutcome:
    """执行槽位查询，返回数值 + 执行 SQL + 结果哈希（全安全链）。"""
    plan = build_query(intent, catalog)
    validate_plan(plan, catalog)
    result = run_query(
        db_path,
        plan,
        timeout_seconds=timeout_seconds,
        max_result_rows=max_result_rows,
        user_limit=intent.limit,
    )
    value: float | None = None
    if result.row_count > 0:
        raw = result.rows[0][0]
        value = None if raw is None else float(raw)
    return QueryOutcome(
        value=value,
        executed_sql=plan.data_sql,
        params=tuple(plan.data_params),
        result_hash=result.result_hash,
    )


def execute_series(
    catalog: ExecutionCatalog,
    db_path: Path,
    intent: AnalysisIntent,
    *,
    timeout_seconds: int,
    max_result_rows: int,
) -> list[tuple[str | None, float | None]]:
    """执行按天分组趋势查询，返回 [(日期, 值), ...]（按查询排序）。"""
    result = _run_plan(
        catalog, db_path, intent,
        timeout_seconds=timeout_seconds, max_result_rows=max_result_rows,
    )
    series: list[tuple[str | None, float | None]] = []
    for row in result.rows:
        dim = None if row[0] is None else str(row[0])
        val = None if row[1] is None else float(row[1])
        series.append((dim, val))
    return series


# ---------------------------------------------------------------------------
# 数值计算（纯函数，BR-113）
# ---------------------------------------------------------------------------


def _dec(value: float | int) -> Decimal:
    return Decimal(str(value))


def compute_ratio(
    numerator: float | None, denominator: float | None, scale: int
) -> float | None:
    """比值 = 分子 ÷ 分母 × scale；缺值或分母为 0 → None。"""
    if numerator is None or denominator is None or denominator == 0:
        return None
    raw = _dec(numerator) / _dec(denominator) * Decimal(scale)
    return float(raw)


def change_pct(current: float | None, previous: float | None) -> float | None:
    """环比 =（本期 − 上期）÷ 上期 × 100%，ROUND_HALF_UP 保留 1 位；上期 0/缺值 → None。"""
    if current is None or previous is None or previous == 0:
        return None
    raw = (_dec(current) - _dec(previous)) / _dec(previous) * Decimal(100)
    return float(raw.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))


def compute_slot_value(
    slot: ReportSlot, parts: dict[str, float | None]
) -> float | None:
    """按槽位形态合并部件值：simple 取 value；ratio 程序算比值。"""
    template = get_template(slot.slot_id)
    if template is None:
        raise ReportQueryError(f"未知指标槽位: {slot.slot_id!r}", code="SLOT_UNKNOWN")
    if template.kind == "ratio":
        return compute_ratio(
            parts.get("numerator"), parts.get("denominator"), template.scale
        )
    return parts.get("value")


# ---------------------------------------------------------------------------
# 报告生成编排（DP-109，TC-RP-06/09）
# ---------------------------------------------------------------------------


def _template_section(slot_rec: dict) -> tuple[str, str | None]:
    """程序模板解读（降级兜底，纯确定性）。返回 (文本, 降级原因)。"""
    name = slot_rec["name"]
    if slot_rec.get("status") != "ok":
        return f"本期{name}查询失败，未取得数据。", "query_failed"
    if slot_rec.get("current") is None:
        return f"本期{name}无数据。", None
    prev = slot_rec.get("previous")
    change = slot_rec.get("change")
    prev_txt = "上期无数据" if prev is None else f"上期 {display_value(prev)}"
    change_txt = "环比 -" if change is None else f"环比 {change:+.1f}%"
    return (
        f"本期{name} {display_value(slot_rec['current'])}，{prev_txt}，{change_txt}。",
        None,
    )


def _collect_trend_series(
    slot: ReportSlot,
    *,
    dataset_id: str,
    time_field_id: str,
    period_start: date,
    period_end: date,
    exec_catalog: ExecutionCatalog,
    db_path: Path,
    timeout_seconds: int,
    max_result_rows: int,
) -> list[tuple[str | None, float | None]]:
    """期内按天趋势：simple 直取；ratio 按天分子÷分母（程序计算）。"""
    queries = build_trend_queries(
        slot, dataset_id, time_field_id, period_start, period_end
    )
    parts: dict[str, list[tuple[str | None, float | None]]] = {}
    for q in queries:
        parts[q.part] = execute_series(
            exec_catalog, db_path, q.intent,
            timeout_seconds=timeout_seconds, max_result_rows=max_result_rows,
        )
    if "value" in parts:
        return parts["value"]
    template = get_template(slot.slot_id)
    numerator = dict(parts.get("numerator", []))
    denominator = dict(parts.get("denominator", []))
    scale = template.scale if template is not None else 1
    return [
        (d, compute_ratio(numerator.get(d), denominator.get(d), scale))
        for d, _ in parts.get("numerator", [])
    ]


def generate_report_document(
    *,
    dataset_id: str,
    data_version: int,
    period_type: str,
    period_start: date,
    period_end: date,
    time_field_id: str,
    slot_ids: list[str],
    fields: list[dict],
    exec_catalog: ExecutionCatalog,
    db_path: Path,
    summary_service,
    timeout_seconds: int = 15,
    max_result_rows: int = 500,
    current_date: str | None = None,
    generated_at: str = "",
    dataset_name: str | None = None,
    report_id: str = "draft",
) -> "ReportDocument":
    """FR-068 报告生成主编排：槽位查询 → 环比 → 趋势 → 受限解读 → 组装。

    确定性程序负责查询/计算/组装；模型只做受限解读（失败降级模板文本）。
    返回 ReportDocument（不含落盘；落盘见 report_assembler.write_report_files）。
    """
    from datapilot.domain.reports.report_document import ReportDocument
    from datapilot.services.report_assembler import (
        build_chart_specs,
        build_csv,
        build_markdown,
        compute_report_hash,
    )

    started = time.perf_counter()
    warnings: list[str] = []

    slots_all = match_slots(fields)
    by_id = {s.slot_id: s for s in slots_all}
    for sid in slot_ids:
        s = by_id.get(sid)
        if s is None:
            raise ReportQueryError(f"未知指标槽位: {sid!r}", code="SLOT_UNKNOWN")
        if not s.matched:
            raise ReportQueryError(
                f"槽位「{s.name}」无对应字段，无法纳入报告", code="SLOT_NOT_MATCHED"
            )

    comp_start, comp_end = comparison_period(period_start, period_end)

    slot_records: list[dict] = []
    for sid in slot_ids:
        slot = by_id[sid]
        template = get_template(sid)
        record: dict = {
            "slot_id": sid,
            "name": slot.name,
            "kind": slot.kind,
            "status": "ok",
            "formula": _slot_formula(slot, fields),
            "current": None,
            "previous": None,
            "change": None,
            "queries": [],
            "error_type": None,
            # scale=100 的比值（转化率/退货率）才是百分比；客单价 scale=1 不带 %（BR-114）
            "scale": template.scale if template is not None else 1,
        }
        try:
            parts: dict[str, dict[str, float | None]] = {}
            for period_label, (ps, pe) in (
                ("current", (period_start, period_end)),
                ("comparison", (comp_start, comp_end)),
            ):
                for q in build_slot_queries(
                    slot, dataset_id, time_field_id, ps, pe, period=period_label
                ):
                    outcome = run_slot_query(
                        exec_catalog, db_path, q.intent,
                        timeout_seconds=timeout_seconds,
                        max_result_rows=max_result_rows,
                    )
                    parts.setdefault(period_label, {})[q.part] = outcome.value
                    record["queries"].append(
                        {
                            "period": period_label,
                            "part": q.part,
                            "sql": outcome.executed_sql,
                            "params": list(outcome.params),
                            "result_hash": outcome.result_hash,
                        }
                    )
            record["current"] = compute_slot_value(slot, parts.get("current", {}))
            record["previous"] = compute_slot_value(slot, parts.get("comparison", {}))
            record["change"] = change_pct(record["current"], record["previous"])
        except Exception as exc:  # noqa: BLE001 - 单槽位失败不牵连其他
            record["status"] = "query_failed"
            record["error_type"] = type(exc).__name__
            _LOGGER.warning(
                "report_slot_query_failed",
                extra={
                    "event": "report_slot_query_failed",
                    "report_id": report_id,
                    "slot_id": sid,
                    "error_type": type(exc).__name__,
                },
            )
        slot_records.append(record)

    # 趋势（首个槽位）
    trend_series: list[tuple[str | None, float | None]] = []
    try:
        trend_series = _collect_trend_series(
            by_id[slot_ids[0]],
            dataset_id=dataset_id,
            time_field_id=time_field_id,
            period_start=period_start,
            period_end=period_end,
            exec_catalog=exec_catalog,
            db_path=db_path,
            timeout_seconds=timeout_seconds,
            max_result_rows=max_result_rows,
        )
    except Exception as exc:  # noqa: BLE001
        warnings.append(f"趋势查询失败（{type(exc).__name__}），未生成趋势图")

    # 受限解读（失败降级模板文本，不影响报告状态）
    ok_records = [r for r in slot_records if r["status"] == "ok"]
    slot_results = [
        {
            "slot_id": r["slot_id"],
            "name": r["name"],
            "current": r["current"],
            "previous": r["previous"],
            "change": r["change"],
        }
        for r in ok_records
    ]
    summary, degrade_reason, prompt_meta = summary_service.generate_and_validate(
        report_id=report_id,
        slot_results=slot_results,
        period={
            "type": period_type,
            "start": period_start.isoformat(),
            "end": period_end.isoformat(),
        },
        current_date=current_date,
    )
    sections: list[dict] = []
    model_sections = {}
    if summary is not None:
        model_sections = {
            sec.slot_id: {
                "slot_id": sec.slot_id,
                "text": sec.text,
                "source": "model",
                "degrade_reason": None,
            }
            for sec in summary.sections
        }
    elif degrade_reason not in {"no_model", "partial_validation_failed"}:
        warnings.append(f"模型解读未采用（{degrade_reason}），已降级为模板文本")
    if degrade_reason == "partial_validation_failed":
        warnings.append("部分模型解读未通过数字溯源，未通过槽位已降级为模板文本")
    for r in slot_records:
        if r["slot_id"] in model_sections:
            sections.append(model_sections[r["slot_id"]])
        else:
            text, reason = _template_section(r)
            sections.append(
                {
                    "slot_id": r["slot_id"],
                    "text": text,
                    "source": "template",
                    # 部分槽位通过时，整体原因只用于本次缺失的模板段；
                    # 已通过的模型段在上方显式标记为 None。
                    "degrade_reason": reason or degrade_reason,
                }
            )

    # 图表（渲染失败降级）
    chart_specs, chart_warnings = build_chart_specs(slot_records, trend_series)
    warnings.extend(chart_warnings)
    from datapilot.infrastructure.charts.matplotlib_renderer import (
        ChartRenderError,
        MatplotlibRenderer,
    )

    renderer = MatplotlibRenderer()
    pngs: dict[str, bytes] = {}
    charts: list[dict] = []
    for name, spec in chart_specs:
        try:
            pngs[f"{name}.png"] = renderer.render_png(spec)
            charts.append({"name": name, "title": spec.title, "chart_type": spec.chart_type})
        except ChartRenderError as exc:
            warnings.append(f"图表渲染失败（{name}：{exc}），本期不含该图")
        except Exception as exc:  # noqa: BLE001
            warnings.append(f"图表渲染异常（{name}：{type(exc).__name__}），本期不含该图")

    # 状态判定
    if not ok_records:
        status = "FAILED"
        error_code = "SLOT_QUERY_FAILED"
        error_detail = "全部指标槽位查询失败"
    elif all(r["current"] is None for r in slot_records):
        status = "EMPTY"
        error_code = None
        error_detail = None
    else:
        status = "SUCCEEDED"
        error_code = None
        error_detail = None

    report_hash = compute_report_hash(slot_records)
    doc = ReportDocument(
        status=status,
        period_type=period_type,
        period_start=period_start.isoformat(),
        period_end=period_end.isoformat(),
        slots=slot_records,
        sections=sections,
        charts=charts,
        pngs=pngs,
        report_hash=report_hash,
        prompt_id=(prompt_meta or {}).get("prompt_id"),
        prompt_version=(prompt_meta or {}).get("prompt_version"),
        prompt_hash=(prompt_meta or {}).get("prompt_hash"),
        warnings=warnings,
        error_code=error_code,
        error_detail=error_detail,
    )
    doc.csv_text = build_csv(slot_records).decode("utf-8")
    doc.markdown = build_markdown(
        doc,
        generated_at=generated_at or datetime.now(timezone.utc).isoformat(),
        dataset_name=dataset_name or dataset_id,
        data_version=data_version,
    )
    _LOGGER.info(
        "report_generated",
        extra={
            "event": "report_generated",
            "report_id": report_id,
            "status": status,
            "duration_ms": int((time.perf_counter() - started) * 1000),
            "report_hash": report_hash,
        },
    )
    return doc


def _slot_formula(slot: ReportSlot, fields: list[dict]) -> str:
    """用用户可见字段名渲染指标公式（口径说明用）。

    MetricTemplate 无独立公式字段，公式由角色的聚合方式 + 字段名程序化拼出：
    simple = AGG(字段)；ratio = AGG(分子) ÷ AGG(分母)（scale=100 时 × 100%）。
    """
    template = get_template(slot.slot_id)
    if template is None:
        return "-"
    name_by_id = {f["id"]: f["source_name"] for f in fields}
    parts = []
    for role in template.roles:
        field_name = name_by_id.get(slot.field_mapping.get(role.role_id, ""), "?")
        parts.append(f"{role.default_aggregation.upper()}({field_name})")
    formula = parts[0] if len(parts) == 1 else " ÷ ".join(parts)
    if template.kind == "ratio" and template.scale == 100:
        formula += " × 100%"
    return formula
