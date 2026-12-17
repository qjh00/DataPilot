# 23 本轮增量 PRD / Spec（FR-065 评估看板）

- 文档状态：**已实现（2026-12-09）**——§6 Q1～Q4 负责人拍板全按推荐（均 A，DEC-20261209-67）；任务 DP-079～DP-084 全部完成（TDD 先红后绿 49 新增测试，全量 1143 passed 零失败，npm build 通过，实机走查 4 项 PASS）
- 实施标注：① `eval_summary` 采用**全部历史口径**（「最近一次登记」不随时间筛选隐藏，运行/反馈统计仍按 start/end 过滤，DEC-20261209-68）；② 评估登记写路径独立为 `EvalSummaryRepository`（仅 INSERT），`EvaluationRepository` 保持 BR-067 只读契约；③ 接口实测补充：POST /evals/import 返回 201 `{eval_run_id, imported_at}`，GET /evals 返回 `{items, total, limit, offset}`，dashboard 的 `eval_summary.latest` 含 `prompt.prompt_id`/`test_set`/`match_count`/`token_total`/`elapsed_total_ms`/`imported_at` 等草案外补充字段（只增不改）；④ 登记表迁移为 `0010_add_eval_summaries.sql`（按 §4.3 DDL）
- 编写日期：2026-12-09
- 版本目标：FR-065「评估看板」——落实 [03-PRD.md](../docs/03-PRD.md) §15.3 V1.2 清单「评估看板」（该清单中除「更丰富的多轮分析」外的最后一项），并回收 [15-increment-prd-v0.6-user-feedback.md](./15-increment-prd-v0.6-user-feedback.md) §2.2 留下的「反馈统计归评估看板范畴」边界
- 输入依据：[03-PRD.md](../docs/03-PRD.md)（US-10、§13 EV-001～EV-013、§15.3）、[02-product-positioning.md](../docs/02-product-positioning.md)（执行记录行「评估看板、批量回归」）、[05-architecture.md](../docs/05-architecture.md)（§6.1 运行状态机、§12.3 审计与评估分离）、[09-evaluation-report.md](../docs/09-evaluation-report.md)（评估指标口径与发布门槛）、2026-12-09 代码调研（结论见 §1.3）
- 编号规则：沿用 PRD §0.4 前缀体系；本轮新增 **FR-065**；任务 **DP-079～DP-084**（拟定，拍板后定稿）；业务规则 **BR-067～BR-072**；异常场景 **EX-060～EX-063**。每个任务给出 SpecDD（Specification-Driven Development，规格驱动开发：先写可评审规格再写代码）必备字段与 TDD（Test-Driven Development，测试驱动开发：先写会失败的测试再写实现）测试设计
- 本文档为**增量 PRD**：只描述本轮变更；未涉及的既有需求（FR/NFR/BR/SEC/EV/EX 全量）保持有效

---

## 1. 与核心产品价值、现有流程的关系

### 1.1 功能定位判断

| 维度 | 判断 |
|---|---|
| 与核心价值的关系 | DataPilot 核心价值是「可信经营分析」。信任层已交付「可追溯」（执行记录 FR-052、审计导出 FR-054）与「口径可查」（指标版本 FR-014）；评估看板补上第三块——**「质量可量」**：把散落的执行记录、用户反馈（FR-053）、AI 评估结论（09 号报告口径）汇总成一页可读的质量画像，直接服务 US-10「查看执行记录和评估结果，以便发现错误并改进」。目前 US-10 只有逐条翻执行记录，没有汇总视角 |
| 与现有流程的关系 | 纯**只读派生展示**：处于主流程末端（执行记录之后的「复盘改进」动作），不进入提问-查询-展示主流程，不改状态机、不改安全模型 |
| 是否改变产品定位/用户角色 | 否。主要服务项目负责人（US-10 延伸）与分析师复盘；普通用户的查数体验不变 |
| 是否跨模块架构调整 | **不需要**。全部数据已存在（runs、run_events、feedback 三张表 + 评估产物文件），只新增只读聚合查询 + 1 个前端页面（可选 1 张评估登记表，见 Q1/Q2）。**AI 链路零改动**（不调用模型、不动提示词、不新增评估跑批） |
| 流程结论 | **按增量流程执行（本文件即增量 PRD/Spec）**，不切换完整迭代；§6 的 Q1～Q4 需负责人拍板后才开发 |

