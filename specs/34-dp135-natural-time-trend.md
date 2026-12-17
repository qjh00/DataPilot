# DP-135 周/月/季度自然时间趋势分析 — SpecDD 规格

- 日期：2026-12-14
- 状态：**实现与最终全量完成（2025 passed / 1 skipped / 0 failed，525.28s）；R5 最终 Review PASS、无剩余 actionable finding，AC-6=4.0/5。真实模型评测与浏览器验收不在本轮执行范围；详细历史和 F-03 advisory 见 `.trae/specs/dp135-natural-time-trend/review.md`**
- 实现偏差（2026-12-14）：**v15** 已被 DP-126 缓存实验占用，趋势候选实际使用 **v16**；v15 原文和注册表哈希保持不变。
- 关联：DP-133 趋势探针、DP-134 受控相对时间过滤、DP-042 图表切换、DP-096 行数契约
- 负责人已确认：**单指标趋势；不补空周期；自然周期键；v16 仅制作候选不启用；本轮不调用真实模型**

## 1. 问题、用户与目标

DP-133 的 12 个趋势探针中，自然粒度形状/数值完整通过为 0/24。旧意图只有 `dimensions`（普通分组字段）和 `time_range`（过滤范围），无法表达“按交易日期的周/月/季度分组”。模型即使说对“按月”，程序也只能按原始日期或错误形状返回。

目标是让用户在明确指定时间字段、指标和周/月/季度时，得到：

1. 每行一个自然周期、按时间升序的聚合答案；
2. 与独立行级计算一致的金额/数量；
3. 同一结果驱动的表格、折线/柱状图、证据与导出；
4. 时间过滤范围与分组粒度互不覆盖；
5. 不新增 SQL 注入、任意函数、未声明 JOIN 或无界日历生成风险；
6. 为后续真实模型 v16 评测准备可复现资产，但不冒充已通过真实 AI 验收。

## 2. 范围

### 2.1 本轮实现

- `week` / `month` / `quarter` 三种时间粒度。
- 一个日期维度承载 `grain`，一个 `field` 或 `metric` 聚合指标。
- 零个或多个现有普通过滤；现有绝对/相对 `time_range` 继续作为过滤，不是分组。
- 单数据集；已声明 JOIN 路径做等价支持与安全回归，若某一既有指标形态不支持必须明确拒绝，不得静默降级。
- 周期键：
  - `week`：该周周一的 ISO 日期 `YYYY-MM-DD`；周一至周日，跨年周归入周一所在年份。
  - `month`：`YYYY-MM`。
  - `quarter`：`YYYY-Q1`～`YYYY-Q4`。
- 只返回至少有一条有效日期记录、进入过滤范围且产生聚合组的周期；**不补零、不生成空周期**。
- 周期默认且强制按时间键升序；不允许 measure 排序或显式降序破坏趋势顺序。
- 结果列：稳定周期键 + 现有指标输出列；列元数据带语义 `time_grain`，供图表/证据识别。
- 图表默认折线；用户仍可按既有规则切换柱状图（>30 类时拒绝柱状图）。
- 结果/证据/CSV/Markdown 导出使用同一查询结果，不重新前端聚合。
- 前端在趋势结果上显示粒度与“未返回周期不代表 0”的提示；历史普通结果保持原样。
- v16 Prompt 候选、注册表登记、模板/结构/离线固定意图测试；`active` 保持 v14。

### 2.2 非目标

- “各渠道每月”等额外普通维度、多系列图、堆叠图、图例拆分。
- 按日/年趋势的新功能；既有相对时间 `day/year` 过滤不变。
- 空周期补零、同比/环比、预测、移动平均、累计值、目标线。
- 自定义周起始日、财年、时区、节假日日历、ISO `YYYY-Www` 周标签。
- 完整自然时间趋势的真实模型准确率、完整 47 题回归或 v16 启用。
- 修改 DP-133 原始报告/黄金结果，或将 scripted 固定意图称为真实 AI Evals。
- 数据库 migration、前端框架/图表库替换、依赖新增、commit/push/部署。

## 3. 方案比较与推荐

### 方案 A：日期维度增加可选 `grain`，确定性 SQL 分桶（推荐）

`dimensions: [{field_id: "<交易日期>", grain: "month"}]`。

