# 06 技术选型

- 文档状态：阶段六技术选型已确认（2026-12-04）；实验未执行，未开始全面开发
- 编写日期：2026-12-04
- 输入依据：[03-PRD.md](./03-PRD.md)、[04-UX-design.md](./04-UX-design.md)、[05-architecture.md](./05-architecture.md)（9 项架构评审已确认）
- 官方资料核对日期：2026-12-04
- 本文结论性质：技术推荐与决策提案，不代表依赖已安装、实验已执行或性能已达标

---

## 0. 执行摘要

### 0.1 推荐技术栈

| 决策 ID | 技术模块 | 推荐方案 | 当前决策边界 |
|---|---|---|---|
| TS-01 | 后端与接口校验 | Python 3.14（64 位）+ FastAPI + Pydantic v2 + Uvicorn | 严格模式、禁止未声明字段；不用框架后台任务代替 QueryWorker |
| TS-02 | 前端与状态管理 | Vue 3 + TypeScript + Vite + Vue Router + Pinia + Element Plus | 五页桌面 Web；生产构建由后端同源托管 |
| TS-03 | 模型服务与接入 | OpenAI Python SDK → 阿里云百炼 OpenAI 兼容模式；严格 JSON Schema + 服务端 Pydantic 复验 | 首选 Qwen3.7-Plus 系列作为质量优先假设；Qwen3.8-Flash 系列对照；默认版本待 TV-03 |
| TS-04 | CSV/Excel 导入 | pandas + openpyxl + defusedxml | 首版支持 `.csv/.xlsx/.xlsm`，不额外支持旧式 `.xls`；不预置 Polars |
| TS-05 | 数据库 | SQLite 元数据库 + SQLite 分析库 | DuckDB 仅在 TV-05 证明 SQLite 不满足已确认目标时替换分析库 |
| TS-06 | 查询构建与安全 | SQLAlchemy Core 构建 + SQLGlot 独立 AST 校验 | 不使用模型 SQL、字符串模板或 `literal_binds` 拼接过滤值 |
| TS-07 | 工作进程与超时 | `multiprocessing` spawn + Windows Job Object（pywin32） | Job Object 负责进程树终止，不被误当成网络/文件系统沙箱；TV-07 是安全门槛 |
| TS-08 | 图表与 PNG | Matplotlib Agg 本地生成静态 PNG，页面与下载复用同一产物 | MVP 不提供悬停、缩放等交互图；解决 PRD 的本地图表渲染待确认项 |
| TS-09 | 结果与导出存储 | 工作区文件系统 + 元数据库相对存储键、哈希和状态 | 不使用 SQLite BLOB 存大文件；备份仅写工作区 `backup/` |
| TS-10 | 日志与追踪 | Python 标准 `logging` + 白名单 JSON + QueueListener | 暂不引入 OpenTelemetry；脱敏由显式字段白名单实现 |
| TS-11 | 自动化测试 | pytest + Playwright | Chrome/Edge 最近两个主版本按 PRD 验证；安全测试不能用 UI 测试替代 |
| TS-12 | 构建、锁定与启动 | Python 3.14 / Node.js 26 LTS + 固定版本 uv + `uv.lock` + npm lockfile + venv + PowerShell 启动 | 暂不采用 Docker/PyInstaller；运行包应包含前端构建产物 |

### 0.2 总体理由

1. **先满足安全与证据，再追求分析速度。** SQLite-only 是否足够必须由 TV-05 证明；不能因为 DuckDB 面向分析查询就跳过实测。
2. **模型只负责结构化理解。** 不引入 Qwen-Agent 等智能体编排框架，因为当前调用链不需要模型自主规划、记忆或调用 SQL 工具。
3. **页面图与导出图使用同一个 PNG。** 当前 PRD 没有交互图要求，Matplotlib 静态产物比“浏览器图表 + 无头浏览器服务端导出”更简单且更容易保证一致。
4. **不增加无明确收益的基础组件。** MVP 不引入 Redis、Celery/RQ、Docker Compose、OpenTelemetry、独立前端图表运行时和双分析引擎。
5. **许可证与模型服务条款分开审查。** SDK 开源许可证不等于托管模型服务条款，也不等于本地模型权重许可证。

---

## 1. 选型方法与证据边界

### 1.1 统一比较维度

每个模块均按以下维度比较：功能适配度、模型效果、开发难度、稳定性、运行成本、响应速度、部署条件、扩展能力、维护成本和许可证。

- **官方事实**：由官方文档、官方仓库或许可证支持，附 `[cite:N]`。
- **需求判断**：根据 DataPilot 的规模、流程和团队约束作出的相对判断，不是行业通用结论。
- **待验证**：没有 DataPilot 同环境、同数据、同问题集的可靠结果；必须通过第 13 节的最小技术验证实验。
- 不使用“流行度”“大厂使用”作为推荐依据，不设置没有测量依据的性能分数。

### 1.2 不可被选型改变的约束

- Windows 10/11 本地单用户；服务仅监听本机回环地址。
- CSV/Excel，单文件 20 MB、100000 行；查询 15 秒；页面与导出最多 500 行。
- 大模型不生成可执行 SQL；单表只读；危险操作由程序拒绝。
- 表格、图表、导出和证据必须同源；任何截断显式提示。
- 上传解析与简单查询的当前数值只是初始目标，不是已实现性能，见 [PRD NFR-001](./03-PRD.md)。
- 备份只能写工作区 `backup/`，不能写 C 盘。

### 1.3 术语

- **AST**（Abstract Syntax Tree，抽象语法树）：把 SQL 解析成可遍历的结构，程序可检查语句类型、表、字段和函数，而不是只做关键词匹配。
- **JSON Schema**（JSON 结构约束）：限定模型输出字段、类型和必填项；结构合法不代表业务语义正确。
- **ASGI/WSGI**：Python Web 应用与服务器之间的两种接口规范；Uvicorn 用于 ASGI，Waitress 用于 WSGI。
- **spawn**：新建独立 Python 解释器进程的启动方式，Windows 多进程默认使用。
- **Job Object**：Windows 将多个进程作为一组管理和终止的操作系统对象，不是完整安全沙箱。
- **BLOB**（Binary Large Object，二进制大对象）：直接存放在数据库字段中的文件内容。

---

## 2. TS-01 后端与接口校验

### 2.1 方案比较

| 维度 | A：FastAPI + Pydantic v2 + Uvicorn | B：Flask + jsonschema + Waitress |
|---|---|---|
| 功能适配 | 原生请求/响应模型、依赖注入、上传和 OpenAPI 描述；适合已定义的 REST 契约[cite:1] | 上传与路由成熟；请求/响应模型和接口文档需自行组合[cite:2] |
| 模型效果 | 无直接影响；严格输入校验能减少无效模型调用 | 同左 |
| 开发难度 | 中：异步、依赖注入和 Pydantic 严格模式需明确约定 | 中：框架简单，但契约、文档和错误映射集成工作更多 |
| 稳定性 | 框架能力有官方文档；DataPilot 故障率待 TV-01 | 同左；Windows 部署有 Waitress 方案[cite:2] |
| 运行成本 | 本地开源，无服务调用费；资源占用待测 | 同左 |
| 响应速度 | **待验证**；不引用框架通用跑分推断本地链路 | **待验证** |
| 部署条件 | Python + Uvicorn；上传需 `python-multipart`[cite:1] | Python + Waitress；Windows 可用[cite:2] |
| 扩展能力 | 类型化契约适合后续新增运行、导出接口 | 灵活，但扩展时更依赖项目自律 |
| 维护成本 | 较低：接口模型与校验集中；需控制 Pydantic 类型强制转换 | 中：校验、文档和错误格式需要独立维护 |
| 许可证 | FastAPI/Pydantic 为 MIT；Uvicorn 为 BSD-3-Clause[cite:1] | Flask 为 BSD-3-Clause；jsonschema 为 MIT；Waitress 为 ZPL-2.1[cite:2] |

### 2.2 推荐、替代与放弃理由

- **推荐 A**：与 `AnalysisIntent`、错误契约和响应模型的匹配更直接，减少自维护接口文档与校验胶水代码。
- **替代 B**：若 TV-01 暴露 FastAPI/Pydantic 与上传或 Windows 部署的阻断问题，可切换，不改动领域服务。
- **强制规则**：模型请求和响应均使用 `strict=True`、`extra="forbid"` 等等价约束；即使供应商宣称 JSON Schema 可严格输出，服务端仍必须复验[cite:3][cite:7]。
- **不采用 FastAPI BackgroundTasks 执行查询**：其官方定位是响应后的轻量后台工作，不能替代可强制终止的独立 QueryWorker[cite:1]。
- **风险**：Pydantic 默认类型转换可能掩盖客户端错误；异步端点内执行阻塞解析/查询会阻塞事件循环，因此重工作必须进入独立任务或进程。FastAPI/Uvicorn 的 `UploadFile` 不等于自动执行 20 MB 总上限，必须在接收流中累计实际字节并及时中止，TV-01 验证超出部分不会无界写盘。

---

## 3. TS-02 前端与状态管理

### 3.1 方案比较

