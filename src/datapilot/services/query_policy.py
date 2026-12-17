"""DP-006 QueryPolicy：最终 SQL 的独立 AST 白名单安全校验。

这是独立于 QueryBuilder 的第二道关：即使 QueryBuilder 有 bug 或被绕过，
最终 SQL 也必须通过本校验才能执行（DP-007 再叠加只读连接 + authorizer）。

用 SQLGlot 把 SQL 解析成 AST（抽象语法树）做结构校验，而非关键词匹配。
校验项：单语句 / 仅 SELECT / 表白名单 / 列白名单 / 函数白名单 /
JOIN 白名单（DP-055：仅声明关联上的等值 INNER/LEFT，方向可交换）。
"""
from __future__ import annotations

import sqlglot
from sqlglot import exp

from datapilot.domain.query.query_plan import (
    JOIN_NOT_DECLARED,
    JOIN_NOT_SUPPORTED,
    ExecutionCatalog,
    ExecutionJoin,
    QueryPlan,
    QueryPolicyViolation,
)

# 允许的函数白名单（小写）。数值守卫用 trim/date，聚合用 sum/count/avg/min/max，
# 类型转换用 cast。SQLGlot 会把 CASE/AND/OR/NOT/IF 等语言构造也规范化为 Func，
# 它们是控制流/运算符而非可注入的危险函数，一并列入白名单；真正的命名函数
# （load_extension / readfile / writefile 等）一律拒绝。
# nullif：DP-034 比值指标除零保护（NULLIF(分母, 0)），与 ifnull/coalesce 同族的安全标量函数。
_ALLOWED_FUNCTIONS = frozenset(
    {
        "sum", "count", "avg", "min", "max",
        "cast", "case", "if", "date", "trim",
        "coalesce", "ifnull", "nullif", "abs", "round",
        "and", "or", "not",
    }
)


def _raise(reason: str, code: str = "POLICY_VIOLATION") -> None:
    raise QueryPolicyViolation(reason, code=code)


def _participating(
    catalog: ExecutionCatalog, catalogs
) -> dict[str, ExecutionCatalog]:
    """参与查询的执行目录：内部表名（小写）→ 目录。主目录恒在。"""
    out = {catalog.internal_table_name.lower(): catalog}
    for c in catalogs or ():
        out.setdefault(c.internal_table_name.lower(), c)
    return out


def _alias_map(node: exp.Expression) -> dict[str, str]:
    """别名 → 实表名（小写）；无别名的表也可按原名查回。"""
    out: dict[str, str] = {}
    for t in node.find_all(exp.Table):
        name = (t.name or "").lower()
        if t.alias:
            out[t.alias.lower()] = name
        out.setdefault(name, name)
    return out


def _resolve_table(col: exp.Column, aliases: dict[str, str]) -> str:
    raw = (col.table or "").lower()
    if not raw:
        return ""
    return aliases.get(raw, raw)


def _policy_column_key(
    col: exp.Column,
    aliases: dict[str, str],
    allowed_by_table: dict[str, set[str]],
) -> tuple[str, str]:
    """将列解析为 (内部表, 内部列)，并按所属表校验白名单。"""
    if _has_ast_value(col.args.get("db")) or _has_ast_value(col.args.get("catalog")):
        _raise("相对时间 DATE 的列不允许数据库或 catalog 限定符")
    table = _resolve_table(col, aliases)
    if not table:
        # 单表 SQL 允许省略限定词；JOIN 中必须明确指定锚点/外表归属，避免歧义。
        if len(allowed_by_table) != 1:
            _raise("相对时间 DATE 的列必须显式限定所属表")
        table = next(iter(allowed_by_table))
    name = (col.name or "").lower()
    if table not in allowed_by_table or name not in allowed_by_table[table]:
        _raise(f"列 {col.name!r} 不属于表 {table!r}")
    return table, name


def _has_ast_value(value) -> bool:
    if value is None or value is False:
        return False
    if isinstance(value, (list, tuple, dict)) and not value:
        return False
    return True


