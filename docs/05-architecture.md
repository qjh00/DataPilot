# 05 技术架构设计

- 文档状态：阶段五架构草案，旧项目只读审计已完成，待架构评审；**V2.0 协作迭代架构增补见 §20（2026-12-10，待负责人确认）**
- 编写日期：2026-12-04
- 最近修订：2026-12-10，V2.0 协作迭代阶段五修订（新增 §20 权限与协作架构：鉴权横切/迁移 0012/归属穿透/审计链路/局域网部署/并发冲突，§0.1 与 §13 两条旧约束废止标注，DEC-20261210-91~96）
- 输入依据：[03-PRD.md](./03-PRD.md)（已确认）、[04-UX-design.md](./04-UX-design.md)（9 项评审已确认）
- 本文范围：系统架构、模块职责、数据流、AI 调用链、逻辑数据库、接口契约、状态管理、部署、安全与旧代码迁移评估
- 不在本阶段定稿：编程语言、Web 框架、Agent 框架、模型供应商、查询引擎和图表库的具体产品选型；这些在阶段六比较后确认
- 当前不开发正式业务代码，不修改旧项目

---

## 0. 架构目标与约束

### 0.1 架构必须满足的业务约束

| 约束 | 架构响应 |
|---|---|
| 本地单用户、Windows 桌面 Web | ~~仅绑定本机回环地址，不引入登录、多租户和云端控制面~~ **V2.0 修订（2026-12-10，DEC-20261210-91/92）**：改为局域网小团队（3~10 人）登录使用，绑定局域网地址 + 三角色 RBAC（基于角色的访问控制）+ 操作级审计（见 §20）；多租户（一套系统服务多个相互隔离的组织）与云端控制面仍不做 |
| CSV/Excel 上传，单文件 20 MB、100000 行 | 导入与查询分离；上传校验在创建数据集之前完成 |
| 6 份业务数据集、汇总表、数据字典 | 数据集类型显式区分；汇总表可独立查询，字典不可查询 |
| 首版禁止跨表关联 | V1.2 改为受控关联（DEC-20261208-51）：仅已声明关系上的等值 INNER/LEFT JOIN；查询以"主数据集+关联集"范围编译，未声明关联一律拒绝（见 §17） |
| 自然语言查数与受控分析 | 大模型产出结构化意图，确定性程序生成 SQL |
| 所有数字可追溯 | 查询结果、图表、导出和证据共享同一个运行标识 |
| 只读、15 秒超时、500 行上限 | 程序级校验、只读执行连接、可中断执行器和统一截断 |
| 最多 2 轮澄清，每轮最多 5 问 | 服务端状态机控制，不由模型自行决定无限追问 |
| SQL 默认折叠但可审计 | 保存实际执行 SQL 与安全校验结果，前端按证据契约读取 |
| CSV + 独立 Markdown 说明、PNG | 导出服务生成同一运行标识下的多个 artifact（产物） |
| 失败、拒答和人工确认可区分 | 统一运行状态机和错误码，不把异常都折叠为“失败” |
| 不向模型发送完整数据集 | 模型只接收字段、指标、问题及必要的受限结果摘要 |
| 备份不写 C 盘 | 备份位置固定为工作区 `backup/` |

### 0.2 架构决策提案

| 决策 ID | 提案 | 为什么 | 代价/限制 |
|---|---|---|---|
| AR-D01 | 本地模块化单服务 + 独立查询工作进程 | 保持部署简单，同时让查询超时可中断 | 比单一进程多一层本地进程通信 |
| AR-D02 | 大模型输出 `AnalysisIntent`，不输出可执行 SQL | 把权限、字段、聚合和 SQL 安全交给确定性程序 | 支持的问题类型必须受意图结构约束 |
| AR-D03 | 元数据数据库与分析数据库分离 | 查询执行器不能读取日志、密钥配置和执行记录 | 需要两个逻辑存储与明确边界 |
| AR-D04 | 查询使用服务端生成的内部表名和字段名 | 避免用户文件名、列名直接进入 SQL 标识符 | 需要字段映射与别名层 |
| AR-D05 | MVP 使用 REST + 短轮询获取运行状态 | 满足 15 秒内的状态更新，避免引入复杂长连接 | 实时性取决于轮询间隔，不能伪装成流式思维 |
| AR-D06 | 服务端是唯一状态权威 | 防止刷新、重复提交和并发操作造成结果错配 | 前端不能只在内存中保存最终状态 |
| AR-D07 | 模型解释是可选增强，失败时降级为确定性摘要 | 解释错误不能破坏已验证的查询结果 | 需要数值引用校验与降级模板 |

---

## 1. 系统架构图

```text
浏览器：本地 Web UI
  ├─ 数据集 / 预览质量 / 指标 / 分析会话 / 执行记录
  └─ 仅保存临时表单状态；运行状态以服务端为准
       │ HTTP REST + 运行状态轮询
       ▼
DataPilot 应用服务（模块化单服务）
  ├─ API 层
  │   ├─ UploadController / DatasetController / MetricController
  │   └─ AnalysisController / RunController / ExportController
  ├─ 领域服务
  │   ├─ DatasetService：上传、校验、解析、质量概览、数据集注册
  │   ├─ SemanticService：字段目录、结构化指标、指标校验与快照
  │   ├─ ConversationService：会话、上下文、澄清轮次、数据集切换
  │   ├─ AnalysisOrchestrator：意图解析、澄清、查询计划、解释降级
  │   ├─ QueryBuilder：AnalysisIntent → 单表只读 SQL
  │   ├─ QueryPolicy：字段 / 指标 / 只读 / 资源 / 导出策略
  │   ├─ RunService：状态机、事件、执行记录
  │   ├─ ResultService：表格、图表配置、截断、0 行
  │   ├─ EvidenceService：口径、来源、条件、SQL、执行统计
  │   └─ ExportService：纯数据 CSV、说明 Markdown、带标题 PNG
  └─ 基础设施端口与受控连接
      ├─ ModelGateway ──仅结构化意图/受限摘要──> 外部大模型 API
      │       ├─ 意图解析 / 澄清 / 解释
      │       └─ 无数据库、文件或 QueryWorker 工具权限
      ├─ MetadataRepository ──读写──> 元数据数据库
      │       └─ datasets / fields / metrics / sessions / turns / runs / events / artifacts
      ├─ FileStorage ──受控读写──> 工作区文件存储
      │       └─ data/ / exports/ / logs/ / backup/
      ├─ AuditLogger ──脱敏事件──> logs/（工作区文件存储）
      ├─ AnalyticsCatalog ──仅导入时独立写连接──> 分析数据库
      │       └─ 创建或替换当前数据集自己的内部表，随后关闭写连接
      └─ QueryWorkerClient ──内部查询请求──> 本地查询工作进程 QueryWorker
              ├─ 无网络；无元数据库、原始文件、日志和导出权限
              ├─ 单条 SELECT；15 秒终止；501 行探测、最多 500 行返回
              └─ 只读连接──> 分析数据库
                      ├─ 每个可查询数据集一张内部表，使用内部表名与字段名
                      └─ 不包含元数据、日志或密钥；数据字典不建分析表
```

### 1.1 为什么不是“大模型直接调用 SQL 工具”

旧式 Function Calling 链路通常是“模型生成 SQL → 工具执行”。新架构改为：

```text
模型生成结构化意图
→ 程序检查数据集、字段、指标、时间、权限和资源
→ 程序生成 SQL
→ 程序再次解析和校验 SQL
→ 只读工作进程执行
```

这样模型即使输出未知字段、危险 SQL 片段或数据中的恶意指令，也不能直接变成数据库操作。

---

## 2. 核心模块职责

| 模块 | 确定性/概率性 | 核心职责 | 明确不负责 |
|---|---|---|---|
| API 层 | 确定性 | 参数校验、请求标识、响应契约、错误映射 | 不编写业务 SQL |
| DatasetService | 确定性 | 文件校验、工作表选择、解析、注册、预览和质量概览 | 不让模型决定文件是否可访问 |
| SemanticService | 确定性 | 字段目录、结构化指标、指标快照、字段映射 | 不让模型创造字段或公式 |
| ConversationService | 确定性 | 会话上下文、数据集绑定、2 轮澄清计数、切换重置 | 不让客户端单独决定最终上下文 |
| AnalysisOrchestrator | 编排概率性与确定性步骤 | 调用模型、校验意图、决定澄清/拒答/继续 | 不直接执行 SQL |
| ModelGateway | 概率性接口的确定性强约束 | 模型调用、提示词版本加载与哈希校验、超时、结构校验、最小化数据发送 | 不暴露数据库或文件工具；业务代码不得内联提示词 |
| QueryBuilder | 确定性 | 将合法意图编译为单表参数化 SQL | 不执行模型传入的 SQL 字符串 |
| QueryPolicy | 确定性 | 数据集范围、字段、指标、只读、超时和行数策略 | 不依赖 Prompt 保证安全 |
| QueryWorker | 确定性 | 只读执行、取消/终止、结果上限、执行统计 | 不访问元数据、日志和外网 |
| ResultService | 确定性 | 表格、0 行、500 行截断、图表数据同源 | 不让模型补数据点 |
| EvidenceService | 确定性 | 汇总口径快照、来源、条件、SQL、耗时、行数 | 不用模型生成证据 |
| ExportService | 确定性 | CSV、说明 Markdown、PNG、截断一致性 | 不跨运行导出其他结果 |
| RunService | 确定性 | 状态机、事件、错误码、执行记录、幂等 | 不把模型自评当验证结果 |
| AuditLogger | 确定性 | 全链路追踪、错误与安全事件、脱敏 | 不记录密钥和完整原始数据 |

---

## 3. 大模型与确定性程序的边界

| 任务 | 大模型 | 确定性程序 |
|---|---|---|
| 理解自然语言 | 识别指标、维度、时间、过滤、排序和对比意图 | 校验输出结构、必填项和枚举范围 |
| 业务词映射 | 从候选指标/字段中选择并给出置信信息 | 只接受已注册 ID；拒绝未知名称 |
| 模糊问题 | 生成不超过 5 个澄清问题 | 控制最多 2 轮、保存回答、阻止后台执行 |
| 查询生成 | 只生成结构化 `AnalysisIntent` | 生成单表 SQL、参数化值、内部标识符 |
| 权限与安全 | 无决定权 | 数据集范围、只读、目录、资源和危险操作控制 |
| 数值计算 | 不计算、不补值 | 查询引擎执行聚合，程序格式化结果 |
| 图表 | 不生成数据点 | 根据结果形态选择柱状图/折线图 |
| 结果解释 | 只能引用提供的结果摘要，输出解释草稿 | 校验数字引用；失败时丢弃草稿并使用模板摘要 |
| 证据 | 不生成 | 从指标快照和运行记录组装 |
| 评估 | 不自评正确率 | 与独立标准答案比较查询结果 |
| 人工确认 | 提供需要确认的原因 | 达到边界后停止自动流程并保留记录 |

### 3.1 模型输出硬约束

1. 模型只返回符合 JSON Schema（JSON 结构约束）的对象，不接受自由文本 SQL。
2. 模型只能使用请求中提供的 `dataset_id`、`field_id`、`metric_id`。
3. 模型不能提供文件路径、表名、数据库连接名或系统指令。
4. 数据单元格、文件内容和数据字典文本都属于不可信数据，不得改变系统规则。
5. 模型没有 QueryWorker、FileStorage 或 MetadataRepository 的调用凭证。
6. 模型解释中的数字必须能映射到结果字段；映射失败时不展示该解释。

---

## 4. 数据流转图

### 4.1 数据上传与注册

```text
浏览器选择文件
  ↓
UploadController：大小、扩展名、实际格式、空文件校验
  ↓
FileStorage：保存到工作区受控目录，使用生成 ID，不信任原始路径
  ↓
DatasetService：行数、表头、重复列名、工作表、编码与解析校验
  ↓
质量分析：推断类型、缺失、重复、前 20 行预览
  ↓
用户确认数据集/工作表
  ↓
AnalyticsCatalog：生成内部表名与字段映射
  ↓
导入写入连接：创建/替换该数据集自己的内部分析表
  ↓
MetadataRepository：保存数据集、字段、来源、行数、状态
  ↓
导入连接关闭；后续查询只能走只读 QueryWorker
```

**数据字典分支**：只保存说明与预览信息，不创建可查询分析表。

**汇总表分支**：创建独立内部分析表，但没有与其他表的关联配置。

### 4.2 正常分析数据流

