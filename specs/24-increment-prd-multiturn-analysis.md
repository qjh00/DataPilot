# 24 本轮增量 PRD / Spec（FR-066 更丰富的多轮分析）

- 文档状态：**已拍板（2026-12-09），进入实现**——§8 Q1～Q4 + 应答解析路线全部由项目负责人确认（DEC-20261209-69/70）
- 编写日期：2026-12-09
- 版本目标：FR-066「多轮追问上下文继承与对话历史」——落实 [03-PRD.md](../docs/03-PRD.md) §15.3 V1.2 清单最后一项「更丰富的多轮分析」（FR-023 多轮上下文的实装深化），并按拍板结果纳入澄清应答结构化改造（Q3=B）
- 输入依据：[03-PRD.md](../docs/03-PRD.md)（FR-023、FR-022、US-06、EV-009、§1.2「多轮断裂」痛点）、[02-product-positioning.md](../docs/02-product-positioning.md)（V1.3 行「更丰富的多轮分析、对比与下钻、保存常用问题」）、[05-architecture.md](../docs/05-architecture.md)（§3 模型/程序边界、§4.2 正常分析数据流「加载当前数据集和上一轮上下文快照」、§5.2 AnalysisIntent 契约、§6.1 状态机 PENDING_CLARIFICATION→PARSING 预留迁移）、2026-12-09 代码调研（结论见 §3）
- 编号规则：沿用 PRD §0.4 前缀体系；本轮新增 **FR-066**；任务 **DP-085～DP-090**；业务规则 **BR-073～BR-081**；异常场景 **EX-064～EX-069**。每个任务给出 SpecDD（Specification-Driven Development，规格驱动开发：先写可评审规格再写代码）必备字段与 TDD（Test-Driven Development，测试驱动开发：先写会失败的测试再写实现）测试设计
- 本文档为**增量 PRD**：只描述本轮变更；未涉及的既有需求（FR/NFR/BR/SEC/EV/EX 全量）保持有效

---

## 1. 与核心产品价值、现有流程的关系

### 1.1 功能定位判断

| 维度 | 判断 |
|---|---|
| 与核心价值的关系 | DataPilot 核心价值是「可信经营分析」。PRD §1.2 把「多轮断裂：追问时反复描述背景」列为五大痛点之一（用户调研 P6 同源），US-06「连续追问时不用重复背景」是 P0 用户故事。**FR-023 是 P0 需求，但其「继承上一轮指标、时间范围和过滤条件」的验收标准至今未实装**（§3 实证）——本轮把 P0 缺口补上，并让历史轮次可回看，属于核心价值的直接兑现，不是锦上添花 |
| 与现有流程的关系 | 处于主流程第 5～10 步（提问 → 解析 → 查询 → 展示 → 追问）的**对话层**：改变「提问时传给模型的上下文」「历史轮次的可见性」「澄清应答的提交机制」，不改查询生成、安全校验、执行、证据、导出任一环节的既有口径 |
| 是否改变产品定位/用户角色 | 否。服务对象仍是电商运营主管/店长（US-06），无新用户角色 |
| 是否跨模块架构调整 | **不需要**。05-architecture §4.2 本来就设计了「ConversationService：加载当前数据集和**上一轮上下文快照**」这一步，提示词 v10 也已预留 `{{context_json}}` 占位符；状态机预留了 `PENDING_CLARIFICATION → PARSING` 恢复迁移——本轮是把设计中已有但未接通的链路接通（详见 §6），不动架构分层 |
| 是否触碰 AI 链路 | **是（小改）**。需新增提示词版本 `parse_intent.v11`（多轮继承规则 + 澄清问答使用规则，见 §6.3），按提示词管理规范：新建版本文件、registry 登记 SHA-256、黄金问题集回归通过后才切换 active。查询/安全仍全由确定性程序负责（提示词不承担安全边界） |
| 流程结论 | **按增量流程执行**，不切换完整迭代；§8 拍板已完成（DEC-20261209-69/70） |

### 1.2 为什么值得做

