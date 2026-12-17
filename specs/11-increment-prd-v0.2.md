# 11 本轮增量 PRD / Spec（V0.2 防回归加固）

- 文档状态：**待项目负责人确认**（确认前不得进入开发）
- 编写日期：2026-12-07
- 版本目标：V0.2「防回归加固 + 工程基线」（UI 改版、体验优化、AI 效果优化本轮全部暂缓）
- 输入依据：[03-PRD.md](../docs/03-PRD.md)（FR/NFR/BR/SEC/EV/EX 编号与规则）、[04-UX-design.md](../docs/04-UX-design.md)、[07-development-plan.md](../docs/07-development-plan.md)（DP 任务组织方式）、[09-evaluation-report.md](../docs/09-evaluation-report.md)、[10-project-retrospective.md](../docs/10-project-retrospective.md)、2026-12-07 用户反馈与修复记录（GBK 编码修复、limit 透传修复、README 停止命令修正）
- 编号规则：沿用 PRD §0.4 前缀体系；本轮交付任务沿用 DP 编号（DP-021～DP-024），每个任务给出 SpecDD（规格驱动开发）必备字段：需求编号、适用范围、输入输出、业务规则、异常与安全边界、验收标准，并同步给出 TDD（测试驱动开发）测试设计。
- 本文档为**增量 PRD**：只描述本轮变更，不重写产品 PRD；未涉及的既有需求（FR/NFR/BR/SEC/EV 全量）保持有效。

---

## 1. 当前问题、用户场景与本轮目标

### 1.1 当前问题（均有实证）

| # | 问题 | 证据 | 类别 |
|---|---|---|---|
| 1 | 用户指定的 `limit`（返回行数上限）曾被 QueryBuilder（SQL 生成器）硬编码 PROBE_LIMIT=501 忽略，`intent.limit`（结构化分析意图中的行数上限字段）全链路未透传（传递） | 2026-12-07 排查记录 + 修复 + 20 项回归测试；存量 535 项测试全绿期间该缺陷真实存在 | Bug（已修复）→ 测试缺口 |
| 2 | Windows 中文环境 QueryWorker（查询执行子进程）默认 GBK（中文 Windows 默认字符编码）输出，主进程按 UTF-8（通用字符编码）解码失败，查询被误标 FAILED（失败），前端长时间无响应 | 2026-12-07 用户反馈"系统响应缓慢"+ 排查记录 + 修复 | Bug（已修复）→ 测试缺口 |
| 3 | 项目无 Git（分布式版本控制工具）仓库，变更不可追溯、不可回滚；README 却含 `git clone` 指引 | `git status` 报 not a git repository（2026-12-07 实测） | 技术债务 |
| 4 | 文档基线漂移：README/复盘记录 535 项测试，实测 555 项；12-07 三项修复未回写 progress.md；DP-020 性能数值留有 `xxxx ms` 占位 | 2026-12-07 实测 555 passed vs 文档 535 | 技术债务 |
| 5 | Excel 工作表检查使用 pandas 已弃用 API `ExcelFile.parse`，产生 7 条 Pandas4Warning（pandas 库的弃用告警），pandas 升级大版本时可能失效 | 2026-12-07 测试实测 7 条警告，定位 [excel_parser.py](../src/datapilot/infrastructure/parsing/excel_parser.py) L156 | 技术债务 |

> 问题 1、2 同属一类根因：**"端到端字段/环境契约"没有被测试覆盖**——后端单元/集成测试全绿，但真实链路（Intent 字段透传、中文 Windows 环境）存在盲区。本轮以补测试为主，而非加功能。

### 1.2 相关用户场景

| 场景 | 描述 | 本轮关联 |
|---|---|---|
| S1 精确取数 | 业务用户提问"各渠道销售额，只看前 3 条"，期望结果恰好 3 行且截断状态正确 | 问题 1 直接影响；契约测试守护 |
| S2 中文 Windows 使用 | 用户在中文 Windows 10/11 上用一键脚本启动并提问（PRD NFR-006 目标平台） | 问题 2 直接影响；回归测试守护 |
| S3 可信核对 | 用户在结果出错时要求开发者定位与回溯修改历史 | 问题 3 影响开发与交付可信度 |
| S4 交付/演示 | 面试或演示时按 README 数字复现测试与性能结果 | 问题 4 影响交付可信度 |

### 1.3 本轮目标

