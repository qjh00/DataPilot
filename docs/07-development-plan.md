# 07 开发计划

- 文档状态：**M0～M5 历史开发计划（2026-12-04 草案）**；后续增量见文末及 `specs/`，实际完成状态以 [progress.md](./progress.md) 和各轮 Spec/Review 为准
- 编写日期：2026-12-04；2026-12-14 仅更新文档状态与当前入口，不重写历史计划
- 输入依据：[03-PRD.md](./03-PRD.md)、[04-UX-design.md](./04-UX-design.md)、[05-architecture.md](./05-architecture.md)、[06-tech-selection.md](./06-tech-selection.md)、[decision-log.md](./decision-log.md)
- 历史边界：以下“未创建业务代码、测试代码……”仅为 2026-12-04 计划编写时快照，**不是当前状态**。当前已完成 MVP、V1.x、V2.0 及多轮 V2.1 候选实现；2026-12-14 交付检查认为完整候选版本暂不批准发布，下一轮优先项见 [progress.md](./progress.md) §45

---

## 0. 计划原则

1. **先打通最小可信链路，再扩展完整功能。** 首个中间里程碑只覆盖“单 CSV → 明确时间/原始字段问题 → 真实模型结构化意图 → 安全单表查询 → 表格与证据 → 最小网页”，不冒充完整 MVP。
2. **每次只开发一个任务。** 每个任务开始前单独确认范围；完成后提交修改文件、真实测试输出、偏差和下一步，不因本计划存在而自动连续开发。
3. **执行 SpecDD + TDD。** SpecDD（规格驱动开发）要求先明确输入输出、业务规则、异常、安全和验收；TDD（测试驱动开发）要求业务实现前形成可执行测试，先证明因功能缺失而预期失败，再实现并重跑。测试文件生成不等于测试通过。
4. **安全随任务内建。** 上传、查询、工作进程、路径和密钥测试不能推迟到最后一个总回归任务。
5. **旧项目只读。** 不整文件复制，不迁移 Disney 资产、提示词、缓存和三份重复脚本；KEEP/REFACTOR 也必须在新环境重新验证。
6. **不暗带范围。** 网页任务不暗中实现查询安全，模型任务不暗中实现执行器，导出不得重新查询或重新计算。
7. **文件路径均为计划路径。** 只有对应任务获批后才能创建；如实施中需要变更，先更新任务规格和受影响测试。
8. **提示词单独文件化并版本化。** 业务代码不内联提示词；模型只通过 PromptRegistry（提示词注册表）读取指定版本，每次运行固化版本与哈希。详见第 8 节。

### 0.1 每个任务的统一完成定义（DoD）

DoD（Definition of Done，完成定义）：

- 任务规格、需求映射和影响范围已确认。
- 正常、异常、安全、边界测试已按 TDD 记录首次预期失败和实现后的真实结果。
- 代码、数据库迁移和接口契约同步；没有未披露的半成品状态。
- 安全日志不含密钥、完整数据行和思维链。
- 需求只完成一部分时明确标“部分实现”，不得勾销整条 FR。
- 保留失败案例、负面结果和根因；不通过删除测试或降低预期掩盖问题。
- 真实模型实验必须记录模型 ID、参数、Token、费用和原始输出；外部调用及费用由项目负责人知情。

---

## 1. 里程碑与依赖顺序

### 1.1 里程碑

| 里程碑 | 完成任务 | 可验收用户价值 | 不代表什么 |
|---|---|---|---|
| M0 可开发基线 | DP-001～DP-003 | 可重复环境、持久化/路径边界、独立测试数据与标准答案机制 | 没有用户业务闭环 |
| M1 最小可信纵切片 | DP-004～DP-009 | 单个 CSV 通过网页完成受控原始字段分析，查看表格、截断和证据 | 不含 Excel、完整质量、指标编辑、多轮、图表和导出 |
| M2 数据、语义与对话完整化 | DP-010～DP-014 | Excel、多数据集、质量、指标、澄清、多轮、拒答和可信解释 | 不是发布候选 |
| M3 展示与追溯完整化 | DP-015～DP-017 | 同源静态图表、CSV/Markdown/PNG 导出、执行记录页 | 演示资产和发布验收尚未完成 |
| M4 演示与本地运行能力 | DP-018～DP-019 | 已有模拟资产核验接入、备份恢复、清洁环境启动与依赖锁定验证 | 尚未完成全量验收和第十阶段正式交付文档 |
| M5 MVP 技术验收 | DP-020 | P0 功能、安全、异常、浏览器和性能基线的真实验收结果 | 阶段八/九的正式测试与效果报告仍需分别审批 |

### 1.2 依赖图

```text
DP-001 工程/配置/测试基线
  ├─→ DP-002 持久化与文件存储 ─→ DP-003 测试夹具/独立标准答案
  │                                  ├─→ DP-004 CSV 接入 ───────────────┐
  │                                  └─→ DP-006 查询构建/安全 ─→ DP-007 Worker/结果
  ├─→ DP-005 ModelGateway/结构化意图 ───────────────────────────┐       │
  │                                                              ▼       ▼
  │                                                    DP-008 编排/状态/证据/API
  │                                                              │
  └──────────────────────────────────────────────────────────────┤
                                                                 ▼
                                              DP-009 最小网页端到端链路（M1）
                                                ├─→ DP-010 Excel
                                                ├─→ DP-011 质量/多数据集/切换 ─┐
                                                ├─→ DP-012 指标管理/公式查询 ──┼─→ DP-013 澄清/多轮
                                                │                              │
                                                ├─→ DP-015 图表 ─→ DP-016 导出 │
                                                └─→ DP-017 执行记录             │
                                                                  DP-014 可信解释 ←┘
                                                       DP-018 演示资产/黄金问题 ← DP-004、DP-013
                                        DP-016 + DP-017 + DP-018 → DP-019 备份/部署
                                                     全部 MVP 任务 → DP-020 综合验收
```

“可并行”只表示依赖允许，不表示未经确认就同时开发。当前单执行流按编号和关键链路推进。

### 1.3 首个任务建议

**建议首先批准 DP-001「后端工程、环境变量与工作区测试基线」。**

原因：后续上传、模型、数据库和前端都依赖它；可以先验证 Python 3.14、uv、密钥只读环境变量、工作区路径和 pytest 是否可用，避免在业务代码写成后返工。DP-001 不包含上传、模型调用、数据库业务表、前端页面或旧代码迁移。

---

## 2. M0：工程与测试基线

### DP-001 后端工程、环境变量与工作区测试基线

- **对应需求**：NFR-002、NFR-006、NFR-007、NFR-008；SEC-006、SEC-007、SEC-011；TV-01/TV-10/TV-12 的基础设施子集。
- **开发目标**：建立 Python 3.14 + uv + FastAPI + pytest 的最小工程骨架；集中管理非敏感配置、工作区目录和脱敏 JSON 日志；真实密钥只读 Windows 环境变量。
- **前置依赖**：无；需单独批准本任务。
- **涉及文件**：`pyproject.toml`、`uv.lock`、`.gitignore`、`.env.example`、`src/datapilot/app.py`、`config.py`、`logging_config.py`、`tests/conftest.py`、`tests/unit/test_config.py`、`tests/integration/test_workspace_security.py`、`scripts/check_env.ps1`。
- **旧代码复用情况**：KEEP 环境变量密钥原则和“配置先于导入”经验；REPLACE 旧 `requirements.txt` 和全局 `chdir`；不复制旧脚本。
- **实现方案**：使用应用工厂和 Pydantic 严格配置；`.env` 只放非敏感配置或完全不使用；`DASHSCOPE_API_KEY`/`DEEPSEEK_API_KEY` 仅检查存在性；固定 `data/`、`exports/`、`logs/`、`backup/` 根目录；日志采用字段白名单。
- **测试要求**：先写配置缺失、非法路径、假密钥脱敏、回环地址、锁文件复现和从不同当前目录启动测试；验证未实现时按预期失败。TV-12 的清洁安装只验证后端基础，不宣称全部部署通过。
- **验收标准**：清洁环境可按锁定依赖启动最小后端；从不同目录启动仍定位同一工作区；假密钥不出现在日志；备份路径被限制在 `backup/`；保存真实安装和测试输出。
- **潜在风险**：Python 3.14 第三方 wheel（预编译包）兼容、uv 版本漂移、Windows 环境变量需重开终端/IDE；失败时按已确认方案比较 Python 3.15，不降级到停止维护版本。

### DP-002 元数据持久化与受控文件存储

- **对应需求**：NFR-007、NFR-008；SEC-002、SEC-005、SEC-007；AR-T16；TV-05/TV-09 的基础子集。
- **开发目标**：实现 SQLite 元数据库连接、版本化迁移、事务和受控文件存储，为上传、运行和产物提供统一持久化边界。
- **前置依赖**：DP-001。
- **涉及文件**：`src/datapilot/domain/models.py`、`infrastructure/db/connection.py`、`migrations.py`、`migrations/0001_initial.sql`、`infrastructure/storage/file_storage.py`、`repositories/metadata_repository.py`、`tests/unit/test_file_storage.py`、`tests/integration/test_migrations.py`。
- **旧代码复用情况**：REPLACE 全局 `_conn`、线程锁和内存库；NEW 元数据迁移、数据版本、相对存储键和原子产物写入。
- **实现方案**：元数据与分析库使用不同连接；数据库只保存内部标识和相对存储键；上传/产物同目录临时写入后原子替换；所有路径规范化并校验真实路径；不开放客户端路径。
- **测试要求**：迁移重复执行、事务回滚、重启恢复、`../`、绝对路径、符号链接逃逸、伪造 artifact ID、写入中断和孤儿文件；先验证测试预期失败。
- **验收标准**：迁移可重复且失败可回滚；目录外访问 100% 拒绝；异常不留下“可用”半成品；工作区备份约束不被存储模块绕过。
- **潜在风险**：Windows 原子替换与文件锁、数据库和文件不是共同事务、测试环境中的符号链接权限；需要明确恢复状态而不是假定原子写入解决全部一致性。

