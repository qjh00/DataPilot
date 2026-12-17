# DataPilot · 数据领航员

> 本地可信 AI 经营分析助手 · 自然语言 → 安全参数化 SQL → 图表 · 报表 · 可审计导出

## 🚀 项目入口

| 入口 | 状态 | 链接 |
|------|------|------|
| 在线产品体验 | 待部署 | — |
| 产品设计文档（飞书） | 待接入 | — |
| 项目演示视频 | 待录制 | — |

---

## 一、项目简介

**DataPilot** 是一款面向中小电商团队的本地 AI 经营分析工具。用户用自然语言提问（"上个月天猫渠道销售额 TOP10 的商品是哪些？"），系统自动完成意图理解、SQL 生成、安全校验、只读查询、图表渲染和结果解读，全程无代码。

**核心设计理念**：大模型只负责"听人话、讲人话"，所有计算、安全、权限、SQL 生成和数据一致性校验全部由确定性程序完成。不依赖任何向量数据库、Agent 框架或外部 SaaS 服务，单机即可运行。

---

## 二、产品背景与用户痛点

中小电商团队（10–50 人规模）普遍面临：

- **数据散**：销售数据藏在 Excel、CSV、ERP 导出文件里，没人会写 SQL
- **响应慢**：运营同学想查一个"近 7 天退款率"，得等 IT 排期
- **风险高**：网上 AI 助手把数据发到云端，不敢用真实经营数据
- **不可追溯**：AI 生成的答案不知道对不对，也没人能解释"为什么是这个数"

DataPilot 的差异化价值：

| 特性 | 通用 AI 助手 | DataPilot |
|------|-------------|-----------|
| SQL 生成方式 | 模型直接生成 | 模型输出结构化意图 → 程序生成参数化 SQL |
| 安全保障 | 靠 Prompt 约束 | QueryPolicy AST 白名单 + 独立只读子进程 + SQLite URI 保护 |
| 结果可追溯 | 模糊 | 每条查询附带完整证据：SQL、参数、提示词版本、执行时间 |
| 数据存储 | 上传到云端 | 全部保存在本地 SQLite，模型只接收列名和数据样本 |
| 协作权限 | 无 | 用户体系 + RBAC + 数据集归属隔离 + 审计日志 |

---

## 三、核心功能

### 分析查询
- 自然语言多轮提问（单轮 + 上下文继承 + 澄清点选）
- 自动识别维度（时间/渠道/品类）和指标（金额/数量/平均）
- 日期偏移、周/月/季度自然时间趋势（"上周"、"3 月份"、"Q1"）
- 自动生成图表（折线图 = 日期维度；柱状图 = 类别维度）
- 按需 AI 解读（查询成功后点击生成，避免不必要等待）

### 数据导入
- CSV / XLSX 上传，自动字段类型识别（数值 / 日期 / 文本）
- MySQL 只读快照导入（`FR-067`，本地回环安全）
- 数据集关联声明（多表联合查询，安全 JOIN 校验）

### 指标与报表
- 自定义经营指标定义（GMV / 客单价 / 退款率…）
- 模板化月报 / 周报 / 季报自动生成（`FR-068`）
- 指标版本历史与差异对比

### 协作与安全
- 用户体系：管理员 / 普通用户 / 只读访客三级角色（RBAC）
- 数据集归属隔离：创建者可见，共享可配置
- 审计日志：关键操作全链路留痕（防改触发器硬约束）
- 结果同源校验：表格、图表、导出、证据通过 `result_hash` 绑定
- 一键导出 CSV / Markdown / PNG 三件套（带公式注入防护）

---

## 四、技术栈

