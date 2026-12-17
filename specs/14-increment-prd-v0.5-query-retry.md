# 14 本轮增量 PRD / Spec（V0.5 查询失败处理与有限重试 FR-033）

- 文档状态：**已确认**（2026-12-08 负责人确认 Q1～Q6 全部按建议执行，DEC-20261208-45）
- 编写日期：2026-12-08
- 版本目标：V0.5「查询失败处理与有限重试」——落实 PRD FR-033（P1，Q-015 已确认最多自动重试 1 次）
- 输入依据：[03-PRD.md](../docs/03-PRD.md)（FR-033、FR-051/052、EX-008/012/013、NFR-002/007/009/010、Q-015、HI-003、§0.4 编号体系）、[13-increment-prd-v0.4-metric-templates.md](./13-increment-prd-v0.4-metric-templates.md)（增量规格模板、工程基线、DP 编号已用至 DP-037）、2026-12-08 代码调研（结论见 §1.3）
- 编号规则：沿用 PRD §0.4 前缀体系；本轮任务 DP-038～DP-042；新增业务规则 BR-031～BR-033、异常场景 EX-029～EX-030。每个任务给出 SpecDD（规格驱动开发：先写可评审规格再写代码）必备字段与 TDD（测试驱动开发：先写会失败的测试再写实现）测试设计。
- 本文档为**增量 PRD**：只描述本轮变更；未涉及的既有需求（FR/NFR/BR/SEC/EV/EX 全量）保持有效。

---

## 1. 与核心产品价值、现有流程的关系

### 1.1 功能定位判断

| 维度 | 判断 |
|---|---|
| 与核心价值的关系 | DataPilot 核心价值是「可信经营分析」：结果不误导（BR-011 数字必须来自查询结果）、失败宁可明确报错不瞎猜。FR-033 的重试是**受控的自我修复（self-repair）**：只对可定位的生成错误、只重试 1 次（Q-015）、修复后输出仍走全链路校验、全程可审计。它提升的是「稳定性/可用性」（NFR-002 错误后仍可继续操作），不触碰可信底线——安全拒绝、超时、模型不可用一律不重试 |
| 与现有流程的关系 | 处在主流程第 5～8 步「解析意图 → 生成查询 → 校验 → 执行」（PRD §4.1）的**失败分支**上：失败发生时先尝试「带反馈重新生成」1 次，成功则流程照旧走完；仍失败则落入既有失败口径（`_classify_failure` 脱敏错误码 + FAILED 终态 + 执行记录）。不改流程顺序、不改成功路径 |
| 是否改变产品定位/用户角色 | 否。不新增用户、不新增场景；使用主体仍是同一个提问-查数闭环 |
| 是否跨模块架构调整 | **不需要架构调整，但触达 3 个既有扩展点**（见 §4.3）：①模型网关（`openai_compatible_gateway`）需开放「修复反馈」输入通道并细化错误分类；②分析编排器（`analysis_orchestrator`）在 PARSING 窗口内加一次尝试环；③错误展示（API error 载荷 + `ErrorCard.vue`）补「建议改写问题」文案。状态机（`run_state.py`）**零改动**（见 §4.4） |
| 流程结论 | **按增量流程执行（本文件即增量 PRD/Spec）**，不切换完整迭代；因涉及提示词治理与重试边界取舍，§7 的 Q1～Q6 需负责人拍板后才开发 |

### 1.2 为什么值得做（真实问题，非臆造）