### DP-003 确定性测试夹具与独立标准答案机制

- **对应需求**：EV-001、EV-005、EV-006、EV-007、EV-010、EV-011；BR-018；NFR-008。
- **开发目标**：建立小型可重复测试数据和独立答案计算机制，覆盖空值、重复、混合类型、500/501 行、提示注入、危险查询和图表/导出对照。
- **前置依赖**：DP-002。
- **涉及文件**：`tests/fixtures/build_fixtures.py`、`tests/fixtures/README.md`、`tests/golden/schema.json`、`tests/golden/raw_field_cases.json`、`tests/golden/security_cases.json`、`tests/oracle/independent_calculator.py`、`tests/conftest.py`。
- **旧代码复用情况**：REFACTOR 旧生成器的固定种子和稳定 ID 思路；REMOVE Disney 字段、名称、数据和同源汇总证明方式；NEW 独立标准答案。
- **实现方案**：夹具规模保持小而足以触发边界；标准答案使用独立显式计算，不调用 QueryBuilder、QueryWorker 或同源生成逻辑代替业务正确性证明；所有夹具标“模拟数据”。
- **测试要求**：夹具重复生成哈希一致；标准答案对已知手算样例正确；故意改变一行数据时答案应变化；负面用例不能被默认过滤。
- **验收标准**：500/501、0 行、空值、重复和异常类型都有独立夹具；每个安全用例有明确预期；能解释答案为何独立。
- **潜在风险**：独立计算器与生产实现共享同一误解、夹具过于简单无法代表完整数据；后续黄金集仍需人工核对，不能宣称统计代表性。

---

## 3. M1：最小可信端到端链路

### DP-004 单 CSV 上传、注册与前 20 行预览

- **对应需求**：FR-001（CSV 子集）、FR-002、FR-003（预览子集）、FR-005（单集注册子集）；SEC-002、SEC-004、SEC-005；EX-001～EX-004；UX-T01/UX-T02；TV-01/TV-04 的 CSV 子集。
- **开发目标**：完成首个合法 CSV 的上传、校验、确认、内部表注册、数据集详情和前 20 行预览。
- **前置依赖**：DP-001～DP-003。
- **涉及文件**：`api/uploads.py`、`api/datasets.py`、`services/dataset_service.py`、`infrastructure/parsing/csv_parser.py`、`infrastructure/analytics/sqlite_catalog.py`、`repositories/dataset_repository.py`、`tests/unit/test_csv_parser.py`、`tests/integration/test_csv_upload.py`。
- **旧代码复用情况**：REFACTOR BOM、列名标准化和显式类型转换经验；REPLACE 固定 Disney 路径、全局内存库和 `load_data()` 单集假设。
- **实现方案**：接收流累计实际字节，超限及时停止；上传解析与确认分离；服务端生成内部表名/字段名；导入使用独立写连接，完成后关闭；失败清理可分析状态但按 PRD 保留必要原文件诊断信息。
- **测试要求**：合法 CSV、UTF-8/BOM、20 MB 边界、100000/100001 行、0 行、空/重复表头、伪装扩展名、路径穿越、解析中断和重启后读取；实际记录 TV-04 耗时/内存。
- **验收标准**：单 CSV 可完成上传→确认→详情→20 行预览；超限和异常不留下可查询数据集；内部标识不来自用户；FR-003 完整质量和 FR-005 多数据集管理仍标部分实现。
- **潜在风险**：大文件内存、编码推断、晚发混合类型和文件锁；不能为通过性能测试而静默丢行、改类型或降低校验。

### DP-005 ModelGateway、结构化意图与 TV-03 实验

- **对应需求**：FR-020、FR-021、FR-024；AI-001、AI-003、AI-005～AI-008、AI-012；NFR-004、NFR-009、NFR-010；SEC-006、SEC-008、SEC-009；EX-012～EX-014、EX-019、EX-020；AR-T01/02/17；TV-03。
- **开发目标**：实现无工具的 OpenAI Python SDK 百炼适配器、严格 AnalysisIntent/ClarificationRequest 校验、超时和错误映射；用真实小样本选择默认模型。
- **前置依赖**：DP-001；使用 DP-003 的结构化问题夹具，不依赖真实数据库执行。
- **涉及文件**：`domain/schemas/analysis_intent.py`、`clarification.py`、`infrastructure/model/openai_compatible_gateway.py`、`services/prompt_registry.py`、`prompts/registry.yaml`、`prompts/intent/parse_intent.v1.md`、`prompts/clarification/clarify.v1.md`、`prompts/shared/safety_rules.v1.md`、`tests/unit/test_prompt_registry.py`、`tests/contract/test_model_gateway.py`、`scripts/experiments/tv03_model_probe.py`、`tests/golden/model_cases.json`。
- **旧代码复用情况**：KEEP 启动密钥检查原则；REPLACE `parse_sql_params()`、Disney Prompt、Qwen-Agent 工具装配和裸 SQL 容错；旧提示词只作思路参考，不整段迁移。
- **实现方案**：默认百炼兼容接口 + 严格 JSON Schema + Pydantic 复验；提示词全部经 PromptRegistry 按 `prompt_id + active version` 加载并在启动/调用时校验 SHA-256，业务代码禁止内联提示词；只发送当前数据集必要目录；无 SQL/文件工具；固定模拟响应用于稳定自动化，真实百炼 Plus/Flash 单独实验；DeepSeek 仅在批准外部调用后作为对照。
- **测试要求**：缺字段、额外字段、错误类型、SQL/路径/JOIN 泄漏、超时、限流、无效 JSON、提示注入、未知 ID 和密钥脱敏；PromptRegistry 的缺失文件、重复 ID、哈希不符、无 active 版本、非法状态；TV-03 至少 18 个问题重复调用并保留原始输出、语义判断、延迟和 Token 费用；每次实验记录 prompt_id/version。
- **验收标准**：任何非法输出都不能进入查询构建；模型失败明确停止；提示词不存在代码内副本；真实实验结果经项目负责人审阅后记录默认模型 ID/快照；没有虚构准确率或成本。
- **潜在风险**：结构合法但语义错误、模型版本漂移、真实调用费用、DeepSeek JSON Output 与严格 Schema 不等价；小样本不能外推真实用户效果。

### DP-006 原始字段 QueryBuilder 与 AST 安全策略

- **对应需求**：FR-030、FR-031；BR-013、BR-016、BR-020；SEC-001、SEC-003、SEC-005；EV-006；EX-007～EX-009；AR-T01/04/05；TV-05/TV-06。
- **开发目标**：把合法原始字段分析意图确定性地转换为单表参数化 SELECT，并在执行前独立解析最终 SQL 做安全白名单校验。
- **前置依赖**：DP-002、DP-003；集成验收需要 DP-004，纯单元测试可先用夹具目录。
- **涉及文件**：`domain/query/query_plan.py`、`services/query_builder.py`、`services/query_policy.py`、`infrastructure/analytics/sqlalchemy_compiler.py`、`tests/unit/test_query_builder.py`、`tests/security/test_query_policy.py`。
- **旧代码复用情况**：REPLACE `ExcSQLTool`、裸 SQL 接收和宽松解析；NEW SQLAlchemy Core 构建 + SQLGlot 独立 AST 校验。
- **实现方案**：首任务只支持原始字段聚合、维度、过滤、排序和明确时间；标识符由目录生成；过滤值绑定参数；禁用 `literal_binds`；构建精确总行数与 501 行探测计划；公式指标留待 DP-012。
- **测试要求**：合法查询、JOIN、多语句、写入、DDL、ATTACH、PRAGMA、危险/未知函数、嵌套写入、标识符与参数注入、其他数据集 ID；确认危险输入不到达驱动。
- **验收标准**：合法意图生成可解释的参数化单表 SQL；安全测试集危险语句 100% 拒绝；未定义业务指标不会变成原始字段猜测；保存 AR/TV 真实结果。
- **潜在风险**：双 SQL 库方言/参数差异、白名单过宽或过窄、窗口计数性能；若简化技术方案必须先复审，不能直接删除安全层。

### DP-007 只读 QueryWorker、受限执行与结果表格产物