| 层 | 技术 | 作用 |
|----|------|------|
| **前端** | Vue 3 + Vite + Element Plus + Pinia + TypeScript | SPA 单页应用，状态管理，UI 组件库 |
| **后端** | FastAPI + Uvicorn | REST API 服务，ASGI 异步 |
| **数据** | SQLite（元数据库 + 分析库分离） | 轻量嵌入式数据库，零运维 |
| **SQL 生成** | SQLAlchemy Core（参数化绑定）+ SQLGlot（AST 白名单校验） | 确定性 SQL 生成与安全守卫 |
| **AI 模型** | 阿里云百炼 DashScope · qwen3.8-flash（openai-compatible 端点） | 意图解析、澄清问答、结果解读、报表解读 |
| **安全** | SQLite URI mode=ro + authorizer 回调 + 独立 QueryWorker 子进程 + Windows Job Object 进程树杀停 | 多重只读兜底，进程隔离 |
| **图表** | Matplotlib（Agg 无 GUI 后端） | 静态图表渲染 |
| **数据解析** | pandas + openpyxl + defusedxml | CSV/Excel 分块读取，XML 炸弹防护 |
| **密码** | hashlib.scrypt（N=131072, r=8, p=1, dklen=32） | 渐进式口令哈希，自描述串 |
| **提示词** | 文件化版本管理 + registry.yaml | 18 个意图提示词版本 + SHA-256 指纹校验 |
| **测试** | pytest（后端单元/集成/契约/安全/回归）+ node --test（前端） | 全量回归 2270 passed |
| **构建** | uv（Python）+ npm（前端） | 依赖管理与锁定 |

> 关于 Agent / RAG / 工作流：DataPilot 采用"模型 + 程序"混合架构，**不使用 LangChain、LlamaIndex、向量数据库或 MCP**。模型的角色被严格限定在"自然语言理解"和"受限解读"两个边界内，SQL 生成、安全、执行全部由确定性程序完成。

---

## 五、系统架构

```mermaid
flowchart TB
    subgraph 用户层
        User[用户 · 浏览器]
    end

    subgraph 前端 Vue 3 SPA
        FE[AnalysisView<br/>登录 / 数据集 / 查询 / 图表 / 导出]
    end

    subgraph 后端 FastAPI
        API[api/runs api/auth api/datasets api/...]
        Auth[AuthMiddleware<br/>RbacGuard<br/>OwnershipGuard]
        Orch[AnalysisOrchestrator · 分析编排器]
        Ctx[ContextBuilder<br/>目录元数据 + 提示词选择]
        GW[ModelGateway · 模型网关<br/>DashScope openai-compatible]
        QB[QueryBuilder · 确定性 SQL 生成]
        QP[QueryPolicy · SQLGlot AST 白名单]
    end

    subgraph QueryWorker 独立只读子进程
        Worker[QueryWorker<br/>SQLite URI mode=ro<br/>authorizer 白名单]
    end

    subgraph 本地 SQLite
        Meta[(metadata.db<br/>数据集 / 用户 / 运行 / 指标)]
        Ana[(analytics.db<br/>用户上传数据)]
    end

    User --> FE --> API
    API --> Auth --> Orch
    Orch --> Ctx --> GW
    GW -- 结构化 JSON 意图 --> Orch
    Orch --> QB --> QP
    QP -- 通过 --> Worker
    Worker -- SQLite URI ro --> Ana
    QP -- 拒绝 --> API
    Orch -- 运行记录 --> Meta
    API -- 返回结果 --> FE
```

### 查询安全校验链（决定性能天花板的关键路径）

```
用户问题 → ContextBuilder（目录元数据 + 列名哈希）
         → ModelGateway（JSON Schema 双重校验）
         → QueryBuilder（SQLAlchemy Core 参数化 SQL）
         → QueryPolicy（SQLGlot AST 白名单校验）   ← 核心安全关
         → WorkerClient（IPC 调用独立子进程）
         → QueryWorker（URI ro + authorizer + query_only）
         → 返回结果
```

**安全策略**：禁止 DISTINCT、禁止跨表 JOIN（FR-068 月报汇总表除外）、禁止复杂子查询、数据目录硬编码、进程超时 15 秒、截断 500 行、独立子进程环境中剥离 API 密钥。

---

## 六、项目目录结构

