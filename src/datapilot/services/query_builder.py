"""DP-006 QueryBuilder：AnalysisIntent → 单表参数化 QueryPlan。

确定性程序（不接模型原始输出、不接用户 SQL）。
- 所有标识符（表名、列名）来自 ExecutionCatalog（程序生成、格式已校验）。
- 所有业务值（过滤值、时间值）走绑定参数 `?`，不内联进 SQL。
- LIMIT 501 是程序常量，以字面量追加到 data_sql（不进入 data_params）。
- 生成两套 SQL：data_sql（LIMIT 501 截断探测）与 count_sql（同口径精确总数）。
"""
from __future__ import annotations

from collections import Counter
from typing import Any

from sqlalchemy import (
    MetaData,
    Table,
    Column,
    and_,
    bindparam,
    func,
    literal_column,
    select,
    text,
)

from datapilot.domain.query.query_plan import (
    ExecutionCatalog,
    ExecutionJoin,
    JOIN_NOT_SUPPORTED,
    OutputColumn,
    QueryBuildError,
    QueryPlan,
    QueryPolicyViolation,
)
from datapilot.domain.metrics.metric_definition import (
    MetricDefinitionV1,
    MetricDefinitionV2,
    parse_definition,
)
from datapilot.domain.schemas.analysis_intent import (
    AnalysisIntent,
    Filter,
    OrderBy,
)
from datapilot.infrastructure.analytics.sqlalchemy_compiler import (
    aggregate_expression,
    aggregate_expression_qualified,
    compile_statement,
    detail_columns_expression,
)

PROBE_LIMIT = 501

_UNIT_TO_SQLITE_MODIFIER: dict[str, str] = {
    "day": "day",
    "week": "day",      # SQLite date() 无 week，按 7 天折算
    "month": "month",
    "quarter": "month",  # 按 3 个月折算
    "year": "year",
}


def _build_table(catalog: ExecutionCatalog) -> Table:
    meta = MetaData()
    cols = [Column(f.internal_name) for f in catalog.fields]
    return Table(catalog.internal_table_name, meta, *cols)


def _trend_dimension(intent: AnalysisIntent):
    """返回唯一合法的趋势日期维度；普通意图返回 None。

    语义校验是第一道门，这里仍做防御性检查，避免绕过目录校验后
    把多维度/明细/Top-N 歧义编译成另一种查询。
    """
    grained = [dimension for dimension in intent.dimensions if dimension.grain]
    if not grained:
        return None
    if (
        len(grained) != 1
        or len(intent.dimensions) != 1
        or intent.measure.kind == "rows"
        or intent.comparison is not None
        or intent.order_by
        or intent.limit is not None
    ):
        raise QueryBuildError(
            "趋势仅支持一个日期周期维度和一个聚合指标，且不支持 order_by/limit"
        )
    return grained[0]


def _period_expression(column_sql: str, grain: str) -> str:
    """把已校验的内部日期列转换为稳定自然周期键。

    column_sql 只能由内部表/列标识符组成，绝不能包含模型提供的表达式。
    """
    date_sql = f"date({column_sql})"
    if grain == "month":
        return f"substr({date_sql}, 1, 7)"
    if grain == "quarter":
        year = f"substr({date_sql}, 1, 4)"
        month = f"CAST(substr({date_sql}, 6, 2) AS INTEGER)"
        return f"{year} || '-Q' || ((({month} - 1) / 3) + 1)"
    if grain == "week":
        # 先到/回到周日，再回退 6 天，结果恒为周一；周日不会被算进下一周。
        return f"date({date_sql}, 'weekday 0', '-6 days')"
    raise QueryBuildError(f"不支持的趋势粒度: {grain!r}")


def _valid_trend_date_condition(column) -> Any:
    """排除 NULL、不可解析日期和 SQLite 会归一化的不存在日历日期。

    例如 DATE('2026-02-30') 会变成 2026-03-02，与原始文本前 10 位不等。
    带时间的合法 ISO 值以归一化日期与前 10 位比较，不会被误伤。
    """
    normalized = func.date(column)
    return and_(
        normalized.is_not(None),
        normalized
        == func.substr(column, literal_column("1"), literal_column("10")),
    )