- 优点：粒度绑定明确日期字段；与普通维度共存结构可向未来扩展；单表/JOIN 共用意图校验；SQL 一次聚合，结果行数和指标口径可核对。
- 缺点：需改严格 Schema、两条 QueryBuilder 路径、AST 安全策略、结果元数据和 Prompt 候选。
- 不选择全局 `time_grain`：容易与 `time_range.field_id` 脱节，也无法表达多日期字段。

### 方案 B：新增独立 `trend` 对象

例如 `trend: {field_id, grain}`，与 `dimensions` 分离。

- 优点：趋势与普通分组在结构上一目了然。
- 缺点：模型需理解更多并行结构；要处理 trend 与 dimensions 重复、排序和 count；未来多系列仍需合并。

### 方案 C：取回明细后由 Python 分桶

- 优点：SQL 策略改动小，周/季度日期计算直接。
- 缺点：受 500/501 行探测上限和大数据传输影响，无法保证全量聚合正确；违反“数据库做确定性聚合、程序做受控规则”的边界。

**推荐 A。** 不采用 C。

## 4. 功能规则

### FR-1：意图契约

- `DateGrain = "week" | "month" | "quarter"`。
- `FieldRef` 新增可选 `grain`，缺省 `null`/不存在表示普通字段维度；为保持旧 JSON 兼容，序列化不得无故写出 `grain: null`（使用排除 None 的既有快照规则或等价处理）。
- `grain` 只能与目录中 effective type 为 `date` 的字段一起使用；模型不能仅凭字段名指定。
- 一个意图最多一个带 `grain` 的维度；本轮趋势要求：
  - `measure.kind ∈ {field, metric}`；
  - `dimensions` 恰好一项且带 `grain`；
  - 不允许额外普通维度；
  - `comparison` 仍必须为 `null`；
  - `rows` 明细不能带时间 grain。
- 非法组合在语义校验阶段返回可读 `QUERY_BUILD_FAILED` 或既有意图错误码，不得生成 SQL 后再依赖数据库报错。
- 同一日期字段可同时用于 `time_range` 与 grain；二者职责独立。

### FR-2：确定性周期表达式

所有内部标识符来自执行目录，不接受用户原文拼 SQL。

- month：基于 `date(<col>)` 的 `substr(...,1,7)`，输出 `YYYY-MM`。
- quarter：年份 + `-Q` + 由 `strftime('%m', date(col))` 或等价受控月份表达式计算的 `(month-1)/3+1`。
- week：以 SQLite `strftime('%w', date(col))`（周日=0）计算距周一的天数：`(w+6)%7`，再由 `date(date(col), '-' || offset || ' days')` 得周一日期。
- 具体 SQL 形态可在实现时选择更易通过 AST 白名单的等价表达式，但必须：
  - 只作用于已声明日期列；
  - 不接受模型传入格式串、修饰符或任意表达式；
  - 对 NULL、无法解析日期以及 `2026-02-30` 等不存在的日历日期不产生伪造周期；不得依赖 SQLite 对非法日历日的自动归一化（Review R1/F-01 澄清，AC 原有 oracle 不变）；
  - 与独立 Python `date.fromisoformat(raw[:10])` oracle 一致。
- 不允许使用 SQLite 非确定性函数、任意 `printf/load_extension/readfile/writefile` 等。

### FR-3：过滤、聚合与排序

- 先应用现有 filters 和 time_range，再分组聚合。
- 聚合表达式、数值守卫、JOIN fan-out（关联一对多导致金额重复放大）防护沿用现有规则。
- 无 time_range 时对全量有效日期分组；有 time_range 时不改变 grain。
- 固定 `ORDER BY` 周期键升序；忽略/拒绝与该顺序冲突的 `order_by`。推荐语义校验直接拒绝趋势中的显式 `order_by`（无论 measure/dimension），避免“看似按销售额排序，实际被覆盖”。
- `limit`：
  - 未指定时沿用系统 500 行探测；
  - 指定 limit 时沿用用户 Top-N 探测，但不得通过用户请求关闭时间升序或取“金额最高 N 个周期”；
  - 若 limit 与完整趋势语义冲突，v1 可拒绝非空 limit，并在 Prompt/API 文档明确；实现时优先选择“拒绝歧义”，而不是静默改变问题。

### FR-4：结果与行数