def _date_arguments(func: exp.Func) -> tuple[list[exp.Expression], bool]:
    """返回 DATE 的实际参数及是否为普通单参数 exp.Date。

    SQLGlot 对单参数 DATE(column) 使用 Date.this；对两参数 DATE 通常使用
    Anonymous.expressions；而 DATE(DISTINCT c, ?) 等可能折叠为
    Date.this=Distinct(expressions=[...])。后者绝不能伪装成普通单参数。
    """
    if isinstance(func, exp.Anonymous):
        if set(func.args) - {"this", "expressions"}:
            return [], False
        return list(func.args.get("expressions") or []), False
    if isinstance(func, exp.Date):
        extra_args = set(func.args) - {"this", "expressions"}
        this = func.this
        if extra_args or _has_ast_value(func.args.get("expressions")):
            return [], False
        if isinstance(this, exp.Distinct):
            _raise("DATE 不允许 DISTINCT 或多参数折叠结构")
        return ([this] if this is not None else []), True
    return [], False


def _validate_relative_date_function(
    func: exp.Func,
    arguments: list[exp.Expression],
    *,
    aliases: dict[str, str],
    allowed_by_table: dict[str, set[str]],
) -> None:
    """校验非普通单参数 DATE 仅为 QueryBuilder 两参数锚点形态。

    不接受任意 Anonymous，也不接受 DISTINCT、内联修饰符、额外参数、
    复杂子查询或不同列。绑定值仍由 SQLite 参数绑定处理。
    """
    if len(arguments) != 2:
        _raise("DATE 相对时间函数必须恰好有两个参数")
    anchor_subquery, modifier = arguments
    if not isinstance(modifier, exp.Placeholder):
        _raise("DATE 相对时间修饰符必须使用绑定占位符")
    if not isinstance(anchor_subquery, exp.Subquery):
        _raise("DATE 第一个参数必须是最大日期标量子查询")
    # SQLGlot 会为 alias/pivots/sample 保留显式 None 空槽；只拒绝实际结构。
    extra_subquery_args = {
        key for key, value in anchor_subquery.args.items()
        if key != "this" and _has_ast_value(value)
    }
    if extra_subquery_args:
        _raise("DATE 锚点子查询不允许别名、PIVOT、采样或其他附加结构")

    select = anchor_subquery.this
    if not isinstance(select, exp.Select):
        _raise("DATE 锚点必须是单个 SELECT")
    from_key = "from_" if select.args.get("from_") is not None else "from"
    present = {key for key, value in select.args.items() if _has_ast_value(value)}
    if present - {"expressions", from_key} or from_key not in present:
        _raise("DATE 锚点子查询不允许 WHERE/GROUP/JOIN/LIMIT 等附加子句")

    projections = select.expressions
    if len(projections) != 1:
        _raise("DATE 锚点只能有一个 MAX 投影")
    maximum = projections[0]
    if (
        not isinstance(maximum, exp.Max)
        or maximum.expressions
        or set(maximum.args) - {"this", "expressions"}
    ):
        _raise("DATE 锚点必须是单个 MAX(date(column))")
    anchor_date = maximum.this
    if (
        not isinstance(anchor_date, exp.Date)
        or anchor_date.expressions
        or set(anchor_date.args) - {"this", "expressions"}
    ):
        _raise("DATE 锚点 MAX 内必须是单参数 DATE(column)")
    anchor_column = anchor_date.this
    if not isinstance(anchor_column, exp.Column):
        _raise("DATE 锚点 MAX 内必须是白名单列")

    from_clause = select.args.get(from_key)
    if from_clause is None or set(from_clause.args) - {"this"}:
        _raise("DATE 锚点 FROM 不允许附加结构")
    source = from_clause.this
    if not isinstance(source, exp.Table) or set(source.args) - {"this"}:
        _raise("DATE 锚点必须直接引用无别名、库名、PIVOT 等附加结构的白名单内部表")
    source_name = (source.name or "").lower()
    if source_name not in allowed_by_table:
        _raise(f"DATE 锚点引用未声明表: {source.name!r}")
    if anchor_column.table and (anchor_column.table or "").lower() != source_name:
        _raise("DATE 锚点列必须属于子查询自身的 FROM 表，不允许相关外层列")

    parent = func.parent
    if not (
        isinstance(parent, exp.GTE)
        and parent.expression is func
        and isinstance(parent.this, exp.Date)
        and not parent.this.expressions
        and isinstance(parent.this.this, exp.Column)
    ):
        _raise("DATE 锚点只能用于 date(time_column) >= date(MAX(...), placeholder)")

    outer_key = _policy_column_key(parent.this.this, aliases, allowed_by_table)
    anchor_key = _policy_column_key(anchor_column, aliases, allowed_by_table)
    if outer_key != anchor_key or outer_key[0] != source_name:
        _raise("DATE 锚点必须与外层时间列属于同一张表的同一列")


