# 20 本轮增量 PRD / Spec（FR-042 图表类型切换）

- 文档状态：**已实现并验收**（2026-12-09 负责人拍板 Q1=A 仅限柱状图过密、Q2=A 表格/图表页签、Q3=A 仅当前结果生效；DP-063~066 全部完成，验收证据见 §9）
- 编写日期：2026-12-09
- 版本目标：FR-042「图表类型切换」——落实 [03-PRD.md](../docs/03-PRD.md) FR-042（P2，已确认进入 V1.2 杂项小轮，[17-v1.2-multidataset-requirements.md](./17-v1.2-multidataset-requirements.md) Q5=A 杂项另起小轮；FR-025 杂项小轮已于同日完成，见 [19-increment-prd-fr025-suggested-questions.md](./19-increment-prd-fr025-suggested-questions.md)）
- 输入依据：03-PRD.md（FR-041/FR-042/FR-044、§4.1 主流程第 9 步「展示表格、图表」）、[04-UX-design.md](../docs/04-UX-design.md)（P-04 结果区「表格/图表页签」、FR-042 原型位）、[18-v1.2-specdd.md](./18-v1.2-specdd.md)（SpecDD 格式、DP 编号已用至 DP-062）、2026-12-09 代码调研（结论见 §1.3）
- 编号规则：沿用 PRD §0.4 前缀体系；本轮任务 DP-063～DP-066；新增业务规则 BR-051～BR-054、异常场景 EX-048～EX-050。每个任务给出 SpecDD（规格驱动开发：先写可评审规格再写代码）必备字段与 TDD（测试驱动开发：先写会失败的测试再写实现）测试设计。
- 本文档为**增量 PRD**：只描述本轮变更；未涉及的既有需求（FR/NFR/BR/SEC/EV/EX 全量）保持有效。

---

## 1. 与核心产品价值、现有流程的关系

### 1.1 功能定位判断