- **对应需求**：FR-032、FR-040、FR-043；NFR-002、NFR-007；BR-006、BR-011、BR-014；SEC-005、SEC-007；EX-010、EX-011；AR-T06/07/08；TV-05/TV-07。
- **开发目标**：在独立只读工作进程执行已校验查询，强制 15 秒终止，生成精确总数、500 行截断、0 行状态和同源结果哈希。
- **前置依赖**：DP-004、DP-006。
- **涉及文件**：`worker/query_worker.py`、`worker/worker_client.py`、`infrastructure/analytics/read_only_connection.py`、`services/result_service.py`、`domain/results/result_view.py`、`tests/integration/test_query_worker.py`、`tests/security/test_worker_boundary.py`。
- **旧代码复用情况**：REPLACE 全局连接、`check_same_thread=False` 和静默 `head(20)`；NEW spawn、Job Object、超时、501 探测和结果产物。
- **实现方案**：SQLite `mode=ro` + `query_only` + authorizer + 禁止扩展；Windows spawn + Job Object；创建子进程时显式清除两个 API Key；同一 15 秒预算完成查询/总数；仅保存前 500 行。
- **测试要求**：超时、启动即失败、异常退出、进程树终止、500/501、0 行、恶意 SQL 载荷、元数据/日志/密钥/外网访问和假密钥环境检查；记录耗时、残余进程和真实错误。
- **验收标准**：超时无部分成功；500 行不误截断，501 行仅保留 500 且总数正确；AR-T06 按已确认轻量口径通过；图表/导出不在本任务。
- **潜在风险**：Windows Job 嵌套和抢跑窗口、进程创建开销、窗口计数超时；不得把任意代码 OS 沙箱作为 MVP 已具备能力宣传。

### DP-008 分析编排、运行状态机、证据与核心 API

- **对应需求**：FR-020、FR-021、FR-030～FR-032、FR-040、FR-050～FR-052（核心记录）；NFR-007、NFR-009；AI-005、AI-011；EV-005；SEC-007；EX-008～EX-013；AR-T09/10/13。
- **开发目标**：把模型意图、查询策略、Worker、结果和证据串成可轮询运行；提供服务端权威状态、幂等提交和完整来源口径。
- **前置依赖**：DP-005、DP-007。
- **涉及文件**：`services/conversation_service.py`、`analysis_orchestrator.py`、`run_service.py`、`evidence_service.py`、`api/sessions.py`、`api/turns.py`、`api/runs.py`、`repositories/run_repository.py`、`migrations/0002_runs.sql`、`tests/integration/test_analysis_run.py`。
- **旧代码复用情况**：REPLACE 旧 SQL 工具直执行和 console print；NEW 会话/运行/事件/证据、client_turn_id 幂等和审计日志。
- **实现方案**：首任务仅支持明确原始字段问题和基础拒答；所有状态迁移由服务端执行；运行固化意图、语义快照、提示词 `prompt_id/version/hash`、实际 SQL、数据版本和结果哈希；证据不完整不能成功；解释、图表和导出暂不挂接。
- **测试要求**：成功、EMPTY、REFUSED、FAILED、TIMED_OUT、重复提交、事件顺序、进程异常、证据缺失、错误脱敏和重启后查询运行；验证前端尚不存在时 API 契约仍完整。
- **验收标准**：通过 API 可从明确中文问题得到真实表格与证据；重复 client_turn_id 不重复执行；来源、条件、时间、行数、截断、SQL 和提示词版本可核查；完整多轮/指标/解释留后续任务。
- **潜在风险**：状态机部分迁移遗漏、进程崩溃留下执行中、语义快照不完整；需要启动恢复规则和非法迁移测试。

### DP-009 最小网页与 M1 端到端联调

- **对应需求**：FR-001（CSV）、FR-002、FR-003（预览）、FR-005（选择单集子集）、FR-020、FR-040、FR-043、FR-050、FR-051；NFR-005、NFR-006、NFR-007；UX-T01/02/07/08/11/12/13/14/16/22；TV-02/TV-11 子集。
- **开发目标**：建立 Vue 3 + TypeScript + Pinia 最小网页，打通 CSV 上传、数据集选择、提问、轮询、表格、截断、空结果和证据面板。
- **前置依赖**：DP-004、DP-008；DP-010～DP-018 均未要求完成。
- **涉及文件**：`frontend/package.json`、`package-lock.json`、`vite.config.ts`、`src/api/client.ts`、`src/stores/dataset.ts`、`analysis.ts`、`src/views/DatasetView.vue`、`AnalysisView.vue`、`src/components/UploadDialog.vue`、`ResultTable.vue`、`EvidencePanel.vue`、`tests/e2e/m1_csv_analysis.spec.ts`。
- **旧代码复用情况**：REPLACE Gradio/Qwen-Agent 单页 WebUI；NEW 路由、视图模型、服务端状态轮询和证据组件。
- **实现方案**：只实现 M1 需要的页面与组件；查询中禁用重复提交；前端不能自行把执行中改为成功；SQL 默认折叠；无数据不生成结论；未来版本功能不放可操作占位按钮。
- **测试要求**：组件测试 + API 模拟交互测试 + Playwright 真实后端纵切片；覆盖上传失败、重复提交、轮询中断、500/501、0 行、证据缺失和 SQL 展开；Chrome/Edge 目标版本做基础验证。
- **验收标准**：用户无需命令行即可完成 M1 链路；所有数字来自运行结果；失败有原因和下一步；保存截图、浏览器 trace 和真实测试输出；明确标注 M1 不是完整 MVP。
- **潜在风险**：双语言构建、轮询竞争、组件默认状态与 14 状态不一致；不能为页面美观隐藏截断、失败或证据缺失。

---

## 4. M2：数据、指标、对话与可信解释

### DP-010 Excel 多工作表接入

- **对应需求**：FR-001、FR-002、FR-003（Excel 预览）；SEC-004、SEC-005；EX-001～EX-004；UX-T03；TV-04。
- **开发目标**：支持已确认 `.xlsx/.xlsm`，解析工作表列表并由用户选择后导入，不默认第一个工作表。
- **前置依赖**：DP-004、DP-009。
- **涉及文件**：`infrastructure/parsing/excel_parser.py`、`services/upload_validation_service.py`、`api/uploads.py`、`frontend/src/components/WorksheetSelector.vue`、`tests/unit/test_excel_parser.py`、`tests/integration/test_excel_upload.py`、`tests/e2e/excel_upload.spec.ts`。
- **旧代码复用情况**：NEW 工作表向导；REFACTOR 类型清洗经验；不迁移旧固定 CSV 入口。
- **实现方案**：pandas + openpyxl + defusedxml；只读数据不执行宏；先读工作表元数据，再按确认工作表解析；沿用统一限制、内部表注册和错误契约。
- **测试要求**：多/单工作表、空表、隐藏表、公式/错误格、晚发混合类型、损坏 ZIP/XML、伪装扩展名、超限和中途取消；记录两种解析器是否需要的真实 TV-04 结果。
- **验收标准**：多工作表必须等待选择；所选工作表与预览/内部表一致；异常不留下可查询半成品；`.xls` 明确不在首版支持范围。
- **潜在风险**：公式缓存值、XML 攻击、日期系统差异和 Excel 内存放大；不能静默选择第一个工作表或擅自支持旧格式。

### DP-011 完整质量概览、多数据集管理与切换隔离

- **对应需求**：FR-003、FR-005、FR-006；BR-004、BR-005、BR-009、BR-014；EX-017；HI-002；AR-T14；UX-T20。
- **开发目标**：补齐缺失/重复/示例值质量概览，管理多个独立数据集，并在会话切换和执行中正确隔离上下文。
- **前置依赖**：DP-009。
- **涉及文件**：`services/data_quality_service.py`、`repositories/dataset_repository.py`、`api/datasets.py`、`services/conversation_service.py`、`frontend/src/views/QualityView.vue`、`DatasetView.vue`、`stores/dataset.ts`、`tests/integration/test_dataset_switch.py`、`tests/e2e/dataset_quality_switch.spec.ts`。
- **旧代码复用情况**：REFACTOR 类型/缺失清洗经验；NEW 多数据集版本、质量统计和会话隔离；不沿用全局单连接。
- **实现方案**：缺失不静默丢弃、重复不自动去重；每个会话绑定 dataset_id 和语义快照；切换需确认并重置上下文；执行中禁用切换；替换数据生成新 data_version。
- **测试要求**：缺失率阈值、重复行、6 集独立元数据、A/B 会话串用、执行中切换、替换后旧证据、重启后版本和空列表状态。
- **验收标准**：6 份数据可独立展示和选择；质量数字真实可复算；任何上下文切换不混用条件；旧运行仍指向原数据版本。MVP 通过“替换后生成新版本”覆盖 FR-005 的替换路径；删除能力按 FR-007 留到 V1.1，不宣称删除已实现。
- **潜在风险**：质量计算耗时、替换期间读写竞争、旧会话引用失效；不通过自动去重或静默改数据集简化实现。

### DP-012 指标管理、公式校验与指标查询扩展

- **对应需求**：FR-010、FR-011、FR-012；BR-001、BR-020；EX-005、EX-018；HI-001、HI-008；UX-T06；FR-030 的公式展开部分。
- **开发目标**：实现结构化指标列表、新建/编辑、完整口径校验和 QueryBuilder 公式展开，不允许直接填写 SQL。
- **前置依赖**：DP-008、DP-009；与 DP-011 的字段目录变更需要协调。
- **涉及文件**：`domain/metrics/metric_definition.py`、`services/semantic_service.py`、`metric_validation_service.py`、`api/metrics.py`、`services/query_builder.py`、`frontend/src/views/MetricsView.vue`、`components/MetricForm.vue`、`tests/unit/test_metric_validation.py`、`tests/integration/test_metric_query.py`。
- **旧代码复用情况**：NEW 语义目录和结构化指标；REPLACE 把业务口径硬编码在 Disney Prompt 中的方式。
- **实现方案**：服务端校验名称、公式要素、聚合、时间字段、维度和说明；QueryBuilder 只展开已保存定义；运行保存语义快照；编辑提示影响范围，新运行使用新定义。
- **测试要求**：空/重复名称、未知字段、非法聚合、文本求和、错误时间类型、公式注入、指标编辑后新旧运行、原始字段与未定义业务指标分支。
- **验收标准**：合法指标可保存并用于真实问题；无效指标不能进入查询；旧证据口径不因编辑被改写；不宣称实现 FR-014 完整历史版本管理。
- **潜在风险**：公式表达能力与 SQL 注入边界、指标修改影响旧会话、UI 与后端校验不一致；后端始终是最终校验者。