def _agg_alias(aggregation: str, field_id: str | None = None, metric_id: str | None = None) -> str:
    """生成聚合列 alias。metric 优先用 metric_id（用户视角），field measure 用 field_id。"""
    ref = metric_id or field_id
    if ref is None:
        raise QueryBuildError("聚合 alias 需要 field_id 或 metric_id")
    return f"{aggregation}_{ref}"


def _filter_condition_col(col, flt: Filter, index: int):
    """过滤条件（列对象版）：值一律走绑定参数。"""
    if flt.op == "eq":
        return col == bindparam(f"f{index}", value=flt.value)
    if flt.op == "ne":
        return col != bindparam(f"f{index}", value=flt.value)
    if flt.op == "gt":
        return col > bindparam(f"f{index}", value=flt.value)
    if flt.op == "gte":
        return col >= bindparam(f"f{index}", value=flt.value)
    if flt.op == "lt":
        return col < bindparam(f"f{index}", value=flt.value)
    if flt.op == "lte":
        return col <= bindparam(f"f{index}", value=flt.value)
    if flt.op == "in":
        values = list(flt.value)  # type: ignore[arg-type]
        if not values:
            # 空 IN：恒假，用 0=1
            return text("0 = 1")
        params = [bindparam(f"f{index}_{j}", value=v) for j, v in enumerate(values)]
        return col.in_(params)
    if flt.op == "between":
        values = list(flt.value)  # type: ignore[arg-type]
        return col.between(
            bindparam(f"f{index}_lo", value=values[0]),
            bindparam(f"f{index}_hi", value=values[1]),
        )
    raise QueryBuildError(f"不支持的过滤操作: {flt.op!r}")


def _filter_condition(table: Table, catalog: ExecutionCatalog, flt: Filter, index: int):
    field = catalog.field(flt.field_id)  # 未知 field_id → QueryBuildError
    return _filter_condition_col(table.c[field.internal_name], flt, index)


def _time_condition(catalog: ExecutionCatalog, intent: AnalysisIntent, table: Table):
    tr = intent.time_range
    if tr is None:
        return None
    field = catalog.field(tr.field_id)
    col = field.internal_name
    tbl = catalog.internal_table_name
    if tr.kind == "absolute":
        col_obj = table.c[col]
        return and_(
            col_obj >= bindparam("tr_start", value=tr.start),
            col_obj <= bindparam("tr_end", value=tr.end),
        )
    # relative：标量子查询取数据集该列最大日期，不引入 JOIN
    unit = _UNIT_TO_SQLITE_MODIFIER.get(tr.unit)
    if unit is None:
        raise QueryBuildError(f"不支持的时间单位: {tr.unit!r}")
    if tr.unit == "week":
        days = tr.value * 7
        modifier = f"-{days} day"
    elif tr.unit == "quarter":
        months = tr.value * 3
        modifier = f"-{months} month"
    else:
        modifier = f"-{tr.value} {unit}"
    cond = text(
        f'date("{col}") >= date('
        f'(SELECT MAX(date("{col}")) FROM "{tbl}"), '
        f":tr_mod)"
    ).bindparams(tr_mod=modifier)
    return cond


def _metric_definition(metric_def):
    """归一化 metric 定义来源（dict / MetricDefinition dataclass）为 v1/v2 定义对象。

    兼容旧契约：dict 直接带 field_id/aggregation（视为 v1）。
    """
    if isinstance(metric_def, dict):
        raw = metric_def.get("definition_json")
        if raw is None and "field_id" in metric_def and "numerator" not in metric_def:
            try:
                return MetricDefinitionV1(
                    field_id=metric_def["field_id"],
                    aggregation=metric_def["aggregation"],
                )
            except Exception as exc:  # noqa: BLE001 —— 非法定义统一受控拒绝
                raise QueryBuildError(f"指标定义非法: {exc}") from exc
        if raw is None:
            raw = metric_def
    else:
        raw = metric_def.definition_json
    try:
        return parse_definition(raw)
    except ValueError as exc:
        raise QueryBuildError(f"指标定义非法: {exc}") from exc