def _literal_number(value: exp.Expression, expected: int) -> bool:
    return (
        isinstance(value, exp.Literal)
        and not value.is_string
        and value.this == str(expected)
    )


def _trend_date_column(expression: exp.Expression) -> exp.Column | None:
    """只接受 DATE(白名单列) 的简单结构；列归属由后续统一校验。"""
    if (
        isinstance(expression, exp.Date)
        and not expression.expressions
        and set(expression.args) <= {"this", "expressions"}
        and isinstance(expression.this, exp.Column)
    ):
        return expression.this
    return None


def _is_week_start_date(func: exp.Func) -> bool:
    """DATE(date(col), 'weekday 0', '-6 days')：固定周一偏移。"""
    if not isinstance(func, exp.Anonymous) or (func.name or "").lower() != "date":
        return False
    if set(func.args) - {"this", "expressions"}:
        return False
    arguments = list(func.args.get("expressions") or [])
    if len(arguments) != 3 or _trend_date_column(arguments[0]) is None:
        return False
    weekday, back_six = arguments[1:]
    return (
        isinstance(weekday, exp.Literal)
        and weekday.is_string
        and weekday.this == "weekday 0"
        and isinstance(back_six, exp.Literal)
        and back_six.is_string
        and back_six.this == "-6 days"
    )


def _is_fixed_trend_substring(func: exp.Func) -> bool:
    """仅允许周期键所需的三个 SUBSTR(DATE(col), start, length) 常量组合。"""
    if not isinstance(func, exp.Substring):
        return False
    if set(func.args) - {"this", "start", "length"}:
        return False
    if _trend_date_column(func.this) is None:
        return False
    start = func.args.get("start")
    length = func.args.get("length")
    return any(
        _literal_number(start, start_value)
        and _literal_number(length, length_value)
        for start_value, length_value in ((1, 7), (1, 4), (6, 2))
    )


def _where_and_chain(expression: exp.Expression | None) -> list[exp.Expression]:
    """展开 WHERE 顶层 AND；其他结构返回空，避免接受嵌套位置不明的守卫。"""
    current = expression
    while isinstance(current, exp.Paren):
        current = current.this
    if isinstance(current, exp.And):
        return _where_and_chain(current.this) + _where_and_chain(current.expression)
    return [current] if current is not None else []


def _same_policy_column(
    left: exp.Column,
    right: exp.Column,
    *,
    aliases: dict[str, str],
    allowed_by_table: dict[str, set[str]],
) -> tuple[str, str]:
    left_key = _policy_column_key(left, aliases, allowed_by_table)
    right_key = _policy_column_key(right, aliases, allowed_by_table)
    if left_key != right_key:
        _raise("严格日期守卫两侧必须是同一表同一列")
    return left_key


def _is_date_not_null(expression: exp.Expression) -> exp.Column | None:
    # SQLAlchemy 的 IS NOT NULL 经 SQLGlot 解析为 NOT (x IS NULL)。
    # 必须显式要求 NOT；单独的 DATE(col) IS NULL 不能冒充非空条件。
    if not isinstance(expression, exp.Not):
        return None
    expression = expression.this
    while isinstance(expression, exp.Paren):
        expression = expression.this
    if not isinstance(expression, exp.Is):
        return None
    if not isinstance(expression.expression, exp.Null):
        return None
    date_func = expression.this
    if not isinstance(date_func, exp.Date) or date_func.expressions:
        return None
    column = date_func.this
    return column if isinstance(column, exp.Column) else None