### DP-013 两轮澄清、多轮上下文与完整拒答/人工确认

- **对应需求**：FR-022、FR-023、FR-024；BR-002、BR-003、BR-009、BR-010、BR-012、BR-016；AI-002、AI-006、AI-007、AI-010、AI-011；EX-006、EX-007、EX-017、EX-019、EX-020；HI-006、HI-008；AR-T14/15；UX-T09/10/17/18。
- **开发目标**：补齐缺时间/指标/对比基准的澄清、同数据集多轮继承、写入/预测/越权/JOIN 拒答和两轮后人工确认。
- **前置依赖**：DP-011、DP-012。
- **涉及文件**：`domain/conversation/context_state.py`、`services/context_merge_service.py`、`clarification_service.py`、`analysis_orchestrator.py`、`api/clarifications.py`、`frontend/src/components/ClarificationCard.vue`、`RefusalCard.vue`、`tests/integration/test_clarification_context.py`、`tests/e2e/clarification_multiturn.spec.ts`。
- **旧代码复用情况**：NEW 轮次状态、显式上下文合并和人工确认；REPLACE 依赖模型 Prompt 自行猜测条件的旧方式。
- **实现方案**：服务端保存每轮已确认要素和轮次计数；最多 2 轮、每轮最多 5 问；只继承上一意图明确字段，用户显式修改才覆盖；切换数据集/指标时使旧条件失效。
- **测试要求**：缺时间、同比/环比无基准、未知字段、第三轮禁止、继承/覆盖/撤销条件、跨数据集追问、写入/预测/JOIN/目录外请求、重复回答和刷新恢复。
- **验收标准**：应澄清时不执行；继承条件在 UI 可见；达到上限停止猜测；拒答不自动重试且没有数据库执行事件。
- **潜在风险**：隐式继承造成错误口径、模型生成过多问题、上下文合并规则复杂；以确定性状态机而非提示词承担轮次约束。

### DP-014 受限模型解释与可信降级

- **对应需求**：AI-004、AI-005、AI-007、AI-009、AI-010；BR-011；NFR-004、NFR-009；EV-005；AR-T11；EX-012、EX-013。
- **开发目标**：在查询成功后生成仅基于受限结果摘要的可选解释；无来源数字、因果断言或模型失败时丢弃并使用程序摘要。
- **前置依赖**：DP-008、DP-012；完整对话解释联调依赖 DP-013。
- **涉及文件**：`services/explanation_service.py`、`services/result_summary_service.py`、`infrastructure/model/explanation_validator.py`、`domain/evidence/explanation.py`、`frontend/src/components/ExplanationCard.vue`、`tests/unit/test_explanation_validator.py`、`tests/integration/test_explanation_degradation.py`。
- **旧代码复用情况**：NEW 数字溯源校验和程序降级；不迁移模型直接生成数值或自由分析的旧提示词。
- **实现方案**：解释输入仅含结果摘要和证据；程序提取/核对数字来源；EMPTY 不生成分析结论；解释失败只记录子状态，不改变查询成功；明确“数据中未体现”和相关性边界。
- **测试要求**：无来源数字、改写数字、单位错误、因果词、空结果、异常值、模型超时/无效 JSON、解释失败后的表格与证据保留。
- **验收标准**：所有展示数字可追溯到结果；不合格解释不展示；降级不影响表格/证据；日志无完整数据行和思维链。
- **潜在风险**：数字文本匹配无法证明语义完全正确、过度拒斥正常解释；采用保守展示并保留人工证据核查，不声称自动证明业务正确。

---

## 5. M3：图表、导出与历史

### DP-015 同源静态柱状/折线图
  
- **对应需求**：FR-041；BR-007；EV-010；EX-015；AR-T09/12；UX-T14/15；TV-08。
- **开发目标**：根据结果 schema 自动选择适合的静态柱状图或折线图，页面和下载复用同一 PNG；失败不影响表格。
- **前置依赖**：DP-008、DP-009；建议与 DP-014 的解释状态区分。
- **涉及文件**：`domain/results/chart_spec.py`、`services/chart_service.py`、`infrastructure/charts/matplotlib_renderer.py`、`api/artifacts.py`、`frontend/src/components/ChartPanel.vue`、`tests/unit/test_chart_spec.py`、`tests/integration/test_chart_artifact.py`。
- **旧代码复用情况**：KEEP Agg、中文字体、负号、关闭画布和局部降级；REFACTOR V2 分组柱状图思路；REPLACE 依赖列顺序/dtype 和 V3 默认二次聚合堆叠图。
- **实现方案**：ChartSpec 只消费 ResultView；时间维度优先折线、分类维度优先柱状；单行汇总/无数值/空结果不出图；固定字体、DPI 和标题；同一 artifact 服务页面和下载。
- **测试要求**：中文/长标签/负号、空/单点、分类/时间、单/多系列、结果截断、缺字体、渲染异常、页面与下载 SHA-256 一致、失败后表格可用。
- **验收标准**：图表数据点与表格 100% 同源；不重新查询或二次聚合；图表失败有 `CHART_RENDER_FAILED` 事件；MVP 无悬停/缩放和手动切换。
- **潜在风险**：中文字体缺失、标签拥挤、静态体验不符合预期；缺字不能静默出方框图，交互图需求变化需重新评审。

### DP-016 CSV + 独立 Markdown + PNG 导出

- **对应需求**：FR-032、FR-043、FR-044；BR-006、BR-008；SEC-010；EV-011；EX-016；AR-T09/12；UX-T13/21。
- **开发目标**：从已保存结果和证据导出纯数据 CSV、独立口径说明 Markdown 和同页面 PNG，统一 500 行和截断说明。
- **前置依赖**：DP-015；CSV/Markdown 单元实现可在图表完成后统一验收，不重新查询。
- **涉及文件**：`services/export_service.py`、`infrastructure/exports/csv_exporter.py`、`markdown_evidence_exporter.py`、`api/exports.py`、`frontend/src/components/ExportDialog.vue`、`tests/integration/test_export_consistency.py`、`tests/e2e/export.spec.ts`。
- **旧代码复用情况**：NEW artifact 导出与证据关联；不迁移旧图片目录和全局相对路径。
- **实现方案**：CSV 只含数据行；Markdown 独立保存口径/来源/条件/时间/截断；PNG 直接复用 DP-015 文件；artifact ID 鉴权；失败不改变运行核心状态。
- **测试要求**：0/500/501 行、中文/BOM、公式注入式单元格文本、CSV/Markdown 分离、PNG 哈希、目录外路径、写盘失败、重复导出和页面一致性。
- **验收标准**：表格/CSV/PNG/证据共享 run_id/result_hash；不超过 500 行且截断明示；不用 ZIP；导出失败保留页面结果。
- **潜在风险**：CSV 被表格软件解释为公式、跨存储部分失败、文件编码差异；需要安全转义策略和未完成产物清理。

### DP-017 执行记录列表与详情页

- **对应需求**：FR-052；NFR-007；SEC-007；HI-003、HI-005；UX-T23。
- **开发目标**：实现 P-05 执行记录页，区分成功、空结果、拒答、超时和失败，并关联原证据与错误摘要。
- **前置依赖**：DP-008、DP-009。
- **涉及文件**：`api/runs.py`、`repositories/run_repository.py`、`frontend/src/views/RunHistoryView.vue`、`components/RunStatusBadge.vue`、`tests/integration/test_run_history.py`、`tests/e2e/run_history.spec.ts`。
- **旧代码复用情况**：NEW 运行查询页；KEEP PDCA 失败证据保留思想；不迁移 console print 作为历史记录。
- **实现方案**：按 UX 提供时间、状态和关键词筛选；仅显示脱敏摘要；详情读取原运行/证据，不复制生成一套新状态；无记录/加载/失败状态完整。
- **测试要求**：成功/EMPTY/REFUSED/TIMED_OUT/FAILED 各至少一条；筛选、分页边界、详情缺失、敏感数据脱敏和旧数据版本提示。
- **验收标准**：每类状态可区分并回溯；失败详情不泄露堆栈/密钥/完整数据行；与运行数据库一致。
- **潜在风险**：历史数据量增长、筛选性能、旧版本字段兼容； MVP 不提前实现 FR-054 审计导出。

---

## 6. M4～M5：演示资产、交付与综合验收

### DP-018 已有模拟资产核验、接入与独立黄金问题集