def _agg_data_type(aggregation: str, effective_type: str) -> str:
    return {
        "sum": "real",
        "avg": "real",
        "count": "integer",
        "count_distinct": "integer",
        "min": effective_type,
        "max": effective_type,
    }[aggregation]


def _select_columns(intent: AnalysisIntent, catalog: ExecutionCatalog) -> tuple[list[str], list[OutputColumn], str | None]:
    """返回 (select 片段列表, 输出列元数据, agg_alias)。维度列在前，聚合列在后。

    metric measure 展开：查 catalog.metrics[metric_id] →
    v1（单字段+单聚合）复用 field measure 编译路径，alias 用 metric_id（用户视角）；
    v2（比值，DP-034）编译「分子 ÷ NULLIF(分母, 0)」（BR-028 除零 → NULL），
    乘 scale 浮点常量防止 SQLite 整数除法截断，alias 用 ratio_{metric_id}。
    """
    fragments: list[str] = []
    outputs: list[OutputColumn] = []

    measure = intent.measure
    if measure.kind == "rows":
        # DEC-20261210-79 选项 A：rows 明细按 dimensions 裁剪结果显示列
        # （dimensions 非空=只选点名字段并保持顺序；空=全列，"空显示列=展示全部字段"）
        rows_fields = (
            [catalog.field(d.field_id) for d in intent.dimensions]
            if intent.dimensions
            else list(catalog.fields)
        )
        for f in rows_fields:
            fragments.append(f'"{f.internal_name}" AS "{f.field_id}"')
            outputs.append(
                OutputColumn(
                    name=f.field_id,
                    source_field_id=f.field_id,
                    aggregation=None,
                    data_type=f.effective_type,
                )
            )
        return fragments, outputs, None

    # field measure：直接用 field_id + aggregation
    if measure.kind == "field":
        field = catalog.field(measure.field_id)
        agg = measure.aggregation
        agg_expr = aggregate_expression(agg, field.internal_name, field.is_numeric)
        alias = f"{agg}_{measure.field_id}"  # alias 用 field_id
        source_field_id = measure.field_id
        out_aggregation = agg
        data_type = _agg_data_type(agg, field.effective_type)
    elif measure.kind == "metric":
        # metric measure：从 catalog.metrics 查定义
        mid = measure.metric_id
        metric_def = catalog.metrics.get(mid) if catalog.metrics else None
        if metric_def is None:
            raise QueryBuildError(
                f"未知 metric_id: {mid!r}（catalog 中不存在该指标）"
            )
        definition = _metric_definition(metric_def)
        if isinstance(definition, MetricDefinitionV2):
            num_field = catalog.field(definition.numerator.field_id)
            den_field = catalog.field(definition.denominator.field_id)
            num_expr = aggregate_expression(
                definition.numerator.aggregation,
                num_field.internal_name,
                num_field.is_numeric,
            )
            den_expr = aggregate_expression(
                definition.denominator.aggregation,
                den_field.internal_name,
                den_field.is_numeric,
            )
            agg_expr = (
                f"({num_expr} * {float(definition.scale)} / NULLIF({den_expr}, 0))"
            )
            alias = f"ratio_{mid}"  # alias 用 metric_id（用户视角）
            source_field_id = definition.numerator.field_id
            out_aggregation = "ratio"
            data_type = "real"
        else:
            agg = definition.aggregation
            source_field_id = definition.field_id
            field = catalog.field(source_field_id)
            agg_expr = aggregate_expression(agg, field.internal_name, field.is_numeric)
            alias = f"{agg}_{mid}"  # alias 用 metric_id（用户视角）
            out_aggregation = agg
            data_type = _agg_data_type(agg, field.effective_type)
    else:
        raise QueryBuildError(f"未知 measure kind: {measure.kind!r}")

    # 维度列在前；grain 维度输出自然周期键而非原始日期。
    for dim in intent.dimensions:
        df = catalog.field(dim.field_id)
        if dim.grain:
            if df.effective_type != "date":
                raise QueryBuildError("时间趋势只能使用 date 类型字段")
            period_sql = _period_expression(f'"{df.internal_name}"', dim.grain)
            fragments.append(f'{period_sql} AS "{df.field_id}"')
            dimension_data_type = "date" if dim.grain == "week" else "text"
            semantic = "time_period"
        else:
            fragments.append(f'"{df.internal_name}" AS "{df.field_id}"')
            dimension_data_type = df.effective_type
            semantic = None
        outputs.append(
            OutputColumn(
                name=df.field_id,
                source_field_id=df.field_id,
                aggregation=None,
                data_type=dimension_data_type,
                semantic=semantic,
                time_grain=dim.grain,
            )
        )

    fragments.append(f"{agg_expr} AS {alias}")
    outputs.append(
        OutputColumn(
            name=alias,
            source_field_id=source_field_id,
            aggregation=out_aggregation,
            data_type=data_type,
        )
    )
    return fragments, outputs, alias