| 维度 | 判断 |
|---|---|
| 与核心价值的关系 | DataPilot 核心价值是「可信经营分析」。FR-042 是**展示层可读性**功能：同一份可溯源的查询结果，用户可以换一种图形（柱状图/折线图）来读。它只改变"怎么看"，不改变"怎么算"——切换后图表仍由同一结果集重绘（result_hash（结果哈希，标识一次查询结果内容的指纹）钉死不变），数字来源、口径、SQL 展开全部不变，不触碰可信底线 |
| 与现有流程的关系 | 处在主流程第 9 步「展示表格、图表、口径与来源」（PRD §4.1）**内部**的展示形态选择：图表在 run（一次分析运行）成功后已由 `analysis_orchestrator._maybe_chart`（[analysis_orchestrator.py](../src/datapilot/services/analysis_orchestrator.py#L948-L1009)）确定性生成；切换 = 对同一结果集换 chart_type（图表类型）重绘 PNG（便携网络图形，一种图片格式）。不改流程顺序、不改状态机、不改安全模型、不重新执行查询 |
| 是否改变产品定位/用户角色 | 否。使用主体仍是同一提问-查数闭环的运营/业务分析用户 |
| 是否跨模块架构调整 | **不需要**。后端在既有图表链路上加"类型覆盖（override，人工指定替代自动判定）"参数 + 2 个 run 级图表端点；前端结果区加图表展示位 + 切换控件。数据结构零迁移、AI 链路零改动、提示词零变更 |
| 流程结论 | **按增量流程执行（本文件即增量 PRD/Spec）**，不切换完整迭代；§7 的 Q1～Q3 需负责人拍板后才开发 |

### 1.2 为什么值得做 + 一个必须先说清的现状差距

| 问题 | 现状行为（2026-12-09 代码核实） | 后果 |
|---|---|---|
| 图表类型由程序自动定死 | [chart_spec.py](../src/datapilot/domain/results/chart_spec.py#L83) `chart_type = "line" if date_col else "bar"`（有日期列就折线图、否则柱状图），用户无法干预 | 分类数据想看趋势、日期数据想看柱状对比都做不到；PRD §6.2/UX §0.1 明确"图表切换"是 V1.2 补齐项 |
| **前端根本没有图表展示位（现状差距，必须先补）** | [AnalysisView.vue](../frontend/src/views/AnalysisView.vue#L700-L703) 结果区只渲染 `ResultTable`（表格）；图表 PNG（chart_png 产物）只在导出后以"🖼️ 图表 PNG"下载链接出现（[AnalysisView.vue](../frontend/src/views/AnalysisView.vue#L87-L88)） | UX 设计 P-04 早就写了"结果区：表格/图表页签"，但图表页签从未实现。FR-042 的验收前提"Given 图表已生成，When 用户切换"要求图表**可见**——所以本轮范围必须包含"把已有 PNG 展示出来"这一最小前置，否则切换无从谈起 |
| 自动选型可能不符合用户视角 | 同一结果"按月看趋势"自动折线没问题，但"各品类对比"若恰好带日期列也会自动折线 | 用户拿到不直观的图只能将就或导出后自己改 |

> **范围说明（重要）**："补上图表展示位"不是扩范围，而是 FR-042 的**验收前提**（切换控件必须依附于可见的图表）。但只做最小展示——直接显示后端已生成的 PNG（与导出 PNG 同一张图，天然满足 FR-044 验收 2"图片内容与页面图表一致"），不引入任何前端图表库、不做交互式图表。

### 1.3 现状调研结论（2026-12-09，实证）

1. **后端图表链路完整且两种图形都已支持**：`build_chart_spec`（[chart_spec.py](../src/datapilot/domain/results/chart_spec.py#L36-L95)）从 ResultView（查询结果视图）推导 ChartSpec（图表规格：类型/x 轴列/数值列/数据点），`MatplotlibRenderer`（[matplotlib_renderer.py](../src/datapilot/infrastructure/charts/matplotlib_renderer.py#L98-L120)）`_draw_line`/`_draw_bar` **两种画法都已实现**。切换类型 = 给 `build_chart_spec` 一个 chart_type 覆盖参数后重绘，渲染层零改动。
2. **图表产物可整体复用**：成功 run 的图表落 `exports/{run_id}/chart.png` + `result_artifacts`（结果产物表）一行 `kind=chart_png`，metadata（元数据）JSON 已记录 `chart_type/title/x_column/y_columns/png_sha256/source_result_hash`（[chart_service.py](../src/datapilot/services/chart_service.py#L84-L92)）；下载走 `GET /api/v1/artifacts/{artifact_id}`（[artifacts.py](../src/datapilot/api/artifacts.py#L50)）。**"同 kind 先删后插"的产物替换先例**已在导出流程实现（[export_service.py](../src/datapilot/services/export_service.py#L224-L245)，表上有 UNIQUE（唯一约束，同一 run 同 kind 只能一行）约束）。
3. **"同一结果集重绘、数值不变"可结构性保证**：切换不重新执行查询，直接从该 run 的 `kind=table` 产物（`schema_json` 内含完整 rows）重建 ResultView 重绘（[runs.py](../src/datapilot/api/runs.py#L240-L250) 即此取法）；metadata 的 `source_result_hash` 必须等于表格产物的 `result_hash`，测试断言之。
4. **导出 PNG 自动跟随**：导出流程的 `png_artifact_id` 就是 chart_png 产物 id（[export_service.py](../src/datapilot/services/export_service.py#L80-L81)）。切换若**替换** chart_png 产物，导出自动与页面显示一致，FR-044 验收"图片内容与页面图表一致"无需额外开发。
5. **测试基线**：全量 **1043 passed 零失败**（2026-12-09 FR-025 收尾实测）；图表相关既有测试：[test_chart_spec.py](../tests/unit/test_chart_spec.py)（自动选型矩阵）、[test_explanation_chart_wiring.py](../tests/integration/test_explanation_chart_wiring.py)（chart 事件/产物接线）、[test_export_consistency.py](../tests/integration/test_export_consistency.py)（导出一致性）。前端无自动化测试框架，沿用 `npm run build` + 实机验收清单。
6. **API 成本策略**：本轮纯确定性程序（重绘 PNG），**零模型调用、零 API 成本**；不改提示词，黄金问题集不动，无需新增 AI Evals（评估）用例（理由见 §6）。

---

## 2. 功能范围与非目标

### 2.1 本轮范围

| 任务编号 | 事项 | 类型 | 性质 | 优先级 |
|---|---|---|---|---|
| DP-063 | 图表类型内核：`build_chart_spec` 支持 chart_type 覆盖 + 「所选类型是否适合当前数据」确定性判定纯函数 + 单元测试 | 领域内核 | 修改 | P0 |
| DP-064 | API：`GET/POST /api/v1/runs/{run_id}/chart`（查询当前图表/切换重绘）+ chart_png 产物替换 + `chart.switched` 事件 + 契约/集成测试 | API | 新增 | P0 |
| DP-065 | 前端结果区「表格/图表」页签 + 图表 PNG 展示 + 柱状图/折线图切换控件 + `npm run build` + 实机清单 | 功能 UI | 新增（含 §1.2 前置展示位） | P0 |
| DP-066 | 全量回归 + 导出跟随回归 + AI Evals 结论登记 + 文档同步（03-PRD/04-UX/07-development-plan/progress/decision-log） | 验收与文档 | 修改 | P0 |

### 2.2 非目标（明确不做）

- **不做前端交互式图表库**（ECharts（一套常用的网页交互图表库）等）：页面显示的就是后端 Matplotlib（一个 Python 绘图库）渲染的 PNG，与导出文件像素级一致；不加缩放/悬停/数据点提示等交互。
- **不加新图表类型**：只有柱状图/折线图（PRD FR-042 原文）；饼图、散点图、堆叠等一律不做。
- **不重新执行查询、不改 SQL、不改安全/超时/行数限制**：切换只重绘，不触碰查询链路；不做图表样式编辑（颜色/字体/尺寸）。
- **不持久化用户图表偏好**（Q3 决策点）：切换只作用于当前 run 的图表产物；不做"全站默认图表类型"设置。
- **不做图表截图标注、图表分享、图表模板**。
- 不改主流程顺序、不改状态机、不改安全模型、不改提示词。

---

## 3. 增量 Spec（SpecDD 规格）

### 3.0 术语

| 术语 | 说明 |
|---|---|
| 图表类型（chart type） | 本轮只含两种：柱状图（bar，适合分类对比）/ 折线图（line，适合趋势） |
| 默认类型（自动选型） | 现有确定性规则：x 轴（横轴）存在日期列 → 折线图；否则（文本分类列）→ 柱状图。切换控件上标注「默认」 |
| ChartSpec（图表规格） | 从查询结果推导出的绘图参数：类型、x 轴列、数值列（y 轴）、数据点、同源哈希 |
| chart_png 产物 | 该 run 的图表 PNG 文件 + `result_artifacts` 中一行 `kind=chart_png` 记录（含 metadata JSON）；同一 run 同 kind 仅一行（UNIQUE 约束），切换 = **替换**该行 |
| result_hash（结果哈希） | 一次查询结果内容的 SHA-256 指纹；切换前后必须一致，用来证明"同一结果集重绘、数值不变" |
| 类别数 | x 轴不同取值的个数（= 图表数据点组数） |
| 覆盖（override） | 用户指定的图表类型优先于自动选型；不影响自动选型规则本身 |

### 3.1 FR-042 图表类型切换（P2，本轮实现）

- **需求编号**：FR-042（PRD 既有，本轮细化）；关联 FR-041（图表生成/不出图口径）、FR-044（导出 PNG 与页面一致）、FR-052（执行记录可审计）、04-UX P-04「表格/图表页签」。
- **适用范围**：分析页结果区；一切 `SUCCEEDED`（成功终态）且能出图的 run（含跨数据集联合查询的 run，图表逻辑同现状不区分）。
- **输入**：run_id + 目标 chart_type（bar/line）。
- **输出**：重绘后的 chart_png 产物（替换旧产物）+ `chart.switched` 事件；或拒绝（保留旧产物并提示原因）。

#### 切换与绘制规则（确定性，Q1 拍板后定稿）

1. 切换 = 用该 run 的表格产物（同一 ResultView）按目标 chart_type 重绘 PNG，**不重新查询**；metadata 记录 `chart_type=目标类型`、`source_result_hash` 必须等于表格产物的 `result_hash`（BR-053）。
2. 默认类型仍按自动选型（date→line / text→bar），前端标注「默认」；切换后 `is_default=false`。
3. 「数据不适合所选类型」的判定是**确定性规则**（拒绝时不强行绘制，FR-042 验收 2），规则矩阵待 Q1 拍板（§7），实现为纯函数 `switch_block_reason(spec, chart_type) -> str | None`。
4. 无图场景（单行汇总/无数值列/无 x 轴列，FR-041 既有口径）不存在切换问题：`available=false`，前端图表页签说明原因。

### 3.2 业务规则

| 编号 | 规则 |
|---|---|
| BR-051 | 图表类型切换只重绘、不重新执行查询；切换前后表格数值、result_hash、SQL、口径与来源全部不变 |
| BR-052 | 所选类型是否适合由确定性规则判定（纯函数，不调用大模型）；不适合时拒绝绘制并提示原因，保留当前图表，不强行出图（FR-042 验收 2） |
| BR-053 | 切换成功 = **替换**该 run 的 chart_png 产物（先删后插，同 kind 仅一行），metadata 的 `source_result_hash` 与表格产物 `result_hash` 一致；导出 PNG 因此自动与页面显示一致（FR-044 联动） |
| BR-054 | 每次切换写入 `chart.switched` 事件（payload 含 chart_type 与 result_hash），执行记录可审计（FR-052）；渲染失败降级沿用既有 `CHART_RENDER_FAILED` 事件口径，且**保留旧图表产物**不动 |

### 3.3 异常与安全边界

| 编号 | 场景 | 处理 |
|---|---|---|
| EX-048 | run 不存在 / run 未到成功终态 / 该 run 本就无图（单行/无数值列/无 x 列） | 404（run 不存在，同既有口径）；无图或未到终态返回 409 `CHART_NOT_AVAILABLE`，前端图表页签显示 FR-041 口径的"不出图原因"，不报错弹窗 |
| EX-049 | 所选类型不适合当前数据（按 Q1 规则命中） | 422 `CHART_TYPE_NOT_SUPPORTED`，错误体带可读原因（如"类别过多，柱状图不可读，建议折线图"）；**不改动现有产物**，前端保留当前图 + 就地提示 |
| EX-050 | 重绘渲染失败（Matplotlib 异常）/ 磁盘写失败 | 沿用既有降级口径：写 `CHART_RENDER_FAILED` 事件，**旧图表产物保留**；返回 500 可读错误，前端提示"切换失败，已保留原图表"，表格结果不受影响（FR-041 验收 3 同源口径） |

安全边界：本功能只读该 run 已落库的查询结果并重绘图片，不接触原始数据表、不产生 SQL、不进入执行链路；请求体只有 `chart_type` 枚举（Pydantic（一个 Python 数据校验库）`Literal["bar","line"]`，非法值直接 422），无任何用户可控内容进入文件名、路径或绘图指令，无注入面。PNG 写入沿用既有 `exports/{run_id}/chart.png` 固定路径，不接受用户传入路径。

### 3.4 验收标准（Given / When / Then）

- Given 图表已生成（自动选型默认类型），When 打开结果区图表页签，Then 显示该 run 的图表 PNG 且标注「默认」类型（FR-042 前置展示位）。
- Given 图表已生成，When 用户切换图表类型（命中适合规则），Then 使用同一结果集（result_hash 与切换前一致）重新绘制，表格数值不变（FR-042 验收 1）。
- Given 当前数据不适合所选类型，When 切换，Then 系统提示限制并保留当前图表，不强行绘制（FR-042 验收 2）。
- Given 切换成功后导出，When 下载 PNG，Then 导出图片与当前页面显示的图表一致并带标题（FR-044 联动验收）。
- Given 该 run 无图（单行/无数值列），When 查看图表页签，Then 说明不出图原因，无切换控件。
- Given 任一次切换，When 查看执行记录事件，Then 可见 `chart.switched` 事件及所选类型（审计可溯）。

---

## 4. 增量设计方案

### 4.1 受影响的页面 / 模块 / 接口 / 数据结构 / AI 链路 / 测试

| 层 | 变更 | 复用 |
|---|---|---|
| 领域内核 | [chart_spec.py](../src/datapilot/domain/results/chart_spec.py)：`build_chart_spec(result, chart_type=None)` 增加覆盖参数（None=保持现有自动选型，行为零变化）；新增纯函数 `switch_block_reason(spec, chart_type)` 实现 §3.1-3 规则矩阵（Q1） | 现有自动选型、ChartSpec 结构、result_hash 机制全部沿用 |
| 后端服务 | [chart_service.py](../src/datapilot/services/chart_service.py)：重构出可指定 chart_type 的渲染入口（`generate_chart` 增加可选参数或抽出 `render_chart`），编排层 `_maybe_chart` 现有调用行为不变 | MatplotlibRenderer 零改动（line/bar 都已支持）；PNG 落盘路径/命名沿用 |
| 后端 API | [runs.py](../src/datapilot/api/runs.py) 新增 `GET /runs/{run_id}/chart`（当前图表信息）与 `POST /runs/{run_id}/chart`（切换重绘）；产物替换走 RunRepository `delete_artifacts_by_run_and_kind` + `create_result_artifact`（[run_repository.py](../src/datapilot/repositories/run_repository.py#L324-L380)） | 404/409/422 错误体沿用 `ApiError` 既有口径；事件写入沿用 `append_event` |
| 数据结构 | **零迁移**：chart_png 产物的 metadata JSON 增记 `is_default`/`switched_at`（附加键，向后兼容）；事件流新增 `chart.switched` 类型（只增不改） | result_artifacts 表结构、UNIQUE 约束、exports 目录结构均不动 |
| AI 链路 | **零改动**：无新提示词、无 PromptRegistry（提示词注册表）变更、不触碰意图解析/澄清/解释 | 全链路确定性程序，天然零 API 成本 |
| 前端 | 新增组件 `ResultChart.vue`（与 ResultTable 并列：PNG 图 + 柱状/折线切换按钮 + 默认标注 + 拒绝提示 + 无图说明）；[AnalysisView.vue](../frontend/src/views/AnalysisView.vue) 结果区改「表格 / 图表」页签（Q2=A 时）；[runs.ts](../frontend/src/api/runs.ts) 增 `fetchRunChart`/`switchRunChart` | 复用 `GET /api/v1/artifacts/{id}` 显示图片（img src 加时间戳防缓存）；无新页面，不涉及顶部导航 |
| 测试 | 扩展 [test_chart_spec.py](../tests/unit/test_chart_spec.py)；新增 `tests/integration/test_chart_switch_api.py`（先例：[test_explanation_chart_wiring.py](../tests/integration/test_explanation_chart_wiring.py) 的产物/事件断言风格）；导出跟随回归 1 条 | 现有 fixture/夹具、TestClient 先例；前端 `npm run build` + 实机清单 |

### 4.2 接口契约（草案）

```
GET /api/v1/runs/{run_id}/chart

200（有图）:
{
  "run_id": "...",
  "available": true,
  "chart_type": "line",            # 当前类型（自动选型或上次切换结果）
  "default_type": "line",           # 自动选型的默认类型（前端标注「默认」按钮）
  "is_default": true,               # 是否为自动选型的默认类型
  "artifact_id": "...",             # 图片下载走 GET /api/v1/artifacts/{id}
  "title": "...", "x_column": "...", "y_columns": [...],
  "result_hash": "...",             # 与表格 result_hash 一致（同源证明）
  "switchable": { "bar": true, "line": true },   # 各类型当前是否可选
  "reasons": { "line": null, "bar": "类别过多…" } # 不可选时的可读原因（可空）
}
200（无图）: { "run_id": "...", "available": false, "reason": "skipped|single_row|no_numeric|no_x" }
404: RUN_NOT_FOUND（同既有口径）

POST /api/v1/runs/{run_id}/chart
body: { "chart_type": "bar" | "line" }     # Pydantic Literal，非法值 422

200: 同 GET 200 有图结构（切换成功后）
404: RUN_NOT_FOUND
409: CHART_NOT_AVAILABLE        # EX-048：无图/未到成功终态
422: CHART_TYPE_NOT_SUPPORTED   # EX-049：类型不适合，detail 带原因；产物不动
500: 重绘失败                    # EX-050：保留旧产物
```

- 事件：切换成功写 `chart.switched`（payload：`{"chart_type": "...", "result_hash": "..."}`）。
- 幂等性：同一类型重复切换 = 重绘覆盖同 kind 产物（与导出覆盖行为一致），无副作用累积。

### 4.3 前端交互（结果区图表页签）

1. run 到 `SUCCEEDED` → 结果区出现「表格 / 图表」页签；进入图表页签时请求 `GET /runs/{id}/chart` → `<img src="/api/v1/artifacts/{artifact_id}?t=时间戳">` 展示。
2. 页签内切换控件：「柱状图」「折线图」两个按钮；当前类型高亮，自动选型的类型旁标「默认」；`switchable[type]=false` 的按钮置灰并带原因提示（title/hint）。
3. 点击切换 → `POST /runs/{id}/chart` → 成功则刷新图片（换 artifact_id / 时间戳）；422 则就地显示原因文案、保留当前图；409/500 显示可读提示，表格结果不受影响。
4. 无图（`available=false`）→ 图表页签显示 FR-041 口径说明（"单行汇总或无数值字段，未生成图表"），无切换控件。
5. 切换后点「导出」→ PNG 链接指向替换后的产物，天然与页面一致。

---

## 5. 任务拆分（可独立验收）

### DP-063 图表类型内核（零 API）

- **输入/输出**：`build_chart_spec(result, chart_type: ChartType | None)` → ChartSpec（覆盖生效或自动选型不变）；`switch_block_reason(spec, chart_type) -> str | None`（None=可画，str=拒绝原因文案）。
- **业务规则**：BR-051（重绘同源）、BR-052（确定性判定）；规则矩阵以 Q1 拍板结果为准（阈值等参数写为模块常量，不过度配置化）。
- **异常**：无图场景返回 None 的既有口径零变化。
- **TDD 测试设计（先红后绿）**：扩展 `tests/unit/test_chart_spec.py`——
  1. `chart_type="line"` 覆盖 text-x 自动 bar 的场景，spec.chart_type == "line"，labels/series 与自动版完全一致（同源）；
  2. `chart_type="bar"` 覆盖 date-x 自动 line 的场景，同上；
  3. `chart_type=None` 行为与现状逐字一致（回归锁定）；
  4. 拒绝规则矩阵：边界值（阈值 / 阈值+1）、两类拒绝原因文案非空、可画时返回 None；
  5. 单行/无数值列/无 x 列仍返回 None（FR-041 口径不漂移）。
- **验收条件**：上述测试先失败→实现→全部通过；零 API 调用。

### DP-064 API 端点 + 产物替换（零 API）

- **接口契约**：§4.2；产物替换复用 RunRepository 先删后插（同 kind 一行）+ `chart.switched` 事件。
- **TDD 测试设计**：`tests/integration/test_chart_switch_api.py`——
  1. GET 有图契约（available/chart_type/is_default/artifact_id/switchable/result_hash）；
  2. GET 无图 run → `available=false` + reason；run 不存在 → 404 同既有错误体口径；
  3. POST 成功：产物被替换（旧 id 失效、新 id 可下载 PNG）、metadata.source_result_hash == 表格 result_hash、`chart.switched` 事件落库；
  4. POST 同类型重复切换幂等（仍一行产物、可下载）；
  5. POST 不适合类型 → 422 带原因、**产物未被改动**（旧 id 仍可下载）；
  6. POST 无图 run → 409；
  7. 回归联动：切换后走导出流程，png_artifact_id == 新产物 id（FR-044 跟随）。
- **验收条件**：先红后绿；既有 chart 相关测试（test_explanation_chart_wiring / test_export_consistency / test_chart_spec）零回归。

### DP-065 前端图表页签 + 切换控件

- **变更**：`ResultChart.vue` 新组件；AnalysisView 结果区页签结构（Q2=A 时）；runs.ts API 封装；img 缓存刷新；拒绝/异常就地提示。
- **验收条件**：`npm run build` 通过；实机清单（沿用 DP-056/061 模式）：
  1. 成功 run 图表页签显示 PNG 且与导出 PNG 一致、默认类型有标注；
  2. 切换类型后图表重绘、表格数值不变（同一 result_hash 展示）；
  3. 命中不适合规则时提示原因并保留当前图（不强行绘制）；
  4. 无图 run 显示 FR-041 口径说明、无切换控件；
  5. 切换后导出 PNG 与页面显示一致；
  6. 刷新页面后图表保持切换后的类型（产物已落库）。

### DP-066 回归、AI Evals 结论与文档同步

- 全量 pytest（基线 1043 passed，允许新增后总数上升、零失败）。
- 导出跟随回归已在 DP-064-7 覆盖；如需补 1 条端到端断言并入集成测试。
- AI Evals 结论登记：**本轮零模型调用、零提示词变更，黄金问题集与评估口径不动**（图表切换是确定性渲染，不影响 NL2SQL（自然语言转 SQL）/澄清/解释任何概率性环节）；在 progress.md 记录该结论，不新增黄金用例。
- 文档同步：03-PRD（FR-042 状态→已实现，含验收证据链接）、04-UX（P-04「表格/图表页签」落地增补 + FR-042 状态更新）、07-development-plan（进度表）、progress.md、decision-log.md（Q1～Q3 → DEC-20261209-61～63）。

---

## 6. 测试与评估汇总

| 类型 | 内容 | 时机 |
|---|---|---|
| 单元测试 | DP-063 覆盖/回归/拒绝规则矩阵（≥5 组） | 开发中，零 API |
| 契约/集成测试 | DP-064 端点契约、产物替换、422 不动产物、导出跟随 | 开发中，零 API |
| 前端验收 | npm build + 6 项实机清单 | DP-065 收尾 |
| 回归 | 全量 pytest 零失败 + 既有 chart/export 测试零漂移 | DP-066 |
| AI Evals | **无需新增**：零模型调用、零提示词变更；黄金集 39 题不动（结论登记于 progress.md） | DP-066 |

---

## 7. 决策问题（2026-12-09 负责人已拍板，均选 A；DEC-20261209-61）

> 拍板结果：Q1=A（仅限柱状图过密拒绝，阈值 30）、Q2=A（表格/图表页签）、Q3=A（仅当前结果生效，不记住偏好）。

- **Q1 「数据不适合所选图表」的判定规则**（决定 BR-052 规则矩阵）：
  - **A.（建议）双向可切换，仅一条拒绝规则**：柱状图在 x 轴类别数 > 30 时拒绝（提示"类别过多，柱状图不可读，建议折线图"）；折线图始终可画（能出图即 ≥2 个点）；默认建议保持现状（date→折线、text→柱状）。
  - B. 按数据形态严格限制：x 为日期列才可选折线图；x 为文本分类列时折线图置灰（提示"分类数据不适合折线图"）；柱状图始终可画。防"分类数据画成假趋势线"的误读，但分类数多时用户两头受限。
  - C. 无拒绝规则，两种始终可切换；PRD 验收 2 的"不适合"仅由无图场景兜底。实现最简，但贴合 PRD 验收 2 程度最弱。
  - > 大白话：切换时什么情况下"不让画"？A 是"只有柱子太多挤成一团时不让画柱状图"；B 是"文字分类的数据不让你画折线图，怕你看成趋势"；C 是"想画啥画啥"。我建议 A——真正画出来没法看的只有"柱子太多"这一种情况，用户自由度也最大。阈值 30 是可读性经验值（超过 30 根柱子在一张图里基本看不清），可以再调。

- **Q2 图表展示形态**（决定 §4.3 结果区结构）：
  - **A.（建议）结果区改「表格 / 图表」页签**：完全按 04-UX 设计稿 P-04 的"表格/图表页签"落地，表格默认页签、图表独立页签，切换控件在图表页签内。
  - B. 图表直接内嵌在表格下方同屏：不用页签，滚动即见图；但结果区变长，与 UX 设计稿不一致。
  - > 大白话：图表放在哪？A 是"结果区顶上加两个标签页，点'图表'才看图"（跟设计稿一致）；B 是"图直接垫在表格下面，往下滚就看到"。我建议 A，跟当初 UX 设计稿对齐，页面也更干净。

- **Q3 切换的生效范围**（决定 BR-053 之外的偏好行为）：
  - **A.（建议）只作用于当前这一次结果**：切换只换当前 run 的图表；下一条新问题的结果仍按数据形态自动选默认类型；不记住偏好（非目标已列）。
  - B. 会话内记住偏好：切换后，同会话后续新结果优先用上次选的类型（数据不适合时自动降级为默认并提示）。
  - > 大白话：你把图切成柱状图后，下一次提问的结果图是"恢复默认自动选"（A），还是"接着用你上次选的柱状图"（B）？我建议 A，行为最简单可预测，也不用加记忆逻辑。

---

## 8. 风险与对策

| 风险 | 对策 |
|---|---|
| Matplotlib 渲染在切换请求中同步执行，类别多时 PNG 可读性差 | 本地单用户场景渲染在百毫秒级可接受；拒绝规则（Q1）挡住最不可读的柱状图过密场景；折线图 x 标签沿用现有 rotation=30（倾斜 30 度）处理 |
| 替换产物后旧 PNG 被覆盖（同路径 exports/{run_id}/chart.png），无历史图表版本 | 与既有导出覆盖行为一致，属既定口径；切换历史由 `chart.switched` 事件审计，不承诺图形文件版本回滚 |
| 前端图表页签改动触碰结果区现有布局（反馈栏/截断提示等） | 页签只包表格与图表两个子区，反馈栏/截断提示/工具栏留在页签外；实机清单逐项回归现有结果区行为 |
| 被误认为"扩大功能范围"（图表展示位是新增可见 UI） | §1.2 已论证为 FR-042 验收前提且只做最小 PNG 展示；若负责人认为展示位应另立任务，可拆出 DP-065 前置半段单独验收 |

---

## 9. 本轮验收结果（2026-12-09，全部为实测证据）

### DP-063 图表类型内核 ✅

- TDD 先红后绿：`tests/unit/test_chart_spec.py` 先因 `ImportError: cannot import name 'switch_block_reason'` 失败（红），实现 `chart_spec.py`（`build_chart_spec` 增加 chart_type 覆盖参数 + `switch_block_reason` 纯函数 + `_BAR_MAX_CATEGORIES = 30`）后 **15 passed**（既有 10 条零漂移 + 新增 5 条：覆盖 line/bar 同源、None 自动选型回归、30/31 边界拒绝矩阵、折线图永不拒绝）。

### DP-064 API 端点 + 产物替换 ✅

- TDD 先红后绿：`tests/integration/test_chart_switch_api.py` 先 8 failed（端点缺失，红），实现 `GET/POST /api/v1/runs/{run_id}/chart`（[runs.py](../src/datapilot/api/runs.py)）+ `ChartService.generate_chart` chart_type 参数（metadata 增记 is_default/switched_at）后 **8 passed**（GET 契约含 default_type/switchable/result_hash 同源、无图 reason=single_row、切换产物替换+旧 id 404+chart.switched 事件、同类型幂等、31 类种子 422 且产物不动、无图 409、404 口径、导出 png_artifact_id 跟随新产物）。
- **真实数据 API 级验证**（零模型调用，历史 run）：437 行 run（9b73131f）GET 默认 line/bar 置灰；POST bar → **422「数据类别过多（437 类，上限 30 类），柱状图不可读，建议折线图」**；POST line → 200 幂等；切换后 GET 持久化为 line。单行 run（0aeaeb87）→ `available=false, reason=single_row`。

### DP-065 前端图表页签 + 切换控件 ✅

- `npm run build` 通过（chunk 体积告警为既有现象）。
- 实机验收清单（浏览器实测，真机运行；共 4 次模型调用）：
  1. **图表页签显示与默认标注 ✅**：「各业务大类的销售数量」（6 行）→ 「表格/图表」双页签；图表页签 PNG 1500×900，柱状图按钮带「默认」标注。
  2. **切换重绘、数值不变 ✅**：点击折线图 → 图片 alt 由「数量合计 按 业务大类 分布图」变「…趋势图」、src 时间戳更新、无错误提示；表格数值与切换前基线逐行一致（服装鞋帽/23085 等 6 行）。
  3. **不适合提示（首轮发现缺口→修复→复验 ✅）**：「按天查看销售数量」（437 行）默认折线图；首轮实测仅按钮置灰、页面无可见原因文案——**不满足 FR-042 验收 2「提示限制」**，修复为切换控件下方可见提示；复验：可见文案「柱状图不可用：数据类别过多（437 类，上限 30 类），柱状图不可读，建议折线图」，图表保持折线图未被强绘。
  4. **无图说明 ✅**：「销售数量合计是多少」（单行 94883）→ 图表页签显示「未生成图表 / 结果为单行汇总或数据点不足…」，无切换控件。
  5. **导出跟随 ✅**：切换折线图后导出，「图表 PNG」链接指向的 artifact 与页面图表同一产物（image/png 1500×900 有效下载）。
  6. **刷新持久化 ⚠️ 如实记录**：F5 刷新后 UI 会话不恢复结果（**既有 SPA 行为**，本功能前即如此，非本轮引入）；产物级持久化由 API 级验证确认（切换后 GET 持久化为切换类型）。真实用户场景可从执行记录审计切换事件（chart.switched 已落库）。

### DP-066 回归、AI Evals 结论与文档 ✅

- 全量回归 **1056 passed 零失败**（基线 1043 + 新增 13：内核 5 / 接口 8）；既有 chart/export 测试零漂移。
- **AI Evals 结论：本轮无需新增评估**——零模型调用（实机验收除外，共 4 次真实调用）、零提示词变更、黄金问题集 39 题不动；图表切换是确定性渲染，不触碰意图解析/澄清/解释任何概率性环节。
- 文档同步：本文件 §9、03-PRD（FR-042 状态→已实现）、04-UX（FR-042 行落地说明）、07-development-plan、progress.md、decision-log.md（DEC-20261209-61）。
- 已知限制（如实留档）：EX-050 渲染失败保留旧图路径沿用既有降级口径，实机未自然触发（代码级保证 + 422/409/404 异常路径已测）；类别数阈值 30 为可读性经验值，如需调整改 `chart_spec._BAR_MAX_CATEGORIES` 常量。