def _validate_strict_date_substring(
    func: exp.Substring,
    *,
    node: exp.Select,
    aliases: dict[str, str],
    allowed_by_table: dict[str, set[str]],
) -> exp.Column:
    """仅允许 WHERE 中与 DATE(col) 等值的 SUBSTR(col,1,10) 严格日历守卫。"""
    comparison = func.parent
    if not isinstance(comparison, exp.EQ) or comparison.expression is not func:
        _raise("原始日期前 10 位截取只能用于 DATE(col) = SUBSTR(col,1,10)")
    date_func = comparison.this
    if not isinstance(date_func, exp.Date) or date_func.expressions:
        _raise("严格日期守卫左侧必须是单参数 DATE(col)")
    raw_column = func.this
    date_column = date_func.this
    if not isinstance(raw_column, exp.Column) or not isinstance(date_column, exp.Column):
        _raise("严格日期守卫只能直接比较白名单列")
    _same_policy_column(
        date_column, raw_column, aliases=aliases, allowed_by_table=allowed_by_table
    )
    if set(func.args) != {"this", "start", "length"} or not (
        _literal_number(func.args.get("start"), 1)
        and _literal_number(func.args.get("length"), 10)
    ):
        _raise("严格日期守卫只允许三参数 SUBSTR(col,1,10)")

    where = node.args.get("where")
    where_expressions = _where_and_chain(where.this if where else None)
    if not any(item is comparison for item in where_expressions):
        _raise("严格日期守卫必须位于 WHERE 顶层 AND 条件")
    not_null_columns = [_is_date_not_null(item) for item in where_expressions]
    if not any(
        column is not None
        and _same_policy_column(
            column, date_column, aliases=aliases, allowed_by_table=allowed_by_table
        )
        for column in not_null_columns
    ):
        _raise("严格日期守卫必须同时包含 DATE(col) IS NOT NULL")
    return date_column


def _validate_trend_date_type(column: exp.Column, participating) -> None:
    """固定周期函数的首参必须是执行目录中的 date 列，而不仅是任意白名单列。"""
    table = (column.table or "").strip('"').lower()
    name = (column.name or "").strip('"').lower()
    matches = []
    for table_name, catalog in participating.items():
        if table and table != table_name.lower():
            continue
        for field in catalog.fields:
            if field.internal_name.lower() == name:
                matches.append(field)
    if len(matches) != 1 or matches[0].effective_type != "date":
        _raise("时间趋势表达式只能作用于唯一归属的 date 字段")


def _validate_function_whitelist(
    node: exp.Select,
    *,
    participating: dict[str, ExecutionCatalog],
    aliases: dict[str, str],
) -> None:
    allowed_by_table = {
        name: {field.internal_name.lower() for field in catalog.fields}
        for name, catalog in participating.items()
    }

    def _validate_fixed_trend(column: exp.Column | None) -> None:
        if column is not None:
            _validate_trend_date_type(column, participating)

    def _validate_strict_guard(func: exp.Func) -> None:
        if isinstance(func, exp.Substring):
            column = _validate_strict_date_substring(
                func,
                node=node,
                aliases=aliases,
                allowed_by_table=allowed_by_table,
            )
            _validate_fixed_trend(column)
            return
        comparison = func.parent
        substring = comparison.expression if isinstance(comparison, exp.EQ) else None
        if not isinstance(substring, exp.Substring):
            _raise("严格日期守卫的 DATE 必须与 SUBSTR(col,1,10) 等值比较")
        column = _validate_strict_date_substring(
            substring,
            node=node,
            aliases=aliases,
            allowed_by_table=allowed_by_table,
        )
        _validate_fixed_trend(column)

    for func in node.find_all(exp.Func):
        fn = func.sql_name().lower()
        is_date = fn == "date" or (
            isinstance(func, exp.Anonymous) and (func.name or "").lower() == "date"
        )
        if is_date and _is_week_start_date(func):
            _validate_fixed_trend(_trend_date_column(func.expressions[0]))
            continue
        if fn == "substring":
            if _is_fixed_trend_substring(func):
                _validate_fixed_trend(_trend_date_column(func.this))
                continue
            if (
                isinstance(func.this, exp.Column)
                and _literal_number(func.args.get("start"), 1)
                and _literal_number(func.args.get("length"), 10)
            ):
                _validate_strict_guard(func)
                continue
        if is_date and isinstance(func, exp.Date) and isinstance(func.this, exp.Column):
            comparison = func.parent
            if isinstance(comparison, exp.EQ) and comparison.this is func:
                _validate_strict_guard(func)
                continue
        if is_date:
            arguments, ordinary_single_arg = _date_arguments(func)
            if ordinary_single_arg and len(arguments) == 1:
                continue
            _validate_relative_date_function(
                func,
                arguments,
                aliases=aliases,
                allowed_by_table=allowed_by_table,
            )
            continue
        if fn in _ALLOWED_FUNCTIONS:
            continue
        _raise(f"非法函数: {fn!r}")


