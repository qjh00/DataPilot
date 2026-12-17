# 13 本轮增量 PRD / Spec（V0.4 预置指标模板 FR-013）

- 文档状态：**已确认**（2026-12-08 负责人确认 Q1～Q7 全部按建议执行，DEC-20261208-44）
- 编写日期：2026-12-08
- 版本目标：V0.4「预置指标模板」——落实 PRD FR-013（原规划 V1.1 / P1，Q-018 已确认 5 类模板）
- 输入依据：[03-PRD.md](../docs/03-PRD.md)（FR-010~013、BR-011/014/020、EX-005/013/017/018、Q-018、§0.4 编号体系）、[12-increment-prd-v0.3-field-type.md](./12-increment-prd-v0.3-field-type.md)（增量规格模板、工程基线、DP 编号已用至 DP-032）、`08_数据字典及业务计算规则_扩充版.csv`（演示数据 44 字段口径）、2026-12-08 代码调研（结论见 §1.3）
- 编号规则：沿用 PRD §0.4 前缀体系；本轮任务沿用 DP 编号（DP-033～DP-037）；新增业务规则 BR-026～BR-030、异常场景 EX-024～EX-028。每个任务给出 SpecDD（规格驱动开发：先写可评审规格再写代码）必备字段与 TDD（测试驱动开发：先写会失败的测试再写实现）测试设计。
- 本文档为**增量 PRD**：只描述本轮变更；未涉及的既有需求（FR/NFR/BR/SEC/EV/EX 全量）保持有效。

---

## 1. 与核心产品价值、现有流程的关系

### 1.1 功能定位判断

| 维度 | 判断 |
|---|---|
| 与核心价值的关系 | DataPilot 核心价值是「可信经营分析」：口径由人定义、数字可追溯（BR-011）、不误导。现有流程里指标要**逐个手建**（FR-011），用户不做配置就提问时走 BR-020「涉及未定义业务指标必须澄清或先配置」→ 反复澄清"销售额用哪个字段"（[project-introduction.md](../docs/project-introduction.md) L154 真实示例）。预置模板把**最常用的 5 类电商指标做成带口径说明的半成品**，用户确认字段映射即得标准口径指标——这是"口径由人定义"的**加速器**，不是替代：公式与映射仍由人确认，系统不自动定口径 |
| 与现有流程的关系 | 处在主流程第 4 步「用户选择数据集，查看或配置指标定义」（PRD §4.1）内部：查看指标 → **从模板创建（新）**/手动新建（既有）→ 指标可用于自然语言提问。不改流程顺序 |
| 是否改变产品定位/用户角色 | 否。使用者仍是分析师/业务负责人做口径配置（PRD §3.1），不新增用户、不新增场景 |
| 是否跨模块架构调整 | **需要一处受控的小扩展**（见下）：5 类模板中客单价/转化率/退货率是**比值指标**（分子/分母两个聚合相除），现有指标 schema（[metric_definition.py](../src/datapilot/domain/metrics/metric_definition.py) `MetricDefinitionV1` 只支持「单字段+单聚合」）表达不了。这正是 progress 里记的"多字段运算公式（A/B）→ V1.1"工程项；FR-013（同为 V1.1）交付 5 类模板**必须**带上这个最小扩展，两者配套。扩展限于「两个聚合相除」一种形态，不引入条件聚合、不引入 SQL 片段、不改安全模型 |
| 流程结论 | **按增量流程执行（本文件即增量 PRD/Spec）**，不切换完整迭代；但因涉及指标 schema 与查询编译语义扩展，§7 的 Q1～Q7 需负责人拍板后才开发 |

### 1.2 为什么值得做（真实问题，非臆造）