def _group_by_clause(intent: AnalysisIntent, catalog: ExecutionCatalog, table: Table):
    # metric measure 也带维度分组，放宽判断条件
    if intent.measure.kind not in {"field", "metric"} or not intent.dimensions:
        return None
    trend = _trend_dimension(intent)
    if trend is not None:
        # SQLite 允许 GROUP BY 使用 SELECT 别名；策略层将其识别为输出别名。
        return [text(f'"{trend.field_id}"')]
    return [table.c[catalog.field(d.field_id).internal_name] for d in intent.dimensions]


def _order_by_clause(intent: AnalysisIntent, catalog: ExecutionCatalog, table: Table, agg_alias: str | None):
    clauses = []
    for ob in intent.order_by:
        direction = ob.direction  # asc / desc
        if ob.target == "measure":
            if agg_alias is None:
                continue
            # 聚合别名排序：用 text 片段直接写方向（TextClause 无 .desc()）
            clauses.append(text(f'"{agg_alias}" {direction.upper()}'))
        elif ob.target == "dimension":
            if ob.field_id is None:
                raise QueryBuildError("dimension 排序缺少 field_id")
            f = catalog.field(ob.field_id)
            col_expr = table.c[f.internal_name]
            clauses.append(col_expr.desc() if direction == "desc" else col_expr.asc())
        else:
            raise QueryBuildError(f"不支持的排序目标: {ob.target!r}")
    return clauses