def _join_normalized_kind(join: exp.Join) -> str:
    """JOIN 类型归一：side(LEFT/RIGHT/FULL) + kind(INNER/OUTER/CROSS)。

    只接受等价于 INNER 或 LEFT 的形态（LEFT OUTER ≡ LEFT），其余超能力拒绝。
    """
    side = (join.args.get("side") or "").upper()
    kind = (join.args.get("kind") or "").upper()
    if kind == "CROSS" or side in {"RIGHT", "FULL"}:
        _raise(f"不支持的 JOIN 类型: {side or kind}", JOIN_NOT_SUPPORTED)
    if side not in {"", "LEFT"} or kind not in {"", "INNER", "OUTER"}:
        _raise(f"不支持的 JOIN 类型: {side or kind}", JOIN_NOT_SUPPORTED)
    return "LEFT" if side == "LEFT" else "INNER"


def _validate_multi_join(
    node: exp.Select,
    catalog: ExecutionCatalog,
    catalogs,
    declared_joins: tuple[ExecutionJoin, ...],
) -> None:
    """DP-055 JOIN 白名单 5 规则（架构 §17.4）。"""
    joins = list(node.find_all(exp.Join))

    # 子查询内 JOIN / FROM 派生表：超能力
    for j in joins:
        anc = j.parent
        while anc is not None:
            if isinstance(anc, exp.Subquery):
                _raise("JOIN 不允许出现在子查询内", JOIN_NOT_SUPPORTED)
            anc = anc.parent
    from_clause = node.args.get("from")
    if from_clause is not None and isinstance(from_clause.this, exp.Subquery):
        _raise("FROM 不允许派生表（子查询）", JOIN_NOT_SUPPORTED)

    # 规则 4：数量 = 声明数（每条恰好引入一表），且 ≤ 2
    if len(joins) > 2:
        _raise("JOIN 数量超过 2（最多 3 表）", JOIN_NOT_SUPPORTED)
    if len(joins) != len(declared_joins):
        _raise("JOIN 数量与声明不一致", JOIN_NOT_SUPPORTED)

    # 规则 5：表白名单
    participating = _participating(catalog, catalogs)
    table_names = {(t.name or "").lower() for t in node.find_all(exp.Table)}
    for name in table_names:
        if name not in participating:
            _raise(f"未声明的表: {name!r}", JOIN_NOT_DECLARED)
    if len(table_names) != len(declared_joins) + 1:
        _raise("存在孤立表/笛卡尔积", JOIN_NOT_SUPPORTED)

    aliases = _alias_map(node)

    # 规则 1～3：每个 JOIN 的类型与 ON 等价比对（方向可交换、别名归一）
    remaining = list(declared_joins)
    for j in joins:
        sql_kind = _join_normalized_kind(j)
        on = j.args.get("on")
        if on is None or not isinstance(on, exp.EQ):
            _raise("JOIN ON 必须是单个等值谓词", JOIN_NOT_SUPPORTED)
        left, right = on.this, on.expression
        if not (isinstance(left, exp.Column) and isinstance(right, exp.Column)):
            _raise("JOIN ON 两侧必须是列引用", JOIN_NOT_SUPPORTED)
        pair = frozenset({
            (_resolve_table(left, aliases), left.name.lower()),
            (_resolve_table(right, aliases), right.name.lower()),
        })
        match = next((d for d in remaining if d.pair_key() == pair), None)
        if match is None:
            _raise("JOIN 条件未匹配任何已声明关联", JOIN_NOT_DECLARED)
        if sql_kind != match.join_type.upper():
            _raise("JOIN 类型与声明不一致", JOIN_NOT_DECLARED)
        remaining.remove(match)

    # 列白名单（按表归属；rowid 仅限主表去重计数用）
    primary_table = catalog.internal_table_name.lower()
    allowed_by_table = {
        name: {f.internal_name.lower() for f in cat.fields}
        for name, cat in participating.items()
    }
    union_cols = set().union(*allowed_by_table.values())
    for col in node.find_all(exp.Column):
        parent = col.parent
        if parent is not None and type(parent).__name__ in {"Ordered", "Group", "Having"}:
            continue
        tname = _resolve_table(col, aliases)
        cname = (col.name or "").lower()
        if cname == "rowid":
            if tname != primary_table:
                _raise("rowid 仅允许限定在主表上", "POLICY_VIOLATION")
            continue
        if tname == "":
            if cname not in union_cols:
                _raise(f"非法列名: {col.name!r}")
        elif tname not in allowed_by_table or cname not in allowed_by_table[tname]:
            _raise(f"列 {col.name!r} 不属于表 {tname!r}")

    # 函数白名单（与单表路径共用同一受控 DATE 判定）
    _validate_function_whitelist(
        node, participating=participating, aliases=aliases
    )