| 问题 | 现状行为（2026-12-08 代码核实） | 后果 |
|---|---|---|
| 业务指标未配置 → 澄清/拒答 | BR-020 + 提示词判定要点：涉及目录中不存在的业务指标返回 clarification（"销售额用哪个字段？"） | 首次使用体验断裂，每个数据集都要手建一遍同样的指标 |
| 手建指标口径全靠自觉 | FR-011 表单只有名称/字段/聚合/时间字段，无口径引导 | "销售额"到底是总价、实付还是净销售额，全凭用户随手选——恰是 01 用户调研里"口径乱"痛点 |
| 比值指标表达不了 | 提示词 v6 明文：「退货率……不是目录字段」→ 永远 clarification（[parse_intent.v6.md](../prompts/intent/parse_intent.v6.md#L152)） | 退货率/客单价这类高频经营问题无法进入查询链路 |

> 模板 = 「预置公式 + 字段角色 + 口径说明」，用户只做**字段映射确认**（哪个字段是"销售额"），生成的指标带完整口径文本，服务 SC-03「指标口径确认」与"根治口径澄清"。

### 1.3 现状调研结论（2026-12-08，实证）

1. **指标链路已具备 metric measure**：模型输出 `{"kind":"metric","metric_id":...}`（[analysis_intent.py](../src/datapilot/domain/schemas/analysis_intent.py#L34-L38)）→ [query_builder.py](../src/datapilot/services/query_builder.py#L159-L175) 查 `catalog.metrics` 展开成聚合 SQL；模型目录已送 `metrics: [{metric_id, name}]`（[openai_compatible_gateway.py](../src/datapilot/infrastructure/model/openai_compatible_gateway.py#L295-L298)）；澄清选项 `opt_m` 映射 metric（[context_merge_service.py](../src/datapilot/services/context_merge_service.py#L168-L176)）。**AI 链路无需改提示词/Schema 即可消费模板生成的指标**（风险见 §4.6）。
2. **指标 CRUD 全链路齐备**：`api/metrics.py`（CRUD + `validate_for_save`）、`metric_validation_service.py`（名称唯一/字段存在/聚合-类型匹配/时间字段，契约键 `effective_type`）、`metadata_repository.py`（metrics 表，`definition_json` + 冗余列 `field_id`/`aggregation`，`_row_to_metric` 从 JSON 解析）。模板生成指标**直接复用**这条创建+校验链路。
3. **schema 限制**：`MetricDefinitionV1 = {version, field_id, aggregation}` 严格模式（extra=forbid）；`MetricDefinition` dataclass 便捷字段只有 `field_id`/`aggregation`。比值指标需要 v2 定义 + 判别加载。
4. **演示数据 44 字段可支撑模板映射**（数据字典实证）：金额类 `实付金额(元)/总价(元)/商品净销售额(元)`、订单标识 `订单编号`、退货 `退货数量/数量`、时间 `交易日期`；**无访客/流量字段** → 转化率（访客口径）在演示数据上不可计算（处理方式见 §7-Q2）。
5. **评估链路**：黄金集 22 例（`tests/golden/model_cases.json`）评分器按 `measure_kind/field_id/aggregation` 断言（[evaluate_model.py](../evals/runners/evaluate_model.py#L100-L108)），**尚无 metric measure 断言键**（`a.measure.field_id` 对 MetricMeasure 不存在，靠 expected 为 None 跳过）——本轮需小扩展 `metric_id` 断言（见 DP-037）。
6. **测试基线**：**705 passed 零失败**（2026-12-08 实测，README 口径一致）；黄金 22/22。

---

## 2. 功能范围与非目标

### 2.1 本轮范围

| 任务编号 | 事项 | 类型 | 性质 | 优先级 |
|---|---|---|---|---|
| DP-033 | 指标模板注册表 + 字段角色映射域模块（纯函数）+ `MetricDefinitionV2`（比值）schema + 单元测试 | 领域内核 | 新增 | P0 |
| DP-034 | v2 指标校验扩展 + 查询编译比值（除零→NULL）+ 口径公式文本 + 单元/对照测试 | 校验与查询层 | 扩展 | P0 |
| DP-035 | 模板应用服务 + API（`GET /metric-templates`、`POST .../metrics/from-template`）+ 集成测试 | 服务与接口 | 新增 | P0 |
| DP-036 | 前端「从模板创建」交互 + 指标公式展示（含缺失字段/重名提示） | 功能 UI | 修改 | P0 |
| DP-037 | AI Evals（黄金集 metric 用例 + 评分器 `metric_id` 断言 + 真实回归）+ 全量回归 + 文档同步 | 验收与文档 | 修改 | P0 |

### 2.2 非目标（明确不做）

- 不改产品定位、用户角色、主流程顺序；不做完整迭代的重新调研/重写 PRD。
- 不做模板编辑器、用户自定义模板持久化、模板管理页面；模板本身只读（随代码版本管理）。
- 不做条件聚合（CASE WHEN，如"支付转化率=有实付订单数/总订单数"）、不做加减混合公式（A-B）、不做窗口函数；比值指标**只支持「单聚合分子 ÷ 单聚合分母」**（可选 ×100%）。
- 不做一键批量应用全部模板（每个模板逐一确认映射、逐一创建）。
- 不自动应用模板：不点确认绝不创建指标（BR-027）。
- 不做 FR-014 指标版本与审计；不改既有指标的增删改逻辑。
- **不改提示词文件**（`prompts/` 零变更）；若黄金回归证明 v6 规则四的"退货率"示例造成退化，另行走提示词版本流程（§4.6、§7-Q6）。
- 不改安全模型：分析仍全只读（SEC-001）、目录边界不变（SEC-002）、本地单用户。

---

## 3. 增量 Spec（SpecDD 规格）

### 3.0 术语

| 术语 | 说明 |
|---|---|
| 指标模板（metric template） | 预置的「指标公式骨架 + 字段角色 + 口径说明」，如「销售额 = SUM(金额字段)」；不是指标，应用后才生成指标 |
| 字段角色（field role） | 公式中的占位槽位，如「金额字段」「订单标识字段」，带类型要求与推荐关键词；用户把角色映射到数据集真实字段 |
| 字段映射（field mapping） | 用户确认的「角色 → 数据集字段」对应关系，是"口径由人定义"的落点 |
| 派生指标 v2（ratio definition） | 新增的比值型指标定义：`分子(字段+聚合) ÷ 分母(字段+聚合)`，可选 ×100；只支持这一种多段形态 |
| 推荐关键词（suggest keywords） | 角色配置里的字段名线索（如金额角色含"实付金额"），仅用于 UI 预选推荐，**不自动生效**，用户必须确认 |
| 口径说明（formula text） | 展示给人看的完整公式文本，如 `SUM(实付金额(元)) ÷ COUNT_DISTINCT(订单编号) × 100%`，写入指标 description 并在口径面板展示 |

### 3.1 FR-013 预置电商指标模板（P1，本轮实现）

- **需求编号**：FR-013（PRD 既有，本轮细化）+ 派生指标 v2（FR-014 前的最小前置能力）
- **适用范围**：`kind` 为 `business`/`summary` 且 `status = ready` 的数据集（dictionary 数据字典与非 ready 数据集拒绝，同 FR-011 既有规则）。
- **输入**：
  - `GET /api/v1/metric-templates` → 模板目录（静态，5 条）：`[{template_id, name, description, kind: "simple"|"ratio", scale, roles: [{role_id, label, expected_type, required, suggest_keywords, default_aggregation}]}]`。
  - `POST /api/v1/datasets/{dataset_id}/metrics/from-template`，请求体 `{template_id, field_mapping: {role_id: field_id}, time_field_id?: field_id, name?: str}`（name 缺省 = 模板名）。
- **输出**（成功 201）：既有 `MetricResponse`（生成的普通指标）+ `formula_text`（口径公式）；失败 422：`{detail}` 说明缺失角色/类型不匹配/名称冲突，**零改动**（不创建任何指标）。
- **5 类模板定义（公式以演示数据字典口径为例写推荐映射，实际以用户映射为准）**：

| template_id | 名称 | 形态 | 公式 | 字段角色（expected_type；推荐关键词） | 口径说明要点 |
|---|---|---|---|---|---|
| T-01 | 销售额 | simple | `SUM(金额字段)` | 金额字段（number；实付金额/销售额/金额） | 默认推荐「实付金额(元)」=买家实付货款；选「商品净销售额(元)」=扣除退款；选「总价(元)」=折扣前——三者口径不同，由人选择 |
| T-02 | 订单数 | simple | `COUNT_DISTINCT(订单标识字段)` | 订单标识字段（text；订单编号/订单号） | 去重订单笔数 |
| T-03 | 客单价 | ratio | `SUM(金额字段) ÷ COUNT_DISTINCT(订单标识字段)` | 金额字段 + 订单标识字段（同上） | 每笔订单平均实付货款；分母为 0 → 空值 |
| T-04 | 转化率 | ratio ×100 | `COUNT_DISTINCT(分子标识字段) ÷ COUNT_DISTINCT(分母标识字段) × 100%` | 分子标识字段（text）+ 分母标识字段（text） | 通用转化口径（如支付订单/访客）；**演示数据无访客/流量字段 → 按 FR-013 验收 2 显示"缺失字段"**，处理选项见 §7-Q2 |
| T-05 | 退货率 | ratio ×100 | `SUM(退货字段) ÷ SUM(销量字段) × 100%` | 退货字段（number；退货数量）+ 销量字段（number；数量/销量） | 默认件数口径：退货件数÷销售件数（备选口径见 §7-Q3） |

  - 所有模板另含可选角色「时间字段」（date；交易日期/日期/时间），映射到指标 `time_field_id`，不影响公式。

- **业务规则**：

| ID | 规则 |
|---|---|
| BR-026 | 模板生成的指标就是**普通指标**（可查看/编辑/删除，与手建指标无异），不引入第二套指标体系；来源记入 description（"来自模板 T-0x"），不做额外数据表 |
| BR-027 | **字段映射必须人工确认**：系统只按推荐关键词给 UI 预选建议，绝不自动替换或自动创建；未确认不落库（FR-013 验收 2 同源） |
| BR-028 | 派生指标 v2 只支持「单聚合分子 ÷ 单聚合分母（可选 ×100）」；分子/分母聚合白名单 `sum/avg/count/count_distinct`（min/max 比值无业务意义，排除）；**分母聚合结果为 0 → 指标值 NULL（空），不得写 0**（避免"0% 退货率"式误导，BR-011 精神） |
| BR-029 | 模板生成的指标必须过既有 `MetricValidationService`（名称唯一/字段存在/聚合-类型匹配：sum、avg 要求数值字段/时间字段合法），校验失败即拒绝，不放宽任何既有规则 |
| BR-030 | 口径必须可展示：生成的指标带完整 `formula_text`（含映射后的中文字段名与聚合），在指标列表/口径面板可见（FR-010、SC-03） |

- **异常与安全边界**：

| ID | 场景 | 检测 | 系统行为 | 用户提示 |
|---|---|---|---|---|
| EX-024 | 必需角色缺失映射 / 映射字段类型不符（如金额角色映射到文本字段） | 服务端映射校验 | 拒绝（422），零创建 | 列出缺失/不匹配的角色与要求类型，不自动替换 |
| EX-025 | 指标名与既有指标重名 | 复用既有名称校验 | 拒绝（422），不覆盖 | 提示改名后重试（同 EX-018 语义） |
| EX-026 | 比值分母为 0（如某分组无订单） | 查询编译 `NULLIF`（除零保护） | 该组结果 NULL | 前端显示"—"，不显示 0 |
| EX-027 | 数据字典 / 非 ready 数据集应用模板 | 请求前置校验 | 拒绝（400/422） | 说明原因与当前状态 |
| EX-028 | 未知 `template_id` / mapping 含未知角色或不存在的字段 | 请求校验 | 拒绝（422） | 指出非法键值 |

  - SEC（安全）关联：SEC-001 只读不变——模板应用只写元数据 `metrics` 表（与既有建指标相同），查询编译仍走白名单聚合函数，**无 SQL 拼接面**；`field_mapping` 的键值均按目录校验（字段存在性），用户输入不进任何 SQL/提示词；模板文案为代码常量，不含用户输入（SEC-009 无新增面）。指标名/口径文本进入模型目录的部分仍只含 `metric_id/name`（与现状一致）。
  - AI 边界：模板与映射是确定性程序（AI-000 分工原则）；模型只在查询期按目录选择 `metric_id`，不参与模板应用。

- **验收标准（GWT）**：
  - Given ready 业务数据集，When 选择「销售额」模板、把金额角色映射到 `实付金额(元)` 并确认，Then 生成指标（名称"销售额"）且展示公式 `SUM(实付金额(元))`，随后问"总销售额是多少"按该指标口径出数。
  - Given 数据集缺少访客/流量类字段，When 使用「转化率」模板，Then 提示缺失字段（含所需角色说明），不自动替换、不创建指标。
  - Given 模板默认名与既有指标"销售额"重名，When 应用模板，Then 422 拒绝并提示改名，既有指标不变。
  - Given 已应用「退货率」模板（件数口径），When 问"退货率最高的品类"，Then 按 `SUM(退货数量)÷SUM(数量)×100%` 分组计算；某分组分母为 0 时该组为 NULL（显示"—"），不显示 0%。
  - Given 任一模板生成的指标，When 查看指标列表/口径面板，Then 可见完整公式与"来自模板"来源说明；When 手动编辑该指标，Then 走既有编辑链路（FR-011）不被特殊化。
  - Given 模板应用请求映射了不存在的字段或未知角色，When 提交，Then 422 拒绝且零创建。

---

## 4. 增量技术方案

### 4.1 比值指标怎么落地：三个方案对比（需负责人拍板，见 §7-Q1）

| 方案 | 做法 | 优点 | 缺点 |
|---|---|---|---|
| A. 窄口径：只交付 2 个可直接表达的模板 | 只做销售额（SUM）、订单数（COUNT_DISTINCT）；客单价/转化率/退货率标注"暂不支持" | 改动最小、零 schema 变更 | **FR-013 只交付一半**：Q-018 点名 5 类，PRD 验收"用户可基于模板创建指标"落空 3 个 |
| **B. 最小派生指标 v2 + 5 模板全交付（推荐）** | 新增比值型定义（分子/分母各一个「字段+聚合」，可选 ×100），查询编译 `agg_a / NULLIF(agg_b, 0)`；5 模板全部可生成 | FR-013 完整交付；与 progress 既定"多字段公式 A/B → V1.1"配套；模型链路零改动（仍只认 metric_id） | 指标 schema 出 v2 判别联合、查询编译加一个分支（受控、可测） |
| C. 代理口径冒充 | 客单价→AVG(实付金额)、退货率→SUM(退货数量) 之类"近似指标" | 无需 schema 变更 | **口径错误且静默**——违反"口径由人定义/不误导"核心价值，等于把 V0.3 刚堵住的"静默算错"换个姿势重开。**否决** |

> **推荐 B**。理由：A 不满足已确认需求；C 违反产品底线；B 是 FR-013 的最小完整实现，扩展形态收窄到"两个聚合相除"一种，不动提示词、不动安全模型、不碰数据。

### 4.2 数据结构变更：无数据库迁移

- 指标存储沿用 `metrics.definition_json`（JSON 文本列），新增 v2 形态（判别键 `version`）：

```json
{ "version": "v2", "kind": "ratio", "scale": 100,
  "numerator":   { "field_id": "f_x", "aggregation": "sum" },
  "denominator": { "field_id": "f_y", "aggregation": "count_distinct" } }
```

- `MetricDefinitionV1` **保持不变**（存量指标、存量测试零迁移）；新增 `MetricDefinitionV2`（严格模式，聚合白名单 `sum/avg/count/count_distinct`，`scale ∈ {1, 100}`）与加载判别（按 `version` 分发）。
- `MetricDefinition` 领域对象扩展为 v1/v2 判别（v1 便捷字段 `field_id/aggregation` 保留；v2 提供 `numerator/denominator`）；`metrics` 表冗余列 `field_id/aggregation` 对 v2 存**分子段**（保持列约束兼容，权威来源仍是 `definition_json`，`_row_to_metric` 已按 JSON 解析——实现时核对列约束后定稿，若列有 NOT NULL 则存分子段，否则存 NULL）。
- 备选（§7-Q4 附带）：模板注册表放 YAML 文件而非代码常量——见 Q4。

### 4.3 受影响模块矩阵

| 层 | 文件 | 改动 | 复用 |
|---|---|---|---|
| 领域 | 新增 `domain/metrics/metric_templates.py`（5 模板注册表 + 角色映射纯函数 `resolve_mapping`）；`domain/metrics/metric_definition.py` 增 `MetricDefinitionV2` + 判别加载 + `formula_text` 生成 | 新增/扩展 | 严格模式 Pydantic、现有 dataclass 结构 |
| 校验 | `services/metric_validation_service.py` 增 v2 分支（分子/分母分别做「字段存在 + 聚合-类型匹配」，复用既有 `_validate_field_exists/_validate_aggregation_type`） | 扩展 | 既有校验函数逐条复用 |
| 查询 | `services/query_builder.py` `_select_columns`：metric 展开处按定义版本分支，v2 编译 `agg_a / NULLIF(agg_b, 0)`，alias `ratio_{metric_id}`，输出列 `data_type="real"`；分组语义天然正确（每组各自聚合再相除） | 扩展 | `aggregate_expression`、OutputColumn 管线 |
| 服务 | 新增 `services/metric_template_service.py`（映射校验→生成定义→复用 `validate_for_save`→`create_metric` 事务） | 新增 | `transaction()`、既有创建链路 |
| API | `api/metrics.py`：新增 `GET /metric-templates`（静态目录）与 `POST /datasets/{id}/metrics/from-template`；`MetricResponse.definition` 改 v1/v2 判别联合（v1 形态不变，**只增不改**） | 扩展 | 既有错误结构（422/404/400） |
| 语义/上下文 | `semantic_service`/`context_merge_service`/`catalog_validation` | **不改**（都按 metric_id 工作） | — |
| AI 链路 | `openai_compatible_gateway` 目录 metrics 形态不变（`metric_id/name`）；**不改提示词/Schema**；`evals/runners/evaluate_model.py` 补 `metric_id` 断言键（评分器小扩展） | 评估脚本小扩展 | 既有目录 payload |
| 前端 | `api/metrics.ts`（模板目录/应用接口/definition 联合类型）、`views/MetricsView.vue`（「从模板创建」按钮 + 模板选择对话框 + 角色映射下拉（推荐预选）+ 公式预览 + 缺失字段/重名提示 + 指标列表公式列） | 修改 | Element Plus 现有 `el-select/el-dialog/el-table`；零新增依赖 |
| 测试 | 新增 `tests/unit/test_metric_templates.py`、`tests/unit/test_metric_definition_v2.py`、`tests/unit/test_query_builder_ratio.py`、`tests/integration/test_metric_from_template.py`；黄金集新增 metric 用例 | 新增 | `build_fixtures`、`FakeGateway`、oracle 独立计算器（比值对照） |
| 文档 | `03-PRD.md`（FR-013 状态回写）、`04-UX-design.md`（模板交互补充）、`08-test-plan.md`、`progress.md`、`decision-log.md`、本文档 §9 | 修改 | 既有文档体系 |

### 4.4 交互设计（增量，MetricsView 内）

1. 入口：指标管理页 →「从模板创建」按钮（业务/汇总数据集才可用；数据字典禁用并提示）。
2. 模板选择对话框：5 张模板卡（名称、公式骨架、口径说明），不适用的模板（角色在当前数据集无候选字段）置灰并标"缺失字段"。
3. 映射确认对话框：每个角色一个字段下拉（按推荐关键词预选**建议**项并标注"推荐"，用户可改）+ 可选时间字段 + 指标名（默认模板名，重名即时提示）+ **公式预览**（映射后的真实字段名）。
4. 确认 → 创建成功：提示"已创建指标（来自模板 T-0x）"，指标列表刷新并展示公式列；失败：对话框内展示缺失/不匹配项或重名提示，零创建。
5. 生成的指标查看/编辑/删除走既有 FR-010/011 交互，口径面板展示 `formula_text`。

### 4.5 性能与成本

| 维度 | 本轮安排 |
|---|---|
| 性能 | 模板应用 = 一次元数据写入（毫秒级）；比值查询 = 两次聚合相除，SQL 复杂度与单聚合同量级（无 JOIN/子查询新增）。**实测记录，不设门槛、不编数值** |
| AI 效果 | 提示词/Schema 零变更，但**模型目录从"无指标"变为"含 5 个命名指标"**，且 v6 规则四示例点名"退货率"→ 按评估口径跑黄金回归（22 例 + 新增 metric 用例）确认无退化（§4.6 风险） |
| 成本 | 无新增依赖、无新增运维项；仅黄金回归的模型 API 费用（§7-Q7） |

### 4.6 AI 链路风险与对策（重要）

- **风险**：提示词 v6 规则四（[parse_intent.v6.md](../prompts/intent/parse_intent.v6.md#L152)）以「退货率」为"目录外衍生概念→clarification"的示例。当退货率成为目录内指标后，规则前提（"目录中不存在"）虽不成立，但示例措辞可能锚定模型继续澄清。
- **对策**：①本轮**不动提示词**（遵守提示词管理规范，避免为猜测改词）；②黄金集新增正反两面用例（"退货率最高的品类"期望 `kind=metric`；数据集**未**配置退货率时的同问题期望 clarification）实测模型行为；③若实测退化，另行立项提示词 v7（走 registry 版本流程 + 黄金回归），不在本轮夹带。
- 同理，"总销售额是多少"期望走 `kind=metric`（而非 `kind=field` 选字段）也用黄金用例钉住，行为以实测为准。

---

## 5. 测试设计（TDD，随规格同步生成）

| 任务 | 测试文件（拟） | 用例覆盖（正常/边界/异常/安全） |
|---|---|---|
| DP-033 | `tests/unit/test_metric_templates.py`、`tests/unit/test_metric_definition_v2.py` | 正常：5 模板注册表结构齐全（id/角色/公式）、关键词推荐命中"实付金额(元)"、v2 定义序列化-反序列化往返、`formula_text` 生成含中文字段名；边界：scale 仅 1/100、聚合白名单排除 min/max、角色映射缺一不可、未知 role_id 拒绝；异常：v2 严格模式拒绝未知键/空 field_id、v1 定义零行为变化（回归钉住）；安全：模板文案为常量不含用户输入（断言注册表可序列化且无外部读取） |
| DP-034 | `tests/unit/test_metric_validation.py`（补）、`tests/unit/test_query_builder_ratio.py` | 正常：v2 校验通过、比值 SQL 生成（分子/分母聚合表达式 + `NULLIF`）、输出列 `data_type=real`、分组查询每组独立相除；边界：分母为 0 → NULL（含全 0 分母组）、scale=100 乘法位置、count_distinct 分母；异常：sum 映射文本字段拒绝、分子分母同字段允许（口径合法）、min/max 分段拒绝；安全：field_id 注入样式字符串被目录校验拒绝；对照：比值结果与 oracle（独立计算器先聚合后相除）一致 |
| DP-035 | `tests/integration/test_metric_from_template.py` | 正常：5 模板逐一应用成功（201 + formula_text + 可被查询使用）、可选时间字段映射、自定义名称；边界：模板应用后走 `kind=metric` 查询结果与 oracle 一致、编辑/删除该指标走既有链路；异常：EX-024（缺角色/类型不符）、EX-025 重名、EX-027 dictionary/非 ready、EX-028 未知键，全部零创建断言；安全：请求体注入样式 field_id/template_id 拒绝、指标名超长拒绝 |
| DP-036 | 前端无自动化（实机验收清单）+ `npm build` | 清单见 §6.2 |
| DP-037 | 黄金集 `tests/golden/model_cases.json` 新增用例 + `evals/runners/evaluate_model.py`（`metric_id` 断言）+ 全量 `pytest tests/ -q` | metric measure 用例（销售额/退货率正例、未配置指标时 clarification 反例）；存量 22 例不劣化；评分器 `metric_id` 断言 + 现有断言零改动；全量存量全绿（基线 **705 passed**，README 口径同步） |

> TDD 顺序：DP-033/034/035 严格「先红后绿」（测试先失败 → 实现 → 通过，保留证据）；评分器扩展先补断言再跑用例；禁止修改测试期望值迁就实现（AGENTS 红线）。黄金新用例的期望值**先按规格定死**再跑模型（沿用 DEC-20261208-40 口径）。

---

## 6. 验收标准（整轮）

### 6.1 整轮验收

| 类型 | 验收项 | 通过条件 |
|---|---|---|
| 正常 | 全量回归 | `pytest tests/ -q` 全绿（存量 705 + 新增），0 failed 0 skipped |
| 正常 | 功能 GWT | §3.1 六条验收标准逐条留证 |
| 正常 | 前端构建 | `npm build` 通过 |
| 边界 | 比值正确 | 比值指标（整体与分组）与 oracle 一致；分母 0 → NULL 不显示 0 |
| 边界 | v1 零回归 | 既有 v1 指标定义/查询/校验行为逐项不变（回归测试钉住） |
| 失败 | 零创建保证 | EX-024/025/027/028 任一路径下指标表无新增记录 |
| 失败 | 测试有效性 | 关键断言做变异检查（临时改错期望值→变红→还原），留存证据 |
| 门槛 | 安全不变量 | 注入样式输入 100% 拒绝；无 SQL 拼接面；模板文案无用户输入进提示词 |
| AI Evals | 黄金回归 | 不劣于基线 22/22 + 新增 metric 用例通过（Q7 确认是否跑真实回归） |

### 6.2 实机验收清单（DP-036）

1. 「从模板创建」→ 选「销售额」→ 金额角色推荐预选「实付金额(元)」且可改 → 公式预览正确 → 创建成功并在列表显示公式。
2. 「转化率」模板在演示数据集上置灰/提示缺失字段（访客类），不给错误创建入口。
3. 重名"销售额"再应用 → 即时/提交时提示改名，既有指标不动。
4. 退货率指标查询"退货率最高的品类"出数且某分组分母 0 显示"—"。
5. 生成的指标可正常编辑/删除；数据字典数据集不显示模板入口。

---

## 7. 关键问题与确认结论（Q1～Q7）

> **2026-12-08 项目负责人已确认：Q1～Q7 全部按建议执行**（DEC-20261208-44）。以下表格保留原始选项与建议作为决策依据。

| # | 问题 | 选项 | 建议 |
|---|---|---|---|
| Q1 | 5 类模板中客单价/转化率/退货率是比值指标，现 schema 表达不了（§4.1） | A. 窄口径只交付 2 个模板 B. 最小派生指标 v2（两聚合相除）+ 5 模板全交付 C. 代理口径冒充 | **B**（A 只交付一半；C 口径错误违反可信底线） |
| Q2 | 转化率口径（演示数据无访客/流量字段） | A. 保留模板 + 通用「分子/分母标识」角色，演示数据上显示"缺失字段"（符合 FR-013 验收 2） B. 改成"支付转化率"（需条件聚合，扩范围） C. 用「退款率(金额)」替换转化率（改 Q-018 确认口径） | **A**（不撒谎、不扩范围；演示时可说明"真实业务接上访客数据即可用"） |
| Q3 | 退货率口径 | A. 件数口径 `SUM(退货数量)÷SUM(数量)×100%`（可直接计算） B. 订单数口径（需条件聚合，超范围） C. 金额口径 `SUM(商品退款金额)÷SUM(实付金额)×100%`（也可直接计算） | **A**（与数据字典"退货件数"定义最贴；生成后指标可手动改口径/换字段） |
| Q4 | 模板注册表存放方式 | A. 代码常量（`domain/metrics/metric_templates.py`，随 Git 版本管理） B. YAML 配置文件（改词不改码，但需解析+校验+防篡改测试） | **A**（本地单用户、模板是产品语义不是用户配置；少一层解析少一类缺陷） |
| Q5 | 生成指标与模板的关系 | A. 生成后即普通指标（可编辑/删除），模板只读、无模板编辑器（BR-026） B. 需要模板管理界面/用户自定义模板 | **A**（符合 MVP 与非目标；B 属扩范围） |
| Q6 | 提示词 v6"退货率→澄清"示例的处理（§4.6） | A. 不动提示词，黄金回归实测，若退化再立项 v7（走提示词版本流程） B. 本轮直接出 v7 改写该示例 | **A**（不为未证实的猜测改词；改词成本含 registry 版本+黄金回归） |
| Q7 | AI Evals 是否本轮跑真实黄金回归（含新 metric 用例，产生 API 费用） | A. 跑一次（22 例 + 新增用例） B. 只做 FakeGateway 契约测试，真实回归延后 | **A**（模型可见目录确实变了、且要验证 §4.6 风险，属"必要的 AI Evals"；DashScope 欠费/不可用则降级 B 并记录） |

> **大白话**：这份规格要你拍板 7 件事。
> ①5 个模板里有 3 个（客单价、转化率、退货率）本质是"两个数相除"，现在的指标系统只会"一个字段算一个数"。要不要给指标系统加一个最小的"相除"能力，把 5 个模板都做出来？我建议加（只加"相除"这一种，不搞复杂公式）。
> ②"转化率"需要"访客数"这类字段，咱们的演示数据里没有。我建议：模板照留，但用演示数据时明确提示"缺字段"，而不是硬凑一个假的转化率。
> ③"退货率"怎么算？按"退货件数÷卖出去的件数"算最直观，我建议就用这个口径，算出来后你想改成别的口径也能手动改。
> ④5 个模板的公式写死在代码里（我推荐），还是放在一个可以改的配置文件里？我建议写代码里，少一层出错的可能。
> ⑤模板生成的指标就是普通指标，可以改可以删；模板本身不提供编辑功能。可以吗？
> ⑥提示词里拿"退货率"当过例子（说它要反问澄清）。现在退货率变成正式指标了，我建议先不动提示词、跑测试看会不会真出问题，出了问题再正式改提示词（改提示词有一套版本流程）。
> ⑦要不要花钱跑一次真实的 AI 黄金测试（加上新指标用例）？我建议跑，因为这次确实改了"给模型看的东西"。
> 你逐条点头或改选项后，我按 DP-033→DP-037 的顺序开发，每步带真实测试证据来验收。

---

## 8. 任务清单与执行顺序（每步可独立验收）

| 顺序 | 任务 | 交付物 | 独立验收标准 |
|---|---|---|---|
| 1 | DP-033 模板注册表 + v2 定义 | `metric_templates.py`、`MetricDefinitionV2` + `tests/unit/test_metric_templates.py`、`test_metric_definition_v2.py` | TDD 先红后绿证据 + 单测全过；纯领域模块，不接 API/UI |
| 2 | DP-034 校验 + 查询编译 | `metric_validation_service.py` v2 分支、`query_builder.py` 比值编译 + 对应单测 | 比值与 oracle 一致、除零 NULL、v1 零回归；全量测试零失败 |
| 3 | DP-035 服务 + API | `metric_template_service.py`、`GET /metric-templates`、`POST .../from-template` + 集成测试 | §3.1 GWT 后端侧留证；失败零创建 |
| 4 | DP-036 前端交互 | `metrics.ts`、`MetricsView.vue` | `npm build` 通过 + §6.2 实机清单（需你本机点验） |
| 5 | DP-037 回归 + AI Evals + 文档 | 黄金集新用例 + 评分器扩展 + 回归记录 + progress/decision-log/PRD/UX/本文档 §9 回填 | 计数与文档口径一致；决策记录落档 |

> 任务间以 Git 提交分隔（提交需你明确指令），每步可单独回滚；执行中发现真实缺陷走缺陷流程并记录，不改测试迁就实现；范围外问题只记录、经你批准后才纳入。

---

## 9. 技术方案与执行记录（确认后逐任务回填）

> 技术方案已按 Q1～Q7 确认结论定稿（DEC-20261208-44）：派生指标 v2（两聚合相除，可选 ×100）+ 5 模板全交付；转化率保留模板 + 缺失字段提示；退货率件数口径；模板注册表代码常量；模板只读、生成指标可编辑；提示词不动（黄金回归把关）；跑真实黄金回归。

### 9.1 执行记录（回填）

| 任务 | 结果 | 提交 |
|---|---|---|
| DP-033 | `domain/metrics/metric_templates.py`（5 模板注册表 + `type_compatible`/`suggest_field_id`/`resolve_mapping`/`build_definition`/`build_formula_text` 纯函数）+ `metric_definition.py` 增 `RatioPart`/`MetricDefinitionV2`/`parse_definition`（v1/v2 判别，未知 version 拒绝）；`tests/unit/test_metric_templates.py` + `test_metric_definition_v2.py` **68 条**；TDD 先红（ImportError 收集期失败）后绿（68 passed）；变异检查：改坏 T-05 scale→3 条测试变红→还原复绿 | 待回填（随收尾统一提交） |
| DP-034 | `metric_validation_service` v2 分支（分子/分母各走「字段存在+聚合-类型匹配」）；`query_builder` v2 比值编译 `分子 * scale / NULLIF(分母, 0)`（浮点乘防 SQLite 整数除法截断，alias `ratio_{metric_id}`，data_type=real）；`query_policy` 函数白名单 +`nullif`（安全标量函数，与 ifnull 同族）；`dataset_service._metric_impact` v2 感知（引用字段含分子/分母）；新增 `tests/unit/test_query_builder_ratio.py` 12 条 + `test_metric_validation.py` v2 段 7 条（含真实 SQLite 执行：7/2=3.5、分母 0→NULL、分组各自相除）；TDD 先红（14 failed）后绿；变异检查（去掉浮点乘→2 条抓出）；全量 **792 passed** 零失败 | 待回填 |
| DP-035 | `services/metric_template_service.py`（映射校验→生成定义→复用 validate_for_save→事务创建，v2 冗余列存分子段）+ `api/metrics.py`（`GET /metric-templates`、`POST .../metrics/from-template`、MetricResponse definition v1/v2 判别联合【只增不改】、update_metric v2 感知）；`tests/integration/test_metric_from_template.py` **17 条**（GWT：T-03 客单价 metric measure 真实查询与手算 668.40/3 一致；EX-024/025/027/028 零创建；注入样式拒绝）；TDD 先红（17 failed 404）后绿；全量 **809 passed** 零失败 | 待回填 |
| DP-036 | `api/metrics.ts`（模板类型 + `listMetricTemplates`/`applyMetricTemplate` + definition v1/v2 联合）；`MetricsView.vue`（「从模板创建」两步弹窗：5 模板卡 + 缺失字段置灰、角色映射下拉【推荐预选+人工确认】、公式预览、v2 指标卡「比值指标」标签、v2 编辑只改名称/说明）；`npm build`（vue-tsc + vite）通过；**浏览器实机冒烟 6 项全 PASS**（T-01 预选/公式/创建、T-03 比值预选与卡片标签、T-04 无推荐提示、T-05 ×100% 公式预览） | 待回填 |
| DP-037 | 评估器扩展（`_catalog_from_case` 支持用例携带指标目录、`metric_id` 断言键，兼容旧期望结构）+ 黄金集新增 M-023（指标查询正例）/ M-024（退货率×维度，§4.6 风险验证）/ M-025（未配置澄清反例）；真实黄金回归 **25/25 全匹配**（Prompt v6 零改动，§4.6 风险未发生，无需 v7）；全量回归 **809 passed 零失败**（曾抓出评估器破坏 9 条→修复→全绿）；文档同步：PRD FR-013→已实现（V0.4）、UX §14、08-test-plan §8.7、README 809 口径、progress §11、DEC-20261208-44 | 待提交（等负责人指令） |

### 9.2 开发前基线（2026-12-08）

- 全量测试基线：**705 passed 零失败**（V0.3 收尾实测，README 口径一致）。
- AI Evals 基线：黄金集 **22/22**（v6 口径，DEC-20261208-40/41）。
- DP 编号基线：已用至 DP-032；本轮 DP-033～DP-037。