def build_query(
    intent: AnalysisIntent,
    catalog: ExecutionCatalog,
    *,
    catalogs: tuple[ExecutionCatalog, ...] | list[ExecutionCatalog] = (),
    declared_joins: tuple[ExecutionJoin, ...] = (),
) -> QueryPlan:
    """编译意图为 QueryPlan。不执行查询。

    - 单数据集（dataset_refs 空且无 declared_joins）：原路径，零回归；
    - 联合查询（DP-055）：按 declared_joins 补列编译 JOIN，去重计数口径。
    """
    if declared_joins or intent.dataset_refs:
        return _build_join_query(intent, catalog, catalogs, declared_joins)
    table = _build_table(catalog)
    trend = _trend_dimension(intent)

    # 选择列、输出元数据和聚合 alias（field 或 metric measure 都带 alias）
    select_fragments, outputs, agg_alias = _select_columns(intent, catalog)

    # WHERE 条件：过滤 + 时间 + 趋势有效日期
    conds: list[Any] = []
    for i, flt in enumerate(intent.filters):
        conds.append(_filter_condition(table, catalog, flt, i))
    time_cond = _time_condition(catalog, intent, table)
    if time_cond is not None:
        conds.append(time_cond)
    if trend is not None:
        trend_field = catalog.field(trend.field_id)
        trend_col = table.c[trend_field.internal_name]
        conds.append(_valid_trend_date_condition(trend_col))
    where_clause = and_(*conds) if conds else None

    # data 语句（不带 limit，编译后追加字面 LIMIT 501）
    select_cols = text(", ".join(select_fragments))
    data_stmt = select(select_cols).select_from(table)
    if where_clause is not None:
        data_stmt = data_stmt.where(where_clause)
    group_by = _group_by_clause(intent, catalog, table)
    if group_by:
        data_stmt = data_stmt.group_by(*group_by)
    order_by = _order_by_clause(intent, catalog, table, agg_alias)
    if order_by:
        data_stmt = data_stmt.order_by(*order_by)
    elif trend is not None:
        data_stmt = data_stmt.order_by(text(f'"{trend.field_id}" ASC'))

    data_sql, data_params = compile_statement(data_stmt)
    # limit 语义：用户指定 limit 时用 limit+1 探测截断（多查 1 行判定是否有更多），
    # 未指定时用 PROBE_LIMIT（501）探测 500 行截断。
    if intent.limit is not None:
        effective_limit = min(intent.limit + 1, PROBE_LIMIT)
    else:
        effective_limit = PROBE_LIMIT
    data_sql = f"{data_sql} LIMIT {effective_limit}"

    # count 语句：同口径 WHERE，精确总数，无 LIMIT
    count_stmt = select(func.count()).select_from(table)
    if where_clause is not None:
        count_stmt = count_stmt.where(where_clause)
    count_sql, count_params = compile_statement(count_stmt)

    return QueryPlan(
        dataset_id=catalog.dataset_id,
        internal_table_name=catalog.internal_table_name,
        data_sql=data_sql,
        data_params=data_params,
        count_sql=count_sql,
        count_params=count_params,
        output_columns=tuple(outputs),
        probe_limit=effective_limit,
    )


# ---------- DP-055 联合查询（受控 JOIN）编译 ----------