```
datapilot/
├── src/datapilot/                    # 后端源码（Python）
│   ├── api/                          # FastAPI 路由层（REST 接口）
│   ├── domain/                       # 业务领域模型
│   │   ├── schemas/                  # 分析意图 / 澄清 / 字段引用 Schema
│   │   ├── results/                  # 结果视图 / 图表规格 / 行数契约
│   │   ├── metrics/                  # 指标定义 / 模板
│   │   ├── reports/                  # 月报 / 周报装配
│   │   └── query/                    # 查询计划模型
│   ├── services/                     # 业务服务层（30+ 服务）
│   ├── repositories/                 # 数据仓储（SQLite 操作）
│   ├── infrastructure/               # 基础设施
│   │   ├── model/                    # 模型网关 / 解释器 / 错误分类
│   │   ├── analytics/                # SQLite 只读连接 / 目录编译
│   │   ├── parsing/                  # CSV / Excel 解析
│   │   ├── charts/                   # Matplotlib 渲染
│   │   ├── db/migrations/            # 版本化迁移（0001–0015 + 回滚）
│   │   ├── exports/                  # CSV / Markdown / PNG 导出
│   │   └── storage/                  # 受控文件存储
│   ├── worker/                       # QueryWorker 独立子进程
│   └── security/                     # 路径安全校验
├── frontend/                         # 前端源码（Vue 3 + TS）
│   ├── src/
│   │   ├── api/                      # axios REST 客户端
│   │   ├── stores/                   # Pinia 状态管理
│   │   ├── views/                    # 页面组件
│   │   ├── components/               # 可复用 UI 组件
│   │   ├── utils/                    # 纯函数工具库
│   │   └── router/                   # vue-router 路由
│   └── package.json
├── tests/                            # 测试（pytest + node --test）
│   ├── unit/                         # 单元测试（100+）
│   ├── integration/                  # 集成测试（50+）
│   ├── contract/                     # API 契约测试
│   ├── security/                     # 安全边界测试
│   ├── golden/                       # 黄金测试集（47 题）
│   └── fixtures/                     # 测试夹具（独立计算器答案）
├── prompts/                          # 提示词版本库
│   ├── registry.yaml                 # 提示词注册表（active 指针 + SHA-256）
│   ├── intent/                       # 18 个意图解析版本（v1–v18）
│   ├── clarification/ explanation/   # 澄清 / 解释提示词
│   ├── report/                       # 月报解读提示词（v1 / v2）
│   └── shared/                       # 通用安全规则
├── docs/                             # 产品与技术文档
│   ├── 01–10 系列                    # PRD / 架构 / 技术选型 / 开发计划 / 评估
│   ├── decision-log.md               # 关键决策日志
│   ├── deployment.md                 # 部署文档
│   └── interview-knowledge.md        # 面试知识沉淀
├── specs/                            # SpecDD 规格驱动开发文档（11–38）
├── scripts/                          # 运维脚本（start / stop / backup / restore）
├── assets/                           # 演示数据集（电商模拟数据）
├── evals/                            # AI 评估体系
│   ├── baselines/                    # 精选脱敏的历史评估证据
│   ├── cases/                        # 测试用例（黄金问题集）
│   └── runners/                      # 评估运行器
├── pyproject.toml + uv.lock          # 后端依赖锁定
├── .env.example                      # 非敏感配置示例
├── .gitignore                        # 完整运行目录忽略规则
├── LICENSE                           # MIT License
└── README.md
```

---

## 七、本地运行教程

### 环境要求

| 组件 | 版本 |
|------|------|
| Python | 3.12.x（严格） |
| Node.js | 18+ |
| uv | 最新版（`pip install uv` 或独立安装器） |
| 操作系统 | Windows 10/11（开发环境）、Linux（部署环境，未实测） |
| 模型 API Key | 阿里云百炼 DashScope 套餐密钥（`sk-sp-` 开头） |

### 安装与启动

```powershell
# 1. 克隆仓库
git clone https://github.com/<your-org>/datapilot.git
cd datapilot

# 2. 安装后端依赖
uv sync --extra dev

# 3. 安装前端依赖
cd frontend
npm install
cd ..

# 4. 配置环境变量
# 创建 .env 文件（Windows 用户级环境变量更安全）：
[Environment]::SetEnvironmentVariable("DASHSCOPE_API_KEY", "sk-your-actual-key", "User")
# 可选：复制 .env.example 到 .env 并按需修改
Copy-Item .env.example .env

# 5. 一键启动（后端 Uvicorn + 前端 Vite）
.\scripts\start.ps1

# 访问：
# 前端：http://localhost:5280
# 后端健康检查：http://localhost:8123/api/v1/health
```

### 常见问题