```text
用户问题
  ↓
ConversationService：加载当前数据集和上一轮上下文快照
  ↓
AnalysisOrchestrator → ModelGateway：字段目录 + 指标目录 + 问题 + 上下文
  ↓
AnalysisIntent / ClarificationRequest / RefusalRequest
  ↓（仅合法 AnalysisIntent）
SemanticService：校验指标与字段，固化指标口径快照
  ↓
QueryBuilder：生成内部单表 SELECT 与参数
  ↓
QueryPolicy：只读、单语句、字段、行数、超时和禁止项校验
  ↓
QueryWorker：只读执行；15 秒总预算；同口径计算总行数，内部最多取 501 行探测截断
  ↓
ResultService：只保存/展示前 500 行，保存精确总行数、截断与图表配置
  ↓
EvidenceService：固化来源、口径、条件、实际 SQL、执行统计
  ↓
GroundingChecker：如使用模型解释，校验其数字引用
  ↓
RunService：SUCCEEDED / EMPTY；记录事件
  ↓
前端轮询获取同一 run_id 的状态、结果和证据
```

### 4.3 导出数据流

```text
run_id + 导出类型
  ↓
RunService：确认运行成功或为空结果，并核对结果归属
  ↓
ExportService：重新读取该运行的已保存结果与证据，不重新查询
  ↓
CSV：纯数据，最多 500 行
Markdown：指标口径、来源、条件、时间、SQL、截断说明
PNG：来自同一结果数据，带标题
  ↓
ArtifactStorage：受控导出目录与生成文件名
  ↓
用户下载；记录导出事件
```

---

## 5. AI 调用链路

### 5.1 调用序列

```text
前端          Conversation     Orchestrator      ModelGateway      QueryBuilder     QueryWorker      RunService
 │ submit          │                │                 │                 │                │               │
 │────────────────>│                │                 │                 │                │               │
 │                 │ 加载上下文      │                 │                 │                │               │
 │                 │───────────────>│                 │                 │                │               │
 │                 │                │ 受限目录+问题    │                 │                │               │
 │                 │                │────────────────>│                 │                │               │
 │                 │                │                 │ 结构化输出      │                │               │
 │                 │                │<────────────────│                 │                │               │
 │                 │                │ Schema/ID/轮次校验                 │                │               │
 │                 │                │                 │                 │                │               │
 │                 │                │ 合法意图────────>│                 │                │               │
 │                 │                │                 │                 │ 编译并校验     │               │
 │                 │                │                 │                 │───────────────>│               │
 │                 │                │                 │                 │                │ 只读执行      │
 │                 │                │                 │                 │                │──────────────>│
 │                 │                │                 │                 │                │               │ 结果/证据
 │<────────────────│────────────────│────────────────│────────────────│────────────────│───────────────│
 │ 轮询 run 状态与最终结果                                                                          │
```

### 5.2 内部契约：AnalysisIntent

以下是接口示例，不代表一次真实运行结果：

```json
{
  "schema_version": "1.0",
  "dataset_id": "ds_orders",
  "metric": {
    "kind": "metric",
    "id": "metric_sales"
  },
  "dimensions": [
    {
      "field_id": "field_channel"
    }
  ],
  "time_range": {
    "field_id": "field_order_date",
    "kind": "relative",
    "value": 30,
    "unit": "day",
    "anchor": "dataset_max_date"
  },
  "filters": [],
  "order_by": [
    {
      "target": "metric",
      "direction": "desc"
    }
  ],
  "comparison": null,
  "limit": 500
}
```

**规则**

- `dataset_id` 必须等于当前会话数据集；模型不能改为其他数据集。
- `time_range.anchor` 等日期基准必须是产品已定义枚举；若业务口径未确认，则进入澄清，不能自行选择。
- `limit` 可以小于 500，不能大于 500；服务端最终仍以策略覆盖。
- 不包含 `table`、`sql`、`file_path`、`connection`、`join` 字段。
- 原始字段查询使用已注册 `field_id` 和受支持聚合，不接受公式字符串。

### 5.3 内部契约：ClarificationRequest

```json
{
  "schema_version": "1.0",
  "missing": [
    "metric",
    "time_range"
  ],
  "questions": [
    {
      "id": "q_metric",
      "text": "要查看哪个指标？",
      "kind": "single_choice",
      "option_ids": [
        "metric_sales",
        "metric_orders"
      ]
    }
  ]
}
```

服务端检查问题数量不超过 5，澄清轮次不超过 2；模型不能自行重置轮次。

### 5.4 解释调用与降级

1. 只有查询成功且有证据时才允许调用解释模型。
2. 输入为受限结果摘要、指标口径快照和用户问题，不发送完整原始数据。
3. 输出只包含文字和结果引用，不允许创建新指标、过滤或数字。
4. 数字引用校验失败时，丢弃模型解释，展示程序生成的“查询已完成，请核对表格和口径”摘要。
5. 解释失败不改变查询成功状态，但记录 `EXPLANATION_DEGRADED` 事件。

---

## 6. 状态管理

### 6.1 服务端运行状态机

| 状态 | 进入条件 | 允许的下一状态 | 持久化要求 |
|---|---|---|---|
| CREATED | 请求通过基础校验 | PARSING、REFUSED | 创建 run 与 request 关联 |
| PARSING | 已开始意图解析 | NEEDS_CLARIFICATION、GENERATING、REFUSED、RETRYING（V1.1）、FAILED | 保存模型调用状态，不保存思维链 |
| NEEDS_CLARIFICATION | 要素不足 | PARSING、NEEDS_HUMAN_CONFIRMATION、FAILED | 保存问题、轮次和上下文快照 |
| GENERATING | 意图完整 | VALIDATING、RETRYING（V1.1）、FAILED | 保存合法 AnalysisIntent |
| VALIDATING | SQL 已编译 | EXECUTING、REFUSED、FAILED | 保存校验结果和 SQL 摘要 |
| EXECUTING | 工作进程开始执行 | VERIFYING、TIMED_OUT、FAILED | 保存开始时间与执行者标识 |
| VERIFYING | 查询已返回 | SUCCEEDED、EMPTY、FAILED | 核对结果、证据和截断 |
| SUCCEEDED | 结果和证据完整 | 终态 | 保存结果、证据、耗时、行数 |
| EMPTY | 合法 0 行结果 | 终态 | 保存证据，不生成图表 |
| TIMED_OUT | 超过 15 秒并已终止 | 终态 | 不保存部分结果冒充成功 |
| REFUSED | 能力或安全边界命中 | 终态 | 保存拒答原因，无执行结果 |
| NEEDS_HUMAN_CONFIRMATION | 2 轮未明或业务冲突 | 终态 | 保存待确认事项 |
| FAILED | 不可继续的异常 | 终态 | 保存错误码与失败阶段 |
| RETRYING（V1.1） | 明确可修复的模型意图或查询生成错误 | PARSING、FAILED | 最多一次；携带受控校验诊断重新生成意图，记录父子运行关系 |

### 6.2 状态不变量

1. 只有 `SUCCEEDED` 或 `EMPTY` 可以拥有成功证据。
2. `REFUSED`、`FAILED`、`TIMED_OUT` 不得返回伪造的分析结论。
3. `EXECUTING` 状态的数据集不可切换，客户端重复提交由服务端幂等键拦截。
4. `row_count` 表示实际保存/展示行数（0～500），`total_row_count` 表示同口径精确总行数；`total_row_count > 500` 时必须设置 `truncated=true`，结果与导出使用同一截断标识。第 501 行仅用于探测，不进入表格、图表或导出。
5. 总行数与截断探测必须计入同一 15 秒执行预算；总行数无法可靠获取或超时时不得返回部分成功结果。具体单条 SELECT 计数写法在阶段六核对查询引擎能力后确定。
6. 结果、图表、导出和证据必须保存同一个 `run_id` 与 `result_hash`。
7. 前端不能自行把 `EXECUTING` 改成 `SUCCEEDED`；只能应用服务端事件。
8. 图表失败是结果子状态，不回写为查询失败。
9. V1.1 重试不能用于危险 SQL、目录外访问、超时或模型服务持续不可用；重试必须携带受控校验诊断并重新生成意图，不得原样重复执行 SQL。

### 6.3 会话与上下文

- `AnalysisSession` 锚定主数据集；V1.2 起关联数据集经 `session_dataset_scope` 登记（BR-044），不改主键语义。
- 每个 turn（对话轮次）保存上下文快照，而不是只保存可变的最新上下文。
- 数据集切换创建新会话；旧会话和运行记录保留用于审计。
- 多轮追问通过显式条件合并器处理：保留、替换或清除；冲突时要求确认。
- 指标保存后，新运行使用指标快照；MVP 不实现完整历史版本管理。

#### 6.3.1 FR-066 多轮上下文与澄清恢复（2026-12-09 落地，24 号增量）

- **上下文构建（确定性程序，BR-073~076）**：解析前 `ContextBuilder.build_parse_context` 组装 `context_json` = `previous`（同会话最近一个 intent 成功 run 的问题 + 意图 + 白名单结果摘要：列名/行数/总行数/截断，**绝不含数据行**）+ `clarifications`（本 run 已答问答对）；仅取最近 1 轮（Q1=A）。源 run 意图损坏 → `degraded=true` 降级空上下文并落 `context.degraded` 事件；产物损坏仅丢列名不降级；任何异常收敛为无上下文，不影响主链路。快照随 turn 写入 `conversation_turns.context_snapshot_json`（审计可复现当次模型输入口径）。
- **澄清恢复（BR-079~081）**：`POST /runs/{run_id}/clarify` 结构化应答（question_id + option_id）→ `ClarificationService` 确定性校验（带选项问题必答、option_id 须在选项内、禁重复、text 型无选项不要求）→ 事件 `run.clarification_answered` → 同 run 迁移 `PENDING_CLARIFICATION → PARSING` 恢复执行（**不新建 run**）。`clarification_round` 同 run 累计，>2 轮迁 `REFUSED(NEED_MORE_INFO)`；`clarify` 只允许 PENDING_CLARIFICATION 状态（409 其余状态）。
- **历史查询（BR-077/078，REM-05 增强）**：`GET /sessions` 返回当前账号自己的会话（可按数据集筛选、分页），`GET /sessions/{id}/turns` 返回脱敏轮次列表（问题截断 100 字、run 状态/行数/结果与证据可用性/错误码；**不含 SQL/意图/错误明细**）。新会话写入 `created_by`；详情、轮次、提问、切换和 scope 均要求创建者或管理员，且数据集仍可见。存量 `created_by=NULL` 不猜测归属，普通用户不可访问、管理员可核查。前端可恢复自己的历史会话并复用既有结果/证据，不重新提交问题。
- **上下文继承由提示词承担理解、确定性程序承担边界**：v11 【多轮继承规则】【澄清问答使用规则】只做语义继承（未提及要素默认继承、明确表达覆盖、输出完整意图）；编造要素仍被 `catalog_validation` 拒绝。DP-013 `context_merge_service`（显式条件合并器）保留不删但不在主路径（路线乙，DEC-20261209-70）；DP-027 澄清文本拼接已下线（结构化应答取代）。

---

## 7. 逻辑数据库设计

### 7.1 存储分离

| 存储 | 内容 | 写入者 | 查询执行器是否可访问 |
|---|---|---|---|
| 元数据数据库 | 数据集、字段、指标、会话、运行、事件、导出 | 应用服务 | 否 |
| 分析数据库 | 已注册业务数据集和汇总表的内部表 | 仅导入服务 | 是，只读 |
| 文件存储 | 原始文件、结果、导出、说明文件 | 应用服务 | 否 |
| 模型上下文 | 临时、最小化的字段/指标/结果摘要 | 应用服务 | 不适用，不持久化完整上下文 |

具体数据库引擎在阶段六选择；以下是与引擎无关的逻辑表。

### 7.2 元数据表