1. **建立意图字段透传契约测试（契约测试：逐项验证程序接口之间数据约定的自动化测试）**，使 limit/order_by/filters 等字段的链路缺陷在测试期暴露（TD-1）。
2. **初始化 Git 版本控制基线**，使本轮及后续所有变更有历史可查、可回滚（TD-2，前置依赖）。
3. **完成文档基线对齐**，README/progress/复盘数字与实测一致（TD-3）。
4. **顺手修**：消除 pandas 弃用告警（TD-5）；核验 PNG 下载提示行为（BUG-1，代码核对已修复，转验证项）；导出产物保留策略待确认后决定是否处理（TD-6，见 §7 待确认）。

**非目标（本轮明确不做）**：UI 视觉改版与 UI 诊断、执行进度反馈（UX-2）、端到端时延测量（PERF-1）、ModelOutput schema（模型输出结构定义）简化与 DeepSeek 重评、评估扩样、explain（结果解释）评估、Playwright（浏览器自动化测试框架）E2E（端到端）测试、全部新功能（FR-004/007/011/013/033/053/061、多轮上下文 FR-023）。

---

## 2. 功能范围及非目标

### 2.1 本轮范围

| 任务编号 | 事项 | 类型 | 性质 | 优先级 |
|---|---|---|---|---|
| DP-021 | Git 版本控制基线 | 技术债务 | 新增（流程） | P0（前置） |
| DP-022 | 意图链路字段透传契约测试 | 技术债务 | 新增（仅测试） | P0 |
| DP-023 | 工程小修：pandas 弃用告警修复 + PNG 提示核验 + （待确认）导出产物保留 | 技术债务/Bug 验证 | 修改（最小） | P1 |
| DP-024 | 文档基线对齐 | 技术债务 | 修改（仅文档） | P1 |

### 2.2 明确不涉及的范围

- 不修改任何业务功能行为：查询语义、安全策略、状态机、API 契约、前端交互均不变。
- 不修改模型层：不改提示词（prompts/ 不动）、不改 ModelOutput schema、不新增模型调用；本轮**零 API 费用**。
- 不动历史数据：`data/`（数据库）、`exports/`（导出文件）、`backup/`（备份）不做删除或迁移。
- 不做 UI/UX 改版、不加新功能、不做性能优化。

---

## 3. 变更后业务流程、功能规则、输入输出与异常场景（SpecDD 规格）

### DP-021 Git 版本控制基线

- **需求编号**：DP-021（对应技术债 TD-2）
- **适用范围**：项目根目录 `e:\AI\AI-Portfolio\DataPilot` 的版本控制初始化，仅本地仓库，不接远程、不推送。
- **输入**：当前工作区全部文件；现有 [.gitignore](../.gitignore)。
- **输出**：本地 Git 仓库 + 首次基线提交（commit，一次版本存档）；`git log` 可查；`git status` 干净。
- **业务规则**：
  - G1 初始化 `main` 分支（主分支，代码的主干历史）。
  - G2 提交前校验 `.gitignore` 覆盖：`.env`（本地密钥文件）、`.venv/`（Python 虚拟环境）、`data/`、`exports/`、`logs/`、`backup/`、`experiments/`、`*.db`（数据库文件）、`backend.*.log`、`node_modules/`、`dist/`、`.screenshots/`、`scripts/_*`（临时脚本）——当前 .gitignore 已覆盖以上条目，校验通过即无需修改。
  - G3 **密钥零提交**：提交前扫描暂存区，确认无 `DASHSCOPE_API_KEY`/`DEEPSEEK_API_KEY`（大模型服务商的访问密钥）等真实密钥；`.env.example`（配置示例文件）允许提交。
  - G4 受控目录（data/exports/backup）下的运行数据**不进入版本库**，与"备份路径在工作区 backup/"的既定规则不冲突。
- **异常与安全边界**：
  - E1 发现疑似密钥/隐私内容 → 拒绝提交，报告并等待人工处理，不擅自改写文件内容。
  - E2 不执行任何 push/fetch/remote 操作；不使用 `--no-verify` 绕过钩子。
- **验收标准**：
  - Given 完成初始化与首次提交，When 执行 `git status`，Then 工作区干净、无未跟踪的运行数据。
  - Given 执行 `git log --oneline`，Then 可见基线提交记录。
  - Given 扫描暂存内容，Then 无任何真实密钥、无 `data/` `exports/` `backup/` 运行数据。
  - Given `git show --stat HEAD`，Then 提交包含 src/ tests/ frontend/ docs/ prompts/ scripts/ 等源码与文档。