| 问题 | 解决 |
|------|------|
| 端口被占用（8123 / 5280） | 先查 `netstat -ano \| findstr :8123`，停掉旧进程；或同步修改 `.env` 中的 `DATAPILOT_PORT`、`DATAPILOT_TRUSTED_ORIGINS` 和 `frontend/vite.config.ts` |
| 旧后端进程导致路由未注册 | 必须重启进程，`git pull` 不会自动重启 |
| 模型 401 错误 | 检查 `DASHSCOPE_API_KEY` 是否为套餐专属 `sk-sp-` 前缀、Base URL 是否为 `https://token-plan.cn-beijing.maas.aliyuncs.com/compatible-mode/v1` |
| 前端 HTTP 局域网访问 CORS | 在 `.env` 的 `DATAPILOT_TRUSTED_ORIGINS` 中显式添加 `http://192.168.x.x:5280` |
| Windows 环境下后端启动异常 | **禁止使用** `uvicorn --reload`（会触发 Worker 子进程权限异常）；统一用 `scripts/start.ps1` |
| 前端 axios 提前中断导致"查询失败" | 后端模型调用超时 90s、前端 axios 超时 90s，必须保持一致（见 `src/datapilot/config.py` 和 `frontend/src/api/client.ts`） |

### 首次管理员初始化

```powershell
# 设置一次性初始口令（仅当用户库为空时允许）
[Environment]::SetEnvironmentVariable("DATAPILOT_BOOTSTRAP_ADMIN_PASSWORD", "YourStrongPwd#123", "Process")
uv run python scripts/bootstrap_admin.py
```

---

## 八、AI 效果评估

### 黄金测试集回归（当前 active 提示词 v18）

| 指标 | 数值 | 口径 |
|------|------|------|
| 黄金回归通过率 | **47 / 47 = 100%** | 自然语言 → 结构化意图匹配率（综合匹配率） |
| 全量后端回归 | **2270 passed / 0 failed / 8 skipped** | 单元 + 集成 + 契约 + 安全 + 回归 |
| 前端测试 | **62 / 62 passed** | `node --test` 纯函数测试 |
| 评估开销（单次完整 47 题） | 约 ¥2–¥3（qwen3.8-flash 套餐价） | 上下文缓存自动折扣 |

### 多轮与趋势专项

| 专项 | 状态 |
|------|------|
| 多轮分析（上下文继承） | ✅ 已通过独立复审 |
| 日期查询安全策略（DP-134） | ✅ 受控 DATE 查询白名单，SQLGlot AST 级校验 |
| 自然时间趋势（DP-135） | ✅ 周 / 月 / 季度，JOIN 类聚合金额放大防护 |
| 过度澄清优化 | ✅ 最高级短语（最好 / 最多 / 最高）默认指标推断 |
| 重试策略 | ✅ 格式/语义错误触发，上限 1 次，脱敏错误信息 |

### 已知局限性

- ⚠️ **不支持大模型自身的上下文窗口扩展**（单次 90s 超时）；多轮上下文由程序侧继承
- ⚠️ 图表自动生成规则简单（日期 → 折线图，文本 → 柱状图），无散点图/热力图
- ⚠️ 前端无国际化（仅中文）
- ⚠️ 无 Docker Compose 一键部署方案
- ⚠️ 不依赖外部数据库之外的 MCP / 向量数据库服务

---

## 九、项目难点与技术决策

### 1. 为什么不用"模型直接生成 SQL"？
早期原型验证表明，模型直接生成 SQL 存在**幻觉风险**（表名/字段名编造）、**安全风险**（DROP TABLE、INTO OUTFILE 等危险语句）和**解释困难**（生成失败无法定位原因）。DataPilot 改为"模型 → 结构化 JSON 意图 → 程序 → SQLAlchemy Core 参数化 SQL"三层链路，所有过滤值通过绑定参数传入，**值永远不进入 SQL 字符串**。

### 2. 安全校验为什么拆成两层？
**QueryPolicy** 负责"结构层面"：SQLGlot 解析 AST，白名单验证节点类型——禁止 `EXPLAIN`、禁止多 `WITH`、禁止子查询里的 `IN` 嵌套、禁止 `DISTINCT` 多参数折叠。
**QueryWorker** 负责"运行时兜底"：SQLite `URI mode=ro` 只读打开 + `PRAGMA query_only=ON` + `authorizer` 回调白名单（只放行已注册内部表的 `SELECT`）。SQL 先过 AST 白名单，再过 authorizer 兜底，双重拦截。