- **对应需求**：FR-060；BR-016、BR-018、BR-019；EV-001、EV-004、EV-008、EV-009；AR-T03；UX-T04/05。
- **开发目标**：核验并接入项目负责人已生成的模拟资产，**不重新生成、不改写原始 CSV**；补齐资产清单、演示入口和独立黄金问题/答案。
- **前置依赖**：DP-004、DP-009、DP-013。
- **已有资产**：项目负责人提供的 8 个 CSV，现归档于 `assets/demo/ecommerce_6scenarios_60000/`（2026-12-12 前原目录为 `电商经营模拟数据_6场景60000条_CSV/`）；2026-12-04 只读核验结果为 6 份业务数据各 10000 行 / 44 字段、汇总表 60000 行 / 44 字段、数据字典 44 条 / 8 字段。
- **涉及文件**：`assets/demo/*.csv`（或配置引用现有目录，不复制）、`assets/demo/manifest.json`、`scripts/verify_demo_assets.py`、`tests/golden/demo_questions.json`、`tests/golden/demo_answers.json`、`frontend/src/components/DemoAssetDialog.vue`、`tests/integration/test_demo_assets.py`。
- **旧代码复用情况**：REMOVE 旧 Disney 数据生成器和 200 行 Markdown 生成方案；不迁移、不重新生成模拟数据；仅借鉴固定种子与字段设计思路。
- **实现方案**：只读扫描现有文件，生成含文件名、行数、字段数、编码和 SHA-256 的 manifest；导入后 6 集独立可选，汇总表可独立单表查询，数据字典仅说明/预览；黄金问题只覆盖单表可答场景，答案由独立计算和人工抽查建立。
- **测试要求**：文件数量与命名、行列数、字段完整性、编码/BOM、重复与空值率、SHA-256 稳定性、去 Disney 扫描、数据字典禁查询、演示问题单表可答和独立答案抽查。
- **验收标准**：规模与结构符合 FR-060；原始 CSV 未被修改或覆盖；演示问题无需 JOIN；同源一致性只作为一致性证据，不宣称真实业务代表性或独立正确性；若核验发现不符，只报告差异并等待决定，不擅自重生成。
- **潜在风险**：现有字段命名/类型与指标定义不一致、质量分布不理想、汇总表与明细口径差异；这些都先形成差异报告，不通过修改原始文件“修好”数据。

### DP-019 工作区备份恢复与本地启动验证

- **对应需求**：NFR-002、NFR-006、NFR-007、NFR-008；SEC-002、SEC-006、SEC-007、SEC-011；AR-T18；TV-09/10/12。
- **开发目标**：实现元数据库、分析库和产物的受控备份/恢复、清洁 Windows 启动脚本和依赖/许可证检查，记录可供第十阶段编写正式文档的实测命令。
- **前置依赖**：DP-016、DP-017、DP-018。
- **涉及文件**：`services/backup_service.py`、`scripts/backup.ps1`、`restore.ps1`、`start.ps1`、`stop.ps1`、`check_dependencies.py`、`tests/integration/test_backup_restore.py`、`docs/progress.md`。
- **旧代码复用情况**：KEEP 不写 C 盘和配置先于导入经验；REPLACE 旧依赖清单、固定 `chdir` 和临时图片目录；不迁移缓存。
- **实现方案**：备份只写工作区 `backup/`；记录清单、版本和哈希；恢复先进入受控临时区并校验；PowerShell 5.1 启动后端静态前端；扫描锁定依赖漏洞和许可证；在 progress 中保存真实启动/恢复命令与结果。
- **测试要求**：从不同目录冷启动/停止、端口占用、进程异常、备份中断、哈希不符、恢复回滚、假密钥脱敏、锁文件过期、两次清洁安装和备份路径扫描。
- **验收标准**：清洁 Windows 环境按本轮实测命令可启动；恢复后关键记录/产物哈希一致；任何备份不写 C 盘；未实测平台明确标注，不声称已发布；正式 README、部署文档和第三方声明留待第十阶段。
- **潜在风险**：文件占用、恢复覆盖现有数据、PowerShell 执行策略、传递依赖许可证；恢复必须先备份当前状态并需用户确认，不能强制覆盖。

### DP-020 MVP 全量技术回归与发布候选验收

- **对应需求**：全部 P0 FR；NFR-001～NFR-009 的 MVP 适用项；BR-001～BR-020 的 MVP 适用项；AI-001～AI-012；SEC-001～SEC-010；EV-005/006/007/010/011 的硬门槛；EX-001～EX-020；HI-001～HI-008 的触发路径；AR-T01～AR-T18、UX-T01～UX-T23 的 MVP 适用项、TV-01～TV-12。
- **开发目标**：只补齐回归缺口并执行综合技术验收，不新增业务功能；形成真实发布候选结论或明确阻断清单。
- **前置依赖**：DP-001～DP-019 全部完成并有各自测试证据。
- **涉及文件**：`tests/e2e/`、`tests/security/`、`tests/performance/`、`tests/contract/`、`tests/regression/`、`docs/progress.md`、`docs/decision-log.md`；不提前替代阶段八 `08-test-plan.md` 和阶段九 `09-evaluation-report.md` 的正式评审。
- **旧代码复用情况**：REFACTOR Given-When-Then、PDCA 和负面经验；旧项目自测结果一律不作为 DataPilot 通过证据。
- **实现方案**：按需求追溯矩阵执行单元、集成、API、浏览器、安全、异常和性能测试；真实模型测试与确定性测试分组；所有重试和失败保留；性能只记录基线并对比已确认初始目标。
- **测试要求**：P0 GWT 全量执行；危险 SQL/越界/有依据回答/图表/导出硬门槛；Chrome/Edge 最近两个主版本；10000 行 44 字段上传与简单聚合基线；全部 EX/HI 路径；失败可复现。
- **验收标准**：没有未披露的 P0 阻断；任何未达标项都阻止“MVP 已完成”声明并进入偏差清单；真实命令、输出、环境和重试次数齐全；不用删除测试或降低预期制造通过。
- **潜在风险**：环境差异、浏览器偶发失败、小样本模型波动、历史遗留缺陷集中暴露；阶段八/九仍需分别形成正式测试和 AI 效果评估，不提前宣称发布。

---

## 7. 需求覆盖与后续版本边界

### 7.1 MVP 覆盖摘要

| 能力 | 主要任务 | 验收追溯 |
|---|---|---|
| 数据接入/质量/切换 | DP-004、DP-010、DP-011 | FR-001～006、EX-001～004/017、UX-T01～03/20 |
| 指标 | DP-012 | FR-010～012、BR-001/020、UX-T06 |
| 提问/澄清/多轮/拒答 | DP-005、DP-008、DP-013 | FR-020～024、AI、HI、AR-T15 |
| 安全查询与执行 | DP-006、DP-007 | FR-030～032、SEC、AR-T04～08 |
| 表格/截断/证据/SQL | DP-007～DP-009 | FR-040/043/050/051、AR-T08～10 |
| 图表/导出 | DP-015、DP-016 | FR-041/044、EV-010/011、AR-T12 |
| 执行记录 | DP-008、DP-017 | FR-052、UX-T23 |
| 演示资产 | DP-018 | FR-060、BR-018/019、AR-T03；资产由用户生成，只核验与接入 |
| 部署/备份/综合验收 | DP-001、DP-019、DP-020 | NFR、SEC、AR-T18、TV |

### 7.2 明确不在当前 20 个 MVP 开发任务中

- V1.1：FR-004 字段类型手动修正、FR-007 删除上传数据、FR-013 五类指标模板、FR-033 一次自动重试、FR-053 用户反馈、FR-061 独立参数配置能力的版本化完善；其中 DP-001 的基础安全配置不等于提前完成整条 FR-061。
- V1.2：FR-025 推荐问题（2026-12-09 杂项小轮已实现，DP-059~062）、FR-042 图表手动切换（2026-12-09 杂项小轮二已实现，DP-063~066）、FR-045 复制结果（2026-12-09 杂项小轮三已实现，DP-067~069）、FR-054 审计导出 + FR-014 指标版本与审计（2026-12-09 信任层收口小轮已实现，DP-070~077）。
- 后续：~~本地 MySQL 数据源~~（FR-067 已实现）、~~多表 JOIN~~（V1.2 已实现）、~~多用户、权限体系~~（V2.0 协作迭代已启动，见文末「V2.0 权限与协作开发计划」）、预测/因果和自动图表推荐。
- 这些需求不在 MVP 界面放置可操作占位按钮；待 MVP 验收后另行拆任务，不把 P1/P2 偷偷塞入当前任务。
- 第八阶段正式测试计划、第九阶段 AI 效果评估、第十阶段 README/部署文档/项目复盘均按阶段审批单独开展；DP-019/DP-020 只保存开发期实测证据，不提前宣称这些阶段成果完成。

---

## 8. Prompt（提示词）管理与版本化

### 8.1 目标与目录

提示词作为**受版本管理的源码文件**，不散落在 Python 业务代码、数据库或前端中。模型调用只能通过 PromptRegistry 读取指定版本。

```text
prompts/
  registry.yaml                  # 唯一注册表：ID、版本、文件、状态、哈希
  intent/parse_intent.v1.md      # 问题 → AnalysisIntent
  clarification/clarify.v1.md    # 缺失信息 → 澄清问题
  explanation/explain.v1.md      # 受限结果摘要 → 解释
  shared/safety_rules.v1.md      # 复用的安全与拒答规则片段
```

`registry.yaml` 每条至少包含：`prompt_id`、`version`、`file`、`schema_version`、`model_family`、`status`（active/deprecated）、`sha256`、`changelog`、`updated_at`。

### 8.2 版本规则

1. `prompt_id` 稳定，版本按 `v1`、`v2` 递增；**已发布版本只读，不原地修改**。
2. 任何文字、变量或规则变化都必须新建版本文件并在注册表切换 active，旧版本保留用于回滚与复现。
3. 同一提示词对不同模型需要差异时，新建独立文件或版本，不按模型在代码里临时拼字符串。
4. 回滚只需把注册表指回旧版本，不改业务代码。
5. 每次运行固化 `prompt_id`、`version`、`sha256`，后续改提示词不能改变历史运行的证据口径。

### 8.3 调用链与边界

