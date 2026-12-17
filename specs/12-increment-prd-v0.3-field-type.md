# 12 本轮增量 PRD / Spec（V0.3 字段类型手动修正 FR-004）

- 文档状态：**待项目负责人确认**（确认前不得进入开发）
- 编写日期：2026-12-08
- 版本目标：V0.3「字段类型手动修正」——落实 PRD FR-004（原规划 V1.1 / P1），外加一处顺带修复（FIX-01 字段列表接线）
- 输入依据：[03-PRD.md](../docs/03-PRD.md)（FR-003/004/012、BR-004/009/011/017、SEC、EV、EX、HI 编号体系）、[04-UX-design.md](../docs/04-UX-design.md)（L103「字段类型修正 V1.1，不进入 MVP 原型」、L161「字段类型在 MVP 只读」、L884「仅预留状态」）、[07-development-plan.md](../docs/07-development-plan.md)（DP 任务编号方式）、[11-increment-prd-v0.2.md](./11-increment-prd-v0.2.md)（工程基线、测试口径、DP-028 之前的编号已用至 DP-027）、2026-12-08 代码调研（结论见 §1.3）
- 编号规则：沿用 PRD §0.4 前缀体系；本轮任务沿用 DP 编号（DP-028～DP-032）；新增业务规则 BR-021～BR-025、异常场景 EX-021～EX-023；顺带修复项编号 FIX-01。每个任务给出 SpecDD（规格驱动开发：先写可评审规格再写代码）必备字段：需求编号、适用范围、输入输出、业务规则、异常与安全边界、验收标准，并同步给出 TDD（测试驱动开发：先写会失败的测试再写实现）测试设计。
- 本文档为**增量 PRD**：只描述本轮变更；未涉及的既有需求（FR/NFR/BR/SEC/EV/EX 全量）保持有效。

---

## 1. 与核心产品价值、现有流程的关系

### 1.1 功能定位判断

| 维度 | 判断 |
|---|---|
| 与核心价值的关系 | DataPilot 的核心价值是「可信经营分析」：所有数字可追溯（BR-011）、口径一致（FR-010）、结果不误导（AI-007）。字段类型是这一切的**上游地基**——类型错，查询就在错的语义上计算，数字照样"可追溯"但追到的是错的口径 |
| 与现有流程的关系 | 处在主流程第 3 步「系统解析字段、推断类型、展示预览和质量概览」（PRD §4.1）与第 4 步「指标配置」之间：先看质量与类型 → 修正错误 → 再配置指标、再提问 |
| 是否改变产品定位/用户角色 | 否。使用者仍是同一角色（分析师/业务负责人做口径与数据确认，PRD §3.1），不新增用户、不新增场景类别 |
| 是否跨模块架构调整 | 否。复用现有「上传解析 → 元数据 → 分析库物化 → 查询编译」链路，只在链路中插入一次「类型修正 + 值规范化」；不引入新技术、不改安全模型 |
| 流程结论 | **按增量流程执行（本文件即增量 PRD/Spec）**，不切换到完整迭代的重新定位/重写 PRD 阶段；但因涉及数据库结构与查询语义，技术方案需负责人在 §7 拍板后才开发 |

### 1.2 为什么值得做（真实问题，非臆造）

现有链路把所有数据存为文本（TEXT），查询时才按「推断类型」临时解释。推断错误会导致**静默算错**而不是报错：