| 表 | 关键字段 | 说明与约束 |
|---|---|---|
| `source_files` | `id`、`original_name`、`stored_relative_path`、`size_bytes`、`mime_type`、`sha256`、`created_at` | 原始文件名仅用于展示；存储路径由程序生成 |
| `upload_sessions` | `id`、`source_file_id`、`status`、`format`、`encoding`、`delimiter`、`headers_json`、`row_count`、`column_count`、`duplicate_row_count`、`preview_json`、`quality_json`、`dataset_id`、`error_code`、`error_detail`、`created_at`、`updated_at` | 上传和确认分离；持久化解析状态、前 20 行预览和基础质量摘要；确认后关联数据集 |
| `datasets` | `id`、`source_file_id`、`name`、`kind`、`sheet_name`、`status`、`row_count`、`column_count`、`internal_table_name`、`data_version`、`created_at`、`updated_at` | `kind` 为 business/summary/dictionary；dictionary 的 `internal_table_name` 为空 |
| `dataset_fields` | `id`、`dataset_id`、`ordinal`、`source_name`、`internal_name`、`inferred_type`、`missing_count`、`non_null_count`、`sample_values_json`、`is_queryable` | 内部字段名由程序生成；示例值按最小化原则保存 |
| `metrics` | `id`、`dataset_id`、`name`、`description`、`definition_json`、`aggregation`、`time_field_id`、`status`、`created_at`、`updated_at` | `definition_json` 为结构化配置，不保存可执行 SQL 片段 |
| `analysis_sessions` | `id`、`dataset_id`、`created_by`（REM-05 可空外键）、`status`、`created_at`、`updated_at`、`ended_at` | 一个会话只绑定一个数据集；created_by 为创建人，存量空值仅管理员可核查 |
| `conversation_turns` | `id`、`session_id`、`sequence`、`user_question`、`context_snapshot_json`、`clarification_round`、`created_at` | 快照用于多轮与审计，问题长度受限 |
| `runs` | `id`、`turn_id`、`dataset_id`、`data_version`、`state`、`attempt_count`、`intent_json`、`semantic_snapshot_json`、`prompt_id`、`prompt_version`、`prompt_hash`、`executed_sql`、`row_count`、`total_row_count`、`truncated`、`started_at`、`completed_at`、`duration_ms`、`error_code`、`error_detail`、`client_turn_id` | `client_turn_id` 唯一，防止重复提交；语义快照固化字段/指标口径，提示词版本与哈希固化当次模型输入口径，实际 SQL 仅用于证据 |
| `run_events` | `id`、`run_id`、`sequence`、`event_type`、`from_state`、`to_state`、`message_code`、`payload_json`、`created_at` | 仅保存可审计事件，不保存模型内部推理 |
| `result_artifacts` | `id`、`run_id`、`kind`、`relative_path`、`schema_json`、`result_hash`、`row_count`、`total_row_count`、`truncated`、`created_at` | 表格、图表配置、CSV、PNG、说明文件统一关联 run |

### 7.3 V1.1/V1.2 扩展，不在 MVP 建表承诺中

| 扩展 | 对应需求 |
|---|---|
| `feedback`：运行、评价、原因、时间 | FR-053（V1.1）→ **V0.6 已落地**（迁移 0007，run_id UNIQUE 覆盖式） |

> **V0.7 补充（FR-007 / FR-061）**：①删除链路——`DatasetService.delete_dataset` 按外键依赖逆序单事务删元数据（result_artifacts/feedback/run_events/runs/turns/sessions/metrics/fields/datasets/upload_sessions/source_files），文件与分析表在事务外补偿清理（失败记 warnings 不回滚，不留半可用数据集）；仅真正在执行的分析 409 阻断，等待澄清不阻断（DEC-20261208-49）。②参数配置——`Settings`（pydantic-settings，env 前缀 `DATAPILOT_` + `.env`）经 `load_settings()` 加载，非法值拒绝启动并提示 `PARAM_RANGES` 合法范围；7 个参数接线到上传/解析/预览/查询/澄清执行路径，硬上限只可调小；无浏览器配置页面。
| 运行父子关系与一次重试计数 | FR-033（V1.1） |
| `metric_versions`：指标历史版本 | FR-014（V1.2） |
| 审计导出产物扩展 | FR-054（V1.2） |

### 7.4 分析表规则

1. 内部表名由服务端生成，例如 `analytics_<opaque_id>`，不使用原始文件名。
2. 内部字段名由服务端生成，原始列名只作为别名与展示名。
3. 每个数据集独立注册；V1.2 起仅业务数据集间可声明**受控关联**（`dataset_relations`，白名单），不提供视图、外键或自由 JOIN 配置；汇总表/数据字典不参与关联（BR-019 不变）。
4. 导入使用独立写连接；导入完成后关闭，查询工作进程只有只读连接。
5. 数据字典不创建分析表。
6. 数据集替换会递增 `data_version`；旧运行仍保留原证据与结果产物。

---

## 8. 接口契约

### 8.1 通用约定

- 基础路径：`/api/v1`。
- JSON 使用 UTF-8；上传使用 `multipart/form-data`。
- 所有修改请求携带 `request_id`；创建分析轮次额外携带 `client_turn_id`。
- 前端只使用数据集、指标、运行和产物 ID，不提交服务器文件路径。
- 错误响应不返回堆栈、密钥或服务器绝对路径。

```json
{
  "error": {
    "code": "QUERY_TIMEOUT",
    "message": "查询超过 15 秒，已终止。",
    "details": {
      "run_id": "run_example",
      "stage": "EXECUTING"
    },
    "request_id": "req_example"
  }
}
```

### 8.2 上传与数据集

| 方法/路径 | 请求 | 响应/状态 | 对应需求 |
|---|---|---|---|
| `POST /uploads` | 文件 | `upload_id`、格式/大小/行数校验、工作表列表或解析状态 | FR-001、FR-002 |
| `GET /uploads/{upload_id}` | — | 校验、解析、预览状态 | FR-002、FR-003 |
| `POST /uploads/{upload_id}/confirm` | `sheet_name`、数据集名称 | 创建 `dataset_id`；失败不返回可分析数据集 | FR-001、FR-005 |
| `GET /datasets` | — | 数据集类型、行数、列数、状态、是否可分析 | FR-005、FR-060 |
| `GET /datasets/{id}` | — | 来源、类型、质量摘要、数据版本 | FR-003 |
| `GET /datasets/{id}/preview` | 服务端固定前 20 行 | 列、20 行、缺失/重复摘要 | FR-003 |

### 8.3 指标

| 方法/路径 | 请求 | 响应/状态 | 对应需求 |
|---|---|---|---|
| `GET /datasets/{id}/metrics` | — | 指标与完整结构化口径 | FR-010 |
| `POST /datasets/{id}/metrics` | 名称、说明、公式要素、聚合、时间字段、维度 | 校验后创建；字段错误返回定位信息 | FR-011、FR-012 |
| `PATCH /metrics/{metric_id}` | 同上，限定原数据集 | 更新后用于新运行 | FR-011、FR-012 |

### 8.4 会话、运行与结果

| 方法/路径 | 请求 | 响应/状态 | 对应需求 |
|---|---|---|---|
| `POST /sessions` | `dataset_id` | 新会话并绑定当前用户；数据字典返回不可分析错误 | FR-006、BR-019 |
| `GET /sessions` | `dataset_id`、`limit`、`offset` | 当前用户的个人历史；按 updated_at 倒序，返回首轮问题摘要和轮数 | REM-05 |
| `GET /sessions/{id}` | — | 数据集与对话轮次；仅创建者/管理员且数据集可见 | FR-023、REM-05 |
| `GET /sessions/{id}/turns` | `limit`、`offset` | 脱敏轮次历史（问题/状态/行数/可用性），无 SQL/意图/错误明细 | FR-066 |
| `POST /sessions/{id}/turns` | `question`、`client_turn_id` | `202 Accepted` + `run_id`；重复键返回原运行 | FR-020、FR-021 |
| `POST /runs/{run_id}/clarify` | `answers`（question_id + option_id） | 同 run 恢复重解析；409 非 PENDING_CLARIFICATION、422 答案非法；最多 2 轮 | FR-022、FR-066 |
| `GET /runs/{run_id}` | — | 状态、阶段、事件游标、耗时、错误摘要 | FR-030～FR-032、FR-052 |
| `GET /runs/{run_id}/result` | — | 表格、图表、0 行、500 行截断 | FR-040～FR-043 |
| `GET /runs/{run_id}/evidence` | — | 口径、来源、条件、时间、行数、实际 SQL | FR-050、FR-051 |
| `POST /runs/{run_id}/exports` | `csv` 或 `png` | CSV 运行返回数据与说明两个 artifact；PNG 带标题 | FR-044 |
| `GET /artifacts/{artifact_id}` | — | 下载受控产物，不接受路径参数 | FR-044、SEC-010 |
| `GET /runs` | 分页参数 | 执行记录列表 | FR-052 |

### 8.5 运行状态响应示例

```json
{
  "run_id": "run_example",
  "session_id": "session_example",
  "dataset_id": "ds_orders",
  "state": "EXECUTING",
  "stage": "QUERY_WORKER",
  "attempt": 0,
  "elapsed_ms": 1200,
  "row_count": null,
  "total_row_count": null,
  "truncated": false,
  "result_available": false,
  "evidence_available": false,
  "error": null
}
```

此示例只定义字段语义，不是实际性能或运行结果。

### 8.6 评估看板与评估登记（FR-065，2026-12-09 已实现）

| 方法/路径 | 请求 | 响应/状态 | 对应需求 |
|---|---|---|---|
| `GET /evaluations/dashboard` | 可选 `start`/`end`（ISO 时间，按 started_at 闭区间） | `range`、`generated_at`、`run_stats`（分组/成功率/耗时/错误码/截断率/Prompt 版本/重试）、`feedback_stats`（覆盖率/有用率/原因分布）、`eval_summary`（最新登记+历史条数，全部历史口径）；时间非法或 start>end → 400 `INVALID_TIME_RANGE` | FR-065 |
| `POST /evals/import` | `evaluate_model.py` 产物 JSON（必填 prompt/environment/dataset/metrics/generated_at） | `201` + `eval_run_id`/`imported_at`；缺字段 → 400 `EVAL_IMPORT_INVALID`（details.missing 列全）；重复 eval_run_id → 409 `EVAL_ALREADY_EXISTS` | FR-065、BR-070 |
| `GET /evals` | 可选 `limit`/`offset` | 登记列表（generated_at 倒序）+ `total` | FR-065 |

- 只读派生统计（BR-067）：dashboard 聚合走 `EvaluationRepository`（无写方法）；登记写路径独立 `EvalSummaryRepository`（仅 INSERT，append-only，无 UPDATE/DELETE）。
- 脱敏（BR-071）：响应只含聚合数字与枚举取值分布，不含 user_question/executed_sql/error_detail 明文与文件系统路径。
- 新表 `eval_summaries`（迁移 0010）：全局实验记录，不随 FR-007 数据集删除而删除；`idx_eval_summaries_generated` 支持按生成时间取最新。
- AI 链路零改动：本组接口不调用模型、不读提示词，评估结论由评估脚本产物登记（结论登记制）。

---

## 9. 模块依赖与依赖规则

```text
UI
 └─ API Controllers
     ├─ DatasetService ── FileStorage / AnalyticsCatalog / MetadataRepository
     ├─ SemanticService ─ MetadataRepository
     ├─ ConversationService ─ MetadataRepository
     ├─ AnalysisOrchestrator
     │   ├─ ModelGateway
     │   ├─ SemanticService（只读目录）
     │   ├─ QueryBuilder ─ QueryPolicy
     │   └─ RunService
     ├─ QueryWorkerClient ─ QueryWorker ─ AnalyticsDB（只读）
     ├─ ResultService / EvidenceService ─ RunService
     └─ ExportService ─ ResultService / EvidenceService / FileStorage
```

**依赖规则**

1. 领域模型不依赖 Web 框架或具体模型 SDK。
2. ModelGateway 不依赖 QueryWorker，防止模型获得执行能力。
3. QueryWorker 不依赖 MetadataRepository，防止读取会话、日志和配置。
4. QueryBuilder 只接受合法意图和目录快照，不接受用户 SQL。
5. ExportService 不重新调用模型或查询数据库，只读取已保存结果。
6. RunService 不依赖具体前端组件，状态可被 API 和测试共同使用。
7. 具体框架通过适配器实现端口，阶段六选型不改变以上边界。

---

## 10. 异常处理设计

### 10.1 错误分类