### DP-022 意图链路字段透传契约测试

- **需求编号**：DP-022（对应技术债 TD-1；守护 FR-030 生成只读查询、FR-032 受限执行、BR-006 截断提示、BR-011 数字来自查询结果）
- **适用范围**：`AnalysisIntent`（模型输出的结构化分析意图）**全部字段**从意图对象 → QueryBuilder → 执行 SQL → ResultView（结果视图）→ 列名翻译的透传正确性。**不含**模型意图解析准确率（属 AI 效果评估，本轮不涉及）。
- **输入**：合成测试夹具（fixtures，固定内容、固定顺序的测试数据）+ 手工构造的 `AnalysisIntent` 对象。
- **输出**：两层自动化测试——①SQL 层断言（生成的 SQL 含预期子句/绑定参数）；②结果层断言（行数、截断标记、列名、result_hash 稳定性）。全部为测试代码，**无业务代码改动**。
- **业务规则（透传矩阵，依据 analysis_intent.py 字段定义）**：

| 字段 | 规格 | 验证点 |
|---|---|---|
| measure.kind=field | 6 种聚合 sum/avg/count/count_distinct/min/max | SQL 聚合函数正确；结果列名后缀（合计/平均/数量等）正确 |
| measure.kind=metric | 按指标定义展开 | 公式按定义展开，不临时改写口径（FR-030） |
| measure.kind=rows | 行数统计 | 不选任何字段做 count 聚合 |
| dimensions | 0～3 个 | 分组子句逐字段出现；>3 个被 Schema 层拒绝 |
| time_range.relative | value/unit/anchor | 时间过滤条件按锚点计算 |
| time_range.absolute | start/end | 边界日期闭区间正确 |
| filters | eq/ne/gt/gte/lt/lte/in/between 共 8 种操作符，多过滤 AND 组合 | 绑定参数逐值断言（值不得进入 SQL 字符串）；in/between 空列表被拒绝 |
| order_by | measure/dimension × asc/desc | 排序子句正确；measure 排序不得带 field_id |
| limit | None / 1 / 3 / 500 / 边界值 | None→LIMIT 501 探测；n→LIMIT min(n+1,501)；结果裁剪至 n 行并正确判定截断（2026-12-07 已实现，纳入矩阵防止复发） |
| dataset_id | 多数据集切换 | 切换后查询仅命中当前数据集内部表 |
| comparison | 保留字段恒为 null | 透传即"不启用"，SQL 无对比子句 |

- **异常与安全边界**：
  - T1 测试仅使用合成夹具，不接触 `data/uploads/` 真实上传数据。
  - T2 **测试有效性验证（变异检查）**：因本轮是对已实现功能补测试（无法按 TDD"先失败"流程走），每层测试至少抽取 2 个关键断言做临时变异（如故意改错期望值/临时改业务代码常量），验证测试确实会失败，验证后**完全还原**，变异不得残留、不进入提交。
  - T3 测试发现真实缺陷时：停止并报告，按缺陷流程修复业务代码并记录，**不得修改测试期望值迁就实现**（AGENTS.md 红线）。
- **验收标准**：
  - Given 透传矩阵全部用例，When 运行 `pytest tests/ -q`，Then 全部通过（存量 555 项 + 新增，零失败零跳过）。
  - Given 变异检查执行，When 注入变异，Then 对应测试变红（失败）；还原后变绿。
  - Given limit=3 的查询有 5 行匹配，When 执行，Then 结果恰好 3 行、truncated=true（截断标记）、result_hash 不含探测行。
  - Given filters 含非数值文本（如 N/A）参与 avg 聚合，When 执行，Then 数值守卫生效，结果与独立计算器（oracle）一致。
  - Given dimensions 超过 3 个或 in 过滤空列表，When 构造意图，Then Schema 层拒绝且报错信息可读。

### DP-023 工程小修

- **需求编号**：DP-023（对应 TD-5 / BUG-1 / TD-6）
- **适用范围**：仅以下三项，互不牵连，单项失败不影响其他项验收。