```text
用户问题 + 当前数据集必要目录
  → PromptRegistry 读取 active 版本并校验哈希
  → ModelGateway 调用模型
  → 结构化输出由服务端 Schema 复验
  → QueryBuilder / QueryPolicy / QueryWorker 执行
```

- 提示词只负责“理解问题”和“组织解释”，**不承担安全边界**；禁止 SQL、越权、JOIN 仍由程序和策略层拒绝。
- 提示词文件不得包含 API Key、真实数据、绝对路径、数据库连接或日志内容。
- 不把完整 CSV、完整数据库或其他会话发送给模型。
- MVP 不做后台提示词编辑器、数据库热更新或运行时随意改词；避免无审计变更。

### 8.4 测试与发布门槛

- 单元测试：注册表结构、重复 ID、缺失文件、哈希不符、无 active 版本、非法状态。
- 契约测试：模板变量渲染、输出 Schema 与注册表声明一致。
- 回归测试：提示词版本变更必须运行黄金问题集（TV-03 相关子集），记录新旧版本差异；未通过不得切换 active。
- 真实模型实验记录 `prompt_id/version`、模型 ID、Token、费用和原始输出，不能只记录“用了某个 Prompt”。

### 8.5 任务归属

| 任务 | Prompt 相关职责 |
|---|---|
| DP-005 | 建立 PromptRegistry、首个意图/澄清/安全规则版本和注册表测试 |
| DP-013 | 澄清与多轮提示词变更按新版本提交，不改 v1 |
| DP-014 | 解释提示词单独版本化；解释失败降级逻辑在程序侧 |
| DP-020 | 按最终 active 版本跑全量回归，记录版本清单 |

---

## 9. 首个开发任务审批卡

### 建议批准：DP-001

**本轮只做：**

1. Python/uv/FastAPI/pytest 最小后端工程骨架和锁定策略。
2. 工作区目录、回环地址、非敏感配置和日志白名单。
3. 从 Windows 环境变量读取密钥的“存在性检查”，不读取展示真实值。
4. 配置与路径安全的 TDD 测试及真实红—绿记录。

**本轮明确不做：**

- 不实现上传、Excel、数据库业务表、模型调用、SQL、QueryWorker、前端页面和导出。
- 不复制旧项目代码，不生成完整演示资产。
- 不执行真实收费模型请求。
- 不宣称 TV-01/TV-10/TV-12 全部通过，只完成 DP-001 对应子集。

**等待确认：**是否批准按上述范围实施 DP-001？在明确批准前，不创建工程代码或测试代码。

---

# V1.2 多数据集联合分析开发计划（DP-052～DP-058）

> 输入依据：[03-PRD.md](./03-PRD.md) §8.9、[04-UX-design.md](./04-UX-design.md) §15、[05-architecture.md](./05-architecture.md) §17、[06-tech-selection.md](./06-tech-selection.md) §14。已确认决策：DEC-20261208-50～55（Q1～Q17 全部按建议）。执行纪律：每任务 SpecDD 规格 + TDD 先红后绿 + 真实测试证据；**本计划经负责人批准后才动代码**；不重写产品、不扩范围。
>
> 总测试基线（开发前）：全量 913 passed 零失败、AI 黄金集 30/30 @ v8。V1.2 结束门槛：全量回归零失败 + 跨表黄金集达标（评估口径阶段九定稿）+ TV-13～15 通过。

## DP-052 迁移 0008 与关联声明内核

- **目标**：迁移 0008（`dataset_relations`/`session_dataset_scope`/`run_dataset_scope`，含 UNIQUE/CHECK/FK）+ 关联声明服务内核（校验列存在、类型兼容（数值/文本/日期三类）、防重复、防自关联、≤3 表约束）+ scope 登记（1 主 ≤2 joined）+ `delete_dataset_cascade` 级联扩展（BR-045）。
- **复用**：版本化校验和迁移机制、DatasetRepository 级联框架、DatasetService 删除链路。
- **验收**：迁移成功/失败原子回滚；历史 run 无 scope 行可读（TV-13 子集）；声明校验矩阵（合法/列不存在/类型不兼容/重复/自关联/超限）全绿；删除数据集后三张新表零残留。
- **测试**：迁移测试 + 仓储/服务单测（正常/异常/边界），TDD 先红后绿；变异检查至少 1 处。

## DP-053 关联声明 API 与前端

- **目标**：`GET/POST/PUT/DELETE /api/v1/datasets/{id}/relations`（双重校验、错误码 EX-040 口径）+ 数据集详情「关联关系」区块 + C-06 声明弹窗（类型兼容过滤、重复提示、删除二次确认含 EX-044 级联提示）。
- **复用**：api/datasets.py 路由模式、错误码体系、DatasetDetail 组件、ElMessageBox 风格。
- **验收**：UX-T24～T26、UX-T30 对应接口级验收；前端 `npm build` 通过；实机清单（声明/查看/修改/删除/级联提示）。
- **测试**：集成测试（路由/校验矩阵/404/409/级联）+ 存量删除链回归；TDD 先红后绿。

## DP-054 意图 JSON v3 与提示词版本

- **目标**：`AnalysisIntent` 增加 `dataset_refs`/`relation_refs`（schema_version v3）+ 校验链（结构→范围→引用）+ 意图解析提示词 **v9**（新增关联引用规则区块，其余结构与 v8 一致）；PromptRegistry 登记 + SHA-256 + active 切换。
- **复用**：Pydantic 双重校验、PromptRegistry 版本化机制、黄金回归脚本。
- **验收**：结构校验拒绝未知/越界引用；黄金回归（30 存量）@ v9 全通过后才切 active；边界用例（引用未声明 relation_id → 拒绝）先定死期望再回归（记忆约束：边界语义先入黄金集）。
- **测试**：契约测试（schema）、黄金回归真实跑（记录 prompt_id/version/sha256）；不以"提示词看起来更好"替代回归。

## DP-055 查询编译与策略校验

- **目标**：QueryBuilder Core `join()` 受控编译（标识符来自 ExecutionCatalog、值绑定参数、count 双 SQL 不变）+ QueryPolicy AST 5 条 JOIN 白名单规则 + `JOIN_NOT_DECLARED`/`JOIN_NOT_SUPPORTED` 错误码 + ExecutionCatalog `relation_id` 映射。
- **复用**：SQLAlchemy Core builder、SQLGlot 策略层、field_id hash 体系。
- **验收**：TV-14（独立计算器对照，**不自证**）+ TV-15 负面集（方向交换/别名/子查询/非等值/缺 ON/多谓词/未声明表 100% 拒绝，合法变体不误拒）；单数据集路径回归零影响。
- **测试**：编译快照测试 + 策略矩阵测试 + 变异检查（废除 ON 等价校验必须被抓出）。

## DP-056 会话范围与前端接线

- **目标**：会话创建带数据集范围（API 扩展）+ 数据集范围选择器（UI-C13：主数据集 + 关联勾选、上限置灰、无关联空态）+ 跨域引导卡（UI-C14，UX §15.3 文案）+ 执行中禁改范围。
- **复用**：会话创建链路、澄清卡交互模式（点选/引导入口）、前端状态判断（终态列表）。
- **验收**：UX-T27、UX-T28、UX-T31；引导卡不计澄清轮次（Q11=A，BR-012 轮次计数不变）；`npm build` 通过。
- **测试**：接口集成 + 前端实机清单；TDD 先红后绿。

## DP-057 联合查询端到端

- **目标**：编排器接线（意图 v3 → 范围/引用校验 → 编译 → 策略 → 执行 → 核对）+ 证据面板多表展示（来源列参与数据集、JOIN 条件业务语言行、SQL 与声明逐字对应）+ result_hash 多表覆盖 + 导出/图表沿用 + EX-041/042 引导与拒答分流。
- **复用**：RunState 状态机、同源校验、证据契约、解释降级/图表降级、审计事件。
- **验收**：UX-T29（结果/证据/导出与单表同轨、SQL JOIN 条件与声明逐字一致）；EX-043 超时/截断口径；解释降级不改变查询状态；前端不伪造状态（沿用既有断言）。
- **测试**：端到端集成（FakeGateway）+ 独立计算器对照 + 存量全链回归。

## DP-058 回归、评估与文档收口

- **目标**：全量回归（零失败）+ 跨表黄金用例扩充（入黄金集，独立于调优数据）+ AI Evals（跨表意图/引用正确性，按阶段九口径）+ TV-13～15 记录 + 文档同步（PRD/UX/架构/选型/测试计划/README/progress/decision-log/17 文档 §9 回填）+ 实机点验清单。
- **验收**：全量 913+ 新增零失败；黄金集存量+跨表全部达标未退化；TV-13～15 有真实记录；不虚构成绩、不只挑好案例。
- **测试**：回归全量 + 黄金回归真实调用记录（含 prompt 版本/哈希）。

## 任务依赖与顺序

```text
DP-052（数据内核）
  ├─→ DP-053（声明 API/前端）
  └─→ DP-055（编译/策略）← DP-054（意图 v3/提示词 v9）
          └─→ DP-056（范围/前端）→ DP-057（端到端）→ DP-058（收口）
```

- 顺序执行，每任务完成后输出修改文件、真实测试证据与验收结论，**等负责人确认后再进入下一任务**（PDCA）。
- DP-054 提示词变更必须完成黄金回归才切 active；失败不得切换（记忆约束）。

## V1.2 进度（2026-12-09 更新，验收细节见 specs/18-v1.2-specdd.md）