- 列元数据至少可表达：`semantic="time_period"`、`time_grain=week|month|quarter`、`source_field_id`；现有 `name/data_type` 保持兼容。
- 周期键的 `data_type`：month/quarter 为 `text`，week 为 `date`；图表必须依赖 `time_grain` 而非仅靠类型猜测。
- `matched_row_count` 继续表示同 WHERE 条件下的过滤后原始记录数。
- 未截断时：`row_count = answer_total_row_count = 实际周期组数`，`total_row_count` 与既有聚合结果口径一致为答案行数。
- 系统 500 组截断时：保留前 500 个最早周期，`truncated=true`、`truncation_reason=SYSTEM_LIMIT`、`answer_total_row_count=null`、`answer_total_known=false`；旧 `total_row_count` 不得把第 501 个探测行当作已知完整答案总数。
- 用户 limit 若获批保留：按现有 USER_LIMIT 规则，且文案不能把它称为“完整趋势”。
- 空过滤结果走既有 EMPTY 语义；无 GROUP BY 的 NULL 聚合行不得混入趋势。
- 新结果使用现有 hash v2；旧结果 JSON 不迁移、不重算、不改变历史 hash。

### FR-5：图表、证据与导出

- `build_chart_spec` 对 `time_grain` 结果默认 `line`，x 轴使用该周期列，y 轴仅一个指标。
- 图表标题/证据显示“交易日期 · 按月/周/季度”；周键需说明为周一日期。
- 前端 ResultTable/ResultChart 从结果元数据读取粒度；无元数据的旧结果不显示新提示。
- 表格不把周期键翻译成无法排序/核对的自由文本；可在列标题显示“交易日期（月）”。
- 导出 CSV/Markdown 保留稳定周期键、指标值、过滤条件、time_range、grain、结果 hash 和“未补空周期”说明。
- 图表生成失败仍按既有规则降级，不影响表格 SUCCEEDED。

### FR-6：v16 Prompt 候选

- 从 v14 完整复制后新建 `parse_intent.v16.md`，不得修改 v14。
- 明确：
  - “按月/每月/月度”“按周/每周”“按季度/每季度”→ 对应日期维度 `grain`；
  - “最近 30 天，按月汇总”同时生成 `time_range=30 day` 与 month grain；
  - “各渠道按月”本轮因额外维度不支持，应澄清或说明暂不支持，不得假装单指标完整覆盖；
  - 不得把 `time_range.unit` 当作 grain，不得编造 field_id；
  - 不支持补零、环比、预测等，不输出不存在的字段或比较结构。
- registry 新增 v16，`status: deprecated` 或等价“候选不可 active”状态需先核对注册表允许枚举；若只允许 active/deprecated，则用 `deprecated` 并在 changelog 标明“candidate, not active, golden pending”，**v14 保持 active**。
- 记录 sha256、schema_version=1.0、model_family=qwen、changelog、updated_at。
- v16 模板变量必须与现有白名单完全一致；每次使用 active 版本的运行证据仍记录 v14。v16 只有显式 render_version 的离线测试才加载。

## 5. 异常、安全与兼容性

- 非日期字段 grain、多个 grain、grain+额外维度、rows+grain、非法 grain、趋势多指标/比较结构：确定性拒绝。
- 非法日期文本（含格式错误、无法解析和不存在的日历日期）、NULL 日期：不产生周期；严格守卫同时进入 data/count，`matched_row_count` 不统计这些记录。相对时间锚点行为沿用 DP-134，不把该守卫扩散到普通查询或 DP-134 时间范围。
- 策略只允许本规格的固定周期表达式；不允许模型或用户提供格式串、修饰符、列以外的首参。
- 所有现有 SQL 单语句、表白名单、列白名单、声明 JOIN、写操作/多语句/注入负例继续通过。
- 不放宽 DP-134 的两参数 DATE 锚点校验。
- 旧意图 JSON 无 `grain`，行为、SQL、结果列和 hash 不变；旧结果 API/前端可读取。
- 单表显式别名是 DP-134 已记录的范围外低咨询，本轮不顺便扩大；若趋势 SQL 不使用别名则不受影响。

## 6. 验收标准（AC）

### AC-1 / rule：意图与兼容

给定合法月/周/季度 `grain` 意图，Schema 接受并保留字段；旧无 grain 意图与旧 JSON fixture 行为不变；非法字段类型、多个 grain、额外维度、rows+grain、非法组合均被确定性拒绝。证据为 Schema/语义单元测试和旧意图回归。