| 维度 | A：Vue 3 + TS + Vite + Pinia + Element Plus | B：React + TS + Vite + Zustand + Ant Design | C：Gradio |
|---|---|---|---|
| 功能适配 | 组件化页面、显式路由和跨页状态适合五页、上传向导、指标表单与 14 种状态[cite:4] | 能力等价，组件生态可承载全部页面[cite:5] | 适合快速模型演示；五页定制和精细状态需额外扩展[cite:6] |
| 模型效果 | 无直接影响；可清晰呈现澄清和降级状态 | 同左 | 同左，但过度封装可能模糊执行阶段 |
| 开发难度 | 中：模板和官方状态/路由方案较集中 | 中：灵活，但状态、组件和表单组合选择更多 | 初期低，深度定制后上升 |
| 稳定性 | **待 TV-02/TV-11** 验证刷新、轮询和浏览器兼容 | 同左 | 旧项目经验不能代替新产品验证 |
| 运行成本 | 静态资源由 Python 服务托管，无额外常驻前端服务 | 同左 | Python 一体化，但会引入其服务端运行时 |
| 响应速度 | 静态资源本地加载；实际交互速度待测 | 同左 | 服务端往返和组件行为待测 |
| 部署条件 | 构建需要 Node.js；运行包可只包含静态文件 | 同左 | 不需独立 Node 构建，但依赖 Gradio 服务端 |
| 扩展能力 | 适合 V1.1/V1.2 新状态和页面 | 同左 | 超出聊天演示后扩展约束增加 |
| 维护成本 | 中：Python 与 Node 两套锁文件，但界面自主性高 | 中：同左，组合决策更多 | 初期低；自定义交互和版本升级成本不确定 |
| 许可证 | Vue/Vite/Pinia/Element Plus 均为 MIT[cite:4] | React/Zustand/Ant Design 均为 MIT[cite:5] | Apache-2.0[cite:6] |

### 3.2 推荐、替代与放弃理由

- **推荐 A**：集中使用官方 Router/Pinia，配合桌面表单和表格组件，能满足当前页面结构而无需自建设计系统。
- **替代 B**：如果开发者已具备明显 React 维护优势，可在不改变 API 契约的前提下反转 A/B；当前没有既有 DataPilot 前端代码必须继承。
- **不选 C**：不是否定其演示价值，而是新 IA 已不是单页聊天原型；保留它会重现旧项目 UI 对产品流程的限制。
- **风险**：引入两套依赖锁定和构建链；Element Plus 组件默认行为不能直接等同于 14 种 AI 状态，运行状态仍以服务端为唯一权威。

---

## 4. TS-03 模型服务、接入与编排

### 4.1 方案比较

| 维度 | A：OpenAI SDK → 百炼兼容模式 | B：百炼 DashScope 原生 SDK | C：Ollama 本地 Qwen |
|---|---|---|---|
| 功能适配 | 同一客户端支持百炼结构化输出；ModelGateway 可封装供应商差异[cite:7] | 可覆盖百炼原生能力，适合兼容模式缺失功能时回退[cite:8] | 本地结构化输出与 OpenAI 兼容接口可用；兼容层官方标为实验性[cite:9] |
| 模型效果 | **待 TV-03**；Qwen3.7-Plus 系列仅是质量优先假设 | 与 A 使用同模型时，SDK 本身不应被视为效果来源 | **待 TV-03**；受模型版本、量化和硬件影响，不能预设与托管等效 |
| 开发难度 | 低到中：一个 SDK + 适配器 + 严格复验 | 低到中：百炼专有参数更直接，但多一套供应商接口 | 中到高：另需模型下载、存储、硬件与本地服务管理 |
| 稳定性 | 受网络、配额、地域和服务升级影响 | 同左 | 无外部网络依赖，但本地进程、模型文件和硬件故障需自行处理 |
| 运行成本 | 按官方模型、地域和 Token 规则计费；不填未经实测的单次成本[cite:7] | 同左 | 无云端 Token 费，但有硬件、电力、存储和维护成本 |
| 响应速度 | **待验证**，记录 P50/P95、首字节和总耗时 | **待验证** | **待验证**，必须记录硬件和量化配置 |
| 部署条件 | API Key、HTTPS、账号地域与模型权限 | 同左 | Windows Ollama、本地模型目录和足够资源[cite:9] |
| 扩展能力 | 适配器可接其他 OpenAI 兼容服务，但仍需逐供应商契约测试 | 百炼专有功能覆盖更直接 | 适合未来离线/隐私部署，不应在 MVP 同时维护两条默认路径 |
| 维护成本 | 中：提示词、Schema、模型版本和价格需持续管理 | 中：供应商锁定更明显 | 高：增加模型资产和运行时维护 |
| 许可证 | OpenAI Python SDK 为 Apache-2.0；托管服务另受服务条款约束[cite:28] | dashscope 为 Apache-2.0；服务条款另计[cite:8] | Ollama 为 MIT；每个 Qwen 权重须逐模型卡核验[cite:9] |

### 4.2 推荐、替代与放弃理由

- **推荐 A**：接口简单且保留迁移可能，能表达严格 JSON Schema；数据库和文件工具完全不注册。
- **模型候选**：以官方已列入 JSON Schema 支持范围的 **Qwen3.7-Plus 系列**作为质量优先假设，**Qwen3.8-Flash 系列**作为对照[cite:7]。这不是效果排名；具体可调用模型 ID、快照和默认版本由 TV-03 后决定。TV-03 实测后已确认默认模型为 `qwen3.8-flash`（延迟优先），`qwen3.7-plus` 保留为质量优先备选，结果见 `docs/progress.md` 的 DP-005 记录。
- **替代 B**：只有兼容模式缺少必要能力且 TV-03 证明需要时启用，不同时维护两套等价调用链。
- **替代 C**：在全离线、数据不出机成为硬要求，或本地实测质量/成本更合适时采用。
- **放弃 Qwen-Agent**：其官方重点是工具调用、规划和记忆，而当前只需要一次受约束的结构化调用；引入它不会替代 Pydantic、QueryPolicy 或证据校验[cite:10]。
- **风险**：JSON Schema 只保证结构，不保证指标、时间和过滤条件语义正确；模型版本漂移、供应商限流和费用变化必须可观测。厂商文档中的“无需额外验证”不能覆盖本项目的业务与安全复验要求[cite:7]。
- **密钥配置（已确认，2026-12-04）**：默认由后端直接读取 Windows 用户/系统环境变量 `DASHSCOPE_API_KEY`；DeepSeek 对照或切换时读取 `DEEPSEEK_API_KEY`。`.env` 不保存真实密钥，只可保存 `MODEL_PROVIDER`、`MODEL_BASE_URL`、`MODEL_ID` 等非敏感配置，也可以完全不使用 `.env`。后端只检查密钥是否存在/非空，不打印、不记录、不传给浏览器；创建 QueryWorker 时使用清理后的环境变量白名单，显式移除 `DASHSCOPE_API_KEY` 和 `DEEPSEEK_API_KEY`，不能依赖子进程默认行为；即使不使用 `.env` 保存密钥，仍保留 `.env` 的 Git 忽略规则以防误提交。

---

## 5. TS-04 CSV/Excel 导入与质量分析

### 5.1 方案比较

| 维度 | A：pandas + openpyxl + defusedxml | B：Polars + fastexcel |
|---|---|---|
| 功能适配 | CSV 类型/空值控制与 xlsx/xlsm 工作表读取接口完整[cite:11][cite:12] | CSV 和 Excel 读取能力完整，显式 schema 可控制推断[cite:13] |
| 模型效果 | 无直接影响；质量统计会影响提供给模型的字段元数据 | 同左 |
| 开发难度 | 低到中：常用 API，日期、混合类型和缺失仍需显式规则 | 中：表达式和 schema 体系不同，但严格推断有优势 |
| 稳定性 | **待 TV-04** 验证损坏文件、公式格、晚发混合类型 | **待 TV-04**；默认抽样推断不能直接当成全量类型事实[cite:13] |
| 运行成本 | 本地开源；峰值内存待测 | 本地开源；峰值内存待测 |
| 响应速度 | **待验证**，不宣称 pandas 慢或快 | **待验证**，不引用通用基准推导本项目倍数 |
| 部署条件 | pandas/NumPy + openpyxl；官方提示 XML 安全防护可使用 defusedxml[cite:12] | Polars + fastexcel 二进制依赖[cite:13] |
| 扩展能力 | 后续质量规则和 Excel 兼容处理资料较多 | 适合未来更大规模列式处理，但不是当前切换理由 |
| 维护成本 | 中：需锁定类型和日期语义 | 中：需维护另一套表达式和推断规则 |
| 许可证 | pandas BSD-3-Clause；openpyxl MIT；defusedxml PSF-2.0[cite:11][cite:12] | Polars/fastexcel MIT[cite:13] |

### 5.2 推荐、替代与放弃理由

- **推荐 A**：当前瓶颈假设在模型与查询，不在导入微秒级差异；优先采用直接的 CSV/Excel 工作表和质量统计接口，避免为未证实性能收益更换技术体系。
- **替代 B**：TV-04 若证明 A 在已确认文件上限内无法满足资源/耗时要求，而 B 在同数据、同规则下达标，再切换 DatasetService 适配器。
- **不预置双栈**：异常 Excel 不能成为同时保留两套解析引擎的理由。
- **已确认边界（2026-12-04）**：首版支持 `.csv`、`.xlsx`、`.xlsm`，不额外支持旧式 `.xls`。未来若必须支持，需重新评估 calamine/xlrd 等引擎及安全测试，不能静默报“不支持”。
- **风险**：编码、日期、公式缓存值、错误单元格、重复表头和 100000 行之后的截断/拒绝规则必须显式定义；XML 防护和文件大小限制不能互相替代。

---

## 6. TS-05 元数据库与分析数据库

### 6.1 方案比较

| 维度 | A：SQLite 元数据库 + SQLite 分析库 | B：SQLite 元数据库 + DuckDB 分析库 |
|---|---|---|
| 功能适配 | 事务、参数绑定、窗口函数、只读连接和备份能力覆盖当前单表聚合[cite:14] | 窗口函数、只读和分析扫描能力完整；适合作为分析加速备选[cite:15] |
| 模型效果 | 无直接影响 | 无直接影响 |
| 开发难度 | 低：一种 SQL 方言、一套备份与连接管理 | 中：两种方言、连接和备份流程 |
| 稳定性 | Python 内置驱动；DataPilot 数据版本/恢复仍待 TV-05 | 官方明确多进程写同库不是自动支持的目标；当前导入/查询分离可降低冲突[cite:15] |
| 运行成本 | 无独立服务和数据库调用费 | 无独立服务，但增加二进制依赖、内存和升级成本 |
| 响应速度 | **待 TV-05**；100000 行内是否达标不能预先保证 | **待 TV-05**；不能仅凭“列式分析”推导必然满足 15 秒 |
| 部署条件 | Windows/Python 标准库可直接使用 | Windows 包和额外运行时依赖[cite:15] |
| 扩展能力 | 后续 MySQL 数据源需新连接器；当前内部库不等于业务 MySQL | 未来大数据扫描可能更有利，但属于后续需求 |
| 维护成本 | 低：单引擎迁移、备份、审计和测试 | 中到高：方言兼容和双引擎升级测试 |
| 许可证 | SQLite 公有领域[cite:14] | SQLite 公有领域；DuckDB MIT[cite:15] |