| 推断错误 | 现有查询行为（2026-12-08 代码核实） | 后果 |
|---|---|---|
| 数值被存成 `1,234`、`¥100` 之类，被推断为文本 | 数值聚合前有「数值守卫」（只把纯数字串转数值），`1,234` 判为非数值 → 求和/求平均时被**静默跳过**（[sqlalchemy_compiler.py](../src/datapilot/infrastructure/analytics/sqlalchemy_compiler.py#L34-L47)） | 销售额**少算**，且无任何提示 |
| 日期被存成 `2026/12/01`，被推断为文本 | 时间过滤用 SQLite（一种嵌入式数据库）的 `date()` 函数解析，非 `YYYY-MM-DD` 会解析成空值 → 时间范围过滤**静默返回空/错结果**（[query_builder.py](../src/datapilot/services/query_builder.py#L97-L127)） | "最近 30 天"变成 0 行，用户以为没数据 |
| 日期被推断为文本 | min/max（最小/最大）结果类型、图表横轴类型、模型可见字段类型全部按文本处理 | 图表、解释、澄清候选字段都错 |

> 这正是 PRD FR-004「字段类型识别与手动修正」要解决的问题；本功能不是新增分析能力，而是**堵住静默算错的口子**，直接服务「可信」这一核心价值。

### 1.3 现状调研结论（2026-12-08，实证）

1. **类型推断**：[csv_parser.py](../src/datapilot/infrastructure/parsing/csv_parser.py#L64-L74) 与 [excel_parser.py](../src/datapilot/infrastructure/parsing/excel_parser.py) 只产出 4 种类型：`number`（数值）/ `boolean`（布尔，真假）/ `date`（日期）/ `text`（文本）。
2. **存储**：分析库内部表所有列建为 `TEXT`（[sqlite_catalog.py](../src/datapilot/infrastructure/analytics/sqlite_catalog.py#L36-L43)），类型只存在于元数据表 `dataset_fields.inferred_type`。
3. **类型消费点**（改动影响面）：查询编译（数值聚合、时间过滤、min/max 结果类型）、指标校验（聚合方式与字段类型匹配，[metric_validation_service.py](../src/datapilot/services/metric_validation_service.py#L96-L121)）、多轮上下文字段候选（[context_merge_service.py](../src/datapilot/services/context_merge_service.py#L179-L205)）、日期范围锚点（[analysis_orchestrator.py](../src/datapilot/services/analysis_orchestrator.py#L382-L400)）、模型可见目录（[openai_compatible_gateway.py](../src/datapilot/infrastructure/model/openai_compatible_gateway.py#L286)）、图表轴类型、前端展示。
4. **数据版本机制已存在**：`datasets.data_version` + `increment_data_version()`（[metadata_repository.py](../src/datapilot/repositories/metadata_repository.py#L207-L219)），`replace_dataset`（[dataset_service.py](../src/datapilot/services/dataset_service.py#L678-L866)）已有「建新表 → 换指针 → 版本 +1 → 旧 run 不受影响」的成熟先例。本功能直接复用该模式。
5. **接线缺陷（新发现，FIX-01）**：前端 [DatasetDetail.vue](../frontend/src/views/DatasetDetail.vue#L91-L106) 的「字段与质量」页签依赖 `detail.fields` 字段，但后端 `_dataset_view`（[dataset_service.py](../src/datapilot/services/dataset_service.py#L606-L629)）**从不返回 `fields`** → 该页签从未显示过，属于与 DP-025/DP-026 同类的「接线层逃逸」（前后端字段契约无测试）。本功能的 UI 恰好必须用字段列表，故顺带修复并补契约测试。

---

## 2. 功能范围与非目标

### 2.1 本轮范围

| 任务编号 | 事项 | 类型 | 性质 | 优先级 |
|---|---|---|---|---|
| DP-028 | 字段值类型转换域模块（纯函数）+ 单元测试 | 新能力（后端内核） | 新增 | P0 |
| DP-029 | 数据结构迁移 + `effective_type`（生效类型）全链路接管 + FIX-01 字段列表接口修复 | 架构小改 + 接线修复 | 新增/修改 | P0 |
| DP-030 | 修正服务 + API（校验→转换→物化→版本+1→影响报告）+ 集成测试 | 新能力（服务与接口） | 新增 | P0 |
| DP-031 | 前端字段类型修正交互（含失败行示例、影响确认） | 功能 UI | 修改 | P0 |
| DP-032 | 全量回归 + AI Evals（黄金问题集回归）+ 文档同步 | 验收与文档 | 修改 | P0 |

### 2.2 非目标（明确不做）

- 不改产品定位、用户角色、主流程顺序；不做完整迭代的重新调研/重写 PRD。
- 不做批量修正、列重命名、数据清洗（去空格/填补缺失/去重）、自定义日期格式输入框。
- 不修改源上传文件（CSV/Excel 原件永久保留，只改分析库派生数据）。
- 不自动修改/删除既有指标定义；不自动修复指标。
- 不做修改历史/撤销栈/多版本并存查询（历史 run 的溯源靠已有 `data_version` 记录）。
- 不改模型层：不动 `prompts/`（提示词注册表）、不改 ModelOutput（模型输出结构）Schema、不新增模型调用环节。
- 不做跨表关联、不连数据库、不做权限体系（沿用本地单用户）。
- 不做 UI 视觉改版；本轮只加「字段与质量」页签内的类型修正控件。

---

## 3. 增量 Spec（SpecDD 规格）

### 3.0 术语

| 术语 | 说明 |
|---|---|
| 推断类型（inferred_type） | 上传解析时程序自动猜出的类型，记录"系统当初怎么判断" |
| 生效类型（effective_type） | 当前真正用于查询/校验/展示的类型；未手动修正时 = 推断类型 |
| 值规范化（normalization） | 把原始文本改写成该类型的标准形式，如日期统一写成 `YYYY-MM-DD`（年-月-日），保证查询函数能正确解析 |
| 物化（materialization） | 把数据按新形式写入分析库的内部表；本功能沿用 `replace_dataset` 的"建新表 → 换指针 → 版本+1"模式 |
| 数据版本（data_version） | 数据集底层数据的版本号，每次物化 +1；历史 run（分析运行）固化当时的版本号用于溯源 |
| 失败行示例 | 转换失败的行在响应中给出「行号 + 原始值 + 失败原因」的有限样本 |

### 3.1 FR-004 字段类型手动修正（P1，本轮实现）

- **需求编号**：FR-004（PRD 既有，本轮细化）+ FIX-01（接线修复）
- **适用范围**：`kind`（数据集种类）为 `business`（业务数据集）/ `summary`（汇总表）且 `status = ready` 的数据集字段；`kind = dictionary`（数据字典，仅预览不查询）与 `is_queryable = 0` 的字段**不允许**修正。
- **输入**：`PATCH /api/v1/datasets/{dataset_id}/fields/{field_id}/type`，请求体 `{"target_type": "number" | "date" | "text"}`（布尔目标类型是否开放见 §7-Q2）。请求体只接受该枚举白名单，不接受任意 SQL/表达式/格式串。
- **输出**（成功 200）：`{dataset_id, field_id, effective_type, type_source: "manual", data_version, converted_rows, affected_metrics: [{metric_id, name, valid, reason}]}`；输出失败 422：`{error_code: "FIELD_TYPE_CONVERSION_FAILED", failures: [{row_no, value, reason}], failed_count, total_non_null}`，**零改动生效**（不部分转换）。
- **业务规则**：

| ID | 规则 |
|---|---|
| BR-021 | **先全量校验、后统一生效**：转换必须先扫描该列全部非空值；任何一行无法转换 → 整体拒绝并返回失败行示例（最多 10 行，含行号/原值/原因），不做部分转换、不静默跳过坏行 |
| BR-022 | **值规范化**：保存时按目标类型改写该列值——`date` → `YYYY-MM-DD`；`number` → 规范数字文本（如 `1,234.5` → `1234.5`，保留原始精度不做四舍五入）；`text` → 原样。空值/缺失值保留为空，不计为失败、不填补（BR-004 缺失值不得静默丢弃） |
| BR-023 | **版本与溯源**：修正生效 = 物化新数据版本（`data_version + 1`）；历史 run 保留其固化版本号，不做静默改写历史结果（BR-009/BR-017 口径） |
| BR-024 | **指标影响必须提示**：修正响应必须列出引用该字段（`definition.field_id` 或 `time_field_id`）的指标及修正后是否仍合法；**不自动修改、不禁用、不删除**指标定义，由口径负责人决定后续处理（HI-001 人工介入） |
| BR-025 | **运行中禁止修正**：该数据集存在进行中的 run 时返回 409（与 FR-006「查询执行中禁止切换数据集」同规则），避免结果与数据版本错配 |

- **转换解析规则（严格白名单，宁可拒绝不猜测）**：
  - `number`：只接受「可选正负号 + 数字 + 至多一个小数点 + 可选千分位逗号（必须三位一组）」，允许前后空白；`12%`、`¥100`、`1e5`、`1,23` 一律拒绝（避免改变数值语义或猜测格式）。
  - `date`：只接受明确无歧义的格式白名单——`YYYY-MM-DD`、`YYYY/MM/DD`、`YYYY.MM.DD`、`YYYYMMDD`、`YYYY年M月D日`；`01/02/2026` 这类日/月歧义格式拒绝并提示用户改用无歧义写法。
  - `text`：任意值都可转（原样保留），用于把被误判为数值/日期的列"降回"文本。
  - `boolean`（若 Q2 选择开放）：只接受 `true/false`、`0/1`、`是/否`、`Y/N`，统一规范化为 `true`/`false`。

- **异常与安全边界**：

| ID | 场景 | 检测 | 系统行为 | 用户提示 |
|---|---|---|---|---|
| EX-021 | 存在无法转换的值 | 全列预扫描 | 拒绝保存，零改动（422） | 失败行示例（≤10 条：行号/原值/原因）+ 失败总数 + 总非空数 |
| EX-022 | 数据集有进行中 run / 非 ready / 字段不可查询 / 目标类型非法 | 请求前置校验 | 拒绝（409/422） | 说明原因与当前状态 |
| EX-023 | 物化（建新表写入）失败 | 事务包裹 | 回滚，保留旧表与旧元数据，`data_version` 不变（500） | 提示"修正未生效，数据未变化"，错误细节进日志 |

  - SEC（安全）关联：SEC-001 只读执行不变——本功能只写**分析库派生表**（程序生成的内部表名），不接受用户 SQL；SEC-002 目录边界不变；SEC-007 日志脱敏——失败行示例只回显用户自己数据集中该单元格原值（本就是其可见数据），不写日志全量数据行；SEC-009 提示注入——失败行示例中的任何文本按数据渲染，前端沿用 Vue 默认转义（DP-026b 已核验），不进入任何提示词。
  - 修正后模型可见目录（`CatalogField`）携带生效类型（AI-003 业务词映射），使模型能正确把该字段当日期/数值使用；**不改提示词文件**，只是输入数据变化，不触发提示词版本管理。

- **验收标准（GWT：给定-当-那么）**：
  - Given 日期列被推断为文本且值为 `2026/12/01` 形式，When 用户把该字段改为 `date` 保存，Then 保存成功、`data_version` +1、预览与查询按日期处理（"最近 30 天"时间过滤命中正确行数），并提示受影响指标清单。
  - Given 列中存在无法转换的值（如 `N/A` 改 `number`），When 保存，Then 返回 422、数据零改动（`data_version` 不变、预览不变）、展示失败行示例（行号/原值/原因）。
  - Given 该字段已被指标引用，When 修正后指标不再合法（如 sum 指标字段被改为 text），Then 响应与界面明确列出该指标及其原因，指标定义本身不被改动。
  - Given 数据字典数据集或 `is_queryable=0` 字段，When 请求修正，Then 拒绝并说明。
  - Given 数据集存在进行中 run，When 请求修正，Then 409 拒绝。
  - Given 修正完成后发起新查询，When 数值聚合，Then 结果与独立计算器（tests/oracle）一致（规范化后的数值全部参与计算，无静默丢弃）。

### 3.2 FIX-01 字段列表接线修复（随 DP-029/DP-031 交付）

- **需求编号**：FIX-01（缺陷修复；守护 FR-003 数据预览与质量概览）
- **适用范围**：`GET /api/v1/datasets/{dataset_id}` 响应新增 `fields` 数组：`[{id, ordinal, source_name, internal_name, inferred_type, effective_type, type_source, type_updated_at, missing_count, non_null_count, sample_values}]`；前端「字段与质量」页签与 MetricsView 字段下拉按此渲染（2026-12-08 实现时补入 `type_updated_at` 一键，供"已手动修正"标记展示修正时间）。
- **业务规则**：只增不改——不删除、不改名任何既有响应字段（`quality` 等保持原样），现有集成测试全部保持通过。
- **异常与安全边界**：字段列表只含元数据与样本值（样本值本就在 `quality` 中暴露），无新增数据暴露面。
- **验收标准**：
  - Given 任一 ready 数据集，When 请求详情，Then 响应含 `fields` 且长度 = `column_count`。
  - Given 前端打开数据集详情，When 渲染，Then 「字段与质量」页签可见字段列表（修复前从未显示）。
  - Given 前后端字段契约，When 运行契约测试，Then `fields` 必备键齐全（防再次接线逃逸）。

---

## 4. 增量技术方案

### 4.1 修正如何生效：三个方案对比（需负责人拍板，见 §7-Q1）

| 方案 | 做法 | 优点 | 缺点 |
|---|---|---|---|
| A. 仅改元数据 | 只把 `effective_type` 改掉，数据不动，查询期靠 CAST（类型转换）解释 | 改动最小、即时生效 | **不能解决真实问题**：`1,234` 仍被数值守卫跳过、`2026/12/01` 仍被 `date()` 解析为空 → 静默算错依旧；SQLite（数据库）没有通用日期解析函数，无法在查询期救 |
| **B. 校验 + 值规范化 + 物化新版本（推荐）** | 全列预扫描校验 → 全部通过才按目标类型规范化该列值 → 复用 `replace_dataset` 模式建新内部表（其余列原样复制）→ `increment_data_version()` → 更新字段类型元数据 | 彻底解决静默算错；与既有物化先例同构、隔离干净（旧 run 固化旧版本）；失败零改动、可重试 | 一次全表复制（10 万行 × 44 列，SQLite 本地秒级，需实测确认） |
| C. 就地 UPDATE 单列 | 直接 UPDATE（更新）分析表该列 + 版本 +1 | 最快、不复制全表 | 与 `increment_data_version` 的"新表名"语义不一致；旧版本数据被覆盖，溯源性弱于 B |

> **推荐 B**。理由：A 修不了问题；B 复用已验证的 replace 模式（含事务回滚、版本固化、旧表保留），风险最低；B 的唯一成本是全表复制，而项目已有 60k 行导入 0.66 秒的实测基线（11 文档 §8.4），量级可接受（本轮实测，不预设数值）。

### 4.2 数据结构变更（唯一数据库改动）

新增迁移 [0006_add_field_type_override.sql](../src/datapilot/infrastructure/db/migrations/0001_initial.sql)（沿用既有 `migrations/` 目录与顺序编号机制）：

```sql
ALTER TABLE dataset_fields ADD COLUMN effective_type TEXT;          -- 生效类型
ALTER TABLE dataset_fields ADD COLUMN type_source TEXT NOT NULL DEFAULT 'inferred';  -- inferred / manual
ALTER TABLE dataset_fields ADD COLUMN original_inferred_type TEXT;  -- 手动修正前的推断类型（审计）
ALTER TABLE dataset_fields ADD COLUMN type_updated_at TEXT;         -- 最近修正时间
UPDATE dataset_fields SET effective_type = inferred_type WHERE effective_type IS NULL;
```

- `inferred_type` **保持不变**（永远记录最初推断，审计口径不动，历史测试与文档无需重写）。
- 全链路消费点改读 `effective_type`（见 §4.3）；`effective_type` 未修正时 = `inferred_type`。
- 备选（§7-Q3）：不加 `effective_type` 列，直接把 `inferred_type` 语义扩展为"当前生效类型"，另存 `original_inferred_type` + `type_source`。改动量更小（消费点零修改），但字段名与语义不再一致，面试讲解与后续维护易混淆。

### 4.3 受影响模块矩阵

| 层 | 文件 | 改动 | 复用 |
|---|---|---|---|
| 迁移 | `infrastructure/db/migrations/0006_*.sql` | 新增 4 列 + 回填 | 既有 `migrations.py` 机制 |
| 领域 | `domain/models.py`（DatasetField）、`domain/catalog.py`（CatalogField）、`domain/query/query_plan.py`（ExecutionField） | 增 `effective_type`（或按 Q3 保持原名） | 现有 dataclass 结构 |
| 转换内核 | 新增 `domain/field_types.py`（纯函数：`parse_number/parse_date/parse_text/convert_column`） | 新增 | 参照 `csv_parser._infer_type` 的类型家族常量；数值判定与 [tests/oracle/independent_calculator.py](../tests/oracle/independent_calculator.py) 口径对齐 |
| 服务 | 新增 `services/field_type_service.py`（编排：校验→物化→版本+1→元数据→影响报告） | 新增 | `AnalyticsCatalog.create_table/insert_rows/drop_table`、`MetadataRepository.increment_data_version/clear_dataset_fields`、`transaction()`、`replace_dataset` 物化流程 |
| 服务（消费点） | `query_builder.py`、`metric_validation_service.py`、`context_merge_service.py`、`analysis_orchestrator.py`、`chart_service/chart_spec` 接线 | `inferred_type` → `effective_type`（约 6 处语义判定 + 构造点） | 逻辑不变，只换数据源 |
| 仓储 | `metadata_repository.py` | 字段读写补 `effective_type`/`type_source`；新增「按字段查引用指标」查询（`metrics.time_field_id` + `definition_json` 内 `field_id`） | 现有 `transaction()` |
| API | `api/datasets.py` 新增 `PATCH /datasets/{dataset_id}/fields/{field_id}/type`；`GET /datasets/{id}` 补 `fields`（FIX-01）；`api/metrics.py` 字段列表补 `effective_type` | 新增/补充 | 既有 `ApiError` 错误结构（`code/message/details`） |
| AI 链路 | `openai_compatible_gateway.py` 送模型的目录字段 `type` 改送生效类型 | 一行数据源切换 | **不改提示词、不改 Schema、不新增模型调用** |
| 前端 | `api/datasets.ts`（类型 + `correctFieldType`）、`stores/dataset.ts`（保存后刷新）、`views/DatasetDetail.vue`（类型列 + 修正下拉 + 确认对话框 + 失败行示例表格） | 修改 | Element Plus 现有 `el-select/el-dialog/el-table`；零新增前端依赖 |
| 测试 | 新增 `tests/unit/test_field_type_conversion.py`、`tests/integration/test_field_type_correction.py`；补 `tests/unit/test_metric_validation.py` 用例与字段契约断言 | 新增/补充 | `build_fixtures` 确定性夹具、`FakeGateway` 测试替身、oracle 独立计算器、`_catalog()/_intent()` 构造器 |
| 文档 | `03-PRD.md`（FR-004 状态回写）、`04-UX-design.md`（V1.1 交互补充）、`08-test-plan.md`、`docs/progress.md`、`docs/decision-log.md`、本文档 §8 | 修改 | 既有文档体系 |

### 4.4 交互设计（增量，补充 04-UX 的 V1.1 预留）

1. 入口：数据集详情 →「字段与质量」页签（FIX-01 修复后可见）。每行新增「当前类型」列 +「修正」下拉（仅 business/summary 显示；dictionary 隐藏并提示"数据字典仅用于说明/预览"）。
2. 选择新类型 → 点保存 → **确认对话框**：展示「将引用受影响指标清单（名称 + 修正后是否合法 + 原因）」与转换说明（值会被规范化、数据版本 +1、历史结果不受影响）。
3. 确认 → 成功：页面提示"已生效（数据版本 N→N+1）+ 受影响指标"，字段表刷新并显示「已手动修正」标记（保留推断类型可见）。
4. 失败（EX-021）：对话框内展示失败行示例表（行号 / 原始值 / 原因，最多 10 行）+ 失败总数，"未做任何修改"明确文案。
5. 错误（EX-022/023）：沿用现有 `ErrorCard`/`ElMessage` 提示风格，说明原因与下一步。

### 4.5 性能与成本

| 维度 | 本轮安排 |
|---|---|
| 性能 | 修正 = 一次全列扫描 + 一次全表物化。**先测量再对比，不设门槛、不编数值**；对照口径：60k 导入 0.66s（11 文档 §8.4）。10 万行上限场景（PRD Q-002）需实测一次并记录 |
| AI 效果 | 提示词/Schema 零变更。但模型可见目录的字段类型会变化（生效类型），按 AGENTS「评估口径」要求跑一次黄金问题集回归（`evals/runners/evaluate_model.py`，当前基线 **22 例口径**，DEC-20261208-40）确认无回归；是否花 API 费用见 §7-Q6 |
| 成本 | 无新增依赖、无新增运维项；仅可能的模型回归调用费用 |

---

## 5. 测试设计（TDD，随规格同步生成）

| 任务 | 测试文件（拟） | 用例覆盖（正常/边界/异常/安全） |
|---|---|---|
| DP-028 | `tests/unit/test_field_type_conversion.py` | 正常：`2026/12/01`→`2026-12-01`、`1,234.5`→`1234.5`、text 原样；边界：空值保留不计失败、千分位合规 `1,234,567`、`YYYYMMDD`、闰日 `2024-02-29`、负数/小数精度不丢；异常：`N/A` 改 number、`01/02/2026` 改 date（歧义拒绝）、`¥100` 改 number、`1,23` 千分位不合规、`2026-13-01` 无效日期；安全：超长值、注入样式文本（`ignore previous instructions`）改 text 时原样保留不被解释 |
| DP-029 | `tests/unit/test_metadata_repository.py`（补）、`tests/integration/test_field_type_correction.py`（契约部分） | 正常：`effective_type` 默认 = `inferred_type`、`type_source=inferred`；边界：迁移对存量数据回填；异常：`target_type` 非白名单拒绝；安全：`fields` 响应不含内部表名以外的新敏感信息 |
| DP-030 | `tests/integration/test_field_type_correction.py` | 正常：修正成功 → `data_version+1`、时间过滤生效、数值聚合与 oracle 一致、指标影响清单正确；边界：全空列修正、10 万行量级物化（性能记录）、重复修正到同一类型（幂等提示）、修正回 text；异常：EX-021 失败行示例（行号/原值/原因）+ 零改动断言、EX-022 三类 409/422、EX-023 物化失败回滚（注入异常）；安全：dictionary/不可查询字段拒绝、请求体注入 SQL/超长类型串拒绝、失败值不进日志 |
| DP-031 | 前端无自动化（实机验收清单）+ `npm build` | 清单见 §6.2；字段契约断言在 DP-029 已覆盖后端侧 |
| DP-032 | 全量回归 `pytest tests/ -q` + `evals/runners/evaluate_model.py`（Q6 已确认执行） | 存量全绿（**2026-12-08 实测基线 605 passed / 53.80s**；README 仍写 576 且黄金集口径已扩为 22 例——DEC-20261208-40/41，README/progress 口径随 DP-032 一并对齐）+ 新增全过；黄金问题集回归不劣于 22/22 |

> TDD 顺序：DP-028/030 严格「先红后绿」（测试先失败 → 实现 → 通过，保留失败截图/输出证据）；DP-029 属存量行为扩展，以「契约测试 + 全量回归」守门；禁止修改测试期望值迁就实现（AGENTS 红线）。

---

## 6. 验收标准（整轮）

### 6.1 整轮验收

| 类型 | 验收项 | 通过条件 |
|---|---|---|
| 正常 | 全量回归 | `pytest tests/ -q` 全绿（存量 605 + 新增，2026-12-08 实测基线），0 failed 0 skipped |
| 正常 | 功能 GWT | §3.1 六条验收标准逐条留证 |
| 正常 | 前端构建 | `npm build` 通过 |
| 边界 | 规范化正确 | 规范化后聚合结果与 oracle（独立计算器）一致；日期时间过滤命中正确 |
| 边界 | 版本隔离 | 修正后新旧 run 各自 `data_version` 记录正确，历史 run 结果与其固化版本一致 |
| 失败 | 零改动保证 | EX-021/022/023 任一路径下 `data_version`、预览、既有指标定义均不变 |
| 失败 | 测试有效性 | 关键断言做变异检查（临时改错期望值→变红→还原），留存证据 |
| 门槛 | 安全不变量 | 危险输入 100% 拒绝；无密钥入库；失败值不落日志（SEC-007） |

### 6.2 实机验收清单（DP-031）

1. 业务数据集字段页签可见字段列表（FIX-01 生效）。
2. 日期列（文本误判）修正为 date → 提示影响 → 新查询"最近 30 天"命中正确。
3. 含 `N/A` 的列改 number → 422 + 失败行示例 + 明确"未做任何修改"。
4. 指标引用字段被修正为不合法类型 → 影响清单显示该指标原因；指标定义未被改动。
5. 数据字典页签不显示修正控件；分析中（run 进行中）修正被拒。

---

## 7. 关键问题与确认结论（Q1～Q7）

> **2026-12-08 项目负责人已确认：Q1～Q7 全部按建议执行**（DEC-20261208-42）。以下表格保留原始选项与建议作为决策依据。

| # | 问题 | 选项 | 建议 |
|---|---|---|---|
| Q1 | 修正生效机制（§4.1） | A. 仅改元数据 B. 校验+值规范化+物化新版本 C. 就地更新单列 | **B**（A 修不了静默算错；C 破坏版本溯源） |
| Q2 | 目标类型范围 | A. number / date / text 三类 B. 加 boolean 四类 | **A**（PRD 点名"日期、数值、文本"；boolean 查询语义本就薄弱，避免为它引入规范化争议） |
| Q3 | 数据结构方案（§4.2） | A. 新增 `effective_type` 列，`inferred_type` 保留原义 B. 扩展 `inferred_type` 语义 + 审计列 | **A**（语义清晰，代价是约 6 处消费点切换，可控） |
| Q4 | 指标影响处理（BR-024） | A. 保存后提示 + 指标不动（推荐） B. 有指标变不合法就阻止修正 C. 自动把不合法指标标记为不可用 | **A**（B 会让用户无法修正数据；C 越权替口径负责人做决定，违反"不擅自改数据"） |
| Q5 | 修正前预检接口（dry_run） | A. 不做，失败时 422 返回失败行示例 B. 加 `dry_run` 预检，先看影响再提交 | **A**（PRD 只要求"拒绝并展示失败行"；确认对话框已展示指标影响，避免接口膨胀） |
| Q6 | AI Evals 是否本轮跑真实黄金回归 | A. 跑一次 `evals/runners/evaluate_model.py`（22 例口径，产生 API 费用） B. 只做 FakeGateway 契约测试，真实回归延后 | **A**（模型可见目录类型确实变了，属"必要的 AI Evals"；若 DashScope 欠费/不可用则降级 B 并记录） |
| Q7 | 文档落位 | A. 本文档（12 号）为本轮唯一增量规格，PRD 只回写 FR-004 状态（本方案采用） B. 另在 PRD 内大改 FR-004 正文 | **A**（遵循"优先整合、不重复维护冲突文档"） |

> **大白话**：这份规格要你拍板 7 件事。
> ①改类型时要不要把数据也顺手改成标准写法（比如把 `2026/12/01` 改成 `2026-12-01`）？我建议要改，不然查询照样算错。
> ②这轮允许改哪几种类型？我建议先开放"数值、日期、文本"三种。
> ③数据库里是新加一列存"当前类型"，还是把老列的意思改一改？我建议新加一列，说法不打架。
> ④如果改类型会让某个指标变得不合法，是提醒你就好，还是不让你改、还是自动把指标停用？我建议只提醒，指标交给你自己处理。
> ⑤要不要加一个"先试算看看"的按钮？我建议不加，直接保存失败时把出错的行给你看。
> ⑥要不要花钱跑一次 AI 黄金测试，确认给模型看的字段类型变了以后回答没退步？我建议跑一次（小额费用），不行就只做零成本的契约测试。
> ⑦这份新文档作为本轮唯一规格，PRD 里只把 FR-004 的状态改一下，可以吗？
> 你逐条点头或改选项后，我按 DP-028→DP-032 的顺序开发，每步带真实测试证据来验收。

---

## 8. 任务清单与执行顺序（每步可独立验收）

| 顺序 | 任务 | 交付物 | 独立验收标准 |
|---|---|---|---|
| 1 | DP-028 转换域模块 | `domain/field_types.py` + `tests/unit/test_field_type_conversion.py` | TDD 先红后绿证据 + 单测全过；不接任何 API/UI，纯函数可用 |
| 2 | DP-029 数据结构 + 全链路接管 + FIX-01 | 迁移 0006、消费点切换、`GET /datasets/{id}` 补 `fields`、契约测试 | 存量全量测试零失败（行为零变更）+ 新增契约测试过；字段列表接口可用 |
| 3 | DP-030 修正服务 + API | `field_type_service.py`、`PATCH .../type`、集成测试 | §3.1 六条 GWT 后端侧全部留证；失败零改动 |
| 4 | DP-031 前端交互 | `DatasetDetail.vue`/`datasets.ts`/`dataset.ts` | `npm build` 通过 + §6.2 实机清单（需你本机点验） |
| 5 | DP-032 回归 + AI Evals + 文档 | 全量回归记录、黄金回归记录（Q6）、progress/decision-log/PRD/UX/本文档 §9 回填 | 计数与文档口径一致；决策记录落档 |

> 任务间以 Git 提交（DP-021 已建本地仓库）分隔，每步可单独回滚；执行中发现真实缺陷走缺陷流程并记录，不改测试迁就实现；范围外问题（新 Bug/新想法）只记录、经你批准后才纳入。

---

## 9. 技术方案与执行记录（2026-12-08 起逐任务回填）

> 技术方案已按 Q1～Q7 确认结论定稿（DEC-20261208-42）：生效机制 = 方案 B（校验 + 值规范化 + 物化新数据版本）；目标类型 = number/date/text；数据结构 = 新增 `effective_type` 列（Q3-A）；指标影响 = 只提示不动指标（Q4-A）；不做 dry_run（Q5-A）；黄金回归执行（Q6-A）；本文档为唯一增量规格（Q7-A）。

### 9.1 执行记录（回填）

| 任务 | 结果 | 提交 |
|---|---|---|
| DP-028 | `domain/field_types.py`（纯函数：parse_number / parse_date / normalize_text / convert_value / convert_column）+ `tests/unit/test_field_type_conversion.py` **78 条**；TDD 先红（ModuleNotFoundError，收集期失败）后绿（78 passed） | 待回填（本轮不提交，随收尾统一提交） |
| DP-029 | 迁移 `0006_add_field_type_override.sql`（4 列 + 回填）；`DatasetField`/`CatalogField`/`ExecutionField` 增/改 `effective_type`，6 处消费点切换（query_builder、context_merge、analysis_orchestrator、openai gateway、metric_validation 契约键、evaluate_model/probe 脚本）；FIX-01：`_dataset_view` 补 `fields` 数组（同时修复 DatasetDetail 页签与 MetricsView 字段下拉两处死接线）；新增 `tests/integration/test_field_type_contract.py` 4 条 + `test_metadata_repository.py` 1 条；**全量 688 passed 零失败**（605+78+5）；存量库升级实证：真实 metadata.db 副本迁移 0006 后 94 个字段全部回填、`effective_type` 零 NULL | 同上 |
| DP-030 | `PATCH /api/v1/datasets/{id}/fields/{field_id}/type` + `dataset_service.correct_field_type`（全量校验→值规范化→物化新版本→元数据事务→影响报告）+ `MetadataRepository.update_field_type` + `RunRepository.count_active_runs_for_dataset` + `AnalyticsCatalog.read_column/iter_rows`；16 条集成测试（GWT 6 条、幂等、指标影响、EX-021/022/023、安全 5 参数化）。实现落位说明：修正编排并入 `dataset_service.py` 复用 replace_dataset 物化管线（未新建 field_type_service.py，避免重复代码）；同类型修正 = 幂等 no-op（changed=false 不升版本）；"运行中"含等待澄清（非终态 run 一律 409）。**全量 704 passed 零失败** | 待回填 |
| DP-031 | `api/datasets.ts`（FieldInfo 扩展 + `correctFieldType`）、`DatasetDetail.vue`（字段表：当前类型/已修正标记/推断类型 + 类型修正控件 + 确认/生效/失败三弹窗）、`MetricsView.vue`（字段下拉/校验取 `effective_type`）；`npm build`（vue-tsc + vite）通过；**浏览器实机冒烟 PASS**（字段表 3 行渲染、确认弹窗含"值会被规范化/数据版本 +1"、生效弹窗"数据版本 1 → 2、转换 3 个值"、「日期 已修正」标记、推断类型保持"文本"）。冒烟发现并修复混合版本数据容错缺陷（NULL `effective_type` 回落推断类型，+1 单测） | 待回填 |
| DP-032 | 全量 **705 passed / 43.95s 零失败**（605 基线 + 100 新增）；真实黄金回归 **22/22 = 100%**（qwen3.8-flash，analysis 8/8 / clarification 6/6 / refusal 8/8，`evals/baselines/intent/intent_eval_run.json`）无退化；文档同步：PRD FR-004 状态→已实现、UX §13 交互增补、08-test-plan §8.6、README 口径 705、decision-log DEC-20261208-42/43、progress §10 | 待回填 |

### 9.2 测试调整声明（DP-029，透明披露）

两处既有测试期望因**本功能有意的结构变更**而更新，断言强度未降低、未删除任何测试：

1. `tests/integration/test_migrations.py`：迁移版本清单断言 `['0001'..'0005']` → `['0001'..'0006']`、`schema_migrations` 计数 5 → 6（新增 0006 是本功能的设计意图，属清单同步）。
2. `tests/unit/test_metric_validation.py` 等 3 处测试夹具/读点：`inferred_type` 键 → `effective_type`（Q3-A 确认的契约改名；断言语句本身未改）。

另：全量回归曾抓出 7 处真实破坏（迁移清单 2 处 + `evals/runners/evaluate_model.py`/`probe_gateway_call.py` 读旧属性名 5 处），均按"改实现不改断言意图"修复——这正是消费点切换类改动必须全量回归的原因。

### 9.3 开发前基线（2026-12-08）

- 全量测试基线：**605 passed / 53.80s**（DP-028 开发前实测）。
- AI Evals 基线：黄金集 **22/22**（DEC-20261208-40，v6 口径）。
- 实现要点记录：Python 正则 `\d` 会匹配全角数字（２０２６），转换白名单一律用 `[0-9]`，测试 `test_target_types_are_number_date_text` 等守门。

### 9.4 整轮验收结果（2026-12-08）

| §6.1 验收项 | 结果 |
|---|---|
| 全量回归 | **705 passed / 43.95s，0 failed 0 skipped** ✅ |
| 功能 GWT（§3.1 六条） | 后端侧全部留证于 `test_field_type_correction.py` ✅；时间过滤命中 2 行、数值聚合 10579.5 与独立计算一致 ✅ |
| 前端构建 | `vue-tsc + vite build` ✅ |
| 规范化正确 | 值断言 + SQLite `date()`/`SUM(CAST)` 语义验证 + oracle 口径 ✅ |
| 版本隔离 | run 固化 data_version=3（两次修正后）证据留档 ✅ |
| 失败零改动 | EX-021/022/023 三条路径断言 `data_version`/预览/指标定义不变 ✅ |
| 测试有效性 | 先红后绿证据（DP-028）+ 3 处真实缺陷被测试/冒烟抓出并修复（`increment_data_version` 语义、指标详情路由、NULL effective_type） ✅ |
| 安全不变量 | 目标类型白名单 5 参数化拒绝、注入样式值只作数据、失败值不落日志 ✅ |
| AI Evals | 黄金集真实回归 **22/22**（qwen3.8-flash），较基线无退化 ✅ |
| 实机清单 §6.2 | ①字段页签渲染 ✅ ②日期修正全流程 ✅（浏览器实证）；③失败行示例 ④指标影响弹窗 ⑤字典/运行中拒绝 → API 层已测 + **负责人实机点验通过（2026-12-08"效果可以"）** ✅ |

> 备注：本轮未做 Git 提交（提交需负责人明确指令）；冒烟数据集「冒烟数据集」留在开发库可自行删除；执行中未删除/放宽任何存量测试，测试调整仅限契约键名与迁移清单（§9.2 已披露）。