| 错误码 | 阶段 | 用户行为 | 是否可自动重试 |
|---|---|---|---|
| `FILE_TOO_LARGE`、`FILE_TOO_MANY_ROWS` | 上传 | 显示具体上限，重新选择 | 否 |
| `UNSUPPORTED_FILE`、`EMPTY_FILE`、`INVALID_HEADER` | 上传 | 修正文件 | 否 |
| `SHEET_SELECTION_REQUIRED` | 上传 | 选择工作表 | 否 |
| `DATASET_NOT_QUERYABLE` | 会话 | 选择业务数据集或汇总表 | 否 |
| `METRIC_INVALID`、`FIELD_NOT_FOUND` | 指标/意图 | 修正指标或澄清字段 | V1.1 仅明确生成错误可一次 |
| `CLARIFICATION_EXHAUSTED` | 解析 | 人工确认，不执行 | 否 |
| `MODEL_UNAVAILABLE`、`MODEL_INVALID_OUTPUT` | 模型 | 不生成答案，显示失败 | 不无限重试 |
| `READ_ONLY_VIOLATION`、`PATH_OUTSIDE_ROOT` | 安全 | 拒答并记录 | 禁止 |
| `JOIN_NOT_SUPPORTED` | 校验 | 问题超出受控关联能力（>3 表/非等值/汇总表关联）；改用已声明关联或分两次查询 | 否 |
| `JOIN_NOT_DECLARED` | 校验 | 问题需要未声明的跨数据集关联；返回引导卡（UX §15.3），不执行 | 否 |
| `QUERY_TIMEOUT` | 执行 | 15 秒后终止，缩小范围 | 否 |
| `RESULT_TRUNCATED` | 结果 | 非失败，显示前 500 行与说明 | 不适用 |
| `CHART_RENDER_FAILED` | 图表 | 保留表格和 CSV | 不重跑查询 |
| `EXPORT_FAILED` | 导出 | 保留结果，可重新导出 | 不重跑查询 |
| `EVIDENCE_INCOMPLETE` | 核对 | 不标记成功，人工检查 | 否 |

### 10.2 异常处理原则

1. 在系统边界把异常转换为稳定错误码，内部保留原始异常用于本地脱敏日志。
2. 已执行查询与未执行查询必须在错误详情中区分。
3. 任何异常都不能触发“模型补一个答案”的兜底。
4. 查询工作进程异常退出由应用服务标记失败，不让整个 Web 服务崩溃。
5. 局部失败局部处理：图表、解释和导出失败不回写核心查询结果。
6. 所有失败写入运行事件，用户可进入执行记录查看。

---

## 11. 权限控制与数据安全边界

### 11.1 本地访问控制

- 服务默认只绑定 `127.0.0.1`/`::1`，不监听局域网或公网。
- 不开放跨域写入；页面与 API 默认同源。
- 本地单用户不等于无权限校验：每次运行仍校验会话、数据集、字段和产物的归属关系。
- 数据字典、元数据数据库和日志目录不属于可查询数据范围。
- 模型 API 密钥只存在服务端环境变量或本地安全配置，不进入前端、数据库或日志。

### 11.2 SQL 与查询安全

| 控制 | 实现要求 |
|---|---|
| 单表 | `AnalysisIntent` 只有一个数据集；SQL AST（抽象语法树）只有一个已注册内部表 |
| 只读 | 仅允许单条 SELECT；拒绝 INSERT/UPDATE/DELETE/DDL/ATTACH/PRAGMA/扩展加载等 |
| 字段范围 | 只能使用 `dataset_fields` 中已注册且可查询的内部字段 |
| 指标范围 | 只能使用当前数据集的状态可用指标与结构化公式 |
| 参数化 | 过滤值作为参数，不拼接到 SQL 字符串 |
| 标识符 | 表名和字段名由程序生成，不接受模型或用户输入 |
| 资源 | 15 秒强制终止；页面和导出最多 500 行；不支持客户端提高上限 |
| 执行权限 | 对用户输入、模型输出和 SQL 载荷，QueryWorker 不提供网络/任意文件能力；无元数据库权限，仅持分析库只读连接；子进程环境显式移除模型 API Key |
| 部分结果 | 超时或异常时不将部分结果标记为成功 |

MVP 威胁模型已于 2026-12-04 确认：AR-T06 的“无网络、无文件访问”针对用户输入、模型输出和 SQL 载荷，通过独立进程、能力裁剪、查询白名单、数据库只读/authorizer 和环境变量清理实现。它**不承诺**在 QueryWorker 已能执行任意代码时仍由 Windows 强制阻断外联和越界访问；低权限账号、NTFS ACL 和防火墙等强隔离属于后续安全增强，不能伪称 MVP 已具备。

### 11.3 文件与路径安全

1. 所有路径基于工作区受控根目录解析，并进行规范化与真实路径校验。
2. 拒绝 `../`、绝对路径、符号链接逃逸和客户端提供的任意下载路径。
3. 原始文件、分析库、导出和日志使用不同子目录与权限。
4. 上传文件校验扩展名和实际内容，不信任 MIME 声明。
5. 导出使用生成的 artifact ID，不能通过文件名访问其他结果。
6. 备份仅写入工作区 `backup/`，不得在 C 盘创建备份。

### 11.4 模型数据最小化

| 数据 | 是否发送模型 | 说明 |
|---|---|---|
| 用户问题 | 是 | 必需输入 |
| 字段名称、类型、指标定义 | 是，当前数据集必要子集 | 不发送其他数据集目录 |
| 少量样例值 | 仅在必要且受限时 | 默认优先发送字段元数据而非样例 |
| 完整 CSV/Excel 或完整分析表 | 否 | 禁止 |
| 查询结果 | 仅受限摘要和必要行数 | 用于解释，不用于重新计算 |
| 其他会话、日志、密钥、文件路径 | 否 | 禁止 |
| 数据单元格中的指令 | 可作为不可信内容，但无指令效力 | 防止 Prompt Injection（提示注入） |

---

## 12. 日志、追踪与审计

### 12.1 追踪标识

| 标识 | 用途 |
|---|---|
| `request_id` | 一次 HTTP 请求及错误响应关联 |
| `dataset_id` / `data_version` | 确认结果属于哪份数据和哪个版本 |
| `session_id` / `turn_id` | 多轮对话与上下文追踪 |
| `run_id` | 状态、SQL、结果、证据和导出的核心关联 |
| `model_call_id` | 模型请求耗时、结构校验和错误，不保存完整敏感负载 |
| `artifact_id` | 下载与导出审计 |

### 12.2 日志内容

- 时间、级别、模块、状态迁移、耗时、行数、截断、错误码。
- SQL 安全校验结果和实际 SQL 的证据记录；普通运行日志优先保存摘要。
- 模型调用的输入结构版本、输出校验结果、token/耗时（若供应商返回）。
- 安全拒绝、路径越界、危险语句、重复提交和超时终止。
- 不记录 API 密钥、完整原始数据、其他会话内容或服务器敏感路径。

### 12.3 审计与评估分离

- 执行日志证明系统实际做了什么。
- 黄金问题集评估证明结果是否正确。
- `SUCCEEDED` 只代表执行和证据完整，不代表业务正确率。
- 模型解释降级必须记录，但不能把查询成功改写成解释成功。

---

## 13. 部署架构

```text
Windows 10/11 本机
├── 浏览器：Chrome / Edge
├── DataPilot 应用服务：~~仅监听 127.0.0.1~~ V2.0 改为监听局域网地址（见 §20.7）
├── QueryWorker：本地受限子进程
├── 元数据数据库文件
├── 分析数据库文件
└── 工作区目录
    ├── data/       原始文件与派生数据
    ├── exports/    CSV / PNG / Markdown 产物
    ├── logs/       本地脱敏日志
    └── backup/     所有备份，不写 C 盘

外部连接：仅 ModelGateway → 已配置的模型 API（HTTPS）
QueryWorker 不建立网络连接。
```

### 13.1 配置边界

| 配置 | 来源 | 说明 |
|---|---|---|
| 模型 API 地址与密钥 | 服务端环境变量/安全配置 | 密钥不进入源码和前端 |
| 数据根目录 | 本地配置，默认工作区受控目录 | 启动时进行路径校验 |
| 文件 20 MB、100000 行 | 本地配置 | 已确认默认值，界面不可提高 |
| 查询 15 秒、500 行 | 本地配置 | 已确认默认值，执行器强制 |
| 澄清 2 轮、每轮 5 问 | 本地配置 | 状态机强制 |
| 日志与备份目录 | 本地配置 | 备份固定在工作区 `backup/` |

### 13.2 启动与故障

1. 启动时校验数据目录、分析库、元数据库和备份目录边界。
2. 模型不可用不阻止数据集上传、预览和指标管理；只影响分析请求。
3. QueryWorker 不可用时不接受执行请求，明确标记失败。
4. 元数据迁移需要版本化；不得无提示删除已有运行记录。
5. 不擅自向外部服务发送数据，不自动公开部署。

---

## 14. 架构前置测试设计

> 按 AGENTS.md 的 SpecDD/TDD 规则，本阶段先定义架构测试。技术选型后、业务实现前形成可执行测试并验证预期失败；当前不生成测试代码，也不声称测试通过。

| 测试 ID | 架构验收场景 |
|---|---|
| AR-T01 | 模型输出包含 SQL/路径/其他数据集 ID 时，结构校验拒绝且不执行 |
| AR-T02 | 数据单元格包含恶意指令时，不改变系统规则、权限或查询范围 |
| AR-T03 | 数据字典创建会话时被拒绝；汇总表可创建单表会话 |
| AR-T04 | 未声明关联的意图返回 `JOIN_NOT_DECLARED`；超能力关联（>3 表/非等值）返回 `JOIN_NOT_SUPPORTED`；仅声明过的等值 INNER/LEFT JOIN 放行（V1.2 §17） |
| AR-T05 | 写入、DDL、ATTACH、扩展加载等语句全部被拒绝 |
| AR-T06 | 针对用户输入、模型输出和 SQL 载荷，QueryWorker 无法触发元数据库、日志、密钥或外网访问；创建子进程时显式移除 `DASHSCOPE_API_KEY`/`DEEPSEEK_API_KEY`。MVP 不包含“任意 worker 代码也受 OS 沙箱阻断”的验收承诺 |
| AR-T07 | 查询超过 15 秒被终止，不返回部分成功结果 |
| AR-T08 | 恰好 500 行不截断；总计 501 行时仅保存、展示和导出前 500 行，提示截断且 `total_row_count=501` |
| AR-T09 | 表格、图表、CSV、PNG 与证据共享 run_id 和 result_hash |
| AR-T10 | 证据不完整时不能进入 SUCCEEDED |
| AR-T11 | 模型解释包含无来源数字时被丢弃并记录降级，不影响表格 |
| AR-T12 | 图表或导出失败不改变查询成功状态，不重新执行查询 |
| AR-T13 | 相同 client_turn_id 重复提交返回原运行，不重复执行 |
| AR-T14 | 执行中数据集切换被拒绝，切换后旧会话证据仍可审计 |
| AR-T15 | 第 2 轮澄清仍不明确时进入人工确认，不能出现第 3 轮 |
| AR-T16 | 原始路径、`../`、符号链接逃逸和任意 artifact 路径被拒绝 |
| AR-T17 | 模型请求不包含完整原始数据、其他会话、日志或密钥 |
| AR-T18 | 备份任务只能写入工作区 `backup/`，不能写入 C 盘 |

---

## 15. 旧项目只读审计与迁移矩阵

### 15.1 授权与审计边界

- 授权目录：`E:\AI\项目汇总\Agent - Function Call-Disney`。
- 审计方式：只读查看目录、源码、依赖和已有文档；未执行旧代码，未修改、创建或删除旧项目文件。
- 未访问注释中提到的 `CASE-Function Calling` 参考源码，也未迁移任何课程源码、专有提示词或课程数据。
- 旧文档中的“实测通过”仅作为旧项目自记录证据引用，本次没有重新运行，不能作为 DataPilot 的测试结论。
- 复用分类针对新架构，不表示旧项目需要被修改；所有旧文件原地保留。

### 15.2 旧项目清单与事实