def validate_sql(
    sql: str,
    catalog: ExecutionCatalog,
    *,
    catalogs=(),
    declared_joins: tuple[ExecutionJoin, ...] = (),
) -> None:
    """解析并校验单条 SQL。违规抛 QueryPolicyViolation（带 code）。

    - 无 JOIN 且无声明：单表原路径（零回归）；
    - 有 JOIN 无声明：JOIN_NOT_DECLARED（引导声明）；
    - 有声明无 JOIN 或两者并存：按 DP-055 JOIN 白名单 5 规则校验。
    """
    # 1. 解析：解析失败（如注释混淆 SEL/**/ECT）直接拒绝
    try:
        statements = sqlglot.parse(sql, read="sqlite")
    except Exception as exc:  # noqa: BLE001 - 任何解析异常都视为危险
        _raise(f"SQL 解析失败: {type(exc).__name__}")

    # 2. 单语句：拒绝多语句（分号分隔的注入）
    if len(statements) != 1:
        _raise(f"拒绝多语句（共 {len(statements)} 条）")
    node = statements[0]
    if node is None:
        _raise("空语句")

    # 3. 仅 SELECT：UNION 在 SQLGlot 中是 exp.Union 而非 exp.Select，会被拒绝
    if not isinstance(node, exp.Select):
        _raise(f"非 SELECT 语句: {type(node).__name__}")

    joins = list(node.find_all(exp.Join))

    # 4. JOIN 分流
    if joins and not declared_joins:
        _raise("未声明关联上的 JOIN", JOIN_NOT_DECLARED)
    if declared_joins:
        _validate_multi_join(node, catalog, catalogs, declared_joins)
        return
    if joins:
        _raise("未声明关联上的 JOIN", JOIN_NOT_DECLARED)

    # 5. 单表白名单（原路径）：所有引用的表必须等于 catalog.internal_table_name
    table_names = {t.name for t in node.find_all(exp.Table)}
    if not table_names:
        # relative 时间的标量子查询也会引用表；无表引用属异常
        _raise("未引用任何表")
    for name in table_names:
        if name != catalog.internal_table_name:
            _raise(f"非法表名: {name!r}")

    # 6. 列白名单：所有列引用必须在目录内部列集合内
    #    例外：ORDER BY / GROUP BY 里引用的列可以是 SELECT alias（sqlglot 解析成 Column，
    #    parent 为 Ordered / Group / Having 时跳过白名单检查）
    allowed_cols = catalog.internal_names()
    for col in node.find_all(exp.Column):
        parent = col.parent
        if parent is not None and type(parent).__name__ in {"Ordered", "Group", "Having"}:
            continue
        if col.name not in allowed_cols:
            _raise(f"非法列名: {col.name!r}")

    # 7. 函数白名单（DATE 锚点需额外结构证明，不能整体放行 anonymous）
    _validate_function_whitelist(
        node, participating={catalog.internal_table_name.lower(): catalog}, aliases={}
    )


def validate_plan(
    plan: QueryPlan,
    catalog: ExecutionCatalog,
    *,
    catalogs=(),
    declared_joins: tuple[ExecutionJoin, ...] = (),
) -> None:
    """校验 QueryPlan 的 data_sql 与 count_sql（独立重解析声明，不信任 plan.joins）。"""
    if plan.internal_table_name != catalog.internal_table_name:
        _raise("QueryPlan 表名与执行目录不一致")
    if plan.dataset_id != catalog.dataset_id:
        _raise("QueryPlan dataset_id 与执行目录不一致")
    validate_sql(plan.data_sql, catalog, catalogs=catalogs, declared_joins=declared_joins)
    validate_sql(plan.count_sql, catalog, catalogs=catalogs, declared_joins=declared_joins)