**（a）pandas 弃用告警修复（TD-5）**
- 输入输出：`list_worksheets()`（列出 Excel 工作表）接口签名与 `WorksheetInfo`（工作表信息对象）输出不变；仅内部把 `xls.parse(...)` 替换为 `pd.read_excel(...)` 等价调用。
- 业务规则：行为零变更——工作表名称、隐藏表标记、行列数估算逻辑保持一致；不改上限策略（10 万行/20MB）。
- 异常与安全边界：保留 defusedxml（防 XML 炸弹的解析防护库）扫描与 .xls 拒绝逻辑，不得回退。
- 验收标准（TDD：先写警告断言测试，先红后绿）：
  - Given 运行 Excel 相关测试，When 捕获告警，Then 无 Pandas4Warning（当前 7 条 → 0 条）。
  - Given 多工作表/隐藏表/单表夹具，When 列出工作表，Then 输出与修复前完全一致（对照既有断言全过）。

**（b）PNG 下载提示核验（BUG-1）**
- 代码核对结论（2026-12-07）：[AnalysisView.vue](../frontend/src/views/AnalysisView.vue) L35-L46 已实现"仅当 `png_artifact_id` 存在才展示 PNG 下载链接；无任何产物时提示'导出生成失败，请重试'"。DP-016 遗留问题 4 描述的行为**已不再存在**。
- 处理：降级为**实机验证项**（一次浏览器导出验证：有图表 run 显示 3 个下载链接、无图表 run 不显示 PNG 链接），无代码改动。

**（c）导出产物保留策略（TD-6）——待确认，默认暂缓**
- 现状：重复导出已按 (run, kind) 删旧建新（[export_service.py](../src/datapilot/services/export_service.py) `_create_artifact_record`），但**跨 run 的历史导出文件与记录永久保留**。
- 待确认项（§7）：A. 暂缓，随 FR-007（删除上传数据）一并做回收（推荐）；B. 本轮加"保留最近 N 个 run 导出"清理策略。在确认前该项**不开发**。

### DP-024 文档基线对齐

- **需求编号**：DP-024（对应 TD-3）
- **适用范围**：仅文档（README.md、docs/progress.md、docs/10-project-retrospective.md、docs/decision-log.md），不改代码。
- **输入**：实测数据（555 passed / 分类 363-126-40-13-13 / 性能四项 0.66s、9.2ms、35.0ms、4.8ms）+ 2026-12-07 修复记录。
- **输出与规则**：
  - README：测试数 535→555 及分类数字更新；"干净环境复现 535 in 62s"补注"2026-12-05 基线，12-07 后为 555"；`git clone` 指引与本地仓库现状一致。
  - progress.md：**历史 DP-001～DP-020 记录原文不改写**（保持证据口径）；新增"2026-12-07 勘误与修复记录"（编码修复、limit 修复、README 命令修正、555 计数）+ 本轮 DP-021～DP-024 完成记录。
  - 10-project-retrospective.md：测试数字处补勘误注（"535 为 12-05 口径，12-07 起 555"）。
  - decision-log.md：补录三条决策——limit 修复方案（动态 LIMIT min(limit+1,501) + user_limit 裁剪语义）、GBK→UTF-8 修复、本轮范围（UI 暂缓、防回归优先）。
  - DP-020 报告中 `xxxx ms` 占位：补注"以复盘 §6 数值为准"或回填实测值，消除占位。
- **异常与安全边界**：只补勘误与新记录，不删除历史结论，不修改历史测试结果表述。
- **验收标准**：
  - Given `pytest tests --collect-only -q` 计数，When 对照 README/progress/复盘，Then 数字一致（555）。
  - Given progress.md，When 查看 12-07 记录，Then 三项修复与本轮任务均有据可查。

---

## 4. 与现有功能及历史数据的兼容要求

| 维度 | 要求 |
|---|---|
| 业务行为 | 零变更。查询结果、安全拦截、状态机、错误码、API 响应结构与本轮前完全一致 |
| 存量测试 | 555 项存量测试必须全部保持通过；禁止删除测试、放宽断言、修改期望结果 |
| API 契约 | 无新增/修改/删除端点；前端无需配合改动（BUG-1 仅验证） |
| 历史数据 | `data/*.db`、`data/uploads/`、`exports/`、`backup/` 不删除不迁移；历史 run 记录、result_hash（结果指纹）口径不变；已导出文件继续可用 |
| 会话/多轮 | 上下文合并（context merge）行为不变 |
| 依赖 | 无新增第三方依赖；pandas 用法替换属同版本内 API 迁移 |
| 平台 | 仍限定 Windows 10/11 + Python 3.12；测试需在中文 Windows 环境执行通过（问题 2 的环境边界） |