### 6.2 推荐、替代与放弃理由

- **推荐 A**：最少组件即可覆盖当前数据规模、窗口总行数和只读要求；是否满足性能必须由 TV-05 证明。
- **替代 B**：只有当 SQLite 在相同正确性规则下未达到已确认目标、DuckDB 达到且新增维护成本可接受时，替换分析库，不动元数据库。
- **不引入 PostgreSQL/MySQL 作为内部 MVP 数据库**：需要独立服务、账号和备份运维，当前没有多用户或外部连接收益。
- **实施约束**：QueryWorker 使用 SQLite URI `mode=ro`、`PRAGMA query_only=ON`、禁用扩展加载，并配合 SQLAlchemy/SQLGlot 与 SQLite authorizer；这些层次不能互相替代[cite:14]。
- **风险**：窗口总行数可能增加计算量；数据集替换与旧运行证据需通过 `data_version` 和产物保留解决，不能覆盖历史结果。

---

## 7. TS-06 查询构建与 AST 安全校验

### 7.1 方案比较

| 维度 | A：SQLAlchemy Core 构建 + SQLGlot 校验 | B：SQLGlot 构建并校验 |
|---|---|---|
| 功能适配 | Core 表达式生成绑定参数；SQLGlot 独立解析最终 SQL 并检查白名单[cite:16][cite:17] | 同一库可构建、遍历和生成多方言 SQL[cite:17] |
| 模型效果 | 无直接影响；严格意图 Schema 已在前序完成 | 同左 |
| 开发难度 | 中：两套表达式语义和参数编译需对齐 | 中：依赖少，但参数样式和构建细节自行承担更多 |
| 稳定性 | 两层检查可减少单点实现疏漏；共同输入错误仍可能发生 | 单库行为更一致，但构建与校验可能共享同一误解 |
| 运行成本 | 本地开源，无额外服务 | 同左 |
| 响应速度 | 构建/解析开销**待 TV-06**，预计是否可忽略不作断言 | **待 TV-06** |
| 部署条件 | 两个 Python 依赖；SQLite 方言内置 | 一个 Python 依赖 |
| 扩展能力 | 后续切换分析方言较清晰 | 多方言解析方便，但安全白名单仍需自建 |
| 维护成本 | 中：依赖更多，但构建与安全职责独立 | 低到中：代码集中，安全审计责任更重 |
| 许可证 | SQLAlchemy/SQLGlot 均 MIT[cite:16][cite:17] | SQLGlot MIT[cite:17] |

### 7.2 推荐、替代与放弃理由

- **推荐 A**：SQL 安全是 P0，独立解析最终 SQL 的价值高于减少一个依赖；Core 只负责从合法意图构建表达式，不接受模型 SQL。
- **替代 B**：若 TV-06 证明双库参数/方言兼容无法稳定维护，可简化为 SQLGlot，但必须保留相同安全测试和参数绑定，不得退回字符串拼接。
- **禁止方案**：Jinja/f-string 拼接值、直接执行模型 SQL、使用 `literal_binds` 渲染用户过滤值。
- **白名单**：单条 SELECT、一个内部表、登记字段、受支持聚合/窗口函数和排序；拒绝 JOIN、多语句、DDL/DML、ATTACH、PRAGMA、表函数、扩展加载及未知函数。
- **风险**：解析器白名单过宽会放大攻击面，过窄会误拒合法指标；所有误拒和绕过都要进入负面测试集。

---

## 8. TS-07 QueryWorker 与 Windows 隔离

### 8.1 方案比较

| 维度 | A：multiprocessing spawn + Job Object | B：独立低权限 Windows worker + ACL/防火墙 + Job Object | C：Celery/RQ + Redis |
|---|---|---|---|
| 功能适配 | 独立解释器可终止；Job Object 可管理/终止关联进程组[cite:18][cite:19] | 在 A 上增加操作系统身份、NTFS ACL 和网络策略，隔离边界更强 | 通用分布式任务队列，面向多 worker/消息代理场景[cite:20] |
| 模型效果 | 无直接影响 | 无直接影响 | 无直接影响 |
| 开发难度 | 中到高：需处理启动即关联、超时、IPC 和异常退出 | 高：需安装账号、权限、防火墙和服务恢复流程 | 高：还需 Broker、Worker 和 Windows 兼容处理 |
| 稳定性 | **待 TV-07**；IDE 既有 Job、嵌套 Job 和抢跑窗口均需实测 | **待 TV-07**；权限配置可能阻断数据库读取 | Celery 官方仍注明 Windows 支持限制；RQ worker 也有 fork/Windows 约束[cite:20] |
| 运行成本 | 无常驻第三方服务；有本地进程开销 | 同左，但部署管理成本更高 | Redis/Broker 常驻及运维成本 |
| 响应速度 | 进程创建与 IPC **待测** | 同左 | 队列序列化与网络跳数增加，实际待测 |
| 部署条件 | Windows + Python + pywin32 | Windows 管理权限和独立账号/策略 | Redis、额外 worker；不符合当前极简目标 |
| 扩展能力 | 当前单查询 worker 足够；以后可多 worker | 更适合高安全边界 | 适合分布式扩展，但不是 MVP 需求 |
| 维护成本 | 中：Windows 专项测试不可省略 | 高 | 高 |
| 许可证 | Python PSF；pywin32 含混合许可，发布前逐源文件审计[cite:18][cite:19] | 同左，另受 Windows 组件许可约束 | Celery BSD-3、RQ BSD-2；Redis 版本对应不同许可[cite:20] |

### 8.2 推荐、替代与放弃理由

- **推荐 A 作为轻量实现候选**：满足“独立进程 + 可强制终止”的核心需求，不引入常驻消息系统。
- **B 是安全增强替代**：如果 AR-T06 被定义为“即使 worker 内执行任意代码，也不能联网或读取其他文件”，A 不足，必须采用 B 或等价操作系统沙箱。
- **不选 C**：它解决分布式任务调度，不解决 SQL 白名单、数据库只读或 Windows 文件权限；还会增加部署组件。
- **关键限制**：Job Object 官方能力包括分组、资源限制和终止，不提供通用网络禁用或文件路径只读保证[cite:19]。因此不能把“使用 Job Object”写成 AR-T06 已通过。
- **风险与决策门槛（2026-12-04 已确认）**：MVP 采用轻量解释，AR-T06 必须证明恶意用户输入、模型输出和 SQL 载荷无法触发网络/文件函数，且子进程不持有 API Key。任意 worker 代码的 OS 级阻断属于后续强隔离增强，不作为本次 MVP 验收承诺；若未来升级为强解释，必须采用 B 或等价方案并重新验收，不能沿用本次通过结论。

---

## 9. TS-08 图表与 PNG 导出

### 9.1 方案比较

| 维度 | A：Matplotlib Agg 静态 PNG | B：Apache ECharts 交互图 + 浏览器/无头浏览器导出 |
|---|---|---|
| 功能适配 | 支持柱状/折线、标题和 PNG；页面 `<img>` 与下载复用同一文件[cite:21] | 交互丰富，自带图像导出；服务端渲染另有官方路径[cite:22] |
| 模型效果 | 无直接影响；图表点只能来自查询结果 | 同左 |
| 开发难度 | 低到中：图表规则、中文字体和布局需实现 | 中到高：前端配置、截图或服务端渲染及导出接口需协调 |
| 稳定性 | 字体、负号、内存释放待 TV-08 | 浏览器动画、视口、DPR 和字体可能影响导出一致性 |
| 运行成本 | 本地 Python 渲染，无浏览器子进程 | 浏览器渲染；若服务端导出则增加 Chromium/Node 运行时 |
| 响应速度 | **待 TV-08** | **待 TV-08** |
| 部署条件 | Matplotlib + 可用中文字体 | ECharts；纯浏览器下载可不需 Node，但当前服务端 artifact 契约若保留则导出链更复杂 |
| 扩展能力 | V1.2 可生成另一种静态图；交互能力有限 | 未来交互图和切换更方便 |
| 维护成本 | 低：一个渲染器、一个产物 | 中到高：双端一致性和浏览器升级维护 |
| 许可证 | Matplotlib 自有许可证，官方称基于 PSF、BSD 兼容，不能简单写成 BSD[cite:21] | Apache-2.0；浏览器及附带组件另审[cite:22] |

### 9.2 推荐、替代与放弃理由

- **推荐 A**：当前 PRD 只要求自动柱状/折线图和带标题 PNG，没有悬停、缩放等交互验收；同一 PNG 同时用于页面和导出，最容易证明一致。
- **替代 B**：未来确认交互图为必需能力后再采用；V1.2 的“手动切换图表类型”本身并不要求必须换 ECharts。
- **风险**：静态图是可访问性和交互能力的取舍；必须在 UX 中明确为静态图片，并提供表格和标题。中文字体缺失不能静默产生方框图。
- **旧经验边界**：可借鉴旧项目中文字体和 Agg 配置，但必须在 TV-08 重新验证，不能直接宣称复用已通过的结论。

---

## 10. TS-09 结果与导出产物存储

### 10.1 方案比较