### AC-2 / rule：自然周期与独立数值

固定真实 CSV（SHA-256 `cef8ab9c…d6353`）导入临时 SQLite 后，无过滤趋势分别得到 **15 个月、64 个周键、6 个季度**，每个键和金额与独立 Python 行级 oracle 完全一致（金额容差 ≤0.01，记录数/键精确）；2026 年绝对时间范围的季度为 Q1～Q4。跨年期、周一边界、月末/季末小数据集另有精确边界测试。

### AC-3 / rule：过滤、时间范围与排序

TR-M03/W03/Q03 的渠道过滤，TR-M04/W04/Q04 的相对范围，以及 Q03 的 2026 绝对范围均保持“先过滤、后分组”；`time_range` 不覆盖 grain；结果按时间升序。DP-134 的 7/30 天金额不回归，相对锚点仍是数据集最大日期和旧 `>=D-N` 口径。

### AC-4 / rule：安全与 JOIN

合法单表和已声明 JOIN 趋势计划通过独立 QueryPolicy；固定表达式之外的 `strftime` 格式串、任意 DATE 修饰符、未声明表/列、相关子查询、多语句、写操作和注入继续拒绝。单表/JOIN 的聚合与 fan-out 防护有测试；不支持的 JOIN/指标组合明确失败而非静默改口径。

### AC-5 / rule：HTTP、结果契约与导出

使用 scripted/fixed intent 经真实 API、worker、result/evidence/history：至少覆盖 M01、W01、Q01、M04 和一个非法 grain 场景，均得到预期 SUCCEEDED/EMPTY/拒绝状态和可核对结果。图表默认 line；CSV/Markdown 含稳定键、grain、过滤与未补零说明。合成 >500 周期测试验证 SYSTEM_LIMIT 时答案总数未知且不把 501 当完整总数；旧结果读取不变。

### AC-6 / rubric：交付质量与证据可信度

设计评分 ≥4/5：模块边界清晰、复用现有聚合/结果/图表而非另起一套；异常可读、文档口径一致、测试覆盖正常/边界/安全/兼容。完整后端回归 0 failed，前端相关测试与 build 通过；v16 注册/哈希/模板测试通过且 active 仍 v14；原始失败和限制不掩盖。最终需 fresh context 独立 Review PASS。

评分锚点：1=补丁式分散逻辑或口径混乱；3=功能可用但重复实现/边界不清；5=单一确定性分桶规则贯穿构建、策略、结果、图表、导出且证据完整。

## 7. 约束、依赖与假设

- 运行环境为 Windows + SQLite + SQLGlot 30.37.0，不新增依赖。
- 固定 CSV 仅在设置 `DP135_REAL_CSV_PATH` 时执行真实数据测试，校验 SHA-256；不复制进 Git。
- 真实模型调用为 0；scripted 测试只证明意图正确后的程序链路。
- 不修改 `tests/golden/model_cases.json` 中 S-001 预期；未来 v16 active 需另行审批黄金变更与真实评测。
- 周键使用周一日期，不声称 ISO 周年编号；季度为自然日历年。
- 当前数据日期可包含时间部分，统一先取 `date(raw)`；非法格式按既有导入/日期守卫处理并记录测试假设。
- 若实现中发现必须新增 migration、改变 hash v2 或引入多系列结构，应停止并回到规格审批，不得自行扩大。

## 8. 待负责人确认的实施细节（本规格推荐直接采用）

1. **趋势中的显式 order_by/limit：v1 一律拒绝**，由程序固定时间升序和系统 500 行保护。理由：避免“Top 销售额周期”与时间序列混淆。
2. **JOIN：允许沿用已声明关联做单指标趋势**，但不新增维度；若既有 metric ratio 或 fan-out 计数无法保证口径，该组合明确返回“暂不支持”。
3. **v16 状态：登记为 deprecated 候选，v14 保持 active**；不触发真实模型或黄金集更新。

> **大白话**：本轮只做“一个指标按周/月/季度排列”的趋势，不做各渠道多根折线，也不给没数据的月份补 0。每周用周一日期表示，每月用 `2026-11`，每季度用 `2026-Q4`。先筛选再汇总，时间范围和“按月分组”是两件事。新提示词只存成候选，线上仍用旧版，等以后真实模型考试通过再切换。