| 问题 | 现状行为（2026-12-08 代码核实） | 后果 |
|---|---|---|
| 模型偶发输出格式错误（非 JSON/截断/Schema 不符）→ 直接判死 | 网关把 `ValidationError` 包成 `ModelInvalidOutputError`（[openai_compatible_gateway.py](../src/datapilot/infrastructure/model/openai_compatible_gateway.py#L131-L144)），编排器一次失败即 `_fail` 落 FAILED | 一次可自愈的抖动就让整轮问答报废，用户只能手动重问——PRD EX-008「有限重试」、EX-013「重试后仍失败则人工」的要求尚未实现 |
| 模型引用不存在的字段/指标 → 直接判死 | `SemanticValidationError`（[catalog_validation.py](../src/datapilot/domain/schemas/catalog_validation.py#L38-L63)）同样被包进 `ModelInvalidOutputError`，失败原因（哪个 field_id 不存在）被吞掉，只留 `MODEL_INVALID_OUTPUT` | FR-033 验收 1「系统可定位原因则自动修正并重试 1 次」落空；可定位的原因没有被用于修复 |
| 失败提示无「下一步」建议 | `ErrorCard.vue` 只有按状态的固定 tip（[ErrorCard.vue](../frontend/src/components/ErrorCard.vue#L19-L23)） | FR-033 验收 2「展示错误类型并建议改写问题」未满足 |
| 部分失败根本不该重试但缺护栏文案 | 安全拒绝/超时/模型不可用与生成错误混在同一个 FAILED 口径 | 若未来引入重试，容易把安全拒绝（QueryPolicyViolation）也带进重试面——必须在本轮规格里**明确禁止**（BR-031） |

### 1.3 现状调研结论（2026-12-08，实证）

1. **失败点全分类**（[analysis_orchestrator.py](../src/datapilot/services/analysis_orchestrator.py#L66-L88) `_classify_failure` + [errors.py](../src/datapilot/infrastructure/model/errors.py) + [worker_client.py](../src/datapilot/worker/worker_client.py#L30-L35)）：

| 阶段 | 异常 | 现有错误码 | 可修复性 | 本轮自动重试 |
|---|---|---|---|---|
| 模型调用 | `ModelUnavailableError`（超时/限流/连接失败） | MODEL_UNAVAILABLE | 服务端故障；EX-012「停止，不编造，提示稍后重试」 | ❌ 不重试 |
| 模型输出解析 | `ModelInvalidOutputError`（非 JSON/空 content/Schema 校验失败） | MODEL_INVALID_OUTPUT | 可修复的生成错误（FR-033 验收 2） | ✅ 1 次 |
| 语义校验 | `SemanticValidationError`（未知 field_id/metric_id/dataset 不匹配）→ 被网关包成 `ModelInvalidOutputError` | MODEL_INVALID_OUTPUT | 可定位原因，可反馈修复（FR-033 验收 1） | ✅ 1 次 |
| 意图分支 | `IntentDatasetMismatch` | INTENT_DATASET_MISMATCH | 模型生成错误（幻觉 dataset_id），同属可反馈修复 | ✅ 1 次 |
| 意图分支 | `ClarificationNotSupported` | CLARIFICATION_NOT_SUPPORTED | 产品行为（转澄清/拒答口径），非故障 | ❌ 不重试 |
| 查询编译 | `QueryBuildError`（如指标定义引用已删除字段） | QUERY_BUILD_FAILED | 配置/内部问题，重新生成修不了 | ❌ 不重试（HI-001 人工） |
| 安全校验 | `QueryPolicyViolation` | READ_ONLY_VIOLATION | 安全拒绝（SEC-003/BR-013） | ❌ **永不重试** |
| 查询执行 | `WorkerError` timeout | QUERY_TIMEOUT / TIMED_OUT | 非生成错误；重试=重跑慢查询 | ❌ 不重试 |
| 查询执行 | `WorkerError` crash/parse | QUERY_WORKER_FAILED | 执行环境问题 | ❌ 不重试 |
| 证据 | `EvidenceIncomplete` | EVIDENCE_INCOMPLETE | 内部完整性问题 | ❌ 不重试 |

2. **状态机零改动可行**：所有可重试失败都发生在 `PARSING` 状态窗口内（模型解析→语义校验→dataset 一致性检查都在 [analysis_orchestrator.py](../src/datapilot/services/analysis_orchestrator.py#L136-L203) 迁移到 GENERATING 之前）；重试 = 在 PARSING 内多一次尝试 + 追加事件，`VALID_TRANSITIONS`（[run_state.py](../src/datapilot/domain/runs/run_state.py#L42-L67)）无需任何新迁移。
3. **网关已有 `context` 注入点**：`analyze(question, catalog, context="")` 渲染进提示词 `{{context_json}}`（[openai_compatible_gateway.py](../src/datapilot/infrastructure/model/openai_compatible_gateway.py#L75-L95)；[parse_intent.v6.md](../prompts/intent/parse_intent.v6.md#L12-L13)「已有对话上下文（没有则为空对象）」）。修复反馈走哪个通道是 Q3 的决策点（新提示词变量 vs 复用 context vs 消息追加）。
4. **错误码契约已稳定**：`_run_state_response` 返回 `error: {code, message}`（[runs.py](../src/datapilot/api/runs.py#L126-L149)），`ErrorCard.vue` 消费 `state + error`。本轮**只增不改**（补 `suggestion`/`retried` 可选字段）。
5. **审计链路可承载重试记录**：`RunService.transition`/`RunRepository.append_event` 已支持自由事件（图表/解释事件即先例）；每次模型调用已记 `prompt_id/version/sha256`（FR-052、提示词管理规范第 6 条），重试事件沿用同一口径即可，**无数据库迁移**。
6. **配置体系**：[config.py](../src/datapilot/config.py#L45-L68) `Settings` 已有超时/行数/澄清轮次等参数（FR-061）；重试次数可挂同一参数体系（默认 1、上限锁 1，见 §4.5）。
7. **测试基线**：**809 passed 零失败**（V0.4 收尾实测，README 口径一致）；黄金集 **25/25**（qwen3.8-flash @ intent.parse_intent v6）；`FakeGateway` 集成测试先例在 [test_analysis_run.py](../tests/integration/test_analysis_run.py#L142)。

---

## 2. 功能范围与非目标

### 2.1 本轮范围

| 任务编号 | 事项 | 类型 | 性质 | 优先级 |
|---|---|---|---|---|
| DP-038 | 重试判定 + 修复反馈构造纯函数（`retry_policy`）+ 错误分类细化（`ModelInvalidOutputError` 带 kind/detail）+ 单元测试 | 领域/服务内核 | 新增 | P0 |
| DP-039 | 模型网关修复反馈通道 + 提示词版本流程（Q3 决策落地：v7 或复用 context）+ 契约测试 | 模型链路 | 扩展 | P0 |
| DP-040 | 编排器尝试环（PARSING 窗口内最多 2 次尝试）+ `generation.retry` 事件 + 终态 retried 标记 + 集成测试 | 编排与审计 | 扩展 | P0 |
| DP-041 | 错误展示增强：API error 载荷补 `suggestion`/`retried` + `ErrorCard.vue` 按错误码建议文案 + 前端构建 | 功能 UI | 修改 | P0 |
| DP-042 | AI Evals（黄金回归 25 例基线 + 修复通道无退化）+ 全量回归 + 文档同步 | 验收与文档 | 修改 | P0 |

### 2.2 非目标（明确不做）

- **不做执行阶段重试**：查询超时（TIMED_OUT）、工作进程崩溃、结果解析失败不自动重跑（FR-032/EX-010 口径不变）。
- **不做模型服务不可用自动重试**：EX-012「停止，不编造，提示稍后重试」不变；用户稍后重新提问即天然重试。
- **不做安全拒绝重试**：`QueryPolicyViolation` 永不进入重试面（BR-013/SEC-003 是程序级红线）。
- **不做配置类失败重试**：`QueryBuildError`（如指标定义引用已删字段）走 HI-001 人工介入，模型重新生成修不了配置。
- **不做多次重试/指数退避（backoff，重试前按倍数递增等待）/重试队列/异步重试**：单用户本地同步接口，重试预算锁死 1 次（Q-015、NFR-010）。
- **不做程序级字段模糊匹配或自动改写口径**：程序绝不替模型改字段、丢条件、猜映射（FR-021「不猜测字段」、BR-011 防口径漂移）。
- **不做手动「重试」按钮**（Q5 决策点；用户重新发送问题即重试，避免第二套重试口径）。
- 不改主流程顺序、不改状态机、不改安全模型、不改超时/行数限制参数值。
- 不做失败自愈报告/重试统计看板（FR-054 审计导出仍是 P2）。

---

## 3. 增量 Spec（SpecDD 规格）

### 3.0 术语

| 术语 | 说明 |
|---|---|
| 生成段（generation stage） | 「模型解析意图 → 输出校验 → dataset 一致性检查 → 查询编译」这一段；其错误由「模型输出质量」引起，是本轮唯一允许重试的范围 |
| 可修复的生成错误（repairable generation error） | ①模型输出格式错误（非合法 JSON/不满足 Schema）；②语义校验失败（引用目录中不存在的 field_id/metric_id、dataset_id 不匹配）。两类都能给出可定位的失败原因 |
| 修复反馈（repair feedback） | 重试时程序生成的**脱敏**失败摘要（错误类别 + 可定位信息，如「引用了目录中不存在的 field_id」），随重新生成请求发给模型；不含堆栈/路径/密钥/完整数据 |
| 修复重试（repair-and-retry） | 带修复反馈重新调用模型生成 1 次；新输出仍走完整校验链（Schema→语义→编译→安全→执行），不降低任何校验 |
| 尝试环（attempt loop） | 编排器内「第 1 次尝试失败 → 记事件 → 第 2 次尝试」的受控循环；总尝试数 = 2（首调 + 修复 1 次） |
| retried 标记 | 运行终态错误载荷中的布尔（真/假）标记，表示「本次失败是否已经历自动修复重试」，供界面与执行记录展示 |

### 3.1 FR-033 查询失败处理与有限重试（P1，本轮实现）

- **需求编号**：FR-033（PRD 既有，本轮细化）；关联 FR-051（失败阶段与错误摘要展示）、FR-052（执行记录含错误类型）、NFR-002/007/009/010、EX-008/012/013、Q-015。
- **适用范围**：一次问答运行（run）的执行链路全部失败点；重试只发生在生成段（§3.0）。
- **输入/输出**：
  - 输入：生成段的可修复错误（§3.0 两类）+ 程序生成的修复反馈。
  - 输出：①修复成功 → 正常走完查询链路（SUCCEEDED/EMPTY/澄清/拒答均可能，**不要求必须出数**）；②修复后仍失败 → FAILED 终态，错误载荷含 `code`（稳定错误码）、`message`（脱敏中文）、`suggestion`（建议改写问题的下一步提示）、`retried=true`。
  - 任何路径都不返回部分结果冒充完整结果（BR-006 同源精神）。
- **业务规则**：

| ID | 规则 |
|---|---|
| BR-031 | 自动重试**仅限生成段可修复错误**（模型输出格式错误、语义校验失败、dataset 不匹配）；最多重试 **1 次**（Q-015），每轮请求模型调用上限 2 次（NFR-010）；安全拒绝（QueryPolicyViolation）、执行超时/崩溃（WorkerError）、模型服务不可用（ModelUnavailableError）、编译/配置类错误（QueryBuildError）、澄清/拒答分支**一律不自动重试** |
| BR-032 | 修复必须**带程序生成的脱敏反馈重新生成**（不静默重跑同输入）；重新输出走完整校验链，任何校验不放宽；程序**不得**替模型改写字段/条件/映射；重新输出为 clarification/refusal 时按既有澄清/拒答流程处理（是合法结果，不是失败） |
| BR-033 | 重试全程**可审计**：每次尝试记 `generation.retry` 事件（尝试序号、错误码、脱敏反馈类别）；成功口径记实际生效的 `prompt_id/version/sha256`；终态错误载荷带 `retried` 标记；错误消息保持脱敏（不含原始异常文本/堆栈/路径，FR-052/NFR-007） |

- **异常与安全边界**：

| ID | 场景 | 检测 | 系统行为 | 用户提示 |
|---|---|---|---|---|
| EX-029 | 修复重试后仍失败（第 2 次生成仍是格式/语义错误） | 尝试环耗尽 | 停止，不再重试，FAILED 终态（错误码按最终失败分类） | 展示错误类型 + 「已自动重试 1 次仍失败」+ 建议改写问题（FR-033 验收 2） |
| EX-030 | 修复调用期间模型转为不可用 / 第 2 次失败类型与第 1 次不同 | 尝试环内异常分类 | 停止，不追加重试，FAILED 终态（错误码按最终失败分类） | 展示最终错误类型与建议；`retried=true` |

  - SEC（安全）关联：修复反馈为**程序生成**（错误类别 + 模型自己输出过的标识符），不拼接用户输入、不进任何 SQL，用户输入仍只出现在 `question` 变量（SEC-009 提示注入面零新增）；重试不触碰只读边界（SEC-001）、目录边界（SEC-002）、危险语句拦截（SEC-003）——安全校验在每次尝试中都完整执行，重试不构成绕过通道；日志/事件保持脱敏（SEC-007）。
  - AI 边界：重试判定、反馈构造、次数上限全部是确定性程序（AI-000 分工原则）；模型只负责「按反馈重新理解与生成」，不决定是否重试、不自我评估。

- **验收标准（GWT）**：
  - Given 模型输出引用目录中不存在的字段导致语义校验失败，When 系统定位到原因，Then 带修复反馈自动重新生成并重试 1 次；成功则正常出结果且执行日志记录 `generation.retry` 事件；仍失败则停止，展示错误类型并提示已重试 1 次。
  - Given 模型输出格式错误（非法 JSON），When 首次解析失败，Then 自动重试 1 次；仍失败则不再重试，展示错误类型并建议改写问题（FR-033 验收 2）。
  - Given 查询被安全校验拒绝（QueryPolicyViolation），When 失败，Then **零重试**，直接按 READ_ONLY_VIOLATION 既有口径记录与提示。
  - Given 查询执行超时，When 失败，Then 零重试，仍按 TIMED_OUT 口径提示，不重跑慢查询。
  - Given 修复重试的重新输出为 clarification/refusal，When 到达，Then 转入既有澄清/拒答流程，不视为重试失败。
  - Given 任一失败终态，When 查看执行记录与失败卡片，Then 可见错误类型、`retried` 标记（是否已自动重试）与「建议改写问题」提示；重试次数与脱敏反馈可在事件序列中追溯。

---

## 4. 增量技术方案

### 4.1 修复方式怎么选：三个方案对比（需负责人拍板，见 §7-Q2）

| 方案 | 做法 | 优点 | 缺点 |
|---|---|---|---|
| **A. 带脱敏反馈重新生成（self-repair，推荐）** | 把可定位的失败原因（如「引用了目录中不存在的 field_id」）作为修复反馈，重新调用模型生成 1 次；新输出全链路重校验 | 修复语义与 FR-033「自动修正并重试」一致；程序不代模型决策，不猜字段（FR-021）；反馈是程序生成，无提示注入面；NL2SQL（自然语言转 SQL）领域标准做法 | 多一次模型调用（上限锁 2 次）；修复效果依赖模型（可能仍失败 → 正常落入 EX-029） |
| B. 程序确定性修正 | 模糊匹配字段名、丢弃非法引用、替换近似字段 | 无需二次调用 | **等于程序替模型猜口径**——丢条件会静默改变查询语义、模糊匹配会引入错误字段，违反 FR-021「不猜测字段」与 BR-011 防误导精神。**否决** |
| C. 无反馈纯重调 | 同输入再调一次模型 | 实现最简单 | temperature=0 下同输入大概率复现同样错误，「修正」落空，验收 1 无法通过；格式错误偶发可自愈但语义错误（字段不存在）绝无自愈可能 |

> **推荐 A**。理由：FR-033 原文是「自动**修正**并重试」，修正必须携带失败原因；B 触碰产品底线；C 名不副实。

### 4.2 修复反馈的提示词通道：三个方案对比（需负责人拍板，见 §7-Q3）

| 方案 | 做法 | 优点 | 缺点 |
|---|---|---|---|
| **A. 提示词 v7 新增 `{{repair_feedback}}` 变量（推荐）** | 新建 `prompts/intent/parse_intent.v7.md`（首次调用该变量为空；有反馈时明确指令「按反馈修正后重新输出」）+ `prompts/registry.yaml` 版本流程（v7 active、v6 保留可回滚）+ 黄金回归 25 例 | 治理最干净：变量语义显式、行为可测试、审计记 v7 版本与 SHA（提示词管理规范第 2/3/5 条全满足） | 走完整提示词版本流程（注册表结构测试 + 模板契约测试 + 黄金回归） |
| B. 复用 `{{context_json}}` 携带 `{"repair_feedback": ...}` | 不改提示词文件，正常路径输入不变（context 仍为空对象） | 零提示词变更、零黄金回归风险（正常用例输入不变） | 变量语义漂移（prompt 写的是「已有对话上下文」）；模型对反馈**没有显式指令**，修复行为靠模型隐式理解，不可测试、不可审计口径模糊 |
| C. 消息多轮追加修复轮 | messages 追加 `assistant(上次输出) + user(修复指令)` | 不改提示词文件 | 修复指令文本进业务代码 = 变相拼接提示词（提示词管理规范第 4 条边界模糊）；同样缺版本/审计口径 |

> **推荐 A**。理由：修复反馈本质是提示词行为变更（「收到反馈要修正」），按提示词管理规范应走版本流程；B 可作为「零提示词变更」的降级备选（若负责人要求不动 prompts/）。

### 4.3 受影响模块矩阵

| 层 | 文件 | 改动 | 复用 |
|---|---|---|---|
| 领域/服务 | 新增 `services/retry_policy.py`（纯函数：`classify_retryable(exc) -> bool`、`build_repair_feedback(exc) -> str`，脱敏保证） | 新增 | 异常类型体系原样 |
| 模型链路 | `infrastructure/model/errors.py`：`ModelInvalidOutputError` 增 `kind`（format/semantic）与 `detail`（脱敏可定位信息）属性（**只增不改**）；`openai_compatible_gateway.analyze` 增 `repair_feedback: str = ""` 参数（按 Q3 渲染进 v7 变量或 context），语义校验失败时带 kind=semantic/detail | 扩展 | PromptRegistry 加载/渲染、SHA 校验链路原样 |
| 提示词 | Q3=A：新增 `prompts/intent/parse_intent.v7.md` + `prompts/registry.yaml`（v7 active、v6 deprecated 保留）；Q3=B/C：零变更 | 视 Q3 | 提示词版本流程、SHA-256 校验 |
| 编排 | `services/analysis_orchestrator.py`：`_execute` 的 PARSING 窗口（模型解析→dataset 检查）包尝试环（≤2 次），重试前 `append_event("generation.retry")`；`_classify_failure` 保留现有错误码契约（只增不改） | 扩展 | `RunService.transition`/`RunRepository.append_event`、`FakeGateway` 测试注入 |
| 配置 | `config.py` `Settings` 增 `max_generation_retries: int = 1`（`ge=0, le=1`，上限锁死 Q-015 口径） | 扩展 | FR-061 参数体系 |
| API | `api/runs.py` `_run_state_response`：error 载荷增可选 `suggestion`/`retried` 字段（**只增不改**，老消费方兼容） | 扩展 | 既有错误结构 |
| 前端 | `api/runs.ts`（error 类型补可选字段）、`components/ErrorCard.vue`（按错误码映射「建议改写问题」类建议文案 + retried 提示行） | 修改 | Element Plus 现有组件，零新增依赖 |
| AI 链路 | `evals/runners/evaluate_model.py` **不改断言逻辑**；黄金回归验证 v7（或修复通道）不劣化 25/25 | 回归 | 既有黄金集与评分器 |
| 测试 | 新增 `tests/unit/test_retry_policy.py`；扩展 `tests/contract/test_model_gateway.py`（修复通道）、`tests/integration/test_analysis_run.py`（尝试环/零重试矩阵） | 新增/扩展 | `FakeGateway`、`build_fixtures` |
| 文档 | `03-PRD.md`（FR-033 状态回写）、`04-UX-design.md`（失败卡片文案补充）、`08-test-plan.md`、`progress.md`、`decision-log.md`、README（测试计数）、本文档 §9 | 修改 | 既有文档体系 |

### 4.4 尝试环与状态机（零迁移设计）

```
PARSING（第 1 次尝试）
  ├─ 模型解析/输出校验/语义校验/dataset 检查
  │    ├─ 可修复错误 & attempts < 2 → append_event("generation.retry") → 第 2 次尝试（带修复反馈）
  │    ├─ 第 2 次仍可修复错误 → 抛出（走 _fail → FAILED，retried=true）
  │    └─ 不可重试错误 → 抛出（走 _fail / 既有 TIMED_OUT 等口径）
  ├─ clarification / refusal → 既有流程（合法结果）
  └─ analysis 成功 → GENERATING → VALIDATING → EXECUTING → …（成功路径零改动）
```

- 所有可重试失败都发生在 `PARSING` 状态窗口内（§1.3-2），重试**不新增任何状态迁移**；`run_state.py` 零改动，不变量护栏不动。
- 重试事件用 `append_event`（与 `chart.generated`/`explanation.degraded` 同机制），不占用状态迁移事件。
- `QueryPolicyViolation`（VALIDATING 段）、`WorkerError`（EXECUTING 段）在尝试环之外，**结构上无法被重试**——不只靠约定，靠代码位置保证（防御性设计）。

### 4.5 性能与成本

| 维度 | 本轮安排 |
|---|---|
| 性能 | 最坏情况单轮多 1 次模型调用（同步等待，无退避睡眠）；正常路径零新增耗时。**实测记录，不设门槛、不编数值** |
| 成本 | 模型调用上限 2 次/轮（BR-031），`Settings.max_generation_retries` 封顶 1；无新增依赖、无新增运维项；黄金回归一次 API 费用（§7-Q6） |
| AI 效果 | 正常路径（无修复反馈）输入不变 → 黄金 25 例应零退化；修复路径为新增行为，用 FakeGateway/契约测试钉住，真实修复效果在黄金回归与实机冒烟中观察并如实记录 |

### 4.6 AI 链路风险与对策

- **风险 1**：修复反馈引导模型「强行给答案」→ 输出分析但口径漂移。**对策**：反馈文本只含错误类别与标识符（如 field_id），不给替代字段建议、不给答案暗示；重新输出仍过全链路校验；黄金用例口径不变。
- **风险 2**：Q3=A 提示词 v7 改写引入正常路径退化（参照 V0.4 §4.6 教训）。**对策**：v7 相对 v6 **只增一段修复反馈说明**，其余文字逐字保留；黄金回归 25/25 是切换 active 的门槛（提示词管理规范第 7 条），退化则回滚指针到 v6 并记录。
- **风险 3**：重试掩盖真实故障率（用户看到的失败变少，但问题没消失）。**对策**：`generation.retry` 事件 + `retried` 标记让「修复过」全程可见（BR-033），执行记录口径不美化。

---

## 5. 测试设计（TDD，随规格同步生成）

| 任务 | 测试文件（拟） | 用例覆盖（正常/边界/异常/安全） |
|---|---|---|
| DP-038 | `tests/unit/test_retry_policy.py` | 正常：格式错误/语义错误/dataset 不匹配 → retryable=True；边界：重试次数 0/1（Settings 关闭重试即 0）、修复反馈文本长度上限；异常：ModelUnavailable/QueryBuildError/QueryPolicyViolation/WorkerError/EvidenceIncomplete/ClarificationNotSupported → retryable=False（全矩阵钉住）；安全：反馈文本不含堆栈/路径/密钥字样（断言脱敏）、反馈仅含错误类别与模型自己输出的标识符 |
| DP-039 | `tests/contract/test_model_gateway.py`（补） | 正常：`analyze(repair_feedback=...)` 渲染正确（v7 变量/context 通道按 Q3）、首次调用 feedback 为空；边界：语义错误带 kind=semantic + detail、格式错误 kind=format；异常：Schema 校验失败仍抛 `ModelInvalidOutputError`（契约不变）；安全：反馈内容不进 system 提示词、不改变安全规则段；回归：v7 = v6 + 唯一新增反馈区（正文逐字保留，钉住结构差异），行为等价由黄金回归把关 |
| DP-040 | `tests/integration/test_analysis_run.py`（补） | 正常：FakeGateway 首次抛语义错误→第 2 次成功→run SUCCEEDED 且事件序列含 `generation.retry`；边界：第 1 次即成功 → 零 retry 事件；重试后输出 clarification → 转 PENDING_CLARIFICATION（不算失败）；异常：两次失败 → FAILED + `retried=true` + 错误码按最终失败分类（EX-029）；修复调用转 ModelUnavailable → FAILED（EX-030）；零重试矩阵：QueryPolicyViolation/WorkerError timeout/ModelUnavailable/QueryBuildError 各自只调用 1 次模型（计数断言）；安全：安全拒绝路径断言模型调用次数=1、无 retry 事件 |
| DP-041 | 前端无自动化（实机验收清单）+ `npm build` | 清单见 §6.2；API 侧补 error 载荷字段断言（集成测试带） |
| DP-042 | 黄金集回归（`evals/runners/evaluate_model.py --run`）+ 全量 `pytest tests/ -q` | Q3=A 时 v7 切换门槛=黄金 25/25 不劣化；全量存量全绿（基线 **809 passed**，README 口径同步） |

> TDD 顺序：DP-038/039/040 严格「先红后绿」（测试先失败 → 实现 → 通过，保留证据）；禁止修改测试期望值迁就实现（AGENTS 红线）；关键断言做变异检查（临时改错实现/期望值 → 变红 → 还原）并留存证据。

---

## 6. 验收标准（整轮）

### 6.1 整轮验收

| 类型 | 验收项 | 通过条件 |
|---|---|---|
| 正常 | 全量回归 | `pytest tests/ -q` 全绿（存量 809 + 新增），0 failed 0 skipped |
| 正常 | 功能 GWT | §3.1 六条验收标准逐条留证 |
| 正常 | 前端构建 | `npm build` 通过 |
| 边界 | 重试上限 | 任一路径模型调用次数 ≤ 2；重试次数恰为 1（Q-015），无第 3 次尝试 |
| 边界 | 零重试矩阵 | 安全拒绝/超时/模型不可用/编译错误路径模型调用次数 = 1，零 `generation.retry` 事件 |
| 失败 | 错误口径 | 失败终态错误码契约不变（只增不改）；`retried` 标记与实际重试一致 |
| 失败 | 测试有效性 | 关键断言做变异检查（临时改错→变红→还原），留存证据 |
| 门槛 | 安全不变量 | 危险 SQL/越界访问拦截率仍 100%（安全回归）；修复反馈无提示注入面（用户输入不进反馈）；无密钥入日志 |
| AI Evals | 黄金回归 | 不劣于基线 25/25（Q6 确认是否跑真实回归；Q3=A 时为切换 v7 的硬门槛） |

### 6.2 实机验收清单（DP-041）

1. 构造一次语义失败（可通过测试开关/模拟网关触发）→ 界面出现「已自动重试」提示 → 成功出结果或展示失败卡片（含「已自动重试 1 次」与建议改写问题文案）。
2. 安全拒绝类问题（如"删除退款订单"）→ 行为与文案与现状一致（拒答/安全拒绝，无重试痕迹）。
3. 超时类问题 → TIMED_OUT 卡片与现状一致（15 秒提示），无重试痕迹。
4. 执行记录页：失败记录可见错误码、`retried` 标记；事件序列可查 `generation.retry`。
5. 重试成功的结果/来源面板/SQL 展开与普通成功路径一致（无双份产物、无幽灵记录）。

---

## 7. 关键问题与确认结论（Q1～Q6）

> **2026-12-08 项目负责人已确认：Q1～Q6 全部按建议执行**（DEC-20261208-45）。以下表格保留原始选项与建议作为决策依据。

| # | 问题 | 选项 | 建议 |
|---|---|---|---|
| Q1 | 哪些失败允许自动重试 1 次？（BR-031 范围） | A. 仅生成段可修复错误：模型输出格式错误 + 语义校验失败（未知字段/指标/dataset 不匹配）；安全拒绝/超时/模型不可用/编译配置错误一律不重试 B. A + 模型服务不可用也重试 1 次 C. 仅格式错误重试，字段不存在直接失败 | **A**（EX-012 明确「停止，提示稍后重试」；B 违背 NFR-009/010 成本口径；C 不满足 FR-033 验收 1） |
| Q2 | 「自动修正」的实现方式（§4.1） | A. 带脱敏修复反馈重新生成（self-repair），全链路重校验，程序不代改 B. 程序确定性修正（模糊匹配/丢弃非法引用） C. 无反馈纯重调 | **A**（B 猜口径违反 FR-021/BR-011；C 在 temperature=0 下修正落空） |
| Q3 | 修复反馈传给模型的提示词通道（§4.2） | A. 新建 parse_intent v7 新增 `{{repair_feedback}}` 变量 + 提示词版本流程 + 黄金回归 B. 复用 `{{context_json}}` 携带（零提示词变更，但语义靠模型隐式理解） C. messages 追加修复轮（修复指令进业务代码） | **A**（治理/可测/可审计最干净；若要求 prompts/ 零变更则退 B 并接受行为不可控风险） |
| Q4 | 重试的可观测与错误展示口径（BR-033） | A. `generation.retry` 事件 + 终态 `retried` 标记 + ErrorCard 按错误码给「建议改写问题」文案（FR-033 验收 2） B. 只写日志，不动 API/前端 | **A**（FR-033 验收 2 与 FR-052 要求展示；B 验收不达标） |
| Q5 | 是否做失败卡片「手动重试」按钮 | A. 不做（重新提问即天然重试） B. 做（复用同一问题一键重跑） | **A**（B 引入第二套重试口径与状态边界，本轮属扩范围；后续真有需要再立项） |
| Q6 | AI Evals 是否本轮跑真实黄金回归（25 例基线，产生 API 费用） | A. 跑一次 B. 只做 FakeGateway/契约测试，真实回归延后 | **A**（Q3=A 时是 v7 切换硬门槛；即使 Q3=B 也验证正常路径零退化；DashScope 不可用则降级 B 并记录） |

> **大白话**：这份规格要你拍板 6 件事。
> ①AI 查数失败后，哪些失败允许它"自己再试一次"？我建议：只有"AI 自己写错了"（比如输出乱码、引用了不存在的字段）才允许自动重试一次；像"查询太慢超时"、"安全拦截"、"AI 服务挂了"这些都不自动重试——超时重跑还是慢，安全拦截绝不能绕。
> ②"自动改正"怎么改？我建议：把"你刚才错在哪"（比如"你引用的字段不存在"）告诉 AI，让它重新理解一次；程序绝不偷偷帮它换字段、删条件——不然数字口径就变了，宁可失败也不能算错。
> ③"错在哪"这句话怎么传给 AI？正规做法是给 AI 的"说明书"（提示词）出个新版本、加一句"如果给了错误反馈就照着改"，然后跑 25 道黄金题确认没变笨（我推荐）；省事做法是塞进现有通道不改说明书，但 AI 不一定领会，出问题也没法测。
> ④重试过程要不要让用户看见？我建议：看见——失败卡片写清"已自动重试 1 次仍失败"和"建议换个说法提问"，执行记录里能查到重试痕迹，不藏着。
> ⑤失败卡片要不要加一个"手动重试"按钮？我建议不加：你把问题再发一遍就是重试，加按钮等于多一套重试规则要维护。
> ⑥要不要花钱跑一次 25 道题的 AI 黄金测试？我建议跑：这轮动了"和 AI 对话的方式"，必须确认没把 AI 改笨。
> 你逐条点头或改选项后，我按 DP-038→DP-042 的顺序开发，每步带真实测试证据来验收。

---

## 8. 任务清单与执行顺序（每步可独立验收）

| 顺序 | 任务 | 交付物 | 独立验收标准 |
|---|---|---|---|
| 1 | DP-038 重试判定 + 修复反馈 | `services/retry_policy.py`、`errors.py` kind/detail 扩展 + `tests/unit/test_retry_policy.py` | TDD 先红后绿证据 + 单测全过；纯函数模块，不接 API/UI |
| 2 | DP-039 网关修复通道 + 提示词 | `openai_compatible_gateway.analyze(repair_feedback)`、Q3 对应提示词产物（v7+registry 或 context 通道）+ 契约测试 | 契约测试全过；无反馈调用 payload 与现状等价（黄金口径不变） |
| 3 | DP-040 编排尝试环 | `analysis_orchestrator.py` 尝试环 + `generation.retry` 事件 + `Settings.max_generation_retries` + 集成测试 | §3.1 GWT 后端侧留证；零重试矩阵计数断言全过 |
| 4 | DP-041 错误展示 | `api/runs.py` error 载荷、`api/runs.ts`、`ErrorCard.vue` | `npm build` 通过 + §6.2 实机清单（需你本机点验） |
| 5 | DP-042 回归 + AI Evals + 文档 | 黄金回归记录 + 全量回归记录 + progress/decision-log/PRD/UX/08-test-plan/README/本文档 §9 回填 | 计数与文档口径一致；决策记录落档 |

> 任务间以 Git 提交分隔（提交需你明确指令），每步可单独回滚；执行中发现真实缺陷走缺陷流程并记录，不改测试迁就实现；范围外问题只记录、经你批准后才纳入。

---

## 9. 技术方案与执行记录（确认后逐任务回填）

> 技术方案已按 Q1～Q6 确认结论定稿（DEC-20261208-45）：self-repair（脱敏反馈重新生成，程序不代改）；提示词 v7 新增 `{{repair_feedback}}` 变量 + 版本流程；重试范围仅生成段可修复错误、1 次上限；`generation.retry` 事件 + `retried` 标记 + 建议文案；不做手动重试按钮；跑真实黄金回归。

### 9.1 执行记录（回填）

| 任务 | 结果 | 提交 |
|---|---|---|
| DP-038 | `services/retry_policy.py`（`classify_retryable`/`build_repair_feedback`/`_sanitize_detail` 纯函数，`MAX_FEEDBACK_DETAIL_LEN=200`）+ `errors.py` `ModelInvalidOutputError` 增 `kind`（format/semantic）/`detail` 属性（只增不改，默认 kind=format 向后兼容）；`tests/unit/test_retry_policy.py` **22 条**（可重试 4 / 边界 4 / 零重试矩阵 9 / 安全 4 + 契约 1）；TDD 先红（ImportError 收集期失败）后绿（22 passed）；变异检查 2 轮：①关闭 detail 截断→1 条抓出 ②重试判定全放行→9 条抓出，还原后复绿；全量 **831 passed** 零失败（809+22） | 待回填（随收尾统一提交） |
| DP-039 | `prompts/intent/parse_intent.v7.md`（由 v6 逐字节生成，仅插入【上次解析失败反馈】区）+ `registry.yaml`（v7 active / v6 deprecated，SHA-256 登记）+ `prompt_registry.ALLOWED_TEMPLATE_VARS` 增 `repair_feedback` + `openai_compatible_gateway.analyze` 增 `repair_feedback` 参数与 kind/detail 分类（semantic 带脱敏 detail、message 保持脱敏）+ `evals/runners/evaluate_model.py` 变量供给适配（断言逻辑零改动）；契约/注册表测试 **6 条**（反馈渲染/空反馈/semantic kind+detail/format kind/v7 激活与 v6 正文逐字保留/白名单）；TDD 先红（5 failed：TypeError/缺变量/kind 未细分/v6 仍 active/白名单）后绿（35 passed）；变异检查：分类失效→1 条抓出还原复绿；全量 **837 passed** 零失败（831+6）；**规格偏差披露**：§5"无反馈 payload 与 v6 逐字节等价"落实为「v7 = v6 + 唯一新增反馈区（`v7.replace(区块,"") == v6` 钉住）」——空反馈时渲染多一行区头，若强求逐字节等价需把提示词正文内联进业务代码（违反提示词管理规范第 1 条），行为等价由黄金回归（DP-042）把关 | 待回填（随收尾统一提交） |
| DP-040 | `analysis_orchestrator` 新增 `_parse_with_retry`（PARSING 窗口尝试环，澄清/拒答为合法输出）与 `_append_retry_event`（`generation.retry` 事件，脱敏只记类别/错误码）+ `config.Settings.max_generation_retries`（默认 1、`le=1` 上限锁死）+ `ModelGateway` 协议与 4 处 FakeGateway 接口适配（加 `repair_feedback` 形参）；集成测试 **9 条**（成功重试/首过零事件/重试转澄清/耗尽恰 2 次/修复期不可用/零重试矩阵：模型不可用+安全拒绝+编译错误+超时）；TDD 先红（4 failed，零重试守卫 1 条先过）后绿（26 passed）；变异检查：重试判定失效→3 条抓出还原复绿（安全拒绝/超时在尝试环外，结构上不受变异影响=设计验证）；全量 **846 passed** 零失败（837+9）；**任务边界微调**：`retried` 标记按 retry 事件派生、在 DP-041 随 error 载荷落地 | 待回填（随收尾统一提交） |
| DP-041 | `api/runs.py` error 载荷增 `suggestion`（按错误码映射「建议改写问题」类文案，13 错误码 + 兜底）与 `retried`（按 `generation.retry` 事件派生，只增不改契约）+ `frontend/api/runs.ts` 类型 + `ErrorCard.vue`（`已自动重试 1 次仍失败` 行 + suggestion 优先展示）；集成断言 2 处加严（suggestion 专指文案/retried 真假各一）；TDD 先红（KeyError: 'retried' 2 条）后绿（26 passed）；变异检查：建议映射失效→1 条抓出还原复绿；`npm build` 通过（仅既有 chunk 体积警告）；全量 **846 passed** 零失败；实机清单 §6.2 待负责人点验 | 待回填（随收尾统一提交） |
| DP-042 | 真实黄金回归 **25/25 = 100%**（qwen3.8-flash @ intent.parse_intent **v7**，`evals/baselines/intent/intent_eval_run.json`）——v7 切换门槛通过、正常路径零退化；全量回归 **846 passed 零失败**（809 + 37：单测 24/契约 4/集成 9）；文档同步（PRD FR-033 已实现、04-UX 重试行、08-test-plan 矩阵+EX-029/030、README 846 口径、decision-log DEC-20261208-45、progress §12、本文档 §9.1） | 待回填（随收尾统一提交） |

### 9.2 开发前基线（2026-12-08）

- 全量测试基线：**809 passed 零失败**（V0.4 收尾实测，README 口径一致）。
- AI Evals 基线：黄金集 **25/25**（qwen3.8-flash @ intent.parse_intent v6，V0.4 收尾实测）。
- 编号基线：DP 已用至 DP-037（本轮 DP-038～DP-042）；BR 已用至 BR-030（本轮 BR-031～BR-033）；EX 已用至 EX-028（本轮 EX-029～EX-030）；DEC 已用至 DEC-20261208-44（本轮从 DEC-20261208-45 起）。