| 维度 | A：受控文件系统 + 元数据记录 | B：SQLite BLOB |
|---|---|---|
| 功能适配 | 适合 CSV、PNG、Markdown 下载和直接核查；元数据库保存相对键、SHA-256、大小、状态[cite:23] | 文件与元数据可同事务写入，备份集中 |
| 模型效果 | 无直接影响 | 无直接影响 |
| 开发难度 | 中：需原子写入、孤儿清理和数据库/文件一致性 | 中：下载流、数据库体积和大字段管理需处理 |
| 稳定性 | 跨文件/数据库不是共同事务，需状态机与恢复 | 事务一致性更直接，但损坏/膨胀影响元数据库 |
| 运行成本 | 文件系统原生存储 | 元数据库体积增长和备份放大 |
| 响应速度 | **待 TV-09**；不引用 SQLite 通用 BLOB 跑分 | **待 TV-09** |
| 部署条件 | 工作区 `data/`、`exports/`、`backup/` | 只需数据库文件，但最终用户导出仍常需落盘 |
| 扩展能力 | 易增加新 artifact 类型和后续对象存储适配 | 大文件增多后维护压力可能增加 |
| 维护成本 | 中：需清理与恢复任务 | 中：数据库压缩、备份和流式读取复杂化 |
| 许可证 | 使用 Python/SQLite，许可证同前述 | 同左 |

### 10.2 推荐、替代与放弃理由

- **推荐 A**：符合已确认部署目录，用户能直接检查导出文件；元数据只存相对存储键，不接受客户端路径。
- **替代 B**：若 TV-09 证明跨存储一致性无法可靠恢复，且产物规模实测不会损害元数据库维护，可重新评估。
- **一致性设计**：先写同目录临时文件并 `fsync`，再原子替换；元数据按“写入中/可用/失败”记录，启动时扫描孤儿和未完成产物。
- **风险**：原子替换不等于数据库与文件共同事务；备份恢复必须校验 `run_id`、相对路径和 `result_hash`。

---

## 11. TS-10 日志、追踪与脱敏

### 11.1 方案比较

| 维度 | A：标准 logging + 白名单 JSON + QueueListener | B：structlog | C：OpenTelemetry |
|---|---|---|---|
| 功能适配 | 结构化事件、级别、文件切分和队列集中写可满足本地审计[cite:24] | 处理链和上下文绑定减少样板代码[cite:24] | 跨进程 traces/metrics 标准完整；Python Logs 状态仍需按官方版本核对[cite:24] |
| 模型效果 | 无直接影响；可记录模型错误与降级，不记录思维链 | 同左 | 同左 |
| 开发难度 | 中：自定义 formatter、字段白名单和跨进程上下文 | 中：API 更集中，但需学习处理链 | 高：Collector/后端及上下文传播体系 |
| 稳定性 | 标准库；队列关闭和进程崩溃语义待 TV-10 | 依赖升级待测 | 组件多，当前收益不足 |
| 运行成本 | 无常驻额外服务 | 同左 | 通常需额外后端才有完整价值 |
| 响应速度 | 队列写入影响**待测** | **待测** | **待测** |
| 部署条件 | Python 标准库 | 一个额外依赖 | SDK、Exporter 及可能的后端 |
| 扩展能力 | 保留 trace context 字段，未来可接 OTel | 同左 | 长期可观测性最强 |
| 维护成本 | 低到中：白名单测试必须持续维护 | 中 | 高 |
| 许可证 | Python PSF | structlog MIT OR Apache-2.0 | Apache-2.0[cite:24] |

### 11.2 推荐、替代与放弃理由

- **推荐 A**：当前需求是本地脱敏审计，不是分布式监控平台；显式传递 `request_id/run_id/model_call_id` 即可形成追踪链。
- **替代 B**：若 TV-10 显示标准库上下文与处理链样板过多且影响正确性，可替换 formatter/processor，不改事件模型。
- **暂缓 C**：没有远端 Trace 查看和跨服务需求，暂不为“可观测性完整”引入额外系统。
- **风险**：JSON 格式化不会自动脱敏；只允许白名单字段进入日志，异常堆栈仅存本地脱敏文件，API 不返回堆栈。

---

## 12. TS-11、TS-12 测试、构建与部署

### 12.1 自动化测试比较

| 维度 | A：pytest + Playwright | B：unittest + Selenium |
|---|---|---|
| 功能适配 | fixture 适合单元/API；Playwright 自动等待、截图和 trace 适合五页流程[cite:25] | unittest 标准库成熟；Selenium WebDriver 适合已有浏览器资产[cite:25] |
| 模型效果 | 模型黄金问题需独立比较器，不由测试框架判断语义 | 同左 |
| 开发难度 | 中：浏览器需安装，异步测试需明确插件/模式 | 中：驱动和显式等待需维护 |
| 稳定性 | **待 TV-11**；自动等待不等于不会偶发失败 | **待 TV-11** |
| 运行成本 | 本地浏览器与依赖下载 | 本地浏览器、WebDriver/Selenium Manager |
| 响应速度 | 测试执行速度待测，不作为首要选型依据 | 同左 |
| 部署条件 | 开发环境安装 Playwright 浏览器；运行用户不需要 | Selenium Manager 可管理驱动/浏览器，仍受网络与版本影响 |
| 扩展能力 | 适合 API、组件和端到端回归 | 适合跨浏览器及既有 WebDriver 体系 |
| 维护成本 | 中：选择器和浏览器版本仍需控制 | 中 |
| 许可证 | pytest MIT；Playwright Apache-2.0 | unittest PSF；Selenium Apache-2.0[cite:25] |

**推荐 A**；B 为已有 Selenium 资产时的替代。当前没有 DataPilot 旧浏览器测试必须继承，因此采用失败证据更完整的 pytest + Playwright。模型效果评估另用独立标准答案，不能用“页面显示成功”替代。

### 12.2 构建、依赖锁定与部署比较

| 维度 | A：uv + uv.lock + venv + 静态前端 + PowerShell | B：pip-tools + venv + 同一启动方式 | C：Docker Compose | D：PyInstaller |
|---|---|---|---|---|
| 功能适配 | `uv sync --locked` 可拒绝过期锁文件，前后端锁定清楚[cite:27] | requirements 工作流透明，可生成锁定清单[cite:27] | 多服务编排能力强[cite:26] | 可将 Python 应用冻结为可执行包[cite:26] |
| 模型效果 | 无直接影响 | 无直接影响 | 无直接影响 | 无直接影响 |
| 开发难度 | 中：固定 uv 版本并维护 Python/npm 两种锁文件 | 中：命令和 requirements 文件较多 | 高：Windows 后端、卷挂载和权限 | 高：资源路径、动态导入、多进程需专项处理 |
| 稳定性 | **待 TV-12** | **待 TV-12** | 受 WSL2/Hyper-V/Docker VMM 等环境影响[cite:26] | 多进程必须处理 `freeze_support()`，单文件临时目录需验证[cite:26] |
| 运行成本 | 无常驻额外服务 | 同左 | Docker Desktop 常驻资源 | 无 Python 安装成本，但包体和启动行为待测 |
| 响应速度 | uv 安装速度不作未实测宣传；应用启动待测 | 待测 | 待测 | 待测 |
| 部署条件 | 开发/构建需 uv、Python、Node；最终运行包包含静态前端 | Python/pip、Node 构建 | Docker Desktop 及 Windows 虚拟化条件 | 必须在 Windows 构建 Windows 包 |
| 扩展能力 | 以后可增加 PyInstaller 或容器，不改领域模块 | 同左 | 适合未来多服务 | 适合免 Python 分发 |
| 维护成本 | 低到中 | 中 | 高 | 中到高 |
| 许可证 | uv MIT OR Apache-2.0；venv PSF；PowerShell 5.1 随 Windows | pip-tools BSD-3-Clause | Compose Apache-2.0；Docker Desktop 另有订阅条款 | GPLv2+ 带引导器分发例外，需保留相应声明[cite:26][cite:27] |

### 12.3 运行时版本基线

| 运行时 | 推荐 | 替代 | 理由与验证边界 |
|---|---|---|---|
| Python | **3.14，64 位** | 3.15，64 位 | 官方版本表显示两者处于 bugfix（缺陷修复）阶段；3.14 发布时间更早，作为依赖兼容优先假设，不声称全部依赖已兼容。TV-04/TV-07/TV-12 失败时比较 3.15，不降到已停止维护版本[cite:29]。**2026-12-04 实际决策调整：项目负责人选择 Python 3.12.10，见 decision-log DEC-20261204-17** |
| Node.js | **26 LTS**（长期支持版本） | 24 LTS | 官方建议生产使用 Active/Maintenance LTS；Node 仅用于构建和测试。TV-12 若 26 与锁定前端依赖不兼容，可改用仍处支持期的 24 LTS[cite:29] |

精确补丁版本在安装时记录并锁定；不能只写“最新版”。运行时版本推荐不代表所有第三方 wheel（预编译 Python 包）已经验证。

### 12.4 推荐与风险

- **推荐 A**：Python 3.14（64 位）+ Node.js 26 LTS；采用 `pyproject.toml + uv.lock + uv sync --locked`，前端使用 `package-lock.json + npm ci`；PowerShell 5.1 即可作为首版启动脚本目标，不要求用户另装 PowerShell 7。
- **替代 B**：如果项目负责人要求纯 pip 工具链，则换 pip-tools，部署结构不变。
- **暂不选 C**：当前只有应用和本地 worker，无多容器收益；Windows 虚拟化、路径挂载和 Docker Desktop 条款增加非必要成本。
- **暂缓 D**：只有“目标机不能安装 Python”成为交付要求后才启动冻结包验证。
- **风险**：锁文件保证可重复依赖，不保证无漏洞；需在开发/发布流程执行依赖漏洞与许可证扫描，并保留第三方声明。

---

## 13. 最小技术验证实验（MVE）

> MVE（Minimum Viable Experiment，最小可行实验）只验证关键技术假设，不是全面开发。当前所有实验均为设计，状态全部为“未执行”。实验实施需在技术选型确认后按 SpecDD/TDD 单独拆任务，先验证测试在未实现时按预期失败。