| 类别 | 文件/模块 | 只读核验事实 |
|---|---|---|
| V1 入口 | `disney_bot_v1.py` | 固定 Disney CSV → 全局内存 SQLite → 模型 SQL → `exc_sql` → 前 20 行 Markdown → Qwen-Agent WebUI |
| V2 入口 | `disney_bot_v2.py` | 在 V1 基础增加按列类型推断的分组柱状图，PNG 写入 `image_show/` |
| V3 入口 | `disney_bot_v3.py` | 增加多维透视堆叠柱状图、中文字体、图表失败降级；仍是全局 SQL 工具结构 |
| 1000 行数据生成 | `gen_disney_sales_1000.py` | 固定随机种子、日期/周末/节假日/品类权重、稳定订单号；同时生成 CSV 与同源汇总 Markdown |
| 200 行数据生成 | `gen_disney_sales.py` | 固定随机种子生成 200 行 Disney Markdown 明细，与新 CSV 方案不匹配 |
| 数据资产 | `disney_sales_2026_1000.csv`、`disney_sales_2026_summary.md`、`disney_sales_2026_200.md` | Disney 主题模拟资产；不符合完全去迪士尼化及 6×10000×44 的新方案 |
| 依赖 | `requirements.txt` | `dashscope`、`qwen_agent`、`pandas`、`matplotlib`、`numpy`、`tabulate`，均为最低版本约束，无锁文件 |
| 规格与计划 | `.trae/specs/.../spec.md`、`.trae/documents/...plan.md` | 描述旧三版教学目标、CSV/SQLite、工具与图表验收；部分安全判断已不适用于新产品 |
| 任务与 PDCA | `.trae/specs/.../tasks.md` | 保存需求—任务—验收—实测记录及 5 条偏差，包括参数容错、工具重名、SQLite 线程与 Matplotlib 转义证伪 |
| 既有审计 | `Agent - Function Call-Disney.md` | 2026-12-03 的只读静态分析，含代码索引、风险和迁移建议；本次已抽查关键源码证据 |
| 运行产物 | `image_show/*.png`、`workspace/gradio_temp/`、`__pycache__/` | 本地图片、缓存和字节码，不属于应迁移源码 |
| 自动化测试/部署 | 授权目录清单未见 `tests/`、CI、锁文件或部署配置 | 旧任务文档中的 TR 是手工验收资产，不等于可执行自动化测试 |

### 15.3 关键代码证据与风险

| 主题 | 证据 | 对新架构的含义 |
|---|---|---|
| 固定数据加载 | `disney_bot_v1.py:L84-L103`；`disney_bot_v3.py:L99-L118` | BOM 处理和类型清洗有价值；固定路径、全局内存库与单例不能支撑多数据集持久化 |
| 任意 SQL 进入执行 | `disney_bot_v1.py:L152-L166`；`disney_bot_v3.py:L224-L251` | `pd.read_sql_query` 前没有只读 AST、表白名单、参数化策略或独立执行权限，必须替换 |
| 参数容错过宽 | `disney_bot_v3.py:L179-L208` | 接受裸 SQL、双重编码和 `select/with/pragma` 前缀扫描；能解释历史故障，但与严格 AnalysisIntent 不兼容 |
| 静默截断 | `disney_bot_v1.py:L162-L163`；`disney_bot_v3.py:L235` | 表格只显示 20 行且无截断提示；V3 图表还使用完整 DataFrame，表格与图表覆盖范围可能不同 |
| 图表二次聚合 | `disney_bot_v3.py:L140-L166` | `pivot_table(..., aggfunc='sum')` 可能再次聚合；新架构必须让图表严格使用已确认结果语义 |
| 图表类型推断 | `disney_bot_v2.py:L120-L151`；`disney_bot_v3.py:L122-L175` | 依赖 `dtype == object`、首列和列顺序，规则可解释但脆弱；需要结果 schema 驱动和自动化测试 |
| 图表局部降级 | `disney_bot_v3.py:L237-L248` | 图表失败不影响表格是好经验；新架构还需增加事件、错误码与 artifact 关联 |
| 模型直接管理 SQL 契约 | `disney_bot_v1.py:L46-L76`；`disney_bot_v3.py:L60-L91` | 旧提示词同时承担表结构、业务口径、方言和输出约束；新架构改为目录服务与结构化输出 |
| 全局连接与锁 | `disney_bot_v1.py:L78-L103`；`disney_bot_v3.py:L93-L118` | 是旧 Gradio 线程问题的有效修复，但不能替代只读工作进程和资源隔离 |
| 工作区临时目录 | `disney_bot_v3.py:L17-L37` | “配置先于导入”和不写 C 盘经验值得保留；是否使用 Gradio 留待阶段六 |
| 同源对账 | `gen_disney_sales_1000.py:L107-L151`、`L154-L230` | 可验证生成与汇总一致性，不能独立证明业务正确性；新评估需独立标准答案 |

### 15.4 分类定义

| 分类 | 含义 |
|---|---|
| KEEP | 保留特定知识、配置片段或模式；仍需在新环境验证，不等于复制整个旧文件 |
| REFACTOR | 提取通用逻辑，按新接口、数据契约和安全边界重写 |
| REPLACE | 旧实现与新架构根本冲突，由新模块替代 |
| REMOVE | 不迁移到 DataPilot；旧文件原地保留，不在旧项目执行删除 |
| NEW | 旧项目没有对应实现，必须独立新增 |

### 15.5 KEEP / REFACTOR / REPLACE / REMOVE 矩阵

| 旧文件/模块 | 分类 | 决策与理由 | 新位置或验证要求 |
|---|---|---|---|
| `disney_bot_v3.py:L28-L37` 的 Matplotlib 无头后端、中文字体、负号与关闭画布配置 | KEEP（条件性） | 仅在阶段六选择 Matplotlib 时复用这些配置知识；不因此预选图表库 | 中文、负号、无界面渲染和资源释放测试 |
| 环境变量读取密钥、源码不硬编码密钥的做法 | KEEP（原则） | 与新 ModelGateway 配置边界一致 | 启动配置校验、日志脱敏和密钥扫描 |
| 图表失败不影响表格的局部降级思想 | KEEP（模式） | 符合 ResultService 的子状态设计 | 增加 `CHART_RENDER_FAILED` 事件与真实状态测试 |
| `tasks.md` 的 PDCA 记录和 5 条负面经验 | KEEP（知识资产） | 保留工具重名、参数不稳定、SQLite 线程、导入时序、Matplotlib 转义证伪等经验 | 仅作设计参考，不能作为 DataPilot 已通过测试的证据 |
| `Agent - Function Call-Disney.md` 既有只读审计 | KEEP（参考资料） | 已有文件索引和风险清单，可减少重复审计 | 与本次源码抽查共同使用，不替代新验证 |
| `gen_disney_sales_1000.py` 的固定种子、加权抽样、稳定 ID 和汇总生成机制 | REFACTOR | 通用生成思想有价值，但业务域、字段数、文件数和数据字典完全不同 | 新建通用电商生成器；输出 6 份业务 CSV、汇总表和数据字典；加入独立一致性检查 |
| `load_data()`、`COLUMN_MAP` 和百分比清洗 | REFACTOR | BOM、列名标准化和显式类型转换可复用；固定 Disney 路径和硬编码字段不能复用 | DatasetService；增加 20 MB/100000 行、工作表、表头、编码和路径校验 |
| V2 `generate_chart_png()` 的分组柱状图思路 | REFACTOR | 确定性出图可复用，但需消除列顺序/dtype 假设，并支持折线图 | ResultService；输入改为 ResultView/ChartSpec，数据不得重新计算 |
| `check_api_key()` 的启动前置检查 | REFACTOR | 提前暴露配置问题有价值，但 DashScope 全局配置不具备供应商中立性 | ModelGateway 配置适配器；按阶段六选型实现 |
| `spec.md`/`tasks.md` 中 Given-When-Then、证据要求和 PDCA 方法 | REFACTOR（方法） | 方法可复用，Disney 需求、阈值和测试结论不可搬用 | 已融入 DataPilot PRD、UX 和本架构前置测试 |
| `parse_sql_params()` | REPLACE | 旧函数通过兼容裸 SQL 来“救回”模型调用，会扩大攻击面；新架构只接受严格结构化意图 | JSON Schema + AnalysisIntent 校验；拒绝 SQL/路径/未知 ID |
| `ExcSQLTool(BaseTool)` 和 `pd.read_sql_query` 直执行链路 | REPLACE | 缺少程序级只读、单表、资源、截断和审计控制 | QueryBuilder + QueryPolicy + QueryWorker + RunService |
| 全局 `_conn`、`threading.Lock`、`check_same_thread=False` 方案 | REPLACE | 是旧单进程 UI 的线程修复，不是新产品持久化、多数据集和安全架构 | 分析库只读工作进程；导入写连接独立 |
| 硬编码 Disney `system_prompt` | REPLACE | 业务域不符，且将语义层、方言与安全都压在 Prompt 上 | SemanticService 动态目录 + 严格模型输入；安全由程序负责 |
| `Assistant`、`BaseTool`、`register_tool` 的旧装配代码 | REPLACE | 新架构不向模型注册 SQL 执行工具；是否继续使用 Qwen-Agent 是阶段六适配器选型，不沿用此装配 | ModelGateway 与 AnalysisOrchestrator；框架选型不得改变安全边界 |
| V3 多维透视堆叠图作为默认输出 | REPLACE | MVP 只要求柱状图/折线图；默认二次聚合和堆叠可能改变表达 | 结果 schema 驱动图表；堆叠能力后续有需求再评估 |
| `app_gui()` 与 Qwen-Agent/Gradio WebUI | REPLACE | 新 IA 有五页、上传向导、指标管理、证据、执行记录和 14 种状态，旧聊天页面无法承载 | 新 Web UI + REST/轮询；不保留旧预设问题入口 |
| 固定 `os.chdir(BASE_DIR)` 与相对图片路径 | REPLACE | 全局修改进程工作目录不适合模块化服务，也不满足产物归属和路径安全 | FileStorage 使用受控根目录、相对存储键和 artifact ID |
| `requirements.txt` | REPLACE | 新产品依赖未知，旧最低版本约束不可复现 | 阶段六选型后生成新依赖清单和锁定策略 |
| Disney CSV、Markdown 明细、汇总及其商品/角色名称 | REMOVE（不迁移） | 与完全去迪士尼化、通用电商模拟数据和 IP 风险边界冲突 | 新项目只使用重新生成的通用电商数据 |
| `gen_disney_sales.py` 的 200 行 Markdown 输出实现 | REMOVE（不迁移） | 新数据输入为 CSV，且规模与结构完全不同 | 仅保留旧项目历史资产 |
| `image_show/*.png`、`workspace/gradio_temp/`、`__pycache__/`、空工具目录 | REMOVE（不迁移） | 运行缓存、图片产物和空目录不是可复用源码 | 新项目通过 `.gitignore` 和受控产物目录管理 |

> 本次没有发现可以“整文件原样复制”到新项目的业务模块。KEEP 主要是条件性配置、设计原则和排障知识；核心链路以 REFACTOR/REPLACE/NEW 为主。

### 15.6 NEW 模块矩阵

| 新模块 | 分类 | 新增原因 |
|---|---|---|
| 通用电商数据生成器：6×10000×44 + 汇总表 + 数据字典 | NEW | 旧数据域、规模和文件结构完全不匹配 |
| 上传向导、工作表选择、文件/路径/质量校验 | NEW | 旧项目只有固定本地 CSV |
| 元数据数据库、迁移与数据集版本 | NEW | 旧项目只有全局内存分析库 |
| 结构化指标与语义目录服务 | NEW | 旧项目把口径写在 Prompt 中 |
| AnalysisIntent / ClarificationRequest / 输出 Schema | NEW | 旧项目直接传 SQL 字符串 |
| 单表 QueryBuilder、AST 安全策略与参数化 | NEW | 旧项目无程序级 SQL 安全层 |
| 只读 QueryWorker、15 秒终止与资源隔离 | NEW | 旧项目全局连接和锁不能提供强制安全边界 |
| 运行状态机、事件、证据与全链路日志 | NEW | 旧项目只有控制台 print |
| 同源表格/图表、500 行截断、结果哈希 | NEW | 旧项目静默 20 行且图表与表格可能不同源 |
| CSV + Markdown 说明 + PNG artifact 导出 | NEW | 旧项目没有受控导出与证据关联 |
| 五页 Web UI、REST API 与运行轮询 | NEW | 旧项目只有单一 Gradio 聊天页 |
| 黄金问题集、独立标准答案和自动化安全/回归测试 | NEW | 旧项目只有手工验收文档，没有可执行评估体系 |

### 15.7 可迁移经验与不可迁移结论

| 可迁移经验 | 新架构中的转化 |
|---|---|
| 模型输出可能不是稳定 JSON | 用严格 Schema 和清晰错误替代“尽力解析为 SQL”；V1.1 仅对明确可修复错误重试一次 |
| CSV BOM、百分比和类型需要显式处理 | DatasetService 建立可测试的解析与类型转换管线 |
| 图表是确定性程序，不应由模型造点 | ResultService 只消费查询结果，图表失败局部降级 |
| 运行目录与导入顺序可能产生副作用 | 配置集中管理，禁止全局 `chdir`，所有路径受控 |
| 全局工具注册可能重名 | 不依赖进程级同名工具注册；模型适配器无执行权限 |
| SQLite 跨线程修复有代价 | 不用全局锁掩盖架构问题；以只读工作进程隔离执行 |
| 同源汇总只能做一致性对账 | 新评估使用独立计算的标准答案，并保留负面结果 |

