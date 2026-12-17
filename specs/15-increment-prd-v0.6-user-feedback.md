# 15 本轮增量 PRD / Spec（V0.6 用户反馈 FR-053）

- 文档状态：**已确认**（2026-12-08 负责人确认按方案开发，Q1～Q5 全部按建议执行，DEC-20261208-47）
- 编写日期：2026-12-08
- 版本目标：V0.6「用户反馈」——落实 PRD FR-053（P1，已确认进入 V1.1）
- 输入依据：[03-PRD.md](../docs/03-PRD.md)（FR-053、FR-052、US-10、BR-011、§0.4 编号体系）、[05-architecture.md](../docs/05-architecture.md)（§7.3 `feedback` 扩展表预留位）、[14-increment-prd-v0.5-query-retry.md](./14-increment-prd-v0.5-query-retry.md)（增量规格模板、DP 编号已用至 DP-042）、2026-12-08 代码调研（结论见 §1.3）
- 编号规则：沿用 PRD §0.4 前缀体系；本轮任务 DP-043～DP-046；新增业务规则 BR-034～BR-036、异常场景 EX-031～EX-034。每个任务给出 SpecDD（规格驱动开发：先写可评审规格再写代码）必备字段与 TDD（测试驱动开发：先写会失败的测试再写实现）测试设计。
- 本文档为**增量 PRD**：只描述本轮变更；未涉及的既有需求（FR/NFR/BR/SEC/EV/EX 全量）保持有效。

---

## 1. 与核心产品价值、现有流程的关系

### 1.1 功能定位判断

| 维度 | 判断 |
|---|---|
| 与核心价值的关系 | DataPilot 核心价值是「可信经营分析」。FR-053 属于**信任层**（PRD §5.1「来源与审计」FR-050～054）：用户对结果标记「有用/无用」并选原因，是**用户侧对结果质量的确认信号**，为后续改进（口径错→指标配置问题、数据错→数据质量问题、答非所问→意图理解问题）提供归因素材。它是**记录型功能**：只收集与展示评价，不改变任何查询、结果与解释行为 |
| 与现有流程的关系 | 挂在主流程第 9～10 步「展示表格/图表/口径 → 追问或导出」之后的**旁路**：结果展示后用户可选做一次评价，评价关联 run（一次问答运行）并进入执行记录。**不改动主流程任何一步**，不评价也能正常使用全部功能 |
| 是否改变产品定位/用户角色 | 否。不新增用户、不新增场景；评价者仍是同一个提问-查数闭环的使用者 |
| 是否跨模块架构调整 | **不需要架构调整**，但触达 4 个既有扩展点（见 §4.3）：①元数据库新增一张 `feedback` 表（05-architecture §7.3 预留的 V1.1 扩展位，走既有迁移机制）；②run 仓储与 API 增加反馈读写（只增不改）；③分析页结果区加评价控件；④执行记录列表加反馈列。**AI 链路（提示词/模型网关/编排器/QueryWorker）零改动** |
| 流程结论 | **按增量流程执行（本文件即增量 PRD/Spec）**，不切换完整迭代；因涉及可评价范围、重复提交口径等取舍，§7 的 Q1～Q5 需负责人拍板后才开发 |

### 1.2 为什么值得做（真实问题，非臆造）