| 实验 ID | 最小假设与步骤 | 必须记录 | 通过/决策条件 | 当前状态 |
|---|---|---|---|---|
| TV-01 接口契约 | A/B 后端各实现同一小型上传与意图校验契约；测试错类型、额外字段、20 MB 边界、非法文件名和错误响应 | 依赖版本、校验结果、是否进入领域服务、Windows 启停错误 | 非法输入 100% 不进入 SQL 构建；错误契约无堆栈/绝对路径；再决定是否需要 Flask 备选 | 未执行 |
| TV-02 前端纵切片 | Vue 实现“数据集选择→提问→模拟 14 状态→结果”最小纵切片，不访问真实模型 | 刷新/重复提交/切换/轮询行为、控制台错误、可访问性问题 | 服务端状态不被前端伪造；MVP 无未来版本按钮；若定制成本明显失控才比较 React | 未执行 |
| TV-03 模型与 SDK | 冻结至少 18 个中文问题，覆盖明确、缺时间、缺指标、多轮、越界、诱导输出 SQL；候选模型各重复调用，比较 Plus/Flash，必要时本地模型 | 精确模型 ID/快照、Schema、提示词、温度、原始输出、意图正确性、澄清质量、SQL 泄漏、P50/P95、Token 费用 | 任何非法输出均不得执行；不以 Schema 通过率代替语义正确；项目负责人审阅结果后才锁默认模型版本 | 未执行 |
| TV-04 导入兼容 | 同一 CSV/XLSX 覆盖空值、重复表头、日期、晚发混合类型、公式/错误格、多工作表和 100000 行边界；A/B 解析器执行同规则 | 编码、类型推断、缺失/重复统计、耗时、峰值内存、失败原文 | 不静默丢行/改类型；先满足正确性，再比较 10 秒初始目标；决定是否换 Polars及 `.xls` 支持 | 未执行 |
| TV-05 数据库基线 | SQLite 与 DuckDB 对同一 100000 行内部表跑同一过滤、聚合、排序、精确总数、500/501 行和备份恢复 | 查询结果哈希、总行数、耗时分布、内存、锁/并发错误、恢复结果 | 正确性是硬门槛；SQLite 达标则保持 SQLite-only；不达标且 DuckDB 达标才换分析库 | 未执行 |
| TV-06 SQL 安全 | 对 QueryBuilder/Policy 输入合法意图及 SQL、JOIN、多语句、PRAGMA、ATTACH、未知函数、标识符注入和参数注入 | 生成 SQL、参数、AST 拒绝原因、是否到达 driver | AR-T01/04/05 等适用用例 100% 按预期拒绝；合法值只能作为绑定参数；误拒进入缺陷集 | 未执行 |
| TV-07 进程与隔离 | 构造可中断长查询、启动即超时、worker 异常和子进程树；测试恶意 SQL 载荷的网络/文件访问及子进程环境变量；任意代码外联仅作为增强风险探查 | PID 树、终止耗时、残余进程、网络/文件结果、脱敏后的环境变量键名 | 15 秒终止无部分成功；恶意载荷 100% 被拒绝；QueryWorker 环境不含两个 API Key。OS 级任意代码阻断不是本次 MVP 通过条件，不得宣称已验证 | 未执行 |
| TV-08 图表产物 | 中文标题、负号、长标签、空/单点、柱/折线生成 PNG；页面与下载读取同一 artifact | 字体、DPI、文件 SHA-256、像素检查、句柄/内存、失败降级 | 无乱码/缺字；页面与下载 SHA-256 相同；图表失败不影响表格 | 未执行 |
| TV-09 路径与恢复 | 测试 `../`、绝对路径、符号链接、伪造 artifact ID、写入中断、孤儿文件和备份恢复 | 规范化路径、真实路径、哈希、数据库状态、恢复差异 | 越界 100% 拒绝；无半成品被下载；备份只在 `backup/`；恢复后哈希一致 | 未执行 |
| TV-10 日志脱敏 | 注入假密钥、中文、换行、异常和父子进程事件，模拟进程崩溃与日志切分 | 每行 JSON、白名单字段、trace 关联、丢失/串行情况、敏感原文扫描 | 密钥和完整数据行不落盘；request/run/model 调用可关联；崩溃不破坏 Web 服务 | 未执行 |
| TV-11 浏览器与测试 | pytest/Playwright 在 Chrome、Edge 目标版本跑上传、澄清、成功、超时、截断和下载 | 浏览器版本、截图、trace、重试次数、非确定性失败 | PRD 目标浏览器通过；任何重试都需披露；安全拒绝以底层测试为主 | 未执行 |
| TV-12 清洁部署 | 在清洁 Windows 环境分别验证推荐运行时与必要时的备选运行时，从不同当前目录执行锁定安装、构建、启动、停止、取消、备份和恢复 | Python/Node/uv 精确版本、锁文件差异、完整命令、路径、端口和备份位置 | 锁文件过期即失败；仅回环可访问；工作进程正常；备份不写 C 盘；恢复可重复；据此锁定运行时补丁版本 | 未执行 |

### 13.1 禁止的实验解释

- 小样本模型实验不能外推为真实用户准确率或统计显著结论。
- 同源 SQLite/DuckDB 结果一致只能证明实现一致，仍需独立标准答案验证业务正确性。
- 测试框架自动重试后的“通过”必须披露重试，不得隐藏不稳定用例。
- 实验未执行前，不得写“性能提升”“零延迟”“生产级稳定”“100% 安全已验证”。

---

## 14. 关键风险与反转条件

| 风险 | 影响 | 当前处理 | 反转条件 |
|---|---|---|---|
| 模型结构合法但语义错误 | 错误指标/时间条件 | TV-03 独立标准答案、Pydantic 与语义目录复验 | Plus/Flash 均不可用时更换模型/供应商，不放松校验 |
| SQLite 聚合或窗口计数不达标 | 15 秒/简单查询目标失败 | TV-05 同数据对比 | DuckDB 实测达标才替换分析库 |
| Job Object 被误认为完整沙箱 | AR-T06 虚假通过 | 恶意 SQL 载荷为 TV-07 硬门槛，任意代码仅作增强风险探查 | 需要抵御任意 worker 代码时升级低权限账号/ACL/防火墙并重新评审 |
| Matplotlib 中文/静态体验不满足 | 缺字或用户需要交互 | TV-08、表格始终保留 | 确认交互图为硬需求后采用 ECharts，并重新设计导出契约 |
| pandas/openpyxl 兼容或资源不达标 | 文件无法导入或超限 | TV-04、明确 Excel 范围 | Polars/fastexcel 同规则实测更优才替换 |
| 双 SQL 库方言/参数复杂 | 合法查询误拒或构建错误 | TV-06、锁定版本、负面用例 | 无法稳定维护时简化 SQLGlot，但不降低安全要求 |
| 双语言构建与许可证维护 | 发布遗漏依赖/声明 | uv/npm 锁文件、扫描和第三方声明 | 无反转；这是持续维护要求 |

---

## 15. 评审记录与剩余确认

2026-12-04，项目负责人明确表示第 1～8 项均同意。记录如下；“技术方向已确认”不等于实验已通过或功能已实现。

| 评审项 | 确认结论 | 状态 |
|---|---|---|
| 1. 推荐技术栈 | 按第 0.1 节推荐组合推进，具体依赖版本通过锁文件管理 | 已确认 |
| 2. SQLite-only 先行 | SQLite 达标则不增加 DuckDB；不达标且 DuckDB 同规则实测达标才替换分析库 | 已确认，TV-05 未执行 |
| 3. Matplotlib 静态 PNG | 页面和下载复用同一图片；MVP 不做悬停、缩放等交互图 | 已确认 |
| 4. 模型接入 | 默认百炼 + OpenAI Python SDK + 严格 JSON Schema；DeepSeek 可作对照；默认模型由 TV-03 决定 | 接入方向已确认，模型版本待验证 |
| 5. Excel 范围 | 首版 `.csv/.xlsx/.xlsm`，不额外支持旧式 `.xls` | 已确认 |
| 6. AR-T06 隔离强度 | 采用轻量解释：防恶意用户输入、模型输出和 SQL 载荷；独立 worker、只读数据库、查询白名单和子进程密钥清理必须通过 TV-07。任意 worker 代码的 OS 级强隔离留作后续增强 | 已确认，TV-07 未执行 |
| 7. 不引入非必要组件 | MVP 不引入 Qwen-Agent、Redis/Celery/RQ、Docker Compose、OpenTelemetry 和 ECharts 服务端导出 | 已确认 |
| 8. MVE 验证门槛 | TV-01～TV-12 作为后续实施门槛，先形成可执行测试并记录真实结果 | 已确认，全部未执行 |

补充确认：真实 API Key 只从本机操作系统环境变量读取，不写入 `.env`；详见 TS-03 与 decision-log。

---

## 14. V1.2 增补选型：多数据集联合分析（TS-13～TS-15）

> 对应 [05-architecture.md](./05-architecture.md) §17。已确认架构口径（DEC-20261208-54）：Q12=A 两张规范化范围表；Q13=A 模型引用 relation_id；Q14=A 错误码拆分。以下三项为本期新增技术取舍。

### 14.1 TS-13 数据库迁移机制

| 维度 | A：沿用版本化校验和迁移（0008 SQL + checksum + 原子回滚） | B：引入 Alembic |
|---|---|---|
| 功能适配 | 本期仅 3 张新表、**只增不改**，手工 SQL 完全覆盖 | 自动 diff/多环境版本管理，能力富余[cite:30] |
| 开发难度 | 低：与 0001～0007 完全同构，迁移测试直接复用 | 中：需接入版本模型、autogenerate 与现有校验和机制并轨 |
| 稳定性 | 既有机制已通过 7 次迁移 + 失败回滚测试 | 成熟工具；但双轨（校验和 + Alembic 版本）需重新验证一致性 |
| 运行成本 | 无新依赖 | 无常驻服务；多一个依赖 |
| 维护成本 | 低 | 中：升级/降级语义与现有"失败原子回滚"约定需对齐 |
| 许可证 | 自研 SQL 文件，无新增许可 | MIT[cite:30] |