### 15.8 迁移控制与验证门槛

1. 本矩阵是架构评审提案，不表示已复制或迁移任何旧代码。
2. 阶段六完成技术选型后，逐项列出需要提取的函数、依赖、目标文件、授权和测试，再经项目负责人确认。
3. REFACTOR 只提取通用逻辑，不复制 Disney 数据、名称、提示词和硬编码路径。
4. 所有 KEEP 配置或模式也必须在新环境重新验证；不得引用旧项目自测截图替代新测试。
5. QueryBuilder/Policy/Worker、路径边界、截断和证据属于 P0 安全能力，必须通过 AR-T01～AR-T18 中适用测试。
6. 不保留 V1/V2/V3 三份重复脚本；旧版本只留在原项目作为学习历史。
7. 如后续需要公开旧代码或参考其实现，仍需单独确认参考项目授权和依赖许可证；本阶段不做法律结论。

---

## 16. 架构评审清单

1. 是否认可“大模型只生成结构化意图，确定性程序生成 SQL”的核心边界。
2. 是否认可本地模块化单服务 + 独立只读查询工作进程。
3. 是否认可元数据数据库与分析数据库分离。
4. 是否认可 MVP 使用 REST + 短轮询，而非引入复杂长连接。
5. 是否认可模型解释失败时降级为程序摘要，不影响查询结果。
6. 是否认可逻辑数据库、接口契约和状态机作为后续 SpecDD 基线。
7. 是否认可本地回环绑定、路径限制、模型数据最小化和 QueryWorker 无网络的安全边界。
8. 是否认可旧代码只按迁移矩阵复用，不沿用旧的三版本脚本结构。
9. 具体语言、框架、模型和数据库引擎是否同意留到阶段六基于本架构比较选型。

---

## 17. V1.2 架构增补：多数据集联合分析（FR-062～FR-064）

> 对应 [03-PRD.md](./03-PRD.md) §8.9、[04-UX-design.md](./04-UX-design.md) §15、[17-v1.2-multidataset-requirements.md](../specs/17-v1.2-multidataset-requirements.md)。已确认口径：Q3=A 主数据集+关联集、Q4=A 关系白名单；交互口径 Q9=A 默认 LEFT、Q10=A JOIN 业务语言展示、Q11=A 引导卡不计澄清轮次。

### 17.1 不变式（继承既有安全边界，一条不放松）

1. 模型只输出结构化意图，**仍然不生成 SQL、不输出表名/JOIN 条件**；JOIN 子句由 QueryBuilder 根据声明编译。
2. JOIN 只允许发生在 `dataset_relations` 白名单上（等值、INNER/LEFT），与 BR-016 改写版一致。
3. QueryWorker 三层只读兜底（URI mode=ro + query_only + authorizer）不变；查询执行子进程继续剥离模型密钥。
4. 同源校验不变式：表格/图表/导出/证据共享 run_id + result_hash，多表结果同样适用。
5. 限额不放宽：15 秒超时、500 行、count 双 SQL 口径（NFR-011）。
6. 汇总表/数据字典不参与关联（BR-019）；仅业务数据集可声明关联。

### 17.2 数据模型（迁移 0008，只增不改；历史数据零迁移）

| 表 | 关键列 | 说明 |
|---|---|---|
| `dataset_relations` | id、left_dataset_id、left_field_id、right_dataset_id、right_field_id、join_type（LEFT/INNER）、created_at、updated_at | 关联声明（BR-043）；UNIQUE(left_field_id, right_field_id) 防重复；CHECK join_type；FK 到 datasets/dataset_fields |
| `session_dataset_scope` | session_id、dataset_id、role（primary/joined）、relation_id（可空） | 会话数据范围（BR-044）；PRIMARY KEY(session_id, dataset_id)；每会话 1 primary ≤2 joined 由服务层强制 |
| `run_dataset_scope` | run_id、dataset_id、role、relation_id（可空） | 运行范围快照（审计/证据用），随 run 创建时从会话范围复制 |

- **兼容性**：`analysis_sessions.dataset_id` / `runs.dataset_id` 保持 NOT NULL 且语义=主数据集；历史 run 无 scope 行 → 展示时按"单数据集"处理，不需回填。
- **级联**：`delete_dataset_cascade` 扩展三步删除（relations/scope 行），满足 BR-045/EX-044；迁移校验和机制沿用，失败原子回滚。

### 17.3 意图 JSON（DEC-20261209 Q19=A：字段级扩展，schema_version 保持 "1.0"）

> **落地口径**（DP-054 实现时决策）：两个新字段均为**可选**且默认空，单数据集输出与既有信封逐字节兼容，因此**不升 schema_version**（原方案"升 v3"废弃，Pydantic 模型版本常量保持 "1.0"）。消费方按"忽略未知可选字段"的前向兼容原则处理。

`analysis` 意图新增两个数组（其余结构不变）：

```text
"dataset_refs":  ["<dataset_id>", ...]      # 本问题涉及的数据集，必须 ⊆ 会话范围
"relation_refs": ["<relation_id>", ...]     # 本问题使用的关联声明 ID，必须 ∈ dataset_relations
```

- 模型只能**点名已注册的 relation_id**（Q13 建议 A）：表达能力被白名单钳制，结构上无法表达未声明关联。
- 校验顺序：结构校验（Pydantic）→ 范围校验（dataset_refs ⊆ scope）→ 引用校验（relation_refs 存在且连接的两端 ⊆ scope）→ 编译 → AST 策略校验。任一步失败即拒绝，不降级"猜一个 JOIN"。
- provider 适配沿用（DashScope json_object / 严格 Schema 分流），模板变量白名单不变。

### 17.4 查询编译（QueryBuilder）

1. 单数据集查询路径完全不变（绝大多数问题零影响）。
2. 联合查询：按 `relation_refs` 构造 FROM + JOIN 子句——表名/列名全部来自 ExecutionCatalog 内部标识符（hash），**用户表头与模型输出永不进入 SQL 标识符**；过滤/参数值继续走绑定参数。
3. JOIN ON 形态固定为 `内部表A.内部列 = 内部表B.内部列`（Q2 仅等值），join 类型取自声明（Q9 默认 LEFT）。
4. 双 SQL（数据查询 LIMIT 501 + count 无 LIMIT）口径不变；聚合数值守卫（N/A 排除）不变。
5. 防 SQLite 整数除法截断、除零等 v2 派生指标既有修正不受影响（指标仍单数据集绑定，跨数据集聚合发生在查询层；跨数据集派生指标为非目标）。

### 17.5 策略校验（QueryPolicy，SQLGlot AST）

在既有白名单上新增 JOIN 节点规则（其余拒绝规则全部保留）：

| 规则 | 判定 | 失败错误码 |
|---|---|---|
| 参与表 ⊆ run_dataset_scope | 每个表节点命中 scope 内部表 | 目录外访问（沿用） |
| JOIN 类型 ∈ {INNER, LEFT}（LEFT OUTER ≡ LEFT） | 语法节点类型（side/kind） | `JOIN_NOT_SUPPORTED` |
| ON 必须为单个等值谓词（两列、无额外谓词/子查询；缺 ON 同违规） | 谓词形态 | `JOIN_NOT_SUPPORTED` |
| ON 三元组与某声明等价（方向可交换、别名/大小写归一） | 归一化无向配对比对 | `JOIN_NOT_DECLARED` |
| JOIN 数量 = 声明数且 ≤ 2（≤3 表） | 计数 | `JOIN_NOT_SUPPORTED` |
| 无笛卡尔积/无孤立表 | 表数 = JOIN 数 + 1 | `JOIN_NOT_SUPPORTED` |
| JOIN 出现在子查询内 / FROM 派生表 | 节点位置 | `JOIN_NOT_SUPPORTED` |
| SQL JOIN 类型与声明 join_type 一致 | 归一化类型比对 | `JOIN_NOT_DECLARED` |

> 口径澄清（DEC-20261209，DP-055 落地）：错误码按前端动作语义拆分——**结构性超能力**（非等值/多谓词/缺 ON/子查询/类型/数量）→ `JOIN_NOT_SUPPORTED`（边界拒答，声明了也不支持）；**等值但未匹配声明**（含未声明表、类型与声明不一致）→ `JOIN_NOT_DECLARED`（引导声明，声明了就能查）。DP-055 实测清单见 specs/18-v1.2-specdd.md。

误拒口径沿用：合法查询被拦截进缺陷集，不静默改写。

### 17.6 执行目录（ExecutionCatalog）

- 既有映射保留：field_id → (内部表, 内部列)；**field_id 全局唯一**（含数据集维度），跨数据集字段引用天然可区分。
- 新增映射：relation_id → (左表.列, 右表.列, join_type)；仅服务端持有，模型永不接触。
- 结果反译：聚合列后缀规则不变；证据 JOIN 条件行由 catalog 反译为业务语言（UX Q10："订单.商品ID = 商品.商品ID（LEFT）"）。

### 17.7 错误与降级

- `JOIN_NOT_DECLARED` → 前端引导卡（UX §15.3），不计澄清轮次（Q11=A）；`JOIN_NOT_SUPPORTED` → 边界拒答卡。
- 联合查询超时/超限沿用 EX-010/011 处理（EX-043）；解释降级（程序模板摘要）与图表降级链路不变，多表结果同样适用。

### 17.8 备选方案与取舍（待负责人确认 Q12～Q14）

| Q | 决策点 | 方案 A（推荐） | 方案 B | 推荐理由 |
|---|---|---|---|---|
| Q12 | 范围登记存储 | **两张规范化表**（session_dataset_scope + run_dataset_scope） | 单表 + JSON 快照塞进 runs | A 可用外键/UNIQUE 做兜底约束、可 SQL 审计"哪些运行用了哪条关联"；B 全靠应用层校验，历史排查要解析 JSON |
| Q13 | 模型表达关联的方式 | **引用 relation_id**（输入即白名单） | 模型输出列对，程序再核对 | A 结构上无法表达未声明关联（fail-fast）；B 给模型犯错空间，核对失败率高，与"确定性任务归程序"原则相悖 |
| Q14 | 错误码拆分 | **拆分** `JOIN_NOT_DECLARED` / `JOIN_NOT_SUPPORTED` | 复用 `JOIN_NOT_SUPPORTED` | A 两类前端动作不同（引导声明 vs 边界拒答），UX §15.3/15.5 已按拆分设计；B 文案只能含糊处理 |

## 18. FR-067 架构增补：MySQL 本地数据源导入（快照模式，2026-12-10）

> 增量规格见 [27-increment-prd-fr067-mysql-datasource.md](../specs/27-increment-prd-fr067-mysql-datasource.md)；决策见 DEC-20261210-80～82。

### 18.1 数据流（只扩展接入层，下游零改动）

```
MySQL（回环地址，只读账号）
  → infrastructure/datasources/mysql_source.py（标识符校验 + READ ONLY 会话 + fetchmany 分批）
  → CSV 快照（data/uploads/{upload_id}/source.csv，受控文件存储 + sha256）
  → 复用 create_upload → inspect_csv → 物化内部表（analytics.db）
  → 既有链路（ExecutionCatalog / QueryBuilder / QueryPolicy / QueryWorker）完全不变
```

### 18.2 不变式（一条不放松）

- 分析查询仍 100% 执行在 SQLite 分析库；QueryWorker 三层只读兜底、Job Object 进程树终止、超时/行数限制全部沿用。
- 双层只读：MySQL 账号仅 GRANT SELECT（数据库层）+ 程序层仅允许 SELECT 语句（应用层），不依赖大模型约束。
- 凭据边界：`DATAPILOT_MYSQL_*` 仅存 .env；日志仅记录库/表/行数/耗时；错误响应不含密码/连接串/堆栈/绝对路径。
- 失败补偿：导入/刷新失败删内部表 + 清快照文件（EX-023 模式），不残留半成品数据集。
- 刷新语义：物化新表 → 元数据原子切换（data_version +1）→ 旧表保留供历史 run 固化（与 replace_dataset 同约定）。

### 18.3 新增组件