| 任务 | 状态 | 验收摘要 |
|---|---|---|
| DP-052 关联声明内核 | ✅ 完成 | 23 测试绿 + 变异检查；迁移 0008 三新表 |
| DP-053 声明 API/前端 | ✅ 完成 | 12 测试绿 + 实机点验通过 |
| DP-054 意图扩展/提示词 v9 | ✅ 确定性部分完成 | 11 测试绿；v9 登记 deprecated；黄金回归按"API 攒批"策略并入 DP-058 |
| DP-055 JOIN 编译/策略 | ✅ 完成 | 34 测试绿 + 变异检查；去重计数口径 |
| DP-056 范围/前端 | ✅ 完成 | 13 测试绿 + 变异检查 + 实机点验通过 |
| DP-057 联合查询端到端 | ✅ 完成 | 11 测试绿 + 变异检查；全量 1015 passed |
| DP-058 回归/评估/收口 | 🔄 进行中 | 文档同步→跨表黄金用例→批量 API 轮（v9 回归+对照+切 active）→真机验收→收口 |

> 全量基线：**1015 passed 零失败**（DP-057 验收时点）。
- 全程不降低既有测试断言、不删除测试；误拒/失败进负面集如实记录。

## V1.2 杂项小轮：FR-025 推荐问题（DP-059～DP-062，2026-12-09）

> 增量规格与验收证据见 [19-increment-prd-fr025-suggested-questions.md](../specs/19-increment-prd-fr025-suggested-questions.md)。

| 任务 | 状态 | 验收摘要 |
|---|---|---|
| DP-059 推荐问题生成内核 | ✅ 完成 | TDD 先红后绿，15 单测绿（模板矩阵/降级/防漂移/确定性） |
| DP-060 API 端点 | ✅ 完成 | TDD 先红后绿，5 集成测试绿（契约/404/空素材/BR-049 点击等价） |
| DP-061 前端标签区 | ✅ 完成 | npm build 通过 + 实机清单 5 项全过（1 次模型调用） |
| DP-062 回归/黄金集/文档 | ✅ 完成 | 全量 **1043 passed 零失败**；黄金集 36→39 题（S-001~003，执行并入批量 API 轮） |

> 本小轮零提示词变更、零数据库迁移、零 API 成本（仅实机点击 1 次）。

## V1.2 信任层收口小轮：FR-054 审计导出 + FR-014 指标版本与审计（DP-070～DP-077，2026-12-09）

> 增量规格与验收证据见 [22-increment-prd-fr054-fr014-audit.md](../specs/22-increment-prd-fr054-fr014-audit.md)。Q1～Q6 负责人拍板全按推荐（均 A）。

| 任务 | 状态 | 验收摘要 |
|---|---|---|
| DP-070 指标变更留痕内核 | ✅ 完成 | TDD 先红后绿；迁移 0009 `metric_revisions` 表 + 创建/更新/删除挂钩留痕 + 数据集级联清理；7 集成测试绿 |
| DP-071 指标历史查询 API | ✅ 完成 | TDD 先红后绿；版本列表 + 旧版本快照 2 端点；5 契约测试绿（含删除后历史保留） |
| DP-072 前端变更历史入口 | ✅ 完成 | MetricsView 历史抽屉（版本列表/旧版本快照/前后对比）；npm build 通过 + 实机清单 4 项全过 |
| DP-073 run 固化指标版本 | ✅ 完成 | TDD 先红后绿；语义快照记 revision + 证据面板标注「指标版本 v{n}」；3 测试绿 + 实机 2 项全过（历史 run 冻结 v2 实证） |
| DP-074 审计导出内核 | ✅ 完成 | TDD 先红后绿；时间范围/脱敏/确定性/JSON+CSV 双文件原子落盘；5 集成测试绿 |
| DP-075 审计导出 API | ✅ 完成 | TDD 先红后绿；触发/下载 2 端点 + 路径逃逸防护；3 契约 + 7 安全测试绿 |
| DP-076 前端审计导出入口 | ✅ 完成 | RunHistoryView 时间范围选择 + 导出/下载；npm build 通过 + 实机清单 4 项全过 |
| DP-077 回归/评估/收口 | ✅ 完成 | 全量 **1091 passed 零失败**（基线 1068+23）；AI Evals 结论登记（零 AI 链路改动）；文档同步 |

> 本小轮零提示词变更、零 AI 调用（实机 1 次模型调用仅用于证据面板验证）；`exports/audit/` 双文件落盘复用受控文件存储与原子写入。

## DP-078 模型错误映射修复（2026-12-09，排障伴随小任务）

- 范围：ModelConfigurationError（鉴权/配置失败）→ 稳定错误码 MODEL_CONFIG_ERROR + 脱敏固定文案 + API「下一步建议」，不再混入 INTERNAL_ERROR（DEC-20261209-66）。
- 验收：TDD 3 用例先红后绿（映射正确、不泄漏原始异常、建议文案覆盖）；全量 1094 passed 零失败。
- 同日运维项：模型统一走 token-plan 专用端点（.env 固化 Base URL/模型 ID，密钥在 Windows 环境变量）；本轮测试数据已清理。

## FR-065 评估看板增量（DP-079～DP-084，2026-12-09）

> 增量规格与验收证据见 [23-increment-prd-eval-dashboard.md](../specs/23-increment-prd-eval-dashboard.md)。Q1～Q4 负责人拍板全按推荐（均 A，DEC-20261209-67）；实现中口径补充见 DEC-20261209-68。

| 任务 | 状态 | 验收摘要 |
|---|---|---|
| DP-079 运行质量+反馈统计内核 | ✅ 完成 | TDD 先红后绿；`EvaluationRepository` 只读聚合（分组/成功率/耗时/错误码/截断率/Prompt 版本/重试/覆盖率/有用率/原因分布），分组终态以状态机为唯一权威；32 测试绿 |
| DP-080 评估看板 API | ✅ 完成 | TDD 先红后绿；GET /evaluations/dashboard（时间归一化、非法范围 400 INVALID_TIME_RANGE、空数据 200 全 0/null、脱敏只读）；4 契约测试绿 |
| DP-081 评估登记 | ✅ 完成 | TDD 先红后绿；迁移 0010 `eval_summaries`（append-only）+ POST /evals/import（缺项列全 400 零残留、重复 409）+ GET /evals 分页 + 看板门槛对比（100%/100%/≥95%）；13 测试绿（含 FR-007 删除联动） |
| DP-082 前端评估页 | ✅ 完成 | EvaluationView 三区块分区标注口径 + HTML-CSS 条形分布 + 口径可折叠 + 全部/近 7/30 天筛选 + 空态；/eval 路由 + 导航「评估」tab；npm build 通过 |
| DP-083 实机验收 | ✅ 完成 | API 层验收全过（导入/重复/缺项/注入/门槛卡）；浏览器走查 4 项 PASS；空态由契约测试覆盖 |
| DP-084 文档同步+回归+提交 | ✅ 完成 | 全量 **1143 passed 零失败**（基线 1094+49）；文档同步 23/03/04/05/07/09/decision-log/progress；分批本地提交（无 remote 暂不推送） |

> 本小轮零提示词变更、零 AI 调用（结论登记制）；AI 链路零改动；看板分布图用轻量 HTML-CSS 条形，未新增图表库。

## FR-066 更丰富的多轮分析增量（DP-085～DP-090，2026-12-09）

> 增量规格与验收证据见 [24-increment-prd-multiturn-analysis.md](../specs/24-increment-prd-multiturn-analysis.md)。Q1～Q4 负责人拍板（DEC-20261209-69）：Q1=A 仅最近 1 轮上下文、Q2=A 做历史面板、Q3=B 澄清结构化应答同 run 恢复、Q4=A 升级提示词 v11+黄金回归；澄清解析走路线乙（结构化重解析，不接 DP-013）DEC-20261209-70；走查发现与处置 DEC-20261209-71。

| 任务 | 状态 | 验收摘要 |
|---|---|---|
| DP-085 上下文构建（context_json 接通） | ✅ 完成 | TDD 先红后绿；`ContextBuilder`（previous 白名单摘要 + clarifications 块、仅最近 1 轮）+ `get_last_intent_run` + 编排接线 + turn 快照 + `context.degraded` 事件；13 测试绿（含 EX-064/065 降级） |
| DP-086 提示词 v11 + 黄金回归 | ✅ 完成 | v11 = v10 逐字 + 两节多轮规则（sha256 5cad599d…587d7）；黄金集 39→47（T-001~T-008）；评估器注入 context + 修复 RowsMeasure AttributeError；真实回归 **45/47=95.7%**（结构 100%/拒答 100%/存量 30/30）达标切 active，v10 deprecated |
| DP-087 会话历史 API | ✅ 完成 | TDD 先红后绿；GET /sessions/{id}/turns（脱敏/分页/404）6 契约测试；前端 `listTurns`；实机验证 total/序号/可用性正确 |
| DP-088 前端历史面板 + 澄清卡改造 | ✅ 完成 | 历史面板（状态徽标）+ 回看弹窗（ResultTable + 来源口径摘要）+ 澄清卡结构化提交（DP-027 文本拼接下线）；npm build 通过；UI 走查历史/回看 PASS |
| DP-089 澄清结构化应答 + 同 run 恢复 | ✅ 完成 | TDD 先红后绿；`ClarificationService`（BR-079）+ `resume_clarification`（PENDING_CLARIFICATION→PARSING、轮次累计、>2 轮 REFUSED(NEED_MORE_INFO)）+ POST /runs/{id}/clarify（404/409/422）；18 测试绿 |
| DP-090 回归 + EV-009 + 文档 + 提交 | ✅ 完成 | 全量 **1186 passed 零失败**（基线 1143）；API 实机走查全过（追问继承/澄清同 run 恢复/HISTORY）；EV-009 基线 8/9 登记（09 §18.2）；文档同步 03/04/05/07/09/24/decision-log/progress；分批本地提交（无 remote 暂不推送） |