**推荐 A**：只增不改的 3 张表用不上 Alembic 的自动迁移能力，引入会造成两套版本模型并存；**B 作升级路径**：当出现改列/回填等复杂演进时再引入，届时以校验和机制生成基线。**禁止**：为 V1.2 单独再造第四套迁移机制。

### 14.2 TS-14 受控 JOIN 编译实现

| 维度 | A：SQLAlchemy Core `join()` 构造 | B：受控 SQL 模板拼接标识符 | C：原生 sqlite3 全手写 SQL |
|---|---|---|---|
| 功能适配 | ON 用内部列对象、JOIN 类型参数化；双 SQL（count/分页）沿用现有 builder 路径 | 能实现，但标识符拼接即字符串拼接 SQL | 能实现，全部重建 |
| 安全性 | 值绑定天然保留；标识符仅来自 ExecutionCatalog（hash） | 内部标识符虽受控，但违反"QueryBuilder 禁字符串拼接"工程规范（memory 约束），审计要逐行盯模板 | 安全性取决于实现者，失去框架层护栏 |
| 开发难度 | 低：现有 Core builder 扩展 join 子句 | 低到中 | 高：计数/截断/守卫逻辑全重写 |
| 稳定性 | 沿用已过 800+ 测试的构建层 | 新模板引入新错误面 | 全新代码面 |
| 维护成本 | 低 | 中（模板与校验层口径易漂移） | 高 |

**推荐 A**：与既有"参数化 + Core 构建 + 独立 AST 校验"双层架构无缝衔接；**B/C 禁止**：字符串拼接 SQL 与全手写都违反已确认的构建层规范，安全回归成本远高于收益。

### 14.3 TS-15 QueryPolicy 的 JOIN 等价校验实现

| 维度 | A：AST 三元组归一化比对 | B：规范化 SQL 文本比对 | C：只校验表在 scope + JOIN 数量 |
|---|---|---|---|
| 功能适配 | 提取 ON 谓词 → (左列, 右列, 类型) 集合，与声明映射比对（左右方向可交换） | transpile 规范方言后字符串相等 | 不校验 ON 等价 |
| 正确性 | 语义级比对，抗别名/大小写/括号差异 | 受别名与格式影响，假阴/假阳难控 | **放弃等价校验 = 攻击面**：可改 ON 做错配/笛卡尔，违背 BR-016 |
| 开发难度 | 中：SQLGlot 节点遍历 + 归一化 | 低 | 低 |
| 稳定性 | 依赖 SQLGlot AST 表示（别名解析），**待 TV-15** | 文本脆性 | 语义漏洞 |
| 维护成本 | 中 | 中 | 低但不可接受 |

**推荐 A**：与"声明即白名单"语义严格对应，误拒可进缺陷集复核；**B 作对照测试**（同一输入两种实现交叉验证，防 A 的归一化 bug）；**C 明确否决**——不校验 ON 等价等于把 JOIN 白名单做成摆设。风险：SQLGlot 对 JOIN/别名的 AST 形态需 TV-15 负面集实测（方向交换、别名、子查询、非等值、缺 ON、多谓词）。

### 14.4 V1.2 验证任务（TV-13～TV-15）

| ID | 目标 | 方法 | 记录 | 门槛 | 状态 |
|---|---|---|---|---|---|
| TV-13 迁移与兼容 | 0008 迁移成功/失败回滚；历史 run 无 scope 行展示回退；删除级联三表清理 | 迁移测试 + 既有删除链回归 | 版本、校验和、回滚差异 | 失败原子回滚；历史数据零回填可读 | 未执行 |
| TV-14 JOIN 编译 | 声明→JOIN SQL 的正确性；LEFT/INNER；count 双 SQL；数值守卫；3 表边界 | 独立计算器对照（不自证）+ 黄金集跨表用例 | 生成 SQL、结果哈希、耗时 | 与独立计算器 100% 一致；超时/截断口径不变 | 未执行 |
| TV-15 AST 等价校验 | 方向交换/别名/大小写/子查询嵌套/非等值/缺 ON/多谓词/未声明表 | SQLGlot 负面集 + 与 TS-15-B 文本比对交叉验证 | AST 节点、判定原因 | 未声明/非等值 100% 拒绝；合法变体不误拒（误拒进缺陷集） | 未执行 |

### 14.5 V1.2 技术决策清单

| # | 决策 | 结论 | 状态 |
|---|---|---|---|
| 1 | 迁移机制 | 沿用版本化校验和迁移，Alembic 留作复杂演进升级路径 | 已确认（DEC-20261208-54） |
| 2 | JOIN 编译 | SQLAlchemy Core 构造，禁止字符串拼接 SQL | 已确认 |
| 3 | JOIN 等价校验 | AST 三元组归一化比对，文本比对作交叉对照，不校验 ON 的方案否决 | 已确认 |
| 4 | 新增验证门槛 | TV-13～TV-15 为 V1.2 发布门槛，先形成可执行测试再实现 | 已确认 |

---

## 15. FR-067 增补选型：MySQL 本地数据源（TS-16，2026-12-10）

### 15.1 方案比较（MySQL 客户端驱动）

| 方案 | 优点 | 缺点 |
|---|---|---|
| **PyMySQL（推荐，已选）** | 纯 Python（无 C 编译，Windows 安装零摩擦）；DBAPI 2.0 接口；支持 SSL、连接/读取超时参数 | 性能弱于 C 驱动（对 10 万行快照导入足够） |
| mysql-connector-python | Oracle 官方维护 | 包体大、历史版本有重复连接 bug 记录 |
| PyMySQL + mysqlclient | 极致性能 | mysqlclient 需 C 编译环境，Windows 部署摩擦大，与"本地单用户工具"定位不匹配 |

### 15.2 推荐、替代与放弃理由

- **选定 PyMySQL**：导入吞吐瓶颈在 CSV 写盘与 SQLite 物化，不在驱动；部署简单性优先（DEC-20261210-80）。
- **连接方式**：单次操作"短连接 + READ ONLY 会话"，不建连接池（非目标）；超时 10s/导入总 60s（BR-105）。
- **快照中转格式选 CSV 而非直写 SQLite**：最大化复用 create_upload 链路（DEC-20261210-80 方案 A1），字段推断单口径；CSV 往返保真由 TC-MY-10 独立计算器对照守护。

## 16. FR-068 增补选型：周报/月报生成（TS-17，2026-12-10）

> 增量规格见 [28-increment-prd-fr068-weekly-monthly-report.md](../specs/28-increment-prd-fr068-weekly-monthly-report.md)。**零新增第三方依赖**：查询（SQLAlchemy Core）、图表（Matplotlib Agg）、数字校验（自研 explanation_validator）、提示词加载（PromptRegistry）、受控存储全部复用。

### 16.1 方案比较（槽位结果存储）

| 方案 | 优点 | 缺点 |
|---|---|---|
| **JSON 快照列（推荐，已选）** | 一张表零 JOIN；沿用 intent_json/semantic_snapshot_json 既有模式；槽位 ≤5 无查询/索引需求 | 槽位级 ad-hoc（临时即席）查询需解析 JSON |
| 独立 report_slots 表 | 可 SQL 审计单槽位历史 | 多一张表+迁移成本，本期无此查询需求，过度设计 |

### 16.2 方案比较（生成方式）

| 方案 | 优点 | 缺点 |
|---|---|---|
| **同步 API（推荐，已选）** | 实现最简、无轮询无状态机膨胀；正常 <30s（本地 SQLite 毫秒级 + 模型 1 次） | 最坏 ≈95s（模型 90s 超时后降级），需前端 150s 超时配合 |
| 后台任务+短轮询 | 长任务更稳 | 复杂度高（任务队列/状态机/轮询接口），与"不过度设计"冲突 |

### 16.3 推荐、替代与放弃理由

- **报告格式选 Markdown+PNG+CSV 三件套**（DEC-20261210-84）：与既有导出链路（FR-044）同模式，口径说明生成可复用；HTML 需维护样式模板、DOCX 需新增 python-docx 依赖，本期性价比低，放弃。
- **解读提示词新建 `report.summarize` 而非复用 `explanation.explain`**：报告解读输入形态（多槽位本期/上期/环比）与单结果解释不同，模板变量契约不同；按提示词版本管理规范独立登记，避免污染已验证的解释提示词。
- **周期计算用纯函数自研**（datetime 标准库）：ISO 周边界逻辑简单（周一为始），引入 dateutil 等日期库无必要。

## 17. V2.0 权限与协作增补选型（TS-18～TS-20，2026-12-10）

> 对应 [05-architecture.md](./05-architecture.md) §20、[03-PRD.md](./03-PRD.md) BR-127/128、SEC-012~014；Q-S1~S3 已拍板（DEC-20261210-97）：服务端会话表 + 随机令牌 / 乐观并发 / 新建默认私有 + 存量默认团队共享。比较维度沿 §1.1，官方依据见 Sources [cite:31]~[cite:33]（访问日期 2026-12-10）。

### 17.1 TS-18 口令慢哈希算法

> BR-127 口径为"加盐慢哈希（scrypt/bcrypt）"，本节在二者之间定选。慢哈希（故意慢的单向变换）+ 盐（salt，每账号独立随机串，防彩虹表（预计算哈希对照表）撞库）。

| 方案 | 优点 | 缺点 |
|---|---|---|
| **scrypt（推荐）** | Python 标准库 `hashlib.scrypt`（RFC 7914），零新增依赖；内存硬化（memory-hard，攻击者用 GPU/ASIC（专用并行硬件）爆破时内存成本剧增）；无输入长度截断；N/r/p 参数可调 | 参数过重会拖慢登录；需显式设置 `maxmem`（OpenSSL 默认内存上限 32 MiB，N=2^17 需要 128 MiB，不设会直接报错） |
| bcrypt（`bcrypt` 第三方包） | 生态成熟、久经考验 | 72 字节输入截断（超长口令被静默截断，语义陷阱）；需新增第三方依赖（C 扩展，Windows 安装摩擦）；OWASP 定位"仅遗留系统使用"（[cite:31]） |
| （参考）Argon2id | OWASP 首选算法 | 需 argon2-cffi 依赖；超出 BR-127 已确认口径（scrypt/bcrypt 二选一），改选需走 PRD 修订，不在本期 |