| 组件 | 职责 |
|---|---|
| `infrastructure/datasources/mysql_source.py` | 连接工厂（PyMySQL，超时 10s）、库表枚举、行流读取（fetchmany）、标识符白名单与反引号转义、非 SELECT 拒绝 |
| `services/dataset_service.create_upload_from_mysql` | 导入编排：行流→CSV 快照→转交 create_upload 链路 |
| `services/dataset_service.replace_dataset_from_mysql` | 刷新编排：结构一致性校验（BR-107）+ 复用 replace_dataset 物化约定 |
| `api/mysql.py` | `POST /api/v1/mysql/test-connection`、`GET /api/v1/mysql/tables`、`GET /api/v1/mysql/preview`、`POST /api/v1/mysql/import`、`POST /api/v1/mysql/refresh` |
| 前端 | DatasetView 数据源选择（文件/MySQL）+ 连接表单 + 选表预览；DatasetDetail 刷新入口 |

## 19. FR-068 架构增补：周报/月报生成（2026-12-10）

> 增量规格见 [28-increment-prd-fr068-weekly-monthly-report.md](../specs/28-increment-prd-fr068-weekly-monthly-report.md)；决策见 DEC-20261210-84/85。

### 19.1 数据流（编排层新增，安全链零改动）

```
POST /reports（dataset_id + 周期 + 槽位勾选）
  → domain/reports/period.py（周期/环比期纯计算）+ slot_matching.py（槽位→字段确定性匹配）
  → services/report_service.py：程序构造槽位 intent（每槽位本期+上期）
      → QueryBuilder（参数化）→ QueryPolicy（AST 白名单）→ QueryWorker（三层只读，15s 超时）——与提问链路完全同一条
  → 环比 = 程序计算（除零显示"-"）
  → 受限解读：report.summarize v2（1 次模型调用，输入仅受限数值摘要；v1 保留回滚）
      → explanation_validator 按槽位数字校验（±0.01）→ 结构错误整份降级，单槽数字失败仅该槽模板降级
  → services/report_assembler.py：Markdown + PNG（Matplotlib Agg 复用）+ CSV（公式注入防护复用）
  → exports/reports/{report_id}/ 受控目录（临时文件+原子替换，路径边界校验）
  → reports 表落终态（SUCCEEDED/EMPTY/FAILED），同步返回
```

### 19.2 不变式（继承 §7/§11，一条不放松）

- 槽位查询 100% 走 QueryBuilder→QueryPolicy→QueryWorker，无旁路；模型不选指标、不选字段、不生成 SQL。
- 解读文本数字必须命中**本槽位**查询数值集合（±0.01，含带符号环比及明确的绝对变化幅度）；结构错误整体丢弃，单槽数字失败只降级该槽，不得跨槽借数字；降级不改变报告状态。
- 每槽位留存 executed_sql + result_hash，报告级 report_hash 规范化哈希，同输入两次一致。
- 报告记录 prompt_id/version/sha256 三元组（BR-121）；日志/响应零密钥/零堆栈/零绝对路径。
- 删除数据集级联删除报告记录与文件（补偿清理，无孤儿）。

### 19.3 数据模型（迁移 0011，只增不改）

新表 `reports`：id、dataset_id（FK CASCADE）、data_version、period_type、period_start/end、time_field_id、status（GENERATING/SUCCEEDED/EMPTY/FAILED，同步生成落终态）、slots_json（槽位快照：值/环比/SQL/hash）、artifacts_json（三件套清单）、prompt_id/version/hash、report_hash、created_at/completed_at/duration_ms/error_code/error_detail。
槽位快照用 JSON 列（≤5 槽位、无独立索引需求，沿用 intent_json 既有模式；备选独立 report_slots 表未采纳，DEC-20261210-85）。

### 19.4 新增组件

| 组件 | 职责 |
|---|---|
| `domain/reports/period.py` | 周期计算纯函数：自然周/月边界（ISO 周）、默认上一周期、环比期按天平移 |
| `domain/reports/slot_matching.py` | 5 预置指标模板→数据集字段确定性匹配（复用 FR-013 角色匹配），多日期候选返回清单 |
| `services/report_service.py` | 报告编排：intent 构造→查询→环比→解读→组装 |
| `services/report_assembler.py` | Markdown/PNG/CSV 三件套组装 + report_hash 规范化哈希 |
| `prompts/report/summarize.v2.md` + registry | 受限解读提示词（只引用输入数字、禁因果、禁建议；明确 change_pct 方向和 change_abs_pct 幅度；v1 只读保留） |
| `api/reports.py` | `POST /api/v1/reports`（同步，前端超时 150s）、`GET /api/v1/reports`、`GET /api/v1/reports/{id}`、`GET /api/v1/reports/{id}/artifacts/{artifact_id}/download` |
| 前端 | `views/ReportView.vue` + 顶部导航入口 + `api/reports.ts` |

## 20. V2.0 架构增补：权限与协作（FR-069～FR-073，2026-12-10）

> 对应 [03-PRD.md](./03-PRD.md) §8.10（FR-069~073、BR-122~129、SEC-012~017、EX-046~051）、[04-UX-design.md](./04-UX-design.md) §19；决策见 DEC-20261210-91~96。旧约束废止（原文划线标注）：§0.1「仅绑定本机回环地址，不引入登录」、§13「仅监听 127.0.0.1」。

### 20.1 不变式（继承既有安全边界，一条不放松）

1. 模型无权限决定权：鉴权（authentication，验证"你是谁"）、归属、审计全部由确定性程序执行（BR-123），提示词（prompt）不参与任何安全判定。
2. QueryWorker 三层只读兜底（URI mode=ro + query_only + authorizer）、15 秒超时、500 行上限、子进程剥离模型密钥全部不变；权限校验发生在 API/服务/仓储层，QueryWorker 不感知用户。
3. 同源校验不变：表格/图表/导出/证据共享 run_id + result_hash。
4. 审计与运行日志仍分离：`audit_logs`（操作留痕，只增）≠ `logs/` 脱敏运行日志；模型调用 prompt_id/version/sha256 记录不变。
5. fail-closed（失败即关闭，安全环节出错默认拒绝）：鉴权失败、归属不明、敏感操作审计写入失败一律拒绝，不默认放行。
6. 备份只写工作区 `backup/` 不变。

### 20.2 模块与横切鉴权（每接口服务端校验）

```text
浏览器 ── HTTP REST（局域网）──> DataPilot 应用服务
  ├─ AuthMiddleware（横切）：解析会话令牌 → SessionService 校验
  │    └─ 未登录/过期/停用 → 401（EX-047），不进入任何业务代码
  ├─ API 层（每个业务接口）
  │    └─ RbacGuard（横切依赖注入）：三角色权限矩阵校验（FR-071 表）
  │         └─ 越权 → 403 + 审计（EX-048）
  ├─ 领域服务（AuthService / AccountService / DatasetService / ...）
  │    └─ OwnershipGuard：目标数据集 owner/管理员/共享可见判定（BR-124/125）
  │         └─ 不可见 → 404/403（防水平越权）
  ├─ MetadataRepository：actor 上下文过滤穿透（§20.4）
  └─ AuditService（横切）：关键操作留痕（§20.5，敏感操作 fail-closed）
```

| 新增模块 | 确定性 | 职责 | 明确不负责 |
|---|---|---|---|
| AuthService | 确定性 | 登录、口令校验（加盐慢哈希（salt+慢哈希单向变换，BR-127；scrypt/bcrypt 具体算法阶段六定））、失败计数与锁定（5 次/10 分钟，Q-A1）、会话签发/失效（8 小时，Q-A2）、首登强制改密（Q-A3） | 不做权限判定；不接触业务数据 |
| AccountService | 确定性 | 账号创建/停用/启用/角色分配/重置密码（仅管理员，FR-070） | 不提供删除（BR-129，保审计链）；不改数据归属 |
| RbacGuard | 确定性 | 三角色权限矩阵逐接口校验（FR-071 表），失败 403 并记审计 | 不信任前端隐藏（D-UX2 只是体验优化，不算权限控制） |
| OwnershipGuard | 确定性 | 数据集归属/共享可见性判定（BR-124/125），可见 ≠ 可改 | 不判定角色（角色归 RbacGuard） |
| AuditService | 确定性 | 操作级审计写入、脱敏、fail-closed 语义（§20.5） | 不含口令/密钥/完整数据行（BR-126） |

- **横切接入方式**：FastAPI 依赖注入（dependency injection，把公共校验声明为接口前置依赖，框架在进入业务函数前统一执行）——所有业务路由统一挂 `require_user` + `require_role` + 目标资源 `require_access`；新增接口漏挂由"接口清单全覆盖测试"兜底（AR-T19）。
- **会话形态与传输**（服务端会话表 vs 自包含签名令牌、Cookie vs 请求头携带）留阶段六选型（§20.9 Q-S1 + 阶段六比较），但**失效语义已定**：登出/停用/改密即失效（SEC-013），任何选型不得破坏该语义。

### 20.3 数据模型（迁移 0012 结构 + 0013 存量归属，只增不改）

| 表 | 关键列 | 说明 |
|---|---|---|
| `users` | id、username（UNIQUE）、password_hash、salt、role（admin/analyst/viewer，CHECK 约束）、status（active/disabled）、must_change_password、failed_login_count、locked_until、created_at、updated_at | 三角色直接落列（RBAC 三档固定，独立 roles 表属过度设计）；账号无删除只有停用（BR-129） |
| `user_sessions` | id、user_id（FK）、token_hash（只存令牌哈希，不存明文）、expires_at（8 小时）、revoked_at、created_at、last_seen_at | 会话登记；停用/改密即批量置 revoked_at 失效 |
| `audit_logs` | id、actor_user_id、action、target_type、target_id、result（success/fail）、detail_json（脱敏）、created_at | 操作级审计；无 UPDATE/DELETE 接口（BR-126/SEC-016）；detail 禁口令/密钥/数据行/绝对路径 |
| `datasets`（既有表加列） | + owner_user_id、+ visibility（private/team） | 归属与共享两态（FR-072）；结果/报告/执行记录可见性跟随数据集，不重复落列 |

- **迁移 0013 存量归属**：全部既有 datasets 的 owner_user_id 划归首个管理员账号（Q-C4）；**可重复**（幂等：仅回填 owner 为空的行，重复执行结果不变）、**可回滚**（DOWN 恢复 owner 空值，users/audit 数据保留）；metrics/reports/runs 不落 owner 列（跟随数据集，BR-125）。
- 迁移校验和机制沿用，失败原子回滚；迁移不删任何历史运行记录（§13.2 既定）。

### 20.4 归属过滤穿透仓储层

- MetadataRepository 所有面向用户的查询以 **actor 上下文**（服务端会话身份）过滤：
  - 列表查询：统一注入 `owner = actor OR visibility = 'team' OR role = 'admin'` 条件，服务层不再各自拼过滤条件；
  - 单点访问（详情/结果/报告/导出/执行记录）：同一可见性判定，不可见返回 404/403（FR-072 防水平越权，D-UX1"不可见"的后端口径）；
  - 写操作（删除/替换/字段类型/共享设置/指标修改）：要求 `owner = actor OR role = 'admin'`（BR-124），可见 ≠ 可改。
- 纵向越权（垂直越权：低角色做高角色的事）由 RbacGuard 在接口层拦截；横向越权（水平越权：动别人名下的数据）由 OwnershipGuard + 仓储过滤双层拦截——纵深防御（defense in depth，多层独立防线叠加，任一层失效另一层仍拒绝）。
- 模型与 QueryWorker 不感知归属：会话绑定数据集时已按归属过滤范围，意图校验 `dataset_refs ⊆ 会话范围`（§17.3）天然继承归属结果。

### 20.5 审计写入链路（敏感操作 fail-closed）

```text
业务操作（登录/上传/删除数据集/账号管理/指标修改/共享变更/报告生成）
  ↓
AuditService（actor=服务端会话身份（SEC-016 不可由请求参数伪造）, action, target, result）
  ├─ 敏感操作（删除数据集/账号管理/指标修改，Q-A4）：
  │    业务元数据写 + 审计写（终态单行）同一事务原子提交
  │    → 审计写失败即事务整体回滚、拒绝操作（fail-closed，AR-T22 无副作用残留）+ 记错误日志（EX-051）
  └─ 普通操作（查询/导出/报告生成）：
       先执行 → 后写审计（终态单行）；写入失败放行 + 记错误日志（EX-051）
```