---

## 5. 验收标准与必要的评估要求

### 5.1 整轮验收（正常 / 边界 / 失败场景）

| 类型 | 验收项 | 通过条件 |
|---|---|---|
| 正常 | 全量回归 | `pytest tests/ -q` 全绿：555 存量 + 新增契约/警告测试，0 failed 0 skipped |
| 正常 | 透传矩阵 | DP-022 矩阵 11 类字段全部有对应用例且通过 |
| 正常 | Git 基线 | `git log` 可见基线提交；`git status` 干净；无密钥入库 |
| 正常 | 文档一致 | README/progress/复盘数字 = 实测计数 |
| 边界 | limit 语义 | limit=1/500/None 三档行为正确；limit+1 超 501 时按 501 截断探测 |
| 边界 | Schema 拒绝 | dimensions>3、in 空列表、limit=0/负数/超上限均被拒绝 |
| 边界 | 中文环境 | 全量测试在中文 Windows（GBK 默认）下通过，无编码异常 |
| 失败 | 变异检查 | 注入变异后对应测试必须失败（证明测试有效），还原后恢复 |
| 失败 | 告警清零 | Excel 测试路径 Pandas4Warning 由 7 → 0 |
| 失败 | 红线 | 任何"改期望值迁就实现"的操作被禁止；发现真实缺陷走缺陷流程 |

### 5.2 评估要求（AI 效果 / 性能 / 成本）

| 维度 | 本轮安排 |
|---|---|
| AI 效果 | **本轮不涉及**（不调模型、不动提示词/Schema）。既有基线（qwen3.8-flash + Prompt v2：综合匹配率 100%（18/18））保持为对照口径；如未来动 prompt 或 schema，必须重跑 `evals/runners/evaluate_model.py` 回归 |
| 性能 | 查询层基线（2026-12-07 实测：60k 导入 0.66s、COUNT 9.2ms、GROUP BY 35.0ms、扫描+LIMIT 4.8ms）不变为对照。**DP-023(a) 前后各测一次 Excel 工作表检查耗时**（该场景现无基线——先测量再对比，不设门槛、不编数值）；全量测试耗时记录（当前基线 30.67s），异常放大（>2 倍）需解释 |
| 成本 | 本轮零模型调用，API 费用 ¥0；无新增运维成本 |

---

## 6. 测试设计（TDD，随规格同步生成）

| 任务 | 测试文件（拟） | 用例覆盖（正常/边界/异常/安全） |
|---|---|---|
| DP-022 | `tests/unit/test_intent_transmission_sql.py`（SQL 层）+ `tests/integration/test_intent_transmission_e2e.py`（结果层） | 正常：11 类字段逐项透传；边界：limit 三档、dimensions 3 个、时间闭区间、between 两端值；异常：Schema 拒绝 4 类非法输入；安全：绑定参数不含用户值字符串、数值守卫 |
| DP-023(a) | `tests/unit/test_excel_parser_warnings.py` | 正常：解析无 Pandas4Warning；边界：多表/隐藏表；异常：损坏文件仍抛 ExcelInspectionError |
| DP-023(b) | 无自动化（前端实机验证清单） | 有图表/无图表两个 run 的导出弹窗表现 |
| DP-024 | 无自动化（文档核对清单） | 计数一致性 4 处 |

> TDD 说明：DP-023(a) 严格"先红后绿"（警告断言先失败→修复→通过）；DP-022 为存量行为补测试，以变异检查（§3 T2）替代"先失败"步骤，并在完成记录中留存变异验证证据。

---

## 7. 尚待项目负责人确认的关键问题

| # | 问题 | 选项 | 建议 |
|---|---|---|---|
| Q1 | Git 首次提交是否执行？（AGENTS 规定提交需明确授权） | A. 允许本地 `git add` + `git commit`（不 push、不接远程） B. 只 init 不提交 | A（否则版本控制形同虚设） |
| Q2 | TD-6 导出产物保留策略 | A. 本轮暂缓，随 FR-007 删除功能做回收 B. 本轮实现"保留最近 N 份导出"清理 | A（本地单用户磁盘压力小，且保留策略与 FR-007 强相关，避免返工） |
| Q3 | BUG-1 核验结论 | A. 认可"代码已修复"，转实机验证项 B. 仍要求开发处理 | A |
| Q4 | progress.md 历史记录处理方式 | A. 历史原文不动 + 新增勘误与 12-07 记录（本 Spec 采用） B. 直接改写历史数字 | A（保持证据口径可追溯） |