- **选定 scrypt**：BR-127 范围内，scrypt 是 OWASP"Argon2id 不可用时"的推荐项（Python 标准库无 Argon2id，即属此情形）；零新增依赖（沿 TS-11 依赖锁定最小化原则）；无 72 字节截断陷阱。
- **参数取 OWASP 下限**：N=2^17、r=8、p=1（约 128 MiB 内存代价）；`hashlib.scrypt` 调用显式把 `maxmem` 提到 256 MiB。OWASP 要求哈希计算不超过 1 秒（[cite:31]）；实机耗时在 TV-16 实测记录，不达标再下调 N 并如实记录理由。
- **存储格式**：`users.password_hash` 存自描述串 `scrypt$N$r$p$salt_b64$hash_b64`（参数随哈希保存，未来提高 N 可在下次登录时渐进重哈希）；`users.salt` 列存 16 字节随机盐（`secrets.token_bytes`）。明文口令永不落库、不进日志（SEC-012）。
- **放弃理由**：bcrypt——72 字节截断 + C 扩展依赖 + OWASP"仅遗留"定位；Argon2id——超出 BR-127 已确认口径，如需改选须先修订 PRD。

### 17.2 TS-19 会话传输方式

> Q-S1 已定服务端会话表 + 随机令牌；本节定令牌从浏览器到服务端的携带方式。令牌生成用标准库 `secrets.token_urlsafe(32)`（加密安全随机数，不可预测，SEC-013）。

| 方案 | 优点 | 缺点 |
|---|---|---|
| **HttpOnly Cookie（推荐）** | HttpOnly（JavaScript 读不到令牌，XSS（跨站脚本攻击，向页面注入恶意 JS）偷不走会话）；浏览器自动携带，前端零改动；令牌不进 URL（SEC-013） | CSRF（跨站请求伪造，恶意站点借浏览器自动携带 Cookie 冒发请求）需防御；明文 HTTP 下无法设置 Secure 属性 |
| Authorization 请求头 Token（前端存 localStorage） | 无 CSRF 风险（不自动携带）；跨端（脚本/curl）调用方便 | 令牌进 JS 可读的 localStorage，XSS 可直接窃取；每个请求需前端手动附加；与 SEC-013"防令牌窃取"目标冲突更大 |

- **选定 HttpOnly Cookie + SameSite=Lax**：局域网团队产品，防 XSS 窃取令牌优先；SameSite=Lax（浏览器规则：跨站 POST 请求不携带此 Cookie）阻断 CSRF 主线；写请求再校验 `Origin`/`Sec-Fetch-Site` 请求头做双保险（纵深防御）。
- **Secure 属性限制（如实记录）**：部署是内网明文 HTTP（SEC-017），Cookie 不能带 Secure（带了浏览器不会回传，功能直接坏）；同网段窃听风险已在 SEC-017 明示，HTTPS 留后续版本，届时加 Secure 属性即可，无需改架构。
- **API 兼容**：FastAPI 原生支持 Cookie 参数读取（[cite:33]）；`/docs` 调试页受浏览器 JS 限制发不出 Cookie，会话验收走前端真机（沿既有惯例）。
- **放弃请求头 Token**：localStorage 窃取面大；本产品前端与 API 同源（同机部署），Cookie 自动携带收益完整，跨端调用场景不存在。

### 17.3 TS-20 防暴力破解（登录锁定）实现

> BR-128/EX-046 口径：失败 5 次锁定 10 分钟（Q-A1），参数可配置；SEC-014 要求失败与锁定均记审计。

| 方案 | 优点 | 缺点 |
|---|---|---|
| **users 行计数列（推荐）** | 复用迁移 0012 既定列（failed_login_count/locked_until）；单语句原子自增；查询/审计简单 | 精确"滑动窗口 10 分钟内 5 次"需额外时间戳（本产品不需要） |
| 独立 login_attempts 表（滑动窗口） | 精确时间窗计数、可追溯每次尝试 | 多一张表 + 清理任务；3~10 人团队过度设计 |
| 进程内存计数 | 实现最简 | 重启即清零（可借重启绕过锁定）；多进程不一致；与 SEC-014"失败记审计"脱节 |

- **选定 users 行计数**：`UPDATE users SET failed_login_count = failed_login_count + 1 WHERE ...` 单语句原子自增（SQLite 单写者（同一时刻只允许一个写事务）下天然串行）；命中阈值时同事务写 `locked_until = now + 10 分钟` 并记审计（EX-046）。
- **清零策略**：登录成功清零；锁定到期（locked_until 早于当前时间）自动视为解锁并清零重计，无需后台任务；管理员重置密码时同步清零（FR-070）。
- **并发防绕过（AR-T25）**：自增与阈值判定放同一事务——`UPDATE ... WHERE failed_login_count < 5`，到达阈值即置锁，两个并发失败请求不可能各自只记到 4 次。
- **放弃理由**：滑动窗口表——Q-A1 已确认"连续失败 5 次"语义，计数列与之一致，窗口表是超配；内存计数——重启清零直接不满足安全语义。

### 17.4 V2.0 验证任务（TV-16～TV-18，发布门槛）

| 任务 | 验证内容 |
|---|---|
| TV-16 | scrypt 参数实机：N=2^17 下登录校验耗时实测（目标 <1 s，记录真实值）；maxmem 配置实证；同口令两账号哈希/盐不同；库中无明文（与 TC-COL-08 同口径） |
| TV-17 | Cookie 会话：HttpOnly 生效（JS `document.cookie` 读不到令牌）；SameSite=Lax 阻断跨站 POST 自动携带；改密/停用后旧 Cookie 请求 401（与 TC-COL-09 同口径） |
| TV-18 | 锁定并发：并发 6 个失败登录原子计数不绕过 5 次阈值；锁定到期自动恢复；失败与锁定均有审计（与 TC-COL-02 同口径） |

### 17.5 V2.0 技术决策清单（待负责人拍板）

| # | 决策点 | 推荐方案 | 状态 |
|---|---|---|---|
| Q-T1 | 口令慢哈希 | scrypt（hashlib 标准库，N=2^17/r=8/p=1，maxmem 256 MiB） | 待确认 |
| Q-T2 | 会话传输 | HttpOnly Cookie + SameSite=Lax + Origin 校验双保险 | 待确认 |
| Q-T3 | 登录锁定实现 | users 行原子计数 + 锁定到期自动解锁 | 待确认 |

---

## Sources

> 以下均为官方文档、官方仓库或官方许可证；统一访问日期为 2026-12-04。多链接条目用于核对同一技术组的能力与许可证，不代表多个独立性能实测来源。