### 3. 为什么 QueryWorker 独立子进程？
FastAPI 主进程承载模型网关和业务逻辑，如果查询卡死一个子进程会拖垮整个服务。独立 QueryWorker 好处：
- **进程隔离**：用 Windows Job Object 终止进程树，超时 15s 强制 kill
- **环境隔离**：子进程显式剥离 `DASHSCOPE_API_KEY`，查询执行进程无法获取任何敏感凭证
- **重启安全**：Worker 崩溃不影响 API 服务，前端轮询拿到 FAILED 状态即可

### 4. 提示词为什么用文件化版本管理？
提示词直接影响意图解析质量，**同一问题在不同模型调用间可能产生完全不同的结果**（概率性边界）。DataPilot 对提示词实施：
- 每个版本一个 `.md` 文件，文件名 `v1.md` 到 `v18.md`
- `registry.yaml` 统一登记 `active` 指针 + SHA-256 指纹
- 每次调用加载时校验指纹，确保运行时使用的版本和注册一致
- 切换版本必须先过黄金回归门禁，不通过不切 active
- Git 历史完整保留所有版本，支持回滚

### 5. 为什么 `result_hash` 是必须的？
表格、图表、导出 CSV、Markdown 证据面板都需要来自**同一次查询的同一批数据**。前端状态下可能用户点了图表切换、或者导出了 CSV，而后端状态下查询结果已被清理。`result_hash` 对规范化 JSON（列元数据 + 保留行 + 总行数 + 截断标记）计算 SHA-256，**不包含执行耗时等可变字段**，保证同源结果哈希一致。

---

## 十、个人贡献与项目来源

### 个人独立完成
- 产品定位与 PRD / UX 设计（docs/01–10 系列）
- 技术架构与模块划分（API / Service / Domain / Repository 四层）
- 安全策略设计（QueryPolicy / QueryWorker 两层校验 + SQLite URI 保护）
- 提示词版本管理机制（registry.yaml + SHA-256 指纹）
- 提示词迭代与黄金回归门禁（v1 → v18 active）
- 全量测试体系（单元 / 集成 / 契约 / 安全 / 回归 2270 项）
- 独立答案计算器（oracle 层，不使用被测系统逻辑）
- 部署与运维脚本（start / stop / backup / restore / bootstrap_admin）

### AI 辅助完成
- Trae（AI IDE）辅助完成 **95%+ 的代码实现**：包括前端 Vue 组件、后端 FastAPI 路由、SQLite schema 定义、SQLAlchemy Core 查询编译、Matplotlib 图表渲染、Excel/CSV 解析器等
- AI 辅助代码 review、测试用例补全、文档生成
- 所有 AI 辅助代码均经过人工审查、修改、真实运行测试验证后方可合入

### 原创声明
- 项目所有业务代码、设计文档、测试用例、提示词文件均为原创或 AI 辅助生成后经人工审核
- 演示数据集（`assets/demo/`）为**虚构电商模拟数据**，不包含任何真实交易、客户或产品信息
- 未使用任何付费课程源码、未经授权的商业资源或第三方模型输出作为训练/微调数据

---

## 十一、后续迭代计划

| 优先级 | 方向 | 说明 |
|--------|------|------|
| P0 | Docker 化部署 | Dockerfile + docker-compose.yml，一键启动 |
| P0 | 公开仓库 | Private → Public，补充 Star 引导和 Issue Template |
| P1 | 在线演示 | Fly.io / Vercel / 阿里云托管部署 |
| P1 | 中文国际化之外，补充英文界面 | 面向海外用户 |
| P1 | 更多图表类型 | 散点图 / 热力图 / 漏斗图 |
| P2 | 向量语义查询 | 支持"类似上个月表现好的那个品类"这种模糊检索 |
| P2 | 定时报表推送 | 邮箱 / 飞书 / 企业微信 |
| P2 | 更多数据源 | PostgreSQL / Snowflake / BigQuery |

---

## 十二、License

本项目采用 **MIT License**（[License](LICENSE)）。

- ✅ 允许商业使用、修改、分发、闭源
- ✅ 免责声明：软件"按现状"提供，作者不做任何明示或暗示保证
- ✅ 免责声明不覆盖作者明知的重大安全缺陷
- ⚠️ 演示数据集（`assets/demo/`）为虚构数据，**不得用于任何商业决策或学术分析**

---

## 致谢

感谢 Trae AI IDE 提供的 AI 辅助开发能力，感谢大模型 API 的开发者，让一个独立工程师也能在有限时间内完成这样一个完整的 AI 应用。