| 问题 | 现状行为（2026-12-08 代码核实） | 后果 |
|---|---|---|
| 用户发现结果口径错/数据错，无处反馈 | 结果区只有「查看证据 / 导出」（[AnalysisView.vue](../frontend/src/views/AnalysisView.vue#L286-L298)），评价无入口 | 错误结果被静默吞下，无法归因（是指标配置问题还是意图理解问题），EV-002/EV-003 类指标无用户侧数据来源 |
| PRD 已承诺 FR-053 但未实现 | 全库检索无任何 feedback 表/接口/组件 | FR-053（P1，V1.1 承诺）验收两条均未满足；V1.1 范围（07-development-plan §尾）中该项缺口 |
| 执行记录无法区分"结果被认可/被否定" | `GET /runs` 列表无评价字段（[run_repository.py](../src/datapilot/repositories/run_repository.py#L162-L218)） | 复盘时只能看成功/失败状态，看不到"成功但答非所问"这类软性失败 |

### 1.3 现状调研结论（2026-12-08，实证）

1. **PRD 口径已定**：FR-053「用户可以对结果标记'有用/无用'，并选择原因（口径错、数据错、答非所问、其他）」；验收 2 条：①点击"无用"选原因提交 → 记录反馈并关联执行记录；②未选原因 → 允许提交但标记"未分类"。02-product-positioning 明确**文字反馈、反馈闭环与评估在 V1.1 之后**（非本轮）。
2. **架构预留位已定**：[05-architecture.md](../docs/05-architecture.md) §7.3「`feedback`：运行、评价、原因、时间」归属 FR-053（V1.1），属**既定扩展**而非新发明。
3. **迁移机制可直接复用**：`infrastructure/db/migrations/` 现有 0001～0006，版本化校验和 + 失败原子回滚 + 启动自动执行（[migrations.py](../src/datapilot/infrastructure/db/migrations.py)）；新增 0007 一个 SQL 文件即可，**符合既有迁移约定**。
4. **run 仓储/API 扩展点现成**：`RunRepository` 已有参数化 SQL + 列白名单约定；`GET /runs`（脱敏列表）与 `GET /runs/{id}`（详情）均为**只增不改**扩展（加字段不影响既有消费方）；POST 子资源先例 = `POST /runs/{id}/exports`（[exports.py](../src/datapilot/api/exports.py)）。
5. **状态机零改动**：可评价状态（SUCCEEDED/EMPTY）是既有终态（[run_state.py](../src/datapilot/domain/runs/run_state.py#L31-L39)），反馈是 run 终态后的旁路写入，不触发任何状态迁移。
6. **AI 链路零接触**：反馈是纯确定性（deterministic，程序可完全决定）功能——枚举值校验、存储、展示全由程序完成，**大模型零参与**，不动提示词、不进 `context_json`、不改查询链路（BR-035 钉死）。
7. **测试基线**：**853 passed 零失败**（FIX-05 收尾实测，progress §13 口径）；黄金集 30/30（qwen3.8-flash @ intent.parse_intent v8）。集成测试先例：[test_run_history.py](../tests/integration/test_run_history.py)（列表 API）、[test_analysis_run.py](../tests/integration/test_analysis_run.py)（run 全链路）。

---

## 2. 功能范围与非目标

### 2.1 本轮范围

| 任务编号 | 事项 | 类型 | 性质 | 优先级 |
|---|---|---|---|---|
| DP-043 | `feedback` 表迁移（0007）+ run 仓储反馈读写（upsert/get）+ 单元与迁移测试 | 数据层 | 新增 | P0 |
| DP-044 | FeedbackService（状态闸门 + 归一化 + 审计事件）+ API（POST 反馈、run 详情/列表带反馈字段）+ 集成测试 | 服务/API | 新增 | P0 |
| DP-045 | 前端：分析页结果区评价控件（有用/无用 + 原因点选）+ 执行记录列表反馈列 + 前端构建 | 功能 UI | 修改 | P0 |
| DP-046 | 全量回归 + 文档同步（PRD/UX/架构/测试计划/progress/decision-log/README/本文档 §9 回填） | 验收与文档 | 修改 | P0 |

### 2.2 非目标（明确不做）

- **不做文字反馈**：不提供自由文本输入框（02-product-positioning 明确文字反馈在 V1.1 之后；且自由文本引入内容安全与存储口径问题，本轮范围外）。
- **不做反馈统计看板/反馈闭环报告**：只记录与展示单条评价，不做汇总分析（后续版本评估看板 FR-054/EV 范畴）。
- **不把反馈接入 AI 链路**：反馈不进提示词、不影响后续查询/澄清/解释行为、不做"差评自动重查"（BR-035）。
- **不做反馈导出**（FR-054 审计导出是 P2 独立需求）。
- **不做删除反馈/反馈历史多版本**：口径见 Q2（覆盖式，最后一次为准）。
- **不做执行记录列表页的快捷评价**：评价入口只在分析页结果区（避免误触；列表页只展示）。
- **不改主流程、状态机、安全模型、提示词、模型网关、QueryWorker、导出链路**。

---

## 3. 增量 Spec（SpecDD 规格）

### 3.0 术语

| 术语 | 说明 |
|---|---|
| 反馈（feedback） | 用户对一次问答运行（run）结果的评价记录：评价（有用/无用）+ 原因（可选枚举）+ 时间 |
| 评价（rating） | 二值枚举：`useful`（有用）/ `useless`（无用），对应 PRD「有用/无用」标记 |
| 原因（reason） | 「无用」时可选的归因枚举：`metric_error`（口径错）/ `data_error`（数据错）/ `irrelevant`（答非所问）/ `other`（其他）；未选择时记 `unclassified`（未分类）；「有用」时原因不适用（存 NULL） |
| 可评价状态 | 允许提交反馈的 run 状态集合，见 Q1（建议：SUCCEEDED / EMPTY，即"出了结果"的终态） |
| 覆盖式提交（upsert） | 同一 run 至多一条反馈记录，重复提交覆盖旧值并刷新更新时间，不保留历史版本（见 Q2） |

### 3.1 FR-053 用户反馈（P1，本轮实现）

- **需求编号**：FR-053（PRD 既有，本轮细化）；关联 FR-052（执行记录）、US-10、BR-011（反馈不产生任何数字，仅记录评价）。
- **适用范围**：run 进入可评价终态之后的旁路操作；不改变 run 状态与任何分析产物。
- **输入/输出**：
  - 输入：`rating`（useful/useless）+ 可选 `reason`（枚举）。
  - 输出：反馈记录（run_id、rating、reason、created_at、updated_at），关联执行记录可查；run 详情与执行记录列表携带反馈字段。
- **业务规则**：

| ID | 规则 |
|---|---|
| BR-034 | 反馈仅接受**枚举值**：rating ∈ {useful, useless}，reason ∈ {metric_error, data_error, irrelevant, other, unclassified}；一切非法值由程序拒绝（422），不入库、不猜测映射；「无用」未选原因 → 记 `unclassified`（PRD 验收 2）；「有用」reason 固定 NULL（不适用） |
| BR-035 | 反馈是**只读旁路记录**：不进入提示词、不改变查询/澄清/解释/导出任何行为，不影响后续提问；同一 run 反馈前后，结果与证据**逐字节不变**（不触发任何重算） |
| BR-036 | 反馈**可追溯**：记录绑定 run_id，保留 created_at/updated_at；提交时写一条 `feedback.submitted` 审计事件（run_events，含 rating/reason 枚举，脱敏）；执行记录列表与 run 详情可查反馈 |

- **异常与安全边界**：

| ID | 场景 | 检测 | 系统行为 | 用户提示 |
|---|---|---|---|---|
| EX-031 | 对不存在的 run 提交反馈 | run 查询为空 | 404 RUN_NOT_FOUND，不创建记录 | 运行不存在 |
| EX-032 | 对非可评价状态（运行中/拒答/失败/超时等，按 Q1）提交反馈 | 状态闸门校验 | 409 FEEDBACK_NOT_AVAILABLE，不创建记录 | 当前状态不允许评价 |
| EX-033 | rating/reason 为非法值（枚举外、类型错误） | Pydantic + 服务端枚举双重校验 | 422 拒绝，不入库 | 评价/原因取值不合法 |
| EX-034 | 同一 run 重复提交 | upsert | 覆盖旧值（Q2=A），更新 updated_at，不报错、不新增行 | 提示"反馈已更新" |

  - SEC（安全）关联：反馈**无自由文本**（纯枚举），零提示注入（prompt injection，用输入诱导模型改行为）面、零 XSS（跨站脚本，存恶意脚本进页面）面；SQL 全参数化（沿用仓储约定）；事件与日志只记枚举值（SEC-007 脱敏天然满足）。
  - AI 边界：反馈的校验、存储、展示全部是确定性程序（AI-000 分工原则）；**大模型零参与**，无新增模型调用、无提示词变更。

- **验收标准（GWT）**：
  - Given 一次 SUCCEEDED 的查询结果，When 用户点击「无用」并选择原因提交，Then 系统记录反馈并关联该执行记录，执行记录列表可见「无用 + 原因」。
  - Given 用户点击「无用」但未选择原因，When 提交，Then 允许提交，原因标记为「未分类」。
  - Given 用户点击「有用」，When 提交，Then 记录「有用」，不需要选择原因。
  - Given 一次已提交反馈的 run，When 用户再次提交不同评价，Then 反馈被覆盖为最新值（Q2=A），执行记录展示最新值。
  - Given run 处于运行中/拒答/失败/超时状态（按 Q1 口径），When 提交反馈，Then 409 拒绝并说明原因。
  - Given 反馈已提交，When 用户重新查看同一结果/证据/导出，Then 一切分析产物与提交前一致（BR-035）。

---

## 4. 增量技术方案

### 4.1 数据结构（05-architecture §7.3 预留位落地，新增迁移 0007）

```sql
CREATE TABLE feedback (
    id          TEXT PRIMARY KEY,
    run_id      TEXT NOT NULL UNIQUE REFERENCES runs(id),
    rating      TEXT NOT NULL CHECK (rating IN ('useful', 'useless')),
    reason      TEXT CHECK (reason IN
        ('metric_error', 'data_error', 'irrelevant', 'other', 'unclassified')),
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);
CREATE INDEX idx_feedback_run_id ON feedback(run_id);
```

- `run_id UNIQUE` = 覆盖式提交（一 run 一条）的结构保证（Q2=A）；`reason` 允许 NULL（「有用」不适用）。
- 迁移走既有版本化校验和机制（[migrations.py](../src/datapilot/infrastructure/db/migrations.py)），文件 `0007_add_feedback.sql`，失败原子回滚、启动自动执行；**无既有表改动，无数据迁移**。

### 4.2 接口设计（只增不改）

| 接口 | 方法 | 变化 |
|---|---|---|
| `/api/v1/runs/{run_id}/feedback` | POST | **新增**。body `{rating, reason?}` → upsert，返回反馈记录；404/409/422 见 EX-031～033 |
| `/api/v1/runs/{run_id}` | GET | **只增**：响应增 `feedback: {rating, reason, created_at, updated_at} | null` |
| `/api/v1/runs`（列表） | GET | **只增**：items 增 `feedback_rating`、`feedback_reason`（中文标签由前端映射）；脱敏口径不变（枚举值无敏感内容） |

### 4.3 受影响模块矩阵

| 层 | 文件 | 改动 | 复用 |
|---|---|---|---|
| 数据库 | 新增 `infrastructure/db/migrations/0007_add_feedback.sql` | 新增 | 迁移版本化校验和/原子回滚机制原样 |
| 仓储 | `repositories/run_repository.py`：增 `upsert_feedback`/`get_feedback`/`list_runs` 联查反馈字段 | 扩展 | 参数化 SQL、列白名单、事务上下文原样 |
| 服务 | 新增 `services/feedback_service.py`（状态闸门 + 枚举归一化 + upsert + `feedback.submitted` 事件） | 新增 | `RunService`/`RunRepository`、`connect_metadata`/`transaction` |
| API | `api/runs.py`：增 `POST /runs/{id}/feedback`；`_run_state_response` 与列表响应增反馈字段（只增不改） | 扩展 | `ApiError` 错误口径、FastAPI Pydantic 校验 |
| 前端 | `api/runs.ts`（类型 + submitFeedback）、`AnalysisView.vue`（结果区评价控件 + 原因点选弹层）、`RunHistoryView.vue`（反馈列） | 修改 | Element Plus 现有组件（el-check-tag/el-radio 等），零新增依赖 |
| AI 链路 | **零改动**：提示词、模型网关、编排器、QueryWorker、QueryPolicy 全部不动 | 无 | — |
| 测试 | 新增 `tests/integration/test_feedback.py`；扩展 `tests/integration/test_migrations.py`、`tests/integration/test_run_history.py`（列表带反馈字段断言） | 新增/扩展 | 既有测试夹具与 FastAPI 测试客户端 |
| 文档 | `03-PRD.md`（FR-053 状态回写）、`04-UX-design.md`（评价交互）、`05-architecture.md`（§7.3 落地标记）、`08-test-plan.md`、`progress.md`、`decision-log.md`、README（测试计数）、本文档 §9 | 修改 | 既有文档体系 |

### 4.4 状态闸门与并发口径

- 可评价状态集合收敛为服务端常量 `RATEABLE_STATES`（Q1 定值），API 层不重复硬编码——闸门只有一处，测试钉住矩阵。
- upsert 在单事务内「查旧值 → 插入或更新」，`run_id UNIQUE` 约束兜底并发重复提交（本地单用户场景并发极低，不做额外锁）。
- `feedback.submitted` 事件用 `RunRepository.append_event`（与 `generation.retry`/`chart.generated` 同机制），`from_state/to_state` 为 NULL（不涉及状态迁移）。

### 4.5 AI 链路说明（本轮无 AI Evals 必要性论证）

- 反馈功能**不触达任何模型调用与提示词**（BR-035、§4.3）：无新提示词变量、无网关参数、无编排改动 → 黄金问题集回归（针对意图解析行为）**不受影响，本轮不需要跑**（见 Q5，负责人可选择加跑一次求稳）。
- 评估口径：本轮以**全量回归 853+ 全绿** + 集成测试证据为验收；不虚构 AI 效果结论。

---

## 5. 测试设计（TDD，随规格同步生成）

| 任务 | 测试文件（拟） | 用例覆盖（正常/边界/异常/安全） |
|---|---|---|
| DP-043 | `tests/integration/test_migrations.py`（补）+ `tests/unit/test_feedback_service.py`（仓储部分） | 迁移：0007 应用成功、重复应用幂等（idempotent，重复执行不出错）、checksum 校验仍生效；仓储：upsert 插入/覆盖、get 不存在返回 None、列表联查字段正确；边界：reason=NULL（有用）、unclassified（无用未选）；安全：非法枚举值被 CHECK/服务层拒绝不入库 |
| DP-044 | `tests/integration/test_feedback.py`（新增） | 正常：SUCCEEDED 提交有用/无用（带原因/未分类）→ 200 + 详情/列表可见；边界：重复提交覆盖（updated_at 变化、行数仍 1）；异常：404（不存在）、409 状态闸门**全矩阵**（CREATED/PARSING/EXECUTING/REFUSED/TIMED_OUT/FAILED/PENDING_CLARIFICATION 各一）、422 非法枚举；安全：提交反馈后再次拉取 result/evidence 与提交前一致（BR-035 同源不变断言）、事件 payload 只含枚举值 |
| DP-045 | 前端无自动化（实机验收清单）+ `npm build` | 清单见 §6.2；API 契约字段断言由 DP-044 集成测试携带 |
| DP-046 | 全量 `pytest tests/ -q` | 存量 853 全绿 + 新增；README 计数口径同步 |

> TDD 顺序：DP-043/044 严格「先红后绿」（测试先失败 → 实现 → 通过，保留证据）；禁止修改测试期望值迁就实现（AGENTS 红线）；关键断言（状态闸门矩阵、覆盖式 upsert）做变异检查（临时改错实现/期望值 → 变红 → 还原）并留存证据。

---

## 6. 验收标准（整轮）

### 6.1 整轮验收

| 类型 | 验收项 | 通过条件 |
|---|---|---|
| 正常 | 全量回归 | `pytest tests/ -q` 全绿（存量 853 + 新增），0 failed 0 skipped |
| 正常 | 功能 GWT | §3.1 六条验收标准逐条留证 |
| 正常 | 前端构建 | `npm build` 通过 |
| 边界 | 状态闸门矩阵 | 非可评价状态提交反馈 100% 拒绝（409），可评价状态 100% 放行 |
| 边界 | 覆盖式提交 | 同一 run 多次提交后仍只有 1 条记录，值为最后一次 |
| 失败 | 契约只增不改 | run 详情/列表既有字段与结构零变化（老消费方兼容） |
| 失败 | 测试有效性 | 关键断言做变异检查（临时改错→变红→还原），留存证据 |
| 门槛 | 安全不变量 | 无自由文本入库（枚举白名单）；SQL 全参数化；无密钥入日志；危险 SQL/越界拦截回归仍 100% |
| AI Evals | 黄金回归 | 本轮 AI 链路零改动，默认不跑（Q5）；若负责人要求则跑 30/30 基线对照，不劣化为门槛 |

### 6.2 实机验收清单（DP-045）

> **点验结果：2026-12-08 负责人实机点验 8 项全部通过**（原文清单保留如下）。

1. 提问得到 SUCCEEDED 结果 → 结果区出现「有用 / 无用」评价控件。
2. 点「无用」→ 出现原因点选（口径错/数据错/答非所问/其他）→ 提交成功并显示「已反馈：无用 · 口径错」。
3. 不选原因直接提交「无用」→ 成功并显示「已反馈：无用 · 未分类」。
4. 点「有用」→ 直接成功，无需选原因。
5. 再次提交不同评价 → 覆盖为最新（提示"反馈已更新"），执行记录列表同步显示最新值。
6. 执行记录列表页：有反馈的记录显示评价与原因标签，无反馈显示「-」。
7. 拒答/失败/超时的结果卡片处**不出现**评价控件（或出现但禁用并提示，按 UX 定稿）。
8. 提交反馈后重新查看证据/导出 → 内容与提交前一致。

---

## 7. 关键问题与确认结论（Q1～Q5）

| # | 问题 | 选项 | 建议 |
|---|---|---|---|
| Q1 | 哪些 run 状态允许评价？（BR 可评价状态） | A. 仅出结果的终态：SUCCEEDED + EMPTY（PRD「对**结果**标记」字面口径） B. 全部终态：A + REFUSED/FAILED/TIMED_OUT（拒答/失败也能评价"无用"） | **A**（FR-053 原文是"对结果"；B 的"答非所问"归因对拒答/失败已有错误码体系承载，扩进来变相扩范围） |
| Q2 | 同一 run 重复提交的口径？ | A. 覆盖式（一 run 一条，最后一次为准，记 created_at/updated_at） B. 提交后不可修改 C. 保留历史多条记录 | **A**（"标记"语义天然覆盖式；B 用户点错无法改，体验差；C 引入版本历史与展示口径复杂度，收益低） |
| Q3 | 「无用」原因选择是单选还是多选？ | A. 单选（口径错/数据错/答非所问/其他） B. 多选 | **A**（PRD 列 4 类扁平原因；单选交互一步完成，归因统计口径干净；多选是展示与统计的扩范围） |
| Q4 | 反馈展示位置？ | A. 分析页结果区评价控件 + 执行记录列表反馈列 + run 详情反馈字段（三处，推荐） B. 仅分析页评价，不进执行记录列表 | **A**（FR-053 验收 1 明确"关联执行记录"，列表可见才算关联可见；详情字段为前端状态恢复所需） |
| Q5 | 本轮是否跑 AI 黄金回归（30 例，产生 API 费用）？ | A. 不跑（AI 链路零改动，黄金回归不受影响；以全量回归为门槛） B. 加跑一次求稳 | **A**（§4.5 论证：无提示词/网关/编排改动；若实机发现异常行为再补跑并记录） |

> **大白话**：这份规格要你拍板 5 件事。
> ①什么样的回答才允许打"有用/无用"？我建议：只有真的查出数据的回答（包括"查了但没数据"）才能评价；像"被拒绝回答"、"查询失败"这些不给评价——它们已经有明确的错误提示了，再加评价反而乱。
> ②同一条回答点了两次评价怎么办？我建议：后点的覆盖先点的（一条回答只留一份评价，但记下第一次和最后一次的时间）；也可以选"点完就不能改"，但点错了没法挽回。
> ③选"无用"的原因只能选一个还是可以多选？我建议：一次选一个，简单直接，以后统计"哪类问题最多"也清楚。
> ④评价显示在哪里？我建议：三处——查数结果旁边（打分入口）、执行记录列表（一眼看到哪些回答被打了差评）、回答详情（回显）。只放在查数页的话，"关联执行记录"这条需求就名存实亡了。
> ⑤要不要花钱跑一次 30 道题的 AI 黄金测试？我建议不跑：这轮完全没动 AI 相关的任何部件，AI 不可能因此变笨；万一实机发现不对劲，我们再补跑并记录。
> 你逐条点头或改选项后，我按 DP-043→DP-046 的顺序开发，每步带真实测试证据来验收。

---

## 8. 任务清单与执行顺序（每步可独立验收）

| 顺序 | 任务 | 交付物 | 独立验收标准 |
|---|---|---|---|
| 1 | DP-043 迁移 + 仓储 | `0007_add_feedback.sql`、`run_repository` 反馈读写 + 迁移/仓储测试 | TDD 先红后绿证据 + 测试全过；纯数据层，不接 API/UI |
| 2 | DP-044 服务 + API | `feedback_service.py`、`POST /runs/{id}/feedback`、详情/列表反馈字段 + `tests/integration/test_feedback.py` | §3.1 后端侧 GWT 留证；状态闸门矩阵 100% 拦截/放行；契约只增不改断言过 |
| 3 | DP-045 前端评价交互 | `AnalysisView.vue` 评价控件、`RunHistoryView.vue` 反馈列、`api/runs.ts` | `npm build` 通过 + §6.2 实机清单（需你本机点验） |
| 4 | DP-046 回归 + 文档 | 全量回归记录 + progress/decision-log/PRD/UX/05-architecture/08-test-plan/README/本文档 §9 回填 | 计数与文档口径一致；决策记录落档 |

> 任务间以 Git 提交分隔（提交需你明确指令），每步可单独回滚；执行中发现真实缺陷走缺陷流程并记录，不改测试迁就实现；范围外问题只记录、经你批准后才纳入。

---

## 9. 技术方案与执行记录（确认后逐任务回填）

> 技术方案已按 Q1～Q5 确认结论定稿（DEC-20261208-47）：可评价状态 = SUCCEEDED/EMPTY；覆盖式提交（一 run 一条，最后一次为准）；原因单选；展示三处（分析页控件 + 执行记录列表列 + run 详情字段）；本轮不跑 AI 黄金回归。

### 9.1 执行记录（回填）

| 任务 | 结果 | 提交 |
|---|---|---|
| DP-043 | `0007_add_feedback.sql`（feedback 表：run_id UNIQUE 覆盖式 + rating/reason CHECK 枚举 + FK）+ `RunRepository.upsert_feedback/get_feedback` + `list_runs` LEFT JOIN `feedback_rating/feedback_reason`；测试 21 条（迁移 1 + 仓储 10 + 既有 `test_run_repository_list` 夹具对齐完整迁移链）；TDD 先红（13 failed：无 0007/无仓储方法）后绿（29 passed 含存量）；变异检查：覆盖写入 reason 改错 → `test_upsert_feedback_overwrites_existing` 抓出，还原复绿 | c745344 |
| DP-044 | `services/feedback_service.py`（`RATEABLE_STATES` 闸门唯一定义点 + `normalize_reason` 归一化 + `feedback.submitted` 审计事件、单事务）+ `POST /runs/{run_id}/feedback`（Pydantic Literal 第一道 + 服务端 `FeedbackValidationError` 第二道）+ `_run_state_response`/列表响应反馈字段（只增不改）；集成测试 **22 条**（正常 3 / 覆盖 1 / 404 1 / 状态闸门 12（非可评价 10 + 可评价 2）/ 422 2 / BR-035 产物不变 1 / 审计事件 1 / 路由 1）；TDD 先红（22 failed）后绿（22 passed）；变异检查：放行状态闸门 → 闸门矩阵 10 条全部抓出，还原复绿 | cbb44d4 |
| DP-045 | `AnalysisView.vue` 结果区评价控件（有用直提 / 无用弹原因单选，可不选提交记「未分类」/ 已反馈可修改，仅 SUCCEEDED/EMPTY 渲染）+ `RunHistoryView.vue` 反馈列（有用 / 无用·原因）+ `api/runs.ts`（Feedback 类型 + `submitFeedback` + 原因标签映射）+ `stores/run.ts` feedback 字段（**任务边界微调**：轮询同步反馈状态所需，一处字段接线）；`npm build` 通过（仅既有 chunk 体积警告）；实机清单 §6.2 **负责人点验 8 项通过（2026-12-08）** | 36a2009 |
| DP-046 | 全量回归 **886 passed 零失败**（853 基线 + 33：单测 10 / 集成 22 / 迁移 1）；文档同步（PRD FR-053 已实现、04-UX 反馈交互、05-architecture §7.3 落地标记、08-test-plan 矩阵 886 口径 + EX-031～034 + FR-053 追溯、README 886 口径、decision-log DEC-20261208-47、progress §14、本文档 §9.1） | 4e6e9ee（测试）+ 本文档所在文档提交 |

### 9.2 开发前基线（2026-12-08）

- 全量测试基线：**853 passed 零失败**（FIX-05 收尾实测，progress §13 口径）。
- AI Evals 基线：黄金集 **30/30**（qwen3.8-flash @ intent.parse_intent v8）；本轮默认不跑（Q5）。
- 编号基线：DP 已用至 DP-042（本轮 DP-043～DP-046）；BR 已用至 BR-033（本轮 BR-034～BR-036）；EX 已用至 EX-030（本轮 EX-031～EX-034）；DEC 已用至 DEC-20261208-46（本轮从 DEC-20261208-47 起）。