def _build_join_query(
    intent: AnalysisIntent,
    primary: ExecutionCatalog,
    catalogs,
    declared_joins: tuple[ExecutionJoin, ...],
) -> QueryPlan:
    """联合查询编译：主表链补列 JOIN + 去重计数口径。

    - 补列方向：FROM 主表，按 declared_joins（BFS 顺序）逐表拼入；
      LEFT=保留已拼入行集全部行，INNER=仅保留匹配行；
    - 标识符全部来自执行目录 hash；过滤值走绑定参数；
    - count_sql 与 count 聚合按主表行去重（fan-out 防膨胀）。
    """
    if not declared_joins:
        raise QueryBuildError("跨数据集查询缺少已声明关联，拒绝降级猜 JOIN")
    trend = _trend_dimension(intent)

    by_table: dict[str, ExecutionCatalog] = {primary.internal_table_name: primary}
    for c in catalogs:
        by_table.setdefault(c.internal_table_name, c)

    # 1) 放置主表 + 按链拼入新表（每条关联恰好引入一个新数据集）
    order: list[tuple[ExecutionCatalog, Any]] = []  # (catalog, table)
    tables: dict[str, Any] = {}

    def _place(cat: ExecutionCatalog):
        t = _build_table(cat)
        tables[cat.internal_table_name] = t
        order.append((cat, t))
        return t

    primary_table = _place(primary)
    placed: set[str] = {primary.internal_table_name}
    join_clauses: list[tuple[Any, Any, bool]] = []

    for j in declared_joins:
        jt = j.join_type.upper()
        if jt not in {"LEFT", "INNER"}:
            raise QueryBuildError(f"不支持的 JOIN 类型: {j.join_type!r}")
        left_in = j.left_table in placed
        right_in = j.right_table in placed
        if left_in == right_in:
            # 断裂（都没拼入）或成环（都已拼入）；resolver 已挡，这里防御
            raise QueryPolicyViolation(
                f"关联 {j.relation_id!r} 未构成主表补列链",
                code="JOIN_NOT_DECLARED",
            )
        if left_in:
            tree_table, tree_col = tables[j.left_table], j.left_column
            new_cat = by_table.get(j.right_table)
            new_col = j.right_column
        else:
            tree_table, tree_col = tables[j.right_table], j.right_column
            new_cat = by_table.get(j.left_table)
            new_col = j.left_column
        if new_cat is None:
            raise QueryBuildError("关联端点缺少执行目录")
        new_table = _place(new_cat)
        onclause = tree_table.c[tree_col] == new_table.c[new_col]
        join_clauses.append((new_table, onclause, jt == "LEFT"))
        placed.add(new_cat.internal_table_name)

    # 2) dataset_refs 与关联链一致性（不多不少；v9 契约：refs 可含主数据集本身，
    #    归一化为"除去主数据集后的关联数据集"再比对）
    joined_ds = {cat.dataset_id for cat, _ in order} - {primary.dataset_id}
    if joined_ds != set(intent.dataset_refs) - {primary.dataset_id}:
        raise QueryBuildError("dataset_refs 与关联链不一致")

    # 3) 字段解析：参与数据集中唯一命中（0→未知，>1→归属歧义）
    def _resolve(field_id: str):
        matches = [
            (cat, f, t.c[f.internal_name])
            for cat, t in order
            for f in cat.fields
            if f.field_id == field_id
        ]
        if not matches:
            raise QueryBuildError(f"未知 field_id: {field_id!r}")
        if len(matches) > 1:
            raise QueryBuildError(
                f"字段归属歧义: {field_id!r} 存在于多个参与数据集"
            )
        return matches[0]

    # 4) 选择列（维度在前、聚合在后；rows 明细跨表补列）
    measure = intent.measure
    fragments: list[str] = []
    outputs: list[OutputColumn] = []
    agg_alias: str | None = None

    if measure.kind == "rows":
        counts = Counter(f.field_id for cat, _ in order for f in cat.fields)
        # DEC-20261210-79 选项 A：rows 明细按 dimensions 裁剪（同单表口径）
        if intent.dimensions:
            rows_picks = [_resolve(d.field_id)[:2] for d in intent.dimensions]
        else:
            rows_picks = [(cat, f) for cat, _t in order for f in cat.fields]
        for cat, f in rows_picks:
            alias = (
                f.field_id
                if counts[f.field_id] == 1
                else f"{cat.dataset_id}.{f.field_id}"
            )
            fragments.append(
                f'"{cat.internal_table_name}"."{f.internal_name}" AS "{alias}"'
            )
            outputs.append(
                OutputColumn(
                    name=alias,
                    source_field_id=f.field_id,
                    aggregation=None,
                    data_type=f.effective_type,
                )
            )
    else:
        # 聚合列构造（count 走主表去重口径，fan-out 防膨胀）
        if measure.kind == "field":
            cat, f, _ = _resolve(measure.field_id)
            agg = measure.aggregation
            agg_alias = f"{agg}_{measure.field_id}"
            source_field_id = measure.field_id
            out_aggregation = agg
            data_type = _agg_data_type(agg, f.effective_type)
        elif measure.kind == "metric":
            metric_def = primary.metrics.get(measure.metric_id) if primary.metrics else None
            if metric_def is None:
                raise QueryBuildError(
                    f"未知 metric_id: {measure.metric_id!r}（catalog 中不存在该指标）"
                )
            definition = _metric_definition(metric_def)
            source_field_id = getattr(definition, "field_id", None)
            if isinstance(definition, MetricDefinitionV2):
                num_cat, num_f, _ = _resolve(definition.numerator.field_id)
                den_cat, den_f, _ = _resolve(definition.denominator.field_id)
                num_expr = aggregate_expression_qualified(
                    definition.numerator.aggregation,
                    num_cat.internal_table_name,
                    num_f.internal_name,
                    num_f.is_numeric,
                )
                den_expr = aggregate_expression_qualified(
                    definition.denominator.aggregation,
                    den_cat.internal_table_name,
                    den_f.internal_name,
                    den_f.is_numeric,
                )
                agg_expr = (
                    f"({num_expr} * {float(definition.scale)} / NULLIF({den_expr}, 0))"
                )
                agg_alias = f"ratio_{measure.metric_id}"
                source_field_id = definition.numerator.field_id
                out_aggregation = "ratio"
                data_type = "real"
            else:
                agg = definition.aggregation
                source_field_id = definition.field_id
                cat, f, _ = _resolve(source_field_id)
                agg_alias = f"{agg}_{measure.metric_id}"
                out_aggregation = agg
                data_type = _agg_data_type(agg, f.effective_type)
        else:
            raise QueryBuildError(f"未知 measure kind: {measure.kind!r}")

        if trend is not None:
            # JOIN 会复制主表行。SUM/AVG 与比值会随复制次数放大；
            # count/count_distinct/min/max 对重复行不敏感（count 另有 rowid 去重）。
            if (
                measure.kind == "metric"
                and isinstance(definition, MetricDefinitionV2)
            ) or agg in {"sum", "avg"}:
                raise QueryPolicyViolation(
                    "JOIN 趋势暂不支持 SUM/AVG/比值指标，避免一对多关联放大；"
                    "请使用单表查询或 count/count_distinct/min/max",
                    code=JOIN_NOT_SUPPORTED,
                )

        if measure.kind == "field" or (
            measure.kind == "metric" and not isinstance(definition, MetricDefinitionV2)
        ):
            if agg == "count":
                agg_expr = (
                    f'COUNT(DISTINCT CASE WHEN "{cat.internal_table_name}"."{f.internal_name}'
                    f'" IS NOT NULL THEN "{primary.internal_table_name}".rowid END)'
                )
            else:
                agg_expr = aggregate_expression_qualified(
                    agg, cat.internal_table_name, f.internal_name, f.is_numeric
                )

        for dim in intent.dimensions:
            d_cat, d_f, _ = _resolve(dim.field_id)
            column_sql = f'"{d_cat.internal_table_name}"."{d_f.internal_name}"'
            if dim.grain:
                if d_f.effective_type != "date":
                    raise QueryBuildError("时间趋势只能使用 date 类型字段")
                fragments.append(
                    f'{_period_expression(column_sql, dim.grain)} AS "{d_f.field_id}"'
                )
                dimension_data_type = "date" if dim.grain == "week" else "text"
                semantic = "time_period"
            else:
                fragments.append(f'{column_sql} AS "{d_f.field_id}"')
                dimension_data_type = d_f.effective_type
                semantic = None
            outputs.append(
                OutputColumn(
                    name=d_f.field_id,
                    source_field_id=d_f.field_id,
                    aggregation=None,
                    data_type=dimension_data_type,
                    semantic=semantic,
                    time_grain=dim.grain,
                )
            )
        fragments.append(f"{agg_expr} AS {agg_alias}")
        outputs.append(
            OutputColumn(
                name=agg_alias,
                source_field_id=source_field_id,
                aggregation=out_aggregation,
                data_type=data_type,
            )
        )

    # 5) FROM + JOIN（补列方向：主表链 LEFT/INNER JOIN 新表）
    from_clause: Any = primary_table
    for new_table, onclause, isouter in join_clauses:
        from_clause = from_clause.join(new_table, onclause, isouter=isouter)

    # 6) WHERE：过滤（绑定参数）+ 时间
    conds: list[Any] = []
    for i, flt in enumerate(intent.filters):
        _cat, _f, col = _resolve(flt.field_id)
        conds.append(_filter_condition_col(col, flt, i))
    if intent.time_range is not None:
        t_cat, t_f, _ = _resolve(intent.time_range.field_id)
        time_cond = _time_condition_multi(t_cat, t_f, intent.time_range)
        if time_cond is not None:
            conds.append(time_cond)
    if trend is not None:
        t_cat, t_f, trend_col = _resolve(trend.field_id)
        conds.append(_valid_trend_date_condition(trend_col))
    where_clause = and_(*conds) if conds else None

    data_stmt = select(text(", ".join(fragments))).select_from(from_clause)
    if where_clause is not None:
        data_stmt = data_stmt.where(where_clause)
    if measure.kind in {"field", "metric"} and intent.dimensions:
        if trend is not None:
            data_stmt = data_stmt.group_by(text(f'"{trend.field_id}"'))
        else:
            data_stmt = data_stmt.group_by(
                *[
                    _resolve(d.field_id)[2]
                    for d in intent.dimensions
                ]
            )
    # ORDER BY
    order_clauses: list[Any] = []
    for ob in intent.order_by:
        if ob.target == "measure":
            if agg_alias is None:
                continue
            order_clauses.append(text(f'"{agg_alias}" {ob.direction.upper()}'))
        elif ob.target == "dimension":
            if ob.field_id is None:
                raise QueryBuildError("dimension 排序缺少 field_id")
            col = _resolve(ob.field_id)[2]
            order_clauses.append(
                col.desc() if ob.direction == "desc" else col.asc()
            )
        else:
            raise QueryBuildError(f"不支持的排序目标: {ob.target!r}")
    if order_clauses:
        data_stmt = data_stmt.order_by(*order_clauses)
    elif trend is not None:
        data_stmt = data_stmt.order_by(text(f'"{trend.field_id}" ASC'))

    data_sql, data_params = compile_statement(data_stmt)
    if intent.limit is not None:
        effective_limit = min(intent.limit + 1, PROBE_LIMIT)
    else:
        effective_limit = PROBE_LIMIT
    data_sql = f"{data_sql} LIMIT {effective_limit}"

    # 7) count 双 SQL：主表行去重（fan-out 防膨胀）
    count_expr = text(
        f'COUNT(DISTINCT "{primary.internal_table_name}".rowid)'
    )
    count_stmt = select(count_expr).select_from(from_clause)
    if where_clause is not None:
        count_stmt = count_stmt.where(where_clause)
    count_sql, count_params = compile_statement(count_stmt)

    return QueryPlan(
        dataset_id=primary.dataset_id,
        internal_table_name=primary.internal_table_name,
        data_sql=data_sql,
        data_params=data_params,
        count_sql=count_sql,
        count_params=count_params,
        output_columns=tuple(outputs),
        probe_limit=effective_limit,
        joins=declared_joins,
        join_tables=tuple(cat.internal_table_name for cat, _t in order[1:]),
    )


def _time_condition_multi(
    catalog: ExecutionCatalog, field, tr
):
    """联合查询的时间条件：列带表限定，相对时间标量子查询同口径。"""
    col_q = f'"{catalog.internal_table_name}"."{field.internal_name}"'
    tbl = catalog.internal_table_name
    if tr.kind == "absolute":
        return text(f"{col_q} >= :tr_start AND {col_q} <= :tr_end").bindparams(
            tr_start=tr.start, tr_end=tr.end
        )
    unit = _UNIT_TO_SQLITE_MODIFIER.get(tr.unit)
    if unit is None:
        raise QueryBuildError(f"不支持的时间单位: {tr.unit!r}")
    if tr.unit == "week":
        days = tr.value * 7
        modifier = f"-{days} day"
    elif tr.unit == "quarter":
        months = tr.value * 3
        modifier = f"-{months} month"
    else:
        modifier = f"-{tr.value} {unit}"
    return text(
        f"date({col_q}) >= date("
        f'(SELECT MAX(date({col_q})) FROM "{tbl}"), '
        f":tr_mod)"
    ).bindparams(tr_mod=modifier)