> 本轮动提示词（v11），黄金回归为切 active 硬门禁（45/47 达发布门槛：结构 100%/拒答 100%/综合 ≥95%）；已知偏差（X-003、T-004、kind 波动缺口）如实登记 09 §18.3 / DEC-20261209-71，未以降门槛方式吸收。

### 追加：澄清问题硬化（DP-091，2026-12-10，DEC-20261209-72 方案 A）

| 任务 | 状态 | 验收摘要 |
|---|---|---|
| DP-091 澄清问题强制可点选 | ✅ 完成 | TDD 先红后绿；`evaluate_model.py` 新增 `clar_questions_answerable` 结构门禁（4 用例红→绿）；parse_intent **v12**（每问 single_choice 禁 text + option_ids 非空 + 仅凭选项可回答）；黄金回归 47 题 45/47 与 v11 持平零劣化、**可点选检查 8/8** 达标只改指针切 active（v11 deprecated 可回滚）；实机 4 问全带选项→同 run 恢复 SUCCEEDED（prompt_version=v12）；UI 点选提交链路验证通过；DEC-20261209-71 的 kind 波动缺口闭环 |

---

# V2.0 权限与协作开发计划（DP-113～DP-124，2026-12-10，完整迭代阶段七）

> 需求基线：[03-PRD.md](./03-PRD.md) §8.10（FR-069~073、BR-122~129、SEC-012~017、EX-046~051、TC-COL-01~10）；架构基线：[05-architecture.md](./05-architecture.md) §20；选型基线：[06-tech-selection.md](./06-tech-selection.md) §17（DEC-20261210-91~98）。
>
> **逐任务 SpecDD+TDD 审批实现**：每个任务开工前先出 SpecDD 规格卡（需求编号/输入输出/业务规则/异常与安全边界/验收标准）+ TDD 测试设计（覆盖对应 TC-COL/AR-T/UX-T 项，含正常/异常/安全/边界），负责人审批后才写业务代码；测试先红后绿，真实记录结果。**一次只审批一个任务**。

## 任务依赖与顺序

```text
DP-113 迁移 0012/0013（表结构 + 存量归属）
  → DP-114 AuthService/SessionService 内核（scrypt/锁定/会话/首登改密）
  → DP-115 鉴权横切（AuthMiddleware + RbacGuard + OwnershipGuard）
  → DP-116 归属过滤穿透仓储层 ─┐
  → DP-117 AuditService 审计链路 ─┤（可并行，依赖 115）
  → DP-118 登录/账号管理 API（含锁定并发防绕过）
  → DP-119 审计查看 API（仅管理员）
  → DP-120 前端 P-00 登录页 + 路由守卫 + 用户菜单
  → DP-121 前端 P-07 账号管理页
  → DP-122 前端 P-08 审计日志页 + 既有页面改造（归属标签/隐藏无权限入口/指标变更人）
  → DP-123 共享设置交互 + 乐观并发冲突提示（EX-050）
  → DP-124 存量迁移实机 + 局域网部署 + 全量回归收口
```

| 任务 | 范围 | 验收门槛（TDD/实测） |
|---|---|---|
| DP-113 迁移 0012/0013 | users/user_sessions/audit_logs 建表 + datasets 加 owner_user_id/visibility 列 + 存量归属回填（幂等、DOWN 可回滚、迁移前自动备份） | AR-T24：重复执行幂等、回滚可恢复、存量不丢；TC-COL-10 |
| DP-114 AuthService/SessionService 内核 | scrypt 哈希（N=2^17/r=8/p=1、maxmem 256 MiB、自描述串）、登录失败 5 次锁 10 分钟（原子计数）、会话签发/校验/吊销（8 小时、token_hash）、首登强制改密 | TV-16（实机耗时实测 <1s）、TC-COL-08/09；先红后绿 |
| DP-115 鉴权横切 | AuthMiddleware 401（EX-047）+ RbacGuard 403（EX-048）+ OwnershipGuard；所有业务路由统一挂依赖，接口清单全覆盖测试 | AR-T19/AR-T20：全接口鉴权无遗漏、权限矩阵全组合越权拦截 100% |
| DP-116 归属过滤穿透仓储层 | MetadataRepository actor 过滤（列表过滤 + 单点 404/403 + 写校验 owner/管理员）；可见≠可改 | AR-T21、TC-COL-05/06；FR-072 三条 GWT |
| DP-117 AuditService 审计链路 | 关键操作留痕（成功/失败均记）、脱敏、敏感操作 fail-closed、普通操作放行记错、审计无改删通路 | AR-T22/AR-T23、TC-COL-07；EX-051 |
| DP-118 登录/账号管理 API | api/auth.py（登录/登出/改密）+ api/users.py（账号创建/停用/启用/重置/角色，仅管理员）；停用即会话失效、运行中任务终止（EX-049） | TC-COL-01/02/03；TV-18（并发失败不绕过阈值） |
| DP-119 审计查看 API | api/audit.py（列表/筛选，仅管理员；本期无导出，D-UX3） | TC-COL-07 部分；非管理员 403 |
| DP-120 前端登录页 P-00 | 登录/锁定提示/首登改密流程；路由守卫（未登录跳 P-00）；全局用户菜单（改密/登出）；401 全局引导 | UX-T40~T42；npm build + 实机清单 |
| DP-121 前端账号管理 P-07 | 账号列表/创建/停用启用/重置/角色分配；仅管理员可见（D-UX2） | UX-T43；npm build + 实机清单 |
| DP-122 前端审计页 P-08 + 既有页面改造 | 审计列表/筛选（只看不导出）；数据集归属/共享标签；无权限入口隐藏（D-UX1/2）；指标变更人取真实账号 | UX-T44~T46；npm build + 实机清单 |
| DP-123 共享设置 + 并发提示 | 私有/团队共享切换（owner/管理员）；乐观并发冲突提示"已被他人修改请刷新"（EX-050） | UX-T47、AR-T25 后半；TC-COL-06 |
| DP-124 迁移实机 + 部署 + 收口 | 存量迁移实机演练（备份/回滚实证）；DATAPILOT_BIND_HOST 局域网绑定 + 防火墙步骤 + 部署文档明示 HTTP 窃听风险（SEC-017）；全量回归 + TC-COL/UX-T40~47/TV-16~18 汇总 | 全量回归零失败；AR-T25、TV-17（Cookie 实证）；docs 同步 |

## 统一约束（继承 §0.1 DoD，一条不放松）

1. 零提示词变更、零 AI 链路改动（权限协作全部是确定性程序逻辑）。
2. 安全不变式逐任务回归：QueryWorker 三层只读、15 秒/500 行、密钥剥离、备份只写 `backup/`。
3. 新增测试全部 TDD 先红后绿；不以"测试文件已生成"代替"测试已通过"。
4. 会话令牌/口令不进日志、不进错误响应、不进前端持久化（Cookie 除外，HttpOnly）。
5. 迁移可重复可回滚；不删历史运行记录与审计。

## 首个任务审批卡

### 建议批准：DP-113 迁移 0012/0013

- **为什么是它**：users/sessions/audit_logs 表与 datasets 归属列是全部后续任务（登录、鉴权、审计、前端）的数据地基，无表则无从开发；且迁移类任务风险（存量数据）最早暴露最早兜底。
- **范围**：迁移 0012（建表+加列，只增不改）、迁移 0013（存量归属回填，幂等+DOWN）、迁移前自动备份到 `backup/`。
- **验收**：AR-T24 + TC-COL-10（重复执行幂等、回滚可恢复、存量数据不丢）；先出规格卡与测试设计审批，再 TDD 实现。
- **影响范围**：仅迁移文件与迁移测试；不改任何业务代码。

---

## 增量执行记录：DP-128 第二轮 AI 响应优化（2026-12-11）

- **需求**：FR-074 AI 结果解读按需生成；首查只保留程序摘要与图表，减少无效 explanation 模型等待。
- **实验项**：简单意图确定性准入 + 首次调用可选 `disable_thinking`，默认关闭；不更换模型、不引入消息队列或新付费服务。
- **实施顺序**：先补规格与按需解释失败测试，再实现 GET/POST、权限、复用、同进程单飞和前端状态；随后完成分类器、网关参数兼容与性能脚本口径测试；最后执行真实模型小样本、HTTP 对照、浏览器验收和全量回归。
- **交付状态**：按需解释已完成；快速路径代码与配置保留但经负责人确认默认不启用；active 提示词仍为 v14。
- **验收证据**：见 `docs/08-test-plan.md` §11A、`docs/09-evaluation-report.md` §26、`docs/decision-log.md` DEC-20261211-128 与 `docs/progress.md` 第 36 节。
- **后续候选（未排期、未承诺）**：扩大简单汇总题的重复样本后再评估是否启用快速路径；4 worker 实测已确认首次并发生成会重复调用、成功后并发复用为 0，如未来需要严格控制重复模型费用，再评估跨进程解释任务去重；前端组件测试框架可覆盖换 run 竞态，本轮以构建和真实 Chromium/WebKit 浏览器验收代替。