> **大白话**：这份规格要你拍板四件小事——①让不让我在本地做第一次 Git 存档（不上传到任何网站）；②历史上导出的文件暂时不清理、以后跟"删除数据"功能一起回收，行不行；③"PNG 提示"那个问题代码里其实已经修好了，我只做一次实机确认、不写新代码，认可吗；④进度文档里过去的记录不改写、只在后面补勘误，认可吗。四件都点头后，我按 DP-021→DP-022→DP-023→DP-024 的顺序开发，每步带真实测试证据来验收。

---

---

## 8. 技术方案与执行记录（2026-12-07 追加整合）

> 技术方案经负责人确认（D1～D3 认可）后并入本文档；执行完成后回填实际结果。

### 8.1 技术方案摘要

- **零架构调整**：新增 4 个测试文件 + 1 处同版本 pandas API 迁移（`ExcelFile.parse`→`pd.read_excel`）+ 文档对齐；不引入任何新技术（变异检查采用手动注入+Git 还原，不引 mutmut）。
- **任务顺序**：T1 Git 基线 → T2 SQL 契约测试 → T3 E2E 透传测试 → T4 变异检查+全量回归 → T5 pandas TDD → T6 PNG 核验 → T7 文档对齐 → T8 收尾回归；每任务独立提交，`git revert` 可单点回滚。
- **可复用能力**：`built_fixtures` 确定性夹具、`tests/oracle/independent_calculator.py` 独立答案计算器、`FakeGateway` 测试替身、既有 `_catalog()/_intent()` 构造器模式。
- **开发前基线**：Git 基线提交（555 passed / 30.67s）+ AI Evals 2026-12-05（18/18）+ 性能四项基线；Excel 检查耗时为新增测量项（修复前 12.3ms）。

### 8.2 执行结果（回填）

| 任务 | 结果 | 提交 |
|---|---|---|
| DP-021 | 基线提交 256 文件、密钥扫描无命中 | 3d67943 |
| DP-022 | 新增 SQL 层 10 条 + E2E 6 条契约测试；发现并修复 count_distinct 列名翻译缺陷（矩阵"6 种聚合列名翻译"行） | 7e1df63 / c486b2b |
| DP-022c | 变异检查 4/4 被杀死，还原后全量绿 | — |
| DP-023(a) | Pandas4Warning 7→0（先红后绿）；耗时 12.3ms→12.6ms 持平 | b0c5176 |
| DP-023(b) | UI 逻辑代码级正确 + API 实机负面场景通过；正面场景被 BUG-2 阻塞（见 8.3），浏览器点验待用户本机 | — |
| DP-024 | README/progress/复盘/决策日志对齐 575 口径；DP-020 占位数值回填 | — |
| **DP-025（范围追加，负责人批准）** | 解释与图表链路静默失效修复（create_event→append_event）+ 接线测试 2 条 | 605ed37 |

### 8.3 执行中新发现（范围外，已记录决策）

1. **BUG-2（已热修为 DP-025）**：编排层调用不存在的 `RunRepository.create_event`，解释与图表（FR-040/041/042/043）在真实运行从未生效；逃逸原因=接线层无测试。DEC-20261207-34。
2. **BUG-3（列入下一轮）**：提示词 v5 过度澄清嫌疑 + v3～v5 无黄金回归记录。DEC-20261207-35。
3. **测试调整声明**：`test_event_order_matches_orchestration` 状态迁移断言改为过滤非迁移事件后全序列断言（DP-025 修复后事件流合法新增 explanation/chart 事件；迁移序列验收强度不变）。

### 8.4 收尾基线

- 全量测试：**575 passed**（unit 375 / integration 134 / security 40 / contract 13 / regression 13），约 30s。
- 性能（12-07 重测）：60k 导入 0.66s、COUNT 9.2ms、GROUP BY 35.0ms、扫描+LIMIT 4.8ms。
- AI Evals：沿用 12-05 基线（v2 口径 18/18），本轮零模型调用。

*本文档随本轮执行完毕转为"已验收（含范围追加 DP-025）"。未涉及的 PRD 既有需求全部继续有效。*