<a id="cite-1"></a>[cite:1] FastAPI：[功能](https://fastapi.tiangolo.com/features/)、[上传](https://fastapi.tiangolo.com/tutorial/request-files/)、[后台任务](https://fastapi.tiangolo.com/tutorial/background-tasks/)、[Uvicorn 部署](https://fastapi.tiangolo.com/deployment/manually/)、[FastAPI 许可证](https://raw.githubusercontent.com/fastapi/fastapi/master/LICENSE)、[Uvicorn 许可证](https://raw.githubusercontent.com/encode/uvicorn/master/LICENSE.md)

<a id="cite-2"></a>[cite:2] Flask/jsonschema/Waitress：[Flask 上传](https://flask.palletsprojects.com/en/stable/patterns/fileuploads/)、[jsonschema 校验](https://python-jsonschema.readthedocs.io/en/stable/validate/)、[Waitress](https://flask.palletsprojects.com/en/stable/deploying/waitress/)、[Flask 许可证](https://raw.githubusercontent.com/pallets/flask/main/LICENSE.txt)、[jsonschema 许可证](https://raw.githubusercontent.com/python-jsonschema/jsonschema/main/COPYING)、[Waitress 许可证](https://raw.githubusercontent.com/Pylons/waitress/main/LICENSE.txt)

<a id="cite-3"></a>[cite:3] Pydantic：[严格模式](https://docs.pydantic.dev/latest/concepts/strict_mode/)、[额外字段配置](https://docs.pydantic.dev/latest/api/config/)、[许可证](https://raw.githubusercontent.com/pydantic/pydantic/main/LICENSE)

<a id="cite-4"></a>[cite:4] Vue 技术组：[Vue](https://vuejs.org/guide/introduction.html)、[Vite](https://vite.dev/guide/)、[Pinia](https://pinia.vuejs.org/introduction.html)、[Element Plus](https://element-plus.org/en-US/guide/design.html)、[Vue 许可证](https://raw.githubusercontent.com/vuejs/core/main/LICENSE)、[Vite 许可证](https://raw.githubusercontent.com/vitejs/vite/main/LICENSE)、[Pinia 许可证](https://raw.githubusercontent.com/vuejs/pinia/v3/LICENSE)、[Element Plus 许可证](https://raw.githubusercontent.com/element-plus/element-plus/dev/LICENSE)

<a id="cite-5"></a>[cite:5] React 技术组：[React](https://react.dev/learn)、[Zustand](https://zustand.docs.pmnd.rs/)、[Ant Design](https://ant.design/docs/react/introduce)、[React 许可证](https://raw.githubusercontent.com/facebook/react/main/LICENSE)、[Zustand 许可证](https://raw.githubusercontent.com/pmndrs/zustand/main/LICENSE)、[Ant Design 许可证](https://raw.githubusercontent.com/ant-design/ant-design/master/LICENSE)

<a id="cite-6"></a>[cite:6] Gradio：[文档](https://www.gradio.app/docs)、[许可证](https://raw.githubusercontent.com/gradio-app/gradio/main/LICENSE)

<a id="cite-7"></a>[cite:7] 阿里云百炼：[OpenAI 兼容调用](https://help.aliyun.com/zh/model-studio/qwen-api-via-openai-chat-completions)、[结构化输出及支持模型](https://help.aliyun.com/zh/model-studio/qwen-structured-output)、[官方计费](https://help.aliyun.com/zh/model-studio/model-pricing)

<a id="cite-8"></a>[cite:8] DashScope：[原生 API](https://help.aliyun.com/zh/model-studio/qwen-api-via-dashscope)、[SDK 与许可证信息](https://pypi.org/project/dashscope/)

<a id="cite-9"></a>[cite:9] Ollama：[结构化输出](https://docs.ollama.com/capabilities/structured-outputs)、[OpenAI 兼容](https://docs.ollama.com/openai)、[Windows](https://docs.ollama.com/windows)、[许可证](https://raw.githubusercontent.com/ollama/ollama/main/LICENSE)

<a id="cite-10"></a>[cite:10] Qwen-Agent：[官方定位](https://qwenlm.github.io/Qwen-Agent/en/guide/)、[许可证](https://raw.githubusercontent.com/QwenLM/Qwen-Agent/main/LICENSE)

<a id="cite-11"></a>[cite:11] pandas：[read_csv](https://pandas.pydata.org/docs/reference/api/pandas.read_csv.html)、[read_excel](https://pandas.pydata.org/docs/reference/api/pandas.read_excel.html)、[许可证](https://raw.githubusercontent.com/pandas-dev/pandas/main/LICENSE)

<a id="cite-12"></a>[cite:12] openpyxl/defusedxml：[格式、MIT/Expat 许可证与安全说明](https://openpyxl.readthedocs.io/en/stable/)、[defusedxml 许可证](https://raw.githubusercontent.com/tiran/defusedxml/main/LICENSE)

<a id="cite-13"></a>[cite:13] Polars/fastexcel：[Polars CSV](https://docs.pola.rs/api/python/stable/reference/api/polars.read_csv.html)、[Excel](https://docs.pola.rs/user-guide/io/excel/)、[Polars 许可证](https://raw.githubusercontent.com/pola-rs/polars/main/LICENSE)、[fastexcel](https://fastexcel.toucantoco.dev/fastexcel.html)、[fastexcel 许可证](https://raw.githubusercontent.com/ToucanToco/fastexcel/main/LICENSE)

<a id="cite-14"></a>[cite:14] SQLite：[公有领域声明](https://www.sqlite.org/copyright.html)、[窗口函数](https://www.sqlite.org/windowfunctions.html)、[query_only](https://www.sqlite.org/pragma.html#pragma_query_only)、[备份 API](https://www.sqlite.org/backup.html)、[Python sqlite3 authorizer](https://docs.python.org/3/library/sqlite3.html#sqlite3.Connection.set_authorizer)

<a id="cite-15"></a>[cite:15] DuckDB：[并发](https://duckdb.org/docs/stable/connect/concurrency)、[Python 只读与参数绑定](https://duckdb.org/docs/stable/clients/python/dbapi)、[窗口函数](https://duckdb.org/docs/stable/sql/functions/window_functions)、[Windows 安装](https://www.duckdb.org/install/)、[许可证](https://raw.githubusercontent.com/duckdb/duckdb/main/LICENSE)

<a id="cite-16"></a>[cite:16] SQLAlchemy：[绑定参数](https://docs.sqlalchemy.org/en/20/core/sqlelement.html)、[SQLite 方言](https://docs.sqlalchemy.org/en/20/dialects/sqlite.html)、[许可证](https://raw.githubusercontent.com/sqlalchemy/sqlalchemy/main/LICENSE)

<a id="cite-17"></a>[cite:17] SQLGlot：[解析与构建](https://sqlglot.com/sqlglot.html)、[许可证](https://raw.githubusercontent.com/tobymao/sqlglot/main/LICENSE)

<a id="cite-18"></a>[cite:18] Python multiprocessing：[官方文档](https://docs.python.org/3/library/multiprocessing.html)、[Python 许可证](https://docs.python.org/3/license.html)

<a id="cite-19"></a>[cite:19] Windows Job Object：[Microsoft Job Objects](https://learn.microsoft.com/en-us/windows/win32/procthread/job-objects)、[AssignProcessToJobObject](https://learn.microsoft.com/en-us/windows/win32/api/jobapi2/nf-jobapi2-assignprocesstojobobject)、[TerminateJobObject](https://learn.microsoft.com/en-us/windows/win32/api/jobapi2/nf-jobapi2-terminatejobobject)、[pywin32 win32job](https://mhammond.github.io/pywin32/win32job.html)、[pywin32 许可说明](https://pypi.org/project/pywin32/)

<a id="cite-20"></a>[cite:20] 任务队列：[Celery Windows 说明](https://docs.celeryq.dev/en/stable/getting-started/introduction.html)、[RQ Worker](https://python-rq.org/docs/workers/)、[Celery 许可证](https://raw.githubusercontent.com/celery/celery/main/LICENSE)、[RQ 许可证](https://raw.githubusercontent.com/rq/rq/master/LICENSE)、[Redis 许可证说明](https://redis.io/legal/licenses/)

<a id="cite-21"></a>[cite:21] Matplotlib：[后端](https://matplotlib.org/stable/users/explain/figure/backends.html)、[许可证](https://matplotlib.org/stable/project/license.html)

<a id="cite-22"></a>[cite:22] Apache ECharts：[图像导出](https://echarts.apache.org/en/option.html#toolbox.feature.saveAsImage)、[服务端渲染](https://echarts.apache.org/handbook/en/how-to/cross-platform/server/)、[许可证](https://raw.githubusercontent.com/apache/echarts/master/LICENSE)

<a id="cite-23"></a>[cite:23] SQLite：[内部与外部 BLOB 官方讨论](https://www.sqlite.org/intern-v-extern-blob.html)

<a id="cite-24"></a>[cite:24] 日志：[logging.handlers](https://docs.python.org/3/library/logging.handlers.html#queuehandler)、[structlog processors](https://www.structlog.org/en/stable/processors.html)、[structlog 许可证](https://raw.githubusercontent.com/hynek/structlog/main/LICENSE)、[OpenTelemetry Python 状态](https://opentelemetry.io/docs/languages/python/)、[OpenTelemetry 许可证](https://raw.githubusercontent.com/open-telemetry/opentelemetry-python/main/LICENSE)

<a id="cite-25"></a>[cite:25] 测试：[pytest](https://docs.pytest.org/en/stable/)、[Playwright Python](https://playwright.dev/python/docs/intro)、[Playwright 自动等待](https://playwright.dev/python/docs/writing-tests)、[unittest](https://docs.python.org/3/library/unittest.html)、[Selenium Manager](https://www.selenium.dev/documentation/selenium_manager/)、[pytest 许可证](https://raw.githubusercontent.com/pytest-dev/pytest/main/LICENSE)、[Playwright 许可证](https://raw.githubusercontent.com/microsoft/playwright-python/main/LICENSE)、[Selenium 许可证](https://raw.githubusercontent.com/SeleniumHQ/selenium/trunk/LICENSE)

<a id="cite-26"></a>[cite:26] 部署：[venv](https://docs.python.org/3/library/venv.html)、[Docker Compose](https://docs.docker.com/compose/)、[Docker Windows 条件](https://docs.docker.com/desktop/setup/install/windows-install/)、[Docker Desktop 许可](https://docs.docker.com/subscription/desktop-license/)、[PyInstaller 原理](https://pyinstaller.org/en/stable/operating-mode.html)、[PyInstaller 多进程](https://pyinstaller.org/en/stable/common-issues-and-pitfalls.html)、[PyInstaller 许可证](https://raw.githubusercontent.com/pyinstaller/pyinstaller/develop/COPYING.txt)

<a id="cite-27"></a>[cite:27] 依赖锁定：[uv sync/locked](https://docs.astral.sh/uv/concepts/projects/sync/)、[uv.lock](https://docs.astral.sh/uv/concepts/projects/layout/#the-lockfile)、[uv 许可证](https://raw.githubusercontent.com/astral-sh/uv/main/LICENSE-APACHE)、[pip-tools](https://pip-tools.readthedocs.io/en/stable/)、[pip-tools 许可证](https://raw.githubusercontent.com/jazzband/pip-tools/main/LICENSE)、[Poetry](https://python-poetry.org/docs/basic-usage/)

<a id="cite-28"></a>[cite:28] OpenAI Python SDK：[官方仓库](https://github.com/openai/openai-python)、[Apache-2.0 许可证](https://raw.githubusercontent.com/openai/openai-python/main/LICENSE)

<a id="cite-29"></a>[cite:29] 运行时官方版本状态：[Python 版本支持表](https://devguide.python.org/versions/)、[Node.js Releases](https://nodejs.org/en/about/previous-releases)

<a id="cite-30"></a>[cite:30] Alembic：[官方文档](https://alembic.sqlalchemy.org/)、[Alembic 许可证](https://github.com/sqlalchemy/alembic/blob/main/LICENSE)（MIT）

<a id="cite-31"></a>[cite:31] OWASP Password Storage Cheat Sheet：[口令存储指南（Argon2id/scrypt/bcrypt 参数与定位）](https://cheatsheetseries.owasp.org/cheatsheets/Password_Storage_Cheat_Sheet.html)（访问日期 2026-12-10）

<a id="cite-32"></a>[cite:32] Python hashlib：[hashlib.scrypt（RFC 7914）](https://docs.python.org/3/library/hashlib.html#hashlib.scrypt)（访问日期 2026-12-10）

<a id="cite-33"></a>[cite:33] FastAPI：[Cookie 参数](https://fastapi.tiangolo.com/tutorial/cookie-params/)（访问日期 2026-12-10）

> 许可证名称按上述官方页面记录；实际发布前仍须以 uv/npm 锁定的具体版本和全部传递依赖重新审计并生成第三方声明。