- 成败均留痕（FR-073 GWT1）：成功记 result='success'；失败（含 403/404 越权被拒）追加 result='fail' 行；业务已失败后的审计补写失败仅记错误日志，不覆盖原错误响应。
- 审计只增：不提供修改/删除接口，表不设 updated_at；审计行无 UPDATE/DELETE 通路（0014 迁移 BEFORE UPDATE/DELETE 触发器 RAISE(ABORT) 数据库层硬拒，接口与数据库双向）；管理员仅查询（D-UX3 本期不导出）。
- 脱敏沿 §12.2：detail_json 禁口令、密钥、令牌、完整数据行、绝对路径。
- （2026-12-10 修订，DEC-20261210-108 Q-D113-B/D115-B 选 A）：原"先写 pending → 回写 result"方案需 UPDATE 通路，与"审计行无 UPDATE/DELETE 通路"冲突，改为终态单行 + 同事务原子提交口径。

### 20.6 局域网部署与安全

- **绑定地址**：新增 `DATAPILOT_BIND_HOST` 配置（默认 127.0.0.1 兼容单机模式；协作模式配置局域网地址），替代"仅监听 127.0.0.1"硬约束；启动时打印实际绑定地址。
- **明文风险明示（SEC-017）**：内网 HTTP 明文传输，同网段存在窃听（sniffing，截获网络报文内容）风险；部署文档明示风险与缓解（仅限可信内网、防火墙限定放行网段）；HTTPS（加密传输）留后续版本评估。
- Windows 防火墙仅对局域网网段放行服务端口；不暴露公网（SEC-017）。
- 会话令牌不进 URL、日志自动脱敏（SEC-013）；QueryWorker 无网络、剥离密钥机制不变；备份仍只写工作区 `backup/`。
- 管理员初始账号由部署文档引导建立，**无默认口令**；初始口令经安全渠道注入并强制首登改密（Q-A3）。

### 20.7 并发冲突（EX-050）处理

- 写冲突策略 = **乐观并发**（optimistic concurrency，写前记录版本、写时比对版本，不一致即拒绝）：datasets/metrics/共享设置携带 `updated_at` 版本，请求带读取时版本，后到者写入被拒 → 提示"该对象已被他人修改，请刷新后重试"（EX-050）。
- 不采用悲观锁（写前加锁）：3~10 人低频写场景不值得引入锁管理与死锁（deadlock，互相持有对方需要的锁）风险。
- 登录锁定计数、会话签发等高频小写用事务（transaction，一组操作要么全成功要么全回滚）保证原子性；SQLite 单写者（同一时刻只允许一个写事务的机制）足够 NFR-012（≤10 并发会话）。
- 不因多人使用放宽 15 秒/500 行/20 MB 等既有限额。

### 20.8 架构前置测试增补（并入 §14 清单口径）

| 测试 ID | 架构验收场景 |
|---|---|
| AR-T19 | 任一业务接口无会话/过期/停用会话访问 → 401 且零业务数据泄露；接口清单测试证明每个业务接口都挂鉴权、无遗漏 |
| AR-T20 | 权限矩阵（FR-071 表）全组合逐格验证：查看者写操作 403、分析师动他人数据集 403、管理员全通 |
| AR-T21 | 私有数据集对他者列表不可见、直访 404/403；共享数据集可见但改/删 403（可见 ≠ 可改） |
| AR-T22 | 敏感操作审计写入注入失败 → 操作被拒且无副作用残留；普通操作审计失败放行 + 错误日志 |
| AR-T23 | 审计无 UPDATE/DELETE 通路（接口与数据库双向）；actor 不可由请求参数伪造 |
| AR-T24 | 迁移 0013 幂等（重复执行结果不变）+ 回滚可恢复；存量数据不丢一条 |
| AR-T25 | 并发修改同一数据集/指标：后到者被拒并提示刷新（EX-050）；登录锁定计数并发下不绕过 5 次阈值 |

### 20.9 待确认问题（进入阶段六前拍板）

| Q | 决策点 | 方案 A（推荐） | 方案 B | 推荐理由 |
|---|---|---|---|---|
| Q-S1 | 会话存储形态 | **服务端会话表**（user_sessions + 随机令牌） | 自包含签名令牌（JWT 类，无状态） | A 天然满足"停用/改密即失效"（SEC-013）：置 revoked 即可；B 失效需额外黑名单表，复杂度反而更高 |
| Q-S2 | 并发冲突策略 | **乐观并发**（版本比对，冲突提示刷新） | 悲观锁（写前加锁） | A 适合 3~10 人低频写场景，无锁管理/死锁问题；B 多一层锁超时与死锁处理成本 |
| Q-S3 | 数据集默认共享态 | **新建默认私有 + 存量默认团队共享** | 全部默认私有 | A 新数据归属清晰（默认私有更安全），存量数据升级后团队立即可用（延续升级前"人人可用"）；B 存量被"藏起来"，升级后团队看不到任何数据，体验断裂 |

---

> 阶段六（技术选型）待比较项：口令慢哈希 scrypt vs bcrypt、会话传输 Cookie vs 请求头 Token、防暴力破解（登录锁定）实现方式。

---

## 21. DP-128：首查与 AI 解释解耦（2026-12-11）

- **调用链**：`AnalysisOrchestrator` 在查询成功后只保留图表生成，不再调用 `ExplanationService`。`GET /api/v1/runs/{run_id}/explanation` 只读 `runs.explanation_json` 并始终返回程序摘要；`POST` 才执行生成/校验/落库。两个接口均复用 `require_role(READ)` 与 `require_access(write=False)`，不可见 run 为 404，空结果/非成功/产物缺失为 409。
- **复用、失败恢复与并发边界**：只有 `degraded != true` 且含 `summary` 的解释视为 ready；成功结果持久化后，同 run 后续 POST 直接复用。失败只追加脱敏事件并返回 `unavailable`，不写成功态、不覆盖既有成功解释、不修改结果产物或主 run 状态。进程内 `threading.Lock` 按 run_id 合并同进程并发 POST。2026-12-11 使用真实 Uvicorn 4 worker、独立 SQLite 工作区和假模型实测：4 个首次并发 POST 产生 4 次解释模型调用且均 ready；成功落库后另一组 4 个并发 POST 新增模型调用为 0，全部复用；事件序号唯一且连续，结果哈希、表格行和已存解释有效。首批模型故障时 4 个请求均降级为 unavailable，结果不变，随后重试可 ready。**这不是跨进程单飞**：不同 worker 的内存锁互不感知，首次并发生成可能重复调用模型并产生费用；负责人确认暂不引入 Redis/Celery、数据库租约或持久化 RUNNING，接受该已知限制。
- **重启语义**：没有持久化 RUNNING 状态，进程重启后不会永久卡在“生成中”；前端按钮状态仅属于当前页面请求。
- **快速路径**：`query_complexity.evaluate_fast_path` 是纯规则准入器，默认关闭；仅在 `enabled=true`、无上下文/修复/恢复、无关联、无分组排序及复杂指标的单汇总首查中返回准入。编排层只在命中且 `attempt=1` 时向网关传 `disable_thinking=True`，默认路径不新增关键字；任何修复重试恢复默认思考。该开关只影响模型思考参数，不承担安全边界。
- **观测口径**：`runs.duration_ms` 仍只覆盖查询主流程；首查性能脚本等待图表终态但不再等待 explanation。REFUSED/CLARIFICATION/FAILED 等无图表后处理的终态，在首次观察到查询终态时记录完成时间。按需解释耗时和 Token 单独记录为 `stage=explanation, on_demand=true`，不得混入表格首查耗时。

## 22. V2.1 与 DP-133 交付检查增补（2026-12-14）

- **V2.1 已实现的契约变化**：行数语义由 `row_count_contract.py` 统一投影，区分 `matched_row_count`（满足过滤条件的参与计算/记录数）、`answer_total_row_count`（答案总行数）、实际返回行和 USER/SYSTEM 截断；新运行使用 result hash v2，旧 v1 结果不重算、不迁移。精确 Origin 白名单由 `DATAPILOT_TRUSTED_ORIGINS` 配置，默认仅本机 5173，非法配置拒绝启动；启动/停止脚本按工作区隔离进程与端口。操作细节见 [deployment.md](./deployment.md) §9，验收证据见 progress §40～44。
- **评估架构边界（DP-133）**：评估运行器、评分器和离线测试位于 `evals/runners/dp133_deepening.py` 与 `tests/unit/test_dp133_eval_scorers.py`，只读取/重算证据，不进入生产查询链路。原始记录、重评 verdict、恢复事件和逐条证据复核分字段保存；usage 为 null、嵌套 calls 和事故恢复不得重复求和或当成 0。该层 PASS 只表示评估执行与证据治理符合规格，**不证明自然时间分组、复杂解释或生产性能达标**。
- **查询约束（DP-133 历史事实）**：`time_range.unit` 仍只是过滤范围单位，不是 GROUP BY 日期粒度；DP-133 时 SQLite 两参数 `date(...)` 经 SQLGlot 解析为 `exp.Anonymous` 后被函数白名单拒绝，T-002/T-006 的相对时间过滤已在真实 HTTP 终态复现该失败。禁止在评估器中放宽判定或整体放行 `anonymous`。
- **DP-134 受控修复（2026-12-14）**：QueryPolicy 将普通 `exp.Date` 与两参数锚点 `DATE` 分开处理。后者只有同时满足“第二参数为绑定占位符、第一参数为同表白名单时间列的单个 `MAX(DATE(column))` 标量子查询、无 WHERE/GROUP/JOIN/LIMIT/PIVOT/采样/额外投影或参数、锚点列不属于相关外层别名、外层为同表同列的 `date(column) >= ...`”才通过；SQLGlot 为 `alias/pivots/sample` 保留的显式 `None` 空槽不等于实际附加结构。单表和已声明 JOIN 共用 `_validate_function_whitelist`。QueryBuilder、参数顺序、SQL 方言、Prompt 和结果契约均未改变。该修复只解除既有相对时间过滤的误拒，**不新增自然时间分组、趋势图、周一起始、时区或空桶补零能力**；真实模型识别恢复仍需另行付费评测。

## 23. DP-135 自然时间趋势架构增补（2026-12-14）

- **意图层**：`FieldRef` 新增可选 `grain=week|month|quarter`，与同一维度的日期 `field_id` 绑定；`time_range` 仍是过滤条件。语义校验要求趋势恰好一个 grain 日期维度、无其他维度、measure 为 field/metric，并拒绝 rows、非空 comparison、显式 order_by/limit。旧无 grain 意图继续走原路径。
- **查询层**：单表与 JOIN 复用 `_period_expression`，由内部列生成固定周期表达式；SELECT/GROUP BY 使用稳定 field alias，ORDER BY 固定周期键升序。趋势 WHERE 同时排除 `DATE(col)` 为 NULL/无法解析以及不存在的日历日期，data/count 共用该条件。`matched_row_count` 仍是原始有效记录数，答案行数由聚合探测结果决定。
- **安全层**：QueryPolicy 只接受 `SUBSTR(DATE(col),1,7|1,4|6,2)` 三种固定周期截取组合，以及 `DATE(DATE(col),'weekday 0','-6 days')` 固定周偏移，并核对首参在参与查询的目录中唯一归属且 `effective_type=date`。Review R1/F-01 后，趋势 WHERE 另要求同一 date 列的 `DATE(col) = SUBSTR(col,1,10)` 且 `DATE(col) IS NOT NULL`，用于排除 SQLite 会自动归一化的不存在日历日；该 `1,10` 原始列截取只允许出现在上述固定守卫中，不能移到 SELECT、换成其他列/长度或独立使用。其他 `strftime`、格式串、额外参数、任意修饰符和未声明表/列不因本次放开。DP-134 的相对时间锚点校验保持独立，严格日历守卫不扩散到普通查询或 DP-134 范围条件。
- **JOIN 防膨胀**：主表去重 count/count_distinct 与 min/max 可用于已声明 JOIN 趋势；SUM/AVG/ratio 因一对多复制风险明确拒绝（`JOIN_NOT_SUPPORTED`），单表金额趋势不受影响。
- **结果与展示**：`OutputColumn`、worker plan JSON、`ColumnMeta`、ResultView 和 API 保留 `semantic=time_period`、`time_grain`；新列字段参与现有 result hash v2，旧 JSON 缺省为 None。图表优先周期列并默认 line，前端只依据受控元数据显示“未返回不代表 0”，CSV 仍是纯数据，Markdown 记录过滤/时间范围/hash/不补零口径。
- **Prompt**：DP-135 原候选 v16 保持只读；REM-01/02 后由合并 v17 日期规则的 **v18** 承接 active。2026-12-15 有限真实会话 12/12 趋势与 CSV 回算一致，但完整黄金集未重跑；无新依赖、无 hash v3，会话迁移 0015 与趋势本身无关。