| 问题 | 现状行为（2026-12-09 代码核实） | 后果 |
|---|---|---|
| 追问不继承上下文 | `context_json` 通道存在但唯一调用方从不传值（恒 `{}`），每轮提问都是孤立问题 | FR-023 验收例「按渠道拆一下」无法继承指标和时间，只能触发澄清或猜错——P0 需求名存实亡 |
| 历史轮次不可见 | 无会话轮次查询接口；前端新提问即清空上一轮结果 | 用户无法对照上一轮结果追问，「追问时反复描述背景」痛点未解（P6） |
| 澄清与多轮脱节 | 澄清应答靠前端把答案拼进问题文本（DP-027），结构化合并服务（DP-013）是死代码且不可直接用（§3-3） | 上下文信息全挤在问题文本里，易嵌套失真；「最多澄清 2 轮」上限跨追问不生效 |
| 多轮质量无测量 | 黄金问题集 39 条全部单轮，EV-009「多轮一致性」待基线 | 多轮效果好坏没有证据口径 |

### 1.3 现状调研结论（2026-12-09，实证）

1. **上下文通道闲置**：提示词 [parse_intent.v10.md](../prompts/intent/parse_intent.v10.md) L12-13 已有「【已有对话上下文】（没有则为空对象）{{context_json}}」占位符；网关 [openai_compatible_gateway.py](../src/datapilot/infrastructure/model/openai_compatible_gateway.py#L75-L98) `analyze()` 有 `context: str = ""` 参数并渲染进 `context_json`；但**唯一调用方** [analysis_orchestrator.py](../src/datapilot/services/analysis_orchestrator.py#L470-L476) `_parse_with_retry` 不传 `context` → 恒为 `{}`。v10 提示词也没有任何「如何使用上下文」的规则。
2. **快照字段闲置**：`conversation_turns.context_snapshot_json`（[0001_initial.sql](../src/datapilot/infrastructure/db/migrations/0001_initial.sql#L69)）建表即有，但 `submit_turn` 恒写 NULL（[conversation_service.py](../src/datapilot/services/conversation_service.py#L102)），仅 `switch_dataset` 会清它（L177-185，防旧条件混入）。
3. **DP-013 确定性合并不适用于澄清应答主路径**：[context_merge_service.py](../src/datapilot/services/context_merge_service.py) 的 `merge_context` 需要一个**完整基础意图**做底（单测中 `prev_intent` 是上一轮完整意图）；但澄清 outcome（ClarificationRequest）不携带任何半成品意图，首轮被澄清时无底可拼；且其 option_id→catalog 映射按索引硬映射，会把上一轮未提及的条件静默搬入。拍板结论（DEC-20261209-70）：**澄清应答走「结构化重解析」（路线乙），不接通 DP-013**。
4. **澄清应答实际走前端文本拼接**：[AnalysisView.vue](../frontend/src/views/AnalysisView.vue#L56-L71) 点选后确定性拼装 `基础问题（问题：答案；…）` 提交为**新 turn、新 run**（正则剥离旧后缀防括号嵌套）。`clarification_round` 记在 run 上（[0004_add_clarification.sql](../src/datapilot/infrastructure/db/migrations/0004_add_clarification.sql)），新 run 恒从 0 计 → 「最多澄清 2 轮」（FR-022/BR）在跨追问路径上不生效；状态机虽留有 `PENDING_CLARIFICATION → PARSING` 恢复迁移（[run_state.py](../src/datapilot/domain/runs/run_state.py#L49-L51)），但无任何恢复接口。
5. **无对话历史**：[sessions.py](../src/datapilot/api/sessions.py) 只有 POST turns（提交）没有 GET turns（回看）；前端 [run.ts](../frontend/src/stores/run.ts#L73-L83) 单 run 模型，提交新问题即清空上一轮 result/evidence。
6. **评估现状**：`evals/runners/evaluate_model.py` 渲染提示词时 `context_json` 固定 `"{}"`（L278），黄金集 [model_cases.json](../tests/golden/model_cases.json) 39 条全部单轮；EV-009 多轮一致性待基线。
7. **既有可复用资产**：`runs.intent_json` 已固化每轮结构化意图（[0001_initial.sql](../src/datapilot/infrastructure/db/migrations/0001_initial.sql#L82)）；结果规范化已产出列名/行数/截断标志（ResultService）；执行记录脱敏口径（问题/SQL 不明文回显）可直接沿用到历史接口；`switch_dataset` 已有上下文清空逻辑；状态机预留恢复迁移。

---

## 2. 功能范围与非目标

### 2.1 功能范围（FR-066）

**FR-066 多轮追问上下文继承与对话历史（P2 落地，补实 FR-023 P0 缺口）**：同一数据集会话内，追问时把上一轮已固化的意图与受限结果摘要作为上下文提供给意图解析模型，使「按渠道拆一下」这类增量式追问能继承上一轮指标、时间范围和过滤条件（用户明确修改的要素以问题为准）；提供会话历史查看；澄清应答改为结构化提交并在原 run 上恢复执行。

拆为四块：

| 子能力 | 内容 | 对应缺口 |
|---|---|---|
| A. 追问上下文继承 | 程序侧组装 `context_json`（上一轮问题 + intent 摘要 + 受限结果摘要）传给模型；提示词 v11 增加继承规则 | §3-1、§3-2 |
| B. 对话历史可见 | `GET /sessions/{id}/turns` + 前端历史面板（轮次列表、点击回看该轮结果/证据摘要） | §3-5 |
| C. 多轮质量测量 | 多轮黄金用例（追问继承类）+ EV-009 基线记录 | §3-6 |
| D. 澄清结构化应答（Q3=B） | `POST /runs/{run_id}/clarify` 结构化答案 + 同 run 恢复（PENDING_CLARIFICATION→PARSING）+ 2 轮上限生效 + 前端澄清卡改造（替换 DP-027 文本拼接路径） | §3-3、§3-4 |

### 2.2 非目标（明确不做）

1. **跨数据集多轮联合**：FR-062～FR-064 是另一条主线（另行推进）；本轮上下文继承严格限同一数据集内（切换数据集即清空，沿用既有 BR）。
2. **对比与下钻、保存常用问题**：[02-product-positioning.md](../docs/02-product-positioning.md) V1.3 与本项并列的另两项，不在本轮；`AnalysisIntent.comparison` 字段维持 null-only。
3. 不改安全模型、查询策略、500 行/15 秒资源限制、证据/导出口径。
4. 不做多会话并行管理、不做跨会话记忆、不做无限上下文窗口（只带最近 1 轮，Q1=A）。
5. 不做流式输出、不改轮询机制。
6. 不接通 DP-013 `merge_context`（DEC-20261209-70，理由见 §1.3-3）；该模块及其单测原样保留，不做删除。

---

## 3. 业务规则（BR-073～BR-081）

| ID | 规则 | 级别 |
|---|---|---|
| BR-073 | 上下文只在同一数据集会话内继承；切换数据集后不继承旧上下文（沿用 switch_dataset 清空逻辑，同时清「继承源」标记） | P0 |
| BR-074 | **继承源**：同会话内**最近一个有 `intent_json` 的 run**（SUCCEEDED / EMPTY 终态）；REFUSED / FAILED / TIMED_OUT / PENDING_CLARIFICATION 轮次不作为继承源（其 intent 未固化或无效）。无继承源时按无上下文处理 | P0 |
| BR-075 | **继承规则**：用户问题中明确表达的要素以问题为准（覆盖上下文）；问题未提及的要素（指标、时间范围、过滤、维度）默认继承上下文；冲突时以问题为准。合并由模型按提示词 v11 规则输出**完整 intent**，程序只做校验不做猜（确定性校验链 catalog/范围/安全不变） | P0 |
| BR-076 | **受限摘要**：传给模型的上下文只含上一轮问题原文、intent（field_id/metric_id 级结构）、结果列名、行数、截断标志；**不含任何数据行**（守住 05-architecture「不向模型发送完整数据集」约束） | P0 |
| BR-077 | **可审计**：组装出的上下文落 `conversation_turns.context_snapshot_json`；run 仍记录 prompt_id / prompt_version / prompt_hash；澄清问答以 `run.clarification_answered` 事件落 run_events（脱敏：只记 question_id/option_id 级，不记自由文本）。历史运行的证据口径不因提示词升级而改变 | P0 |
| BR-078 | **历史脱敏**：会话历史接口沿用执行记录脱敏口径（不回显 SQL 明文；问题文本按既有 runs 口径处理），以契约测试固化 | P1 |
| BR-079 | **澄清结构化应答**：`POST /runs/{run_id}/clarify` 只接受 `question_id + option_id` 且 option_id 必须在该轮澄清实际提供的选项内；仅 `PENDING_CLARIFICATION` 态可应答，其余态 409 | P0 |
| BR-080 | **同 run 恢复与轮次上限**：应答后在**原 run** 上恢复（PENDING_CLARIFICATION → PARSING，状态机既有合法迁移），重新解析时携带「原问题 + 结构化澄清问答」；`clarification_round` 在同一 run 上累计，超过 2 轮强制 REFUSED(NEED_MORE_INFO)（FR-022 口径真正生效） | P0 |
| BR-081 | **DP-027 文本拼接路径下线**：前端澄清卡改走结构化接口；原「拼文本提新 run」路径由本轮替换（REPLACE，决策见 DEC-20261209-70），不再维护双路径 | P1 |

## 4. 异常场景（EX-064～EX-069）

| ID | 场景 | 处理 | 用户可见 |
|---|---|---|---|
| EX-064 | 上一 run 无有效 intent（首轮提问 / 上轮澄清、拒答、失败） | 降级为无上下文（`context_json` 不含 previous），不报错、不阻塞 | 无感知 |
| EX-065 | 上下文组装失败（快照缺失/JSON 损坏/结果产物已删） | 降级为无上下文，记录 `context.degraded` 事件（脱敏），提问照常执行 | 无感知 |
| EX-066 | 历史轮次的结果产物缺失（如产物被清理；注意：数据集删除按 BR-037 会连同会话/轮次一并删除，不存在"删数据集后还能看历史"的场景） | 轮次仍列出（question/状态保留），`result_available=false` 标记「不可用」，不报 500 | 明确提示 |
| EX-067 | 模型受上下文影响输出编造/冲突要素 | 既有确定性校验链（catalog 校验、范围校验、安全校验）照常拒绝，走 FR-033 修复重试或失败口径；**上下文不豁免任何校验** | 既有错误口径 |
| EX-068 | 澄清应答非法（run 非挂起态 / question_id 不存在 / option_id 不在选项内 / 漏答必答项） | 400/409 拒绝，run 状态不变，可重新应答 | 明确错误提示 |
| EX-069 | 应答恢复执行中途进程崩溃 | 恢复机制（recover_stale_runs）把 PARSING 等中间态标 FAILED(RECOVERED_AFTER_CRASH)；用户可重新提问；PENDING_CLARIFICATION 态本身不受影响 | 既有恢复口径 |

## 5. 验收标准（GWT，核心）

1. Given 上一轮成功查询「最近 30 天各渠道销售额」，When 追问「按渠道拆一下」（或「那按商品拆呢」类增量追问），Then 继承指标（销售额）与时间（近 30 天）并按追问生成查询，不再反问指标和时间（FR-023 验收例直接覆盖）。
2. Given 上一轮查询同上，When 追问「改成近 7 天的」，Then 时间范围被修改为近 7 天，指标继承，不沿用旧时间。
3. Given 上一轮为拒答或失败，When 追问任意问题，Then 按无上下文解析（上下文不含 previous 有据可查）。
4. Given 会话切换数据集，When 在新数据集提问，Then 不继承切换前上下文。
5. Given 会话内已有 ≥2 轮问答，When 打开分析页历史面板，Then 可见各轮问题、状态，点击可回看该轮结果表格/证据摘要。
6. Given 上下文组装异常（EX-065 注入），When 提交追问，Then 降级为无上下文正常执行并记录事件，接口不报错。
7. Given 某轮触发澄清，When 用户点选答案提交，Then 在**原 run** 上恢复执行并成功出结果（不再创建新 run），`run.clarification_answered` 事件有据可查。
8. Given 同一 run 已澄清 2 轮仍未明确，When 再次应答后仍输出澄清，Then run 转 REFUSED(NEED_MORE_INFO) 并给出人工确认建议。
9. Given 澄清应答含非法 option_id，When 提交，Then 400/409 拒绝且 run 状态不变。
10. Given 本轮全部完成，When 跑全量回归，Then ≥1143 既有测试零失败（只增不改口径）；黄金问题集回归通过且不劣化；多轮任务测试记录 EV-009 基线。

---

## 6. 增量设计（受影响的页面 / 模块 / 接口 / 数据结构 / AI 链路 / 测试）

### 6.1 总原则

**优先复用**：`runs.intent_json`（已固化）、结果规范化产物（列名/行数/截断）、`context_snapshot_json` 字段（建表已有，**零新增迁移**）、`switch_dataset` 清理逻辑、执行记录脱敏口径、`{{context_json}}` 提示词通道、状态机 `PENDING_CLARIFICATION → PARSING` 预留迁移（直接启用，不动迁移表）。安全口径零变化。

### 6.2 后端（新增/修改）

| 模块 | 变更 | 说明 |
|---|---|---|
| `services/context_builder.py`（新） | 纯函数：按 BR-074 筛选继承源 run 的 intent_json + 结果摘要 → 组装 `{"previous": {...}}`；澄清恢复时附加 `clarifications` 问答块 | 不调模型、不确定继承内容（继承是模型职责）；失败抛可识别异常供降级（EX-065） |
| `services/analysis_orchestrator.py` | ① `_execute` 解析前调 ContextBuilder 传 `context` 进 `gateway.analyze`（参数已有）；② 新增 `resume_clarification(run_id, answers)`：校验 → `run.clarification_answered` 事件 → PENDING_CLARIFICATION→PARSING → 带澄清问答重解析 → 复用既有管线；③ 澄清轮次判定改按同 run 累计（BR-080） | EX-065 降级 + `context.degraded` 事件；EX-067 校验链不动 |
| `services/conversation_service.py` | `submit_turn` 落 `context_snapshot_json`（BR-077） | 字段已有，只是开始写 |
| `api/sessions.py` | 新增 `GET /sessions/{id}/turns`：分页返回轮次（sequence、question、run_id、state、row_count、结果可用性），脱敏沿用 runs 口径 | 历史面板数据源 |
| `api/runs.py` | 新增 `POST /runs/{run_id}/clarify`：`{"answers": [{"question_id", "option_id"}]}`，BR-079 校验 | 202 返回 run_id，前端续轮询同 run |
| `repositories/run_repository.py` | 新增 `list_turns_with_runs(session_id)` 查询；`get_last_intent_run(session_id)` 继承源查询 | 参数化 SQL、列白名单 |

### 6.3 AI 链路（提示词，Q4=A）

- 新建 `prompts/intent/parse_intent.v11.md`：在 v10 基础上新增两节——
  - 【多轮继承规则】：上下文含 `previous` 且本轮问题未明确某要素时，默认继承其指标/时间/过滤/维度；问题明确表达的要素覆盖上下文；输出始终是完整 intent，禁止输出增量补丁。
  - 【澄清问答使用规则】：上下文含 `clarifications`（结构化问答）时，必须把答案合并进本次输出的意图；已有答案不得再反问。
- `prompts/registry.yaml` 登记 v11（prompt_id、version、sha256、changelog、updated_at），黄金问题集回归（39 条存量不劣化）+ 新增多轮黄金用例（追问继承 / 明确修改 / 无上下文首轮 / 澄清问答合并，约 8～12 条）通过后切换 `active`；v10 保留可回滚。
- `evals/runners/evaluate_model.py` 与黄金测试扩展：用例支持可选 `context` 字段（现状固定 `"{}"`）。
- 每次运行继续记录 prompt_id/version/sha256，历史运行证据口径不变（BR-077）。
- **模型输出结构（AnalysisIntent / ClarificationRequest JSON Schema）不变**——继承与应答合并都发生在输入侧，下游 QueryBuilder/QueryPolicy/QueryWorker 零改动。

### 6.4 前端

| 位置 | 变更 |
|---|---|
| `api/sessions.ts` | 新增 `listTurns(sessionId)` |
| `api/runs.ts` | 新增 `submitClarification(runId, answers)` |
| `stores/run.ts` | ① 新增历史轮次状态（只读列表，不改单 run 轮询模型）；② 新增 `submitClarification` 动作：同 run 恢复轮询（PENDING_CLARIFICATION 从「终态停轮询」改为「应答后继续」） |
| `views/AnalysisView.vue` | ① 历史面板（侧栏/折叠列表）：轮次 + 状态徽标 + 点击回看该轮结果/证据（复用 ResultTable / EvidencePanel）；② 澄清卡改结构化提交（BR-081，替换 DP-027 文本拼接） |
| 复用 | ResultTable、EvidencePanel、RunStatusCard、状态中文映射 |

### 6.5 测试

| 层 | 内容 |
|---|---|
| unit | ContextBuilder：继承源筛选（BR-074）、摘要字段白名单（BR-076）、损坏快照降级（EX-065）、澄清问答块组装（BR-080） |
| integration | submit_turn 落 context_snapshot_json（BR-077）；orchestrator 传 context 到网关（fake gateway 断言收到非空 context）；EX-064/065 降级路径；resume_clarification 同 run 恢复 + 2 轮上限转 REFUSED（BR-080） |
| contract | GET /sessions/{id}/turns 响应契约 + 脱敏断言（BR-078）；POST /runs/{id}/clarify 契约（BR-079/EX-068）；EX-066 结果不可用口径 |
| golden / eval | 提示词 v11 黄金回归（存量 39 条）+ 新多轮用例；EV-009 多轮一致性基线记录（09 号报告登记，结论登记制，不虚构数值） |
| regression | 全量 ≥1143 零失败；npm run build；实机走查（追问继承 / 历史回看 / 澄清应答 / 切换数据集隔离） |

---

## 7. 任务清单（DP-085～DP-090；每任务独立可验收，PDCA + TDD 先红后绿）

| 任务 | 内容 | 验收 | 依赖 |
|---|---|---|---|
| DP-085 | ContextBuilder + orchestrator 接线 + turn 落库（BR-073～077、EX-064/065） | unit + integration 测试绿；fake gateway 收到正确 context | Q1=A |
| DP-086 | 提示词 v11（继承 + 澄清问答规则）+ registry 登记 + 黄金回归扩展（§6.3） | 存量黄金不劣化 + 新用例通过 + registry 结构/契约测试绿 | Q4=A、DP-085 |
| DP-087 | GET /sessions/{id}/turns + 仓储查询 + 契约测试（BR-078、EX-066） | 契约测试绿；脱敏断言过 | Q2=A |
| DP-088 | 前端历史面板 + 回看交互 + npm build + 实机走查 | build 过；走查清单 PASS | Q2=A、DP-087 |
| DP-089 | 澄清结构化应答：POST /runs/{id}/clarify + 同 run 恢复 + 2 轮上限 + 澄清卡改造（BR-079～081、EX-068/069） | 状态机迁移 + 集成 + 契约测试绿 | Q3=B + 路线乙 |
| DP-090 | 回归（≥1143 零失败）+ EV-009 基线记录 + 文档同步（03/04/05/07/09/progress/decision-log + 本文实施标注）+ 分批本地提交 | 全量绿 + 文档齐 | 全部 |

---

## 8. 拍板记录（2026-12-09，DEC-20261209-69/70）

| ID | 问题 | 拍板结果 |
|---|---|---|
| Q1 | 追问携带历史上下文范围 | **A. 仅最近 1 轮**（上一轮问题 + intent + 受限结果摘要） |
| Q2 | 前端对话历史面板 | **A. 做**（历史轮次可回看） |
| Q3 | 澄清应答机制 | **B. 改造为结构化应答**（同 run 恢复 + 2 轮上限生效） |
| Q4 | 提示词升级 | **A. 升级 v11** + 黄金问题集回归 |
| Q3 子项 | 澄清答案解析机制 | **路线乙：结构化重解析**（原问题 + 结构化答案重新解析；不接通 DP-013，理由见 §1.3-3，DEC-20261209-70） |

## 9. 风险与已知限制

1. **继承是概率性行为**：模型可能过度继承或漏继承；缓解 = 提示词规则 + 黄金多轮用例 + 确定性校验兜底（编造要素必被拒）；EV-009 记录基线但不承诺具体数值（与既有评估口径一致，不虚构指标）。
2. **上下文不等于对话记忆**：Q1=A 只带 1 轮，三轮以上的链式条件依赖（第 3 轮只依赖第 1 轮、未在第 2 轮出现）不在承诺内，属已知限制。
3. **澄清重解析多一次模型调用**：每轮澄清应答触发一次重解析（路线乙的固有成本），受 NFR-010 成本控制约束（单次超时 + 轮次上限 2 封顶）。
4. **提示词升级的回归成本**：每次动 v11 都要跑黄金回归（规范强制）；本轮只升一次，后续迭代按提示词管理规范执行。

---

## 10. 实施标注（DP-085～DP-090 完成，2026-12-09）

### 10.1 交付与规格一致性

- **FR-066 A 上下文继承**：`ContextBuilder` 实现 BR-073~076、EX-064/065；实际 `context_json` schema 与 §6.1 一致：`previous`（question / intent / result_summary{columns,row_count,total_row_count,truncated}）+ `clarifications`（`[{question, answer}]`，由 `ClarificationService.assemble_clarifications_block` 从 run 的 `clarification_answered` 事件累计组装）。turn 快照落 `conversation_turns.context_snapshot_json`（BR-077），异常收敛为空上下文（`context.degraded` 事件留痕）。
- **FR-066 B 会话历史**：`GET /sessions/{id}/turns` 按 §4 接口契约实现（BR-077/078、EX-066）；EX-066 表述在实现前已修正：数据集删除按 BR-037 连会话一并删除，「结果不可用」指产物缺失（`result_available=false`）场景。
- **FR-066 C 澄清结构化应答**：`POST /runs/{id}/clarify` + `resume_clarification` 同 run 恢复（BR-079~081、EX-068/069）；DP-027 前端文本拼接正则已删除，DP-013 `context_merge_service` 保留不删但退出主路径（路线乙，DEC-20261209-70）。
- **FR-066 D 提示词 v11**：`prompts/intent/parse_intent.v11.md`（v10 逐字保留 + 两节新规则），sha256 `5cad599d…587d7`；registry 登记 active，v10 转 deprecated 只读可回滚。澄清提示词（clarification.clarify）未改动。

### 10.2 验收证据

- **黄金回归**：47 题（M 30 + X 6 + S 3 + T 8）真实回归 **45/47 = 95.7%**，结构合格率 100%、拒答正确率 100%、存量 M 30/30 零劣化——达标切 active。证据 `evals/baselines/intent/intent_eval_v11_r2.json`（首轮 43/47 含评估器 `RowsMeasure` AttributeError 崩溃，`getattr` 安全取值修复后干净重测；评分器缺陷修复非调整期望）。已知偏差：X-003 明细显示列（dimensions）两轮复现；T-004「只看天猫的」过滤条件未继承（EV-009 基线弱点）。
- **EV-009 多轮一致性基线**：黄金 T 口径 6/7 + 实机 2/2 = **8/9（88.9%）**，弱点=过滤条件继承，登记 09 号报告 §18.2。
- **全量回归**：**1186 passed 零失败**（基线 1143 + 本轮新增），npm run build 通过。
- **API 实机走查**（真实模型 qwen3.8-flash + 真实数据集）：明确问题 SUCCEEDED（1730 口径正确）；追问「只看 paid 的」继承 sum(amount)+分组维度并追加 `status=paid` 过滤（结果随过滤变化）；「帮我分析一下数据。」→ 澄清 3 个带 `option_ids` 的 single_choice 问题 → 结构化应答 → **同 run_id 恢复**至 SUCCEEDED（事件链 `run.clarification_answered(round=1)` + `clarification.resumed`）；HISTORY 接口 total/序号/可用性正确。证据 `backup/walkthrough_report.json`、`backup/walkthrough_inherit.json`。
- **UI 走查**（浏览器代理）：结果表、历史面板（多轮列表 2 轮 + 状态徽标）、回看弹窗（结果 + 来源口径摘要含 `intent.parse_intent@v11`）均 PASS；UI 会话内追问「只看 paid 的」继承生效（1730→1640，过滤后数值下降）；澄清卡渲染出现但见 10.3 缺口。

### 10.3 走查发现（如实登记，DEC-20261209-71）

1. **走查工具乱码（非产品缺陷）**：PowerShell 5 脚本无 BOM 按 GBK 解析 + `Invoke-RestMethod` 请求体 Latin-1 编码，中文提问被压成「?」入库，模型对乱码提问要求澄清属正确行为；改 Python UTF-8 走查后全链路正常。教训：Windows + PowerShell 5 走查中文负载必须用 UTF-8 工具链。
2. **澄清问题 kind 输出波动（体验缺口）→ 已按方案 A 关闭（2026-12-10，DEC-20261209-72）**：同一问题 API 走查返回带选项 single_choice（可结构化应答），UI 走查却返回 text 型问题（`option_ids` 空）——澄清卡无选项按钮、提交按钮置灰。负责人拍板方案 A：parse_intent **v12** 硬化（每问 kind=single_choice 禁 text、option_ids 必须非空、仅凭选项可回答）+ 评估器新增 `clar_questions_answerable` 结构门禁。黄金回归 47 题达标（综合 95.7% 零劣化、澄清可点选 8/8、证据 `evals/baselines/intent/intent_eval_v12.json`）切 active；实机 4 问全带选项、同 run 恢复 SUCCEEDED。
3. **模型字段混淆波动**：「按 channel_code 分组」两次被解析为 category_code，随后对照实验同问法正确——`field_id` 直传无映射环节（已查证），定性模型随机波动、与多轮无关。
4. **2 轮澄清上限实机未触发**（需模型连续两轮澄清，不可强制），由集成测试（FakeGateway）覆盖 BR-081 边界。