### 1.2 为什么值得做

| 问题 | 现状行为（2026-12-09 代码核实） | 后果 |
|---|---|---|
| 质量无汇总 | 执行记录只有分页列表（`GET /api/v1/runs`，[runs.py](../src/datapilot/api/runs.py#L102-L132)），要回答「最近失败多不多、为什么失败、平均多慢」只能一条条翻 | US-10「发现错误并改进」缺抓手 |
| 反馈没有闭环视图 | FR-053 只记录/展示单条评价（15 号文档 §2.2 明确汇总归「评估看板」范畴） | 「有用率多少、差评集中在哪类原因」无法回答 |
| 评估结论散落 | AI 评估结果散在 [09-evaluation-report.md](../docs/09-evaluation-report.md) 与评估 JSON 产物（现分存于 `evals/baselines/` 与 `evals/reports/`，当时位于 `scripts/_eval_output/`，20+ 份历史产物），没有统一查看入口 | prompt 版本迭代效果、门槛达成情况只能翻文档 |
| 证据口径易混淆 | 运行统计（描述性数据）与 AI 评估指标（黄金集结论）容易被混为一谈 | 需要一页之内**明确区分两类口径**（05-architecture §12.3「审计与评估分离」），防止把「成功率」误当「准确率」 |

### 1.3 现状调研结论（2026-12-09，实证）

1. **runs 表字段足够聚合**（[0001_initial.sql](../src/datapilot/infrastructure/db/migrations/0001_initial.sql#L75-L97)）：`state`、`attempt_count`、`prompt_id/prompt_version/prompt_hash`、`started_at/completed_at/duration_ms`、`error_code`、`row_count/total_row_count/truncated`，且已有 `idx_runs_dataset` 索引；反馈表 `feedback`（[0007_add_feedback.sql](../src/datapilot/infrastructure/db/migrations/0007_add_feedback.sql)）：`rating`（useful/useless）+ `reason`（metric_error/data_error/irrelevant/other/unclassified），覆盖式 upsert（一个 run 一条评价，FR-053 口径）
2. **状态机口径**：运行状态枚举以代码为准（前端 [runs.ts](../frontend/src/api/runs.ts#L3-L15) 的 RunState 共 12 个：CREATED/PARSING/GENERATING/VALIDATING/EXECUTING/VERIFYING/SUCCEEDED/EMPTY/REFUSED/TIMED_OUT/FAILED/PENDING_CLARIFICATION）；05-architecture §6.1 是设计名（NEEDS_CLARIFICATION 等），实现名与之有差异，**统计分组以实现枚举为准**（BR-069 给出分组）
3. **AI 评估产物结构现成**：`evals/runners/evaluate_model.py` 产出 `evals/baselines/intent/intent_eval_run.json`，含 `prompt`（prompt_id/version/sha256）、`dataset`（test_set/total_cases）、`metrics`（overall_match_rate、struct_failure_count、token/耗时统计）、`outcome_breakdown`（analysis/clarification/refusal 各 total/match）——与 09 号报告的「结构合格率/拒答正确率/综合匹配率」口径同源；黄金集 [model_cases.json](../tests/golden/model_cases.json) 当前 39 条。历史产物多版本并存（v8/v9/v10、golden36 等 20+ 文件），**「哪次是最新的」没有权威出处**——这正是看板要解决的问题之一
4. **前端现状**：5 个页面（数据集/数据集详情/指标/分析/执行记录），导航在 [App.vue](../frontend/src/App.vue) tabs；[RunHistoryView.vue](../frontend/src/views/RunHistoryView.vue)（299 行）可作页面模式参考；无任何统计/看板类页面；图表组件仅用于查询结果（柱状/折线），看板分布图**不新增图表库**，用轻量 HTML/CSS 条形即可
5. **复用资产**：22 号审计导出已示范「时间范围查询 + 脱敏口径」（[run_repository.py](../src/datapilot/repositories/run_repository.py#L237-L275) `list_runs_for_audit`）；执行记录列表脱敏口径（error_detail 截断、不回显 SQL/问题明文）可直接沿用；迁移机制（版本化校验和 + 启动自动执行）支持可选的 0010 迁移
6. **测试基线**：全量 pytest **1094 passed 零失败**（2026-12-09）；tests/ 分 unit/integration/contract/security/regression/golden/oracle/fixtures。本轮零 AI 调用，黄金回归与 AI Evals **无需新增调用**（结论登记制，符合省钱策略）

---

## 2. 功能范围与非目标

### 2.1 本轮范围（拟定 DP-079～DP-084，最终以 §6 拍板为准）

| 任务编号 | 事项 | 类型 | 性质 | 优先级 |
|---|---|---|---|---|
| DP-079 | 运行质量 + 反馈统计内核（runs/feedback 聚合查询：状态分布、结果分组、成功率、耗时、错误码分布、截断率、prompt 版本分布、反馈有用率/原因分布）+ 单元/集成测试 | 后端数据层 | 新增 | P0 |
| DP-080 | 评估看板查询 API（`GET /api/v1/evaluations/dashboard`，支持时间范围）+ 契约测试 + 脱敏安全测试 | 后端 API | 新增 | P0 |
| DP-081 | 评估结论登记内核（迁移 0010 `eval_summaries` 表 + 导入/查询 API + 幂等校验）（**仅当 Q1 含 AI 评估板块**；若 Q1=B 则本任务取消，编号顺移） | 后端数据层 | 新增 | P0（条件） |
| DP-082 | 前端评估页（EvaluationView：总览卡片、状态/错误码/反馈分布、AI 评估卡）+ 路由 + 导航 tab + `npm run build` | 前端 UI | 新增 | P0 |
| DP-083 | 实机清单验证（空态/有数据态/时间筛选/登记导入/异常态） | 验证 | 新增 | P0 |
| DP-084 | 文档同步（23 实施标注、03-PRD 新增 FR-065、04-UX、05-architecture 接口契约补记、07-development-plan、09-evaluation-report 评估登记说明、progress、decision-log DEC-20261209-67 起）+ 全量回归 + 分批本地提交 | 文档/回归 | 新增 | P0 |

### 2.2 非目标（明确不做）

- **不做自动评估跑批/定时回归**：「批量回归」是 02 号文档并列的另一项未来能力，不在本轮；评估仍是「脚本手工跑 + 结论登记」
- **不改 AI 链路**：不调用模型、不动提示词与 prompts/registry.yaml、不改意图解析/查询生成；AI Evals 无新增调用（结论登记制）
- **不做反馈闭环报告/文字反馈**：15 号文档既有边界保持（自由文本不进系统）
- **不做实时推送/自动刷新**：进入页面加载 + 手动刷新按钮即可
- **不做看板数据导出**：带走明细复盘走 FR-054 审计导出，本轮不重复造
- **不做 EV-012/EV-013 主观指标**（效率对比、信任评分需真实用户，仍属未验证假设）
- **不把运行统计宣称为「AI 准确率」**：成功率/耗时是运行侧描述性统计，EV-001 等正确率仍以黄金集评估结论为准（05-architecture §12.3 审计与评估分离），页面上两类口径分区展示、分别标注
- **不动既有数据与页面**：runs/feedback 既有记录、执行记录页交互、审计导出均不变
- **不做多用户/权限、不做移动端适配、不新增第三方图表库**

---

## 3. SpecDD 规格（FR-065 评估看板）

### 3.1 需求编号与适用范围

- 需求编号：**FR-065**（新，落 PRD §8.1 需求总表「信任/评估」域，P2→本轮实现）
- 适用范围：本地单用户工作台新增「评估」页面及其后端聚合接口；面向项目负责人/分析师的**只读**质量汇总
- 不适用：普通查数主流程、数据集/指标管理、任何写操作

### 3.2 输入输出

| 项 | 定义 |
|---|---|
| 输入 | 无用户数据输入；查询参数：时间范围 `start/end`（ISO 日期，可缺省=全部历史）。可选输入：评估登记 JSON（`POST /api/v1/evals/import`，仅当 Q1 含 AI 板块），来源为 `evals/runners/evaluate_model.py` 产物，必填字段 `prompt{prompt_id,version,sha256}`、`environment{model_id}`、`dataset{test_set,total_cases}`、`metrics{overall_match_rate,struct_failure_count,match_count}`、`generated_at` |
| 输出 | 看板 JSON（`GET /api/v1/evaluations/dashboard`）：`run_stats`（总量、结果分组、状态分布、成功率、耗时、错误码分布、截断率、prompt 版本分布、含重试数）、`feedback_stats`（覆盖率、有用率、原因分布）、`eval_summary`（最近一次登记 + 历史条数，仅当 Q1 含 AI 板块）、`generated_at`、`range`。前端渲染为评估页 |

### 3.3 业务规则

| ID | 规则 |
|---|---|
| BR-067 | 评估看板是**只读派生统计**：只做聚合查询，不回写、不修改、不删除任何业务表数据；统计源与执行记录列表同一 metadata DB（元数据库），口径同源 |
| BR-068 | 反馈统计按「当前有效评价」口径（FR-053 覆盖式 upsert，一个 run 至多一条评价）：有效反馈覆盖率 = 有评价的终态 run 数 ÷ 终态 run 数；有用率 = useful 条数 ÷ 评价总条数；分母为 0 时页面显示「—」并注明「暂无数据」，不显示 0% 误导 |
| BR-069 | 运行结果分组以**实现状态枚举**（[run_state.py](../src/datapilot/domain/runs/run_state.py) RunState，12 个）为准：成功 = SUCCEEDED ∪ EMPTY；拒答 = REFUSED；失败 = FAILED ∪ TIMED_OUT；待澄清（挂起）= PENDING_CLARIFICATION（非终态，可继续对话）；进行中 = CREATED/PARSING/GENERATING/VALIDATING/EXECUTING/VERIFYING。**终态 = 状态机 TERMINAL_STATES**（成功 ∪ 拒答 ∪ 失败，5 个）；成功率 = 成功 ÷ 终态 run 数；PENDING_CLARIFICATION 与进行中不入成功率分母；未知状态兜底「其他」分组、计入总数不计入成功率。页面对分组给出含状态说明 |
| BR-070 | 评估登记 **append-only（只增不改）**：以 `eval_run_id`（取产物内唯一标识，缺省用 `generated_at`+prompt 版本合成）幂等；重复导入同一 eval_run_id **拒绝并提示已存在**（保留历次可比性）。登记为全局实验记录：不绑定业务数据集，**不随 FR-007 数据集删除而删除**（数据删除联动仅限 runs/feedback 统计变化） |
| BR-071 | 脱敏：看板响应只含聚合数字与枚举取值分布，**不输出 user_question、executed_sql、error_detail 明文与文件系统路径**（与 list_runs 脱敏口径一致，SEC 边界保持） |
| BR-072 | 口径标注与分区：每个指标卡附口径说明（可折叠说明行）；**运行统计区**与 **AI 评估区**视觉分区、分别标注「运行侧描述性统计，不代表模型准确率」与「黄金集评估结论（独立标准答案比对）」；评估登记卡必须展示 prompt 版本 + sha256 前 8 位 + 测试集规模 + 生成时间，保证证据口径可追溯 |

### 3.4 异常与安全边界

| ID | 场景 | 检测方式 | 系统行为 | 用户提示 |
|---|---|---|---|---|
| EX-060 | 无任何 run/反馈/评估数据（新环境） | 聚合结果为空 | 返回全 0/空结构（HTTP 200） | 前端空态：「暂无执行记录，完成一次分析后可在此查看质量概览」 |
| EX-061 | 评估登记 JSON 不合法/缺关键字段 | schema 校验（复用 ModelOutput 式强校验思路，程序校验不靠模型） | 拒绝导入（400），逐项指出缺什么；不落半行数据（单事务） | 「登记文件格式不完整：缺 prompt.version 等 x 项」 |
| EX-062 | 时间范围非法（start > end、格式错误） | 参数校验 | 400，不执行查询 | 「时间范围不合法：开始时间需早于结束时间」 |
| EX-063 | 统计接口被尝试写入/注入 | 只读接口无写方法；聚合 SQL 全参数化（无字符串拼接）；安全测试回归 | 既有 SEC-001～SEC-011 不变量全部保持 | 无需新提示 |

### 3.5 验收标准（GWT）

1. **统计正确**：Given 造 12 条不同状态 run（覆盖 6 个分组）+ 3 条反馈（2 useful 1 useless-metric_error），When 打开评估页，Then 结果分组计数、成功率、平均耗时、错误码分布、反馈有用率与独立 SQL 手工核对**逐项一致**。
2. **空态**：Given 无任何数据，When 打开评估页，Then 显示空态引导，接口 200、无报错、无 NaN/undefined。
3. **评估登记**（仅当 Q1 含 AI 板块）：Given 导入一份合法 `intent_eval_run.json`，Then 看板展示综合匹配率/结构输出合格情况/拒答匹配情况与发布门槛（100%/100%/≥95%）的达成对比，含 prompt 版本、sha256 前 8 位、模型、测试集规模、生成时间；Given 同一 eval_run_id 再导入，Then 拒绝且提示已存在。
4. **登记异常**：Given 缺 `prompt.version` 的 JSON，Then 400 并指出缺失项，`eval_summaries` 表零新增行。
5. **脱敏**：Given 响应 JSON 全文检索，Then 不含任何 user_question/executed_sql/error_detail 明文与绝对路径。
6. **口径可见**：Then 页面每个指标可展开口径说明，且运行统计区与 AI 评估区分区标注。
7. **回归**：全量 pytest **≥1094 passed 零失败**（新测试只增不减）+ `npm run build` 通过 + 既有执行记录/审计导出/反馈功能实机抽查无破坏。

---

## 4. 增量技术方案

### 4.1 受影响模块（优先复用）

| 层 | 变更 | 复用既有能力 |
|---|---|---|
| 后端数据层 | [run_repository.py](../src/datapilot/repositories/run_repository.py) 新增只读聚合查询（`GROUP BY state/error_code/prompt_version`、join feedback、`avg/max(duration_ms)`、时间范围过滤），或独立轻量 `evaluation_repository`（拍板后定，倾向后者：聚合职责与逐条 CRUD 分离） | `connect_metadata`、`list_runs_for_audit` 的时间范围过滤写法、既有索引 |
| 后端 API | 新增 `src/datapilot/api/evaluations.py`：`GET /api/v1/evaluations/dashboard`（+ 可选 `GET /api/v1/evals`、`POST /api/v1/evals/import`），挂载进 FastAPI app | FastAPI 路由/错误映射模式、`_ERROR_SUGGESTIONS` 式脱敏文案、审计导出的参数校验写法 |
| 数据库 | **条件性**迁移 `0010_add_eval_summaries.sql`（仅当 Q1 含 AI 板块且 Q2=A）：只增表不改表 | 版本化校验和迁移机制（0001～0009 先例）、单事务原子写入 |
| 前端 | 新增 `frontend/src/views/EvaluationView.vue` + `frontend/src/api/evaluations.ts`；[router/index.ts](../frontend/src/router/index.ts) 加 `/eval` 路由；[App.vue](../frontend/src/App.vue) 导航加「评估」tab | RunHistoryView 页面骨架与 API client 模式；分布图用轻量 HTML/CSS 条形，**不新增图表库** |
| AI 链路 | **零改动**（不调用模型、不动 prompts/registry.yaml、不改意图解析/查询生成/解释） | — |
| 测试 | unit（分组/率值/去重口径）、integration（种子数据核对、FR-007 删除联动）、contract（响应 schema 只增不改）、security（脱敏、只读、参数化）、regression（全量） | tests/ 既有分层与夹具；22 号审计测试作范本 |

### 4.2 接口草案（最终以契约测试定稿）

```
GET /api/v1/evaluations/dashboard?start=&end=
→ {
    "range": {"start": null, "end": null},
    "generated_at": "...",
    "run_stats": {
      "total": 42, "terminal": 38, "in_progress": 2,
      "groups": {"succeeded": 30, "refused": 4, "pending_clarification": 2, "failed": 4, "in_progress": 2},
      "success_rate": 0.789,           # 成功 ÷ 终态（TERMINAL_STATES）；分母 0 → null
      "duration_ms": {"avg": 5821, "max": 14203},   # duration_ms 非空的 run（终态写入）
      "error_codes": {"QUERY_TIMEOUT": 2, "MODEL_INVALID_OUTPUT": 2},
      "truncated_rate": 0.1,           # truncated=1 ÷ 成功组
      "prompt_versions": [{"prompt_id": "intent.parse_intent", "version": "v7", "count": 42}],
      "with_retry": 3                  # attempt_count > 0
    },
    "feedback_stats": {
      "coverage_rate": 0.3, "useful": 9, "useless": 3, "useful_rate": 0.75,
      "reasons": {"metric_error": 2, "irrelevant": 1}
    },
    "eval_summary": {                  # 仅当 Q1 含 AI 板块
      "latest": {"eval_run_id": "...", "generated_at": "...", "prompt": {"version": "v7", "sha256_prefix": "60907f6c"},
                 "model_id": "qwen3.8-flash", "total_cases": 39,
                 "overall_match_rate": 1.0, "struct_failure_count": 0,
                 "refusal": {"total": 8, "match": 8},
                 "thresholds": {"struct": 1.0, "refusal": 1.0, "overall": 0.95}, "pass": true},
      "history_count": 5
    }
  }

# 仅当 Q1 含 AI 板块：
POST /api/v1/evals/import   # body = evaluate_model.py 产物 JSON（schema 校验后单事务落库）
GET  /api/v1/evals          # 登记列表（分页，只读）
```

设计取舍：耗时只给 avg/max 不做 p50（分位数）——SQLite（本项目用的嵌入式数据库）无内建分位数函数，自实现排序取中位数对本地单用户工具是过度设计；`success_rate` 分母口径固定为终态 run 数并在页面标注。

### 4.3 数据结构（条件性，仅 Q2=A 时新增）

```sql
-- 0010_add_eval_summaries.sql（草案，append-only）
CREATE TABLE eval_summaries (
    id            TEXT PRIMARY KEY,          -- eval_run_id
    generated_at  TEXT NOT NULL,             -- 评估产物生成时间
    prompt_id     TEXT NOT NULL,
    prompt_version TEXT NOT NULL,
    prompt_hash   TEXT NOT NULL,
    model_id      TEXT NOT NULL,
    test_set      TEXT NOT NULL,
    total_cases   INTEGER NOT NULL,
    match_count   INTEGER NOT NULL,
    struct_failure_count INTEGER NOT NULL,
    overall_match_rate REAL NOT NULL,
    outcome_breakdown_json TEXT NOT NULL,
    token_total   INTEGER,
    elapsed_total_ms REAL,
    imported_at   TEXT NOT NULL
);
CREATE INDEX idx_eval_summaries_generated ON eval_summaries(generated_at);
```

历史数据零迁移（新表为空 → 看板 AI 区显示「暂无登记」+ 导入引导）；登记后不可 UPDATE/DELETE（应用层不提供写路径）。

---

## 5. 测试设计（TDD，先红后绿）

| 层 | 用例要点 |
|---|---|
| unit | ① 结果分组映射（12 状态逐个归组，含未知状态兜底归「其他」不崩溃）② 率值计算（分母 0 → null；四舍五入位数固定）③ 反馈覆盖式去重（同 run 两次评价只计最后一次，FR-053 口径）④ eval 登记 schema 校验（缺 prompt.version → 拒绝并列缺失项；eval_run_id 幂等） |
| integration | ① 种子 12 状态 run + 3 反馈 → 聚合结果与独立 SQL 核对逐项一致 ② 时间范围过滤边界（含 start=end 当天）③ FR-007 删除数据集后 runs/feedback 统计联动变化、eval_summaries 不受影响 ④ 导入合法/非法登记 JSON 的落库行为（单事务零残留） |
| contract | dashboard 响应 schema（字段只增不改）、400 错误体结构与既有错误映射一致 |
| security | 响应全文不含 user_question/executed_sql/error_detail/绝对路径；注入型参数（start=`' OR 1=1 --`）被 400 拒绝；接口无写方法（除登记导入外均为 GET） |
| golden / AI Evals | **零 AI 调用**，不新增模型用例；黄金回归沿用现有 tests/golden，AI Evals 结论登记制（登记进 eval_summaries 或文档） |
| 回归 | 全量 pytest ≥1094 passed 零失败 + `npm run build` + 实机清单（见 DP-083） |

---

## 6. 关键问题与确认结论（2026-12-09 负责人拍板，DEC-20261209-67）

> 拍板结论：**Q1=A、Q2=A、Q3=A、Q4=A，全部按推荐执行**。DP-081（评估登记内核）保留；页面为独立 `/eval` 路由 +「评估」导航 tab；时间范围 = 全部历史 + 近 7 天/近 30 天快捷筛选。

| 编号 | 问题 | 选项与推荐 |
|---|---|---|
| Q1 | 看板包含哪些板块？ | **A. 运行质量 + 反馈统计 + AI 评估登记（推荐）**：一次把 US-10「执行记录和评估结果」收口，评估结论有统一入口；B. 仅运行质量 + 反馈统计：最省工，AI 评估仍翻文档；C. 仅 AI 评估展示：不解决反馈/失败汇总痛点 |
| Q2 | AI 评估结果的数据来源？（Q1 含 AI 板块时生效） | **A. eval_summaries 表 + 导入 API（推荐）**：显式登记、append-only 可审计、支持 prompt 版本迭代历史对比、不耦合实验目录；B. 直接读评估输出目录（当时为 `scripts/_eval_output`，现分存 `evals/baselines/` 与 `evals/reports/`）最新 JSON：省一张表，但 20+ 份历史文件「何为最新」无权威出处、删文件即丢历史；C. 界面手工录入：最简但易录错、与产物脱钩 |
| Q3 | 统计时间范围？ | **A. 全部历史 + 近 7 天/近 30 天快捷筛选（推荐）**：日常复盘够用且实现简单；B. 仅全部历史：最简，但数据多了看不出近期质量；C. 自定义起止时间：灵活但多一套日期控件与校验 |
| Q4 | 页面入口形态？ | **A. 独立路由 /eval + 导航新增「评估」tab（推荐）**：与执行记录同级、互不干扰，职责清晰；B. 执行记录页顶部统计区：少一个页面，但页面职责混杂、与 299 行既有列表耦合 |

> 大白话：Q1 问「评估页上放哪几块内容」——我建议三块都放（提问跑得怎么样、用户觉得结果有没有用、AI 考试成绩），一次看全。Q2 问「AI 考试成绩从哪来」——我建议做个「成绩登记本」（数据库表），每次跑完评估把成绩存进来，以前的成绩也能对比；而不是每次去实验文件夹里翻文件。Q3 问「看多久的数据」——我建议默认看全部，再给「最近 7 天/30 天」一键切换。Q4 问「评估页放哪」——我建议顶部导航新加一个「评估」标签页，跟「执行记录」并排。

---

## 7. 任务拆分与验收方式（可独立验收小任务）

| 任务 | SpecDD 必备 | TDD 测试设计 | 独立验收标准 |
|---|---|---|---|
| DP-079 统计内核 | 输入：runs/feedback 表 + 时间范围；输出：聚合结构；规则：BR-067/068/069/071；异常：EX-060 | unit 分组/率值/去重 + integration 种子核对（先红后绿） | 单测+集成全绿，聚合结果与独立 SQL 一致；不触碰 API/UI |
| DP-080 看板 API | 输入：start/end；输出：§4.2 JSON；规则：BR-067/071/072；异常：EX-060/062/063 | contract schema + security 脱敏/注入（先红后绿） | 契约/安全测试全绿；curl 实调返回结构正确 |
| DP-081 评估登记（条件） | 输入：eval 产物 JSON；输出：eval_summaries 行 + 列表；规则：BR-070/072；异常：EX-061 | unit schema 校验/幂等 + integration 落库/零残留（先红后绿） | 导入合法→可查；非法→400 零残留；重复→拒绝 |
| DP-082 前端评估页 | 输入：dashboard API（+evals API）；输出：评估页；规则：BR-068/069/072 空态/分区/口径标注；异常：EX-060 前端空态 | `npm run build` 通过 + 既有前端行为不破坏 | 构建绿；页面与 API 对齐；不新增依赖 |
| DP-083 实机清单 | 按 §3.5 验收 1～6 逐条走查（browser 验证攒批执行） | — | 清单逐项通过并记录证据 |
| DP-084 文档+回归+提交 | 23 实施标注、PRD FR-065、04-UX、05-architecture、07-plan、09 报告登记说明、progress、DEC-20261209-67 起 | 全量 pytest ≥1094 + npm build | 文档齐全、回归全绿、分批本地提交（沿用惯例；仓库无 remote 暂不推送） |

> 大白话：整个功能拆成 6 个小活儿。前两个是后端「算数」和「出接口」，第三个是可选的「成绩登记本」，第四个是前端页面，第五个是真机点一遍验收，第六个是写文档+跑全部测试+存档。每个小活儿都能单独验收，做错一个不影响其他。

---

## 8. 风险与依赖

| 风险 | 影响 | 缓解 |
|---|---|---|
| 状态枚举实现名与架构文档设计名不一致（PENDING_CLARIFICATION vs NEEDS_CLARIFICATION） | 分组口径若拍脑袋会数错 | BR-069 明确以实现枚举为准；实现时以 run 实际 state 值域测试固化 |
| 运行统计被误读为「AI 准确率」 | 违反 09 号评估口径、误导决策 | BR-072 分区标注 + 口径说明；文档同步时在 09 号登记说明 |
| eval 产物 schema 后续演进（v8→v10 已多次变） | 登记校验过严/过松 | schema 校验只锁 4 个必填块（prompt/environment/dataset/metrics），其余字段原样保留进 outcome_breakdown_json |
| SQLite 大数据量聚合性能 | 本地单用户 + 索引已有，风险低 | 时间范围过滤走 `started_at`；不做实时轮询 |
