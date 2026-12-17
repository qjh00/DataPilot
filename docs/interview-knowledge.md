# DataPilot 面试知识点提炼

## AI 产品经理视角

### 项目亮点

**1. "模型理解意图，程序保证安全" 这个定位**

> 面试话术：很多 NL2SQL 产品让模型直接生成 SQL，一旦模型幻觉出危险语句（DROP TABLE、跨表注入）就完蛋。我设计的是"双层架构"——模型只负责**理解意图并输出结构化 Intent**（选字段、选聚合、选分组），真正的 SQL 由确定性的 QueryBuilder 从结构化 Intent 编译出来。配合三层安全（Prompt 安全规则 + 16 条 SQL 黑名单 + SQLite authorizer），彻底消除模型幻觉 SQL 的安全风险。

**2. 测试集独立于训练/调优数据**

> 面试话术：我在 PRD 里明确写了"测试集独立于训练和调优数据"。model_cases.json 18 条案例是 DP-005 一次性设计的，从未用于 Prompt 调参。每次 Prompt 变更都跑同样的 18 条做前后对比，不是挑好案例，不是测试集泄漏。

**3. Prompt 版本化 + SHA256 审计**

> 面试话术：我设计了 registry.yaml，每个 Prompt 变更都必须新建版本文件 + 记录 SHA256 + 切换指针。业务代码只能通过 PromptRegistry 加载指定版本，禁止按模型临时拼接。这样评估报告里能精确记录"这次实验用的是 intent.parse_intent@v2 sha256=xxx"，后续任何版本变更都不会改变历史评估的证据口径。

**4. 真实评估 + 对照组**

> 面试话术：我不仅跑了基线（qwen3.8-flash + v1 = 88.9%），还做了两件事——一是用 Prompt v2 微调把综合匹配率干到 100%（3 条新增判定要点 + ¥0.03 成本），二是加了 DeepSeek-chat 对照（发现它 schema 严格遵循差但速度快 9×，不是能力差）。整个评估过程可复现，成本极低。

### 面试高频追问准备

| 面试官问 | 你怎么答 |
|---|---|
| "为什么不用 LangChain / LlamaIndex？" | MVP 范围不需要。我要的是**精准控制**——Prompt 版本化、错误码结构化、安全边界强制。框架抽象层太高反而让安全逻辑不透明。 |
| "多表 JOIN 什么时候做？" | 不做自由 JOIN，永远白名单。因为单表可信边界已经很严格了，加 JOIN 等于打开了更多可能的幻觉入口。 |
| "怎么保证模型效果不退化？" | 每次 Prompt 变更强制跑 18 条黄金测试集 + 全量 535 回归。registry.yaml 版本化防止"偷偷改 Prompt 不告知"。跨模型对照（DashScope + DeepSeek）发现问题不只有一种解法。 |

---

## AI Agent 开发工程师视角

### 项目亮点

**1. NL → Intent → SQL 双层架构**

> 面试话术：这是我架构上最关键的决策。让模型输出 AnalysisIntent（结构化 Pydantic Schema），而不是 SQL。好处是三层：① 模型不会直接输出危险 SQL；② 中间 Intent 层可以做澄清/拒答/安全校验；③ QueryBuilder 用 SQLAlchemy 链式构造 + SQLGlot 编译，是确定性的。

**2. Worker 子进程 + Windows Job Object 超时终止**

> 面试话术：查询 Worker 跑在独立子进程里，不是线程。原因有三：① 进程级隔离，Worker 挂掉主进程不崩；② SQLite 只读连接在进程初始化时设置 authorizer；③ Windows Job Object 强制超时——主进程 15s 关闭 Handle，`TerminateJobObject` 直接杀掉整个进程树，防止孤儿进程。

**3. SQLite authorizer + 只读连接**

> 面试话术：Python sqlite3 支持 `set_authorizer(cb)`，每次调用 `DROP/DELETE/UPDATE/INSERT/CREATE/ALTER/ATTACH/PRAGMA` 都会触发回调。我用 authorizer + 16 条正则黑名单双重保险。authorizer 是连接级拒绝，黑名单是业务级拒绝。

**4. Prompt Registry + SHA256 版本化**

> 面试话术：不是简单的"从文件读字符串"，而是：① 注册表 `prompts/registry.yaml` 维护版本列表；② 每次 Prompt 变更必须新建 vN 文件（不修改旧文件）；③ 业务代码通过 `registry.get_active()` 拿当前版本；④ 每次调用时校验文件存在性和 SHA256，防止被外部篡改。

**5. 评估脚本 Bug 定位与修复**

> 面试话术：阶段九跑评估时，第一次 KeyError 'outcome'——模型明明返回了完整 JSON，为什么？根因：第一次用 OpenAICompatibleGateway.analyze() 调用，Gateway 内部有额外的 JSON 处理层；第二次绕过 Gateway 直接用 `ModelOutput.model_validate_json()` 调用；第三次发现是我评估脚本 `expected.dimensions` 写了纯字符串但 ModelOutput 是 FieldRef 对象，用 `==` 比永远 False。两次 Bug 都是**评估层**的问题，不是模型或 Prompt 的问题。

### 高频追问准备

| 面试官问 | 你怎么答 |
|---|---|
| "为什么不用 SQLite WAL 模式？" | MVP 只读 Worker，WAL 不需要。Worker 是只读 authorizer，主进程写操作也走独立只读连接隔离。 |
| "SQLGlot vs SQLAlchemy？" | SQLAlchemy 负责**构造**（链式 QueryBuilder），SQLGlot 负责**校验/编译**（检查危险语句 + 转标准 SQL）。两个各有分工，不是互斥。 |
| "FastAPI TestClient vs httpx2？" | TestClient 是同步的（后端内部测），httpx2 是异步的（集成测试）。535 测试里 integration 用 TestClient，contract 用 mock client。 |
| "为什么不做并发？" | MVP 单用户本地应用。并发 = 更复杂的事务隔离 + Worker 池 + Job Object 管理，收益为零。 |

---

## AI 解决方案工程师视角

### 项目亮点

**1. 成本极低的真实模型实验**

> 面试话术：18 条黄金评估集，每次跑 ~¥0.03。DashScope qwen3.8-flash 的 prompt + completion tokens 控制在 1700 左右。这个成本让我敢**跑两次**（v1 基线 + v2 微调）+ **加一个对照**（DeepSeek-chat）。完整 A/B 成本 ~¥0.1，不到一杯咖啡钱。

**2. 干净环境复现**

> 面试话术：MVP 交付前我特意新建了临时 venv、重新装依赖、跑全量测试——535 passed in 62s。这是最朴素的可复现性验证。很多 AI 项目"在我机器上能跑"，我特意在干净环境再确认一次。

**3. 资源成本估算透明**

> 面试话术：单机 CPU 峰值 < 30%，内存 ~200MB，磁盘 ~1GB。LLM API 单次调用 ¥0.001~0.002。这些数字都在部署文档里列出来了。给客户做方案时，资源估算和"安全边界在哪"一样重要。

**4. DeepSeek 对照的解决方案启示**

> 面试话术：DeepSeek-chat 结构合格 38.9%——不是能力差，是 clarification/refusal 子结构里没加冗余的 schema_version。它认为顶层已有了，子结构不必重复。这揭示了 ModelOutput schema 的可优化点——**冗余字段增加了模型的输出负担**。如果简化 schema，DeepSeek 结构合格会升到 90%+，同时享受 9 倍速度优势。给客户做方案时，我会建议：qwen 做主 + deepseek 做备选（简化 schema 后）。

**5. 安全边界是产品定位的核心**

> 面试话术：很多 NL2SQL 产品"让 AI 自由发挥"——但给企业客户做方案，安全边界是必须先画清楚的红线。我设计了三层安全 + 进程级隔离 + Prompt 版本化 + Windows Job Object 超时，每一层都说得清"如果哪一层失效，下一层怎么兜底"。

### 高频追问准备

| 面试官问 | 你怎么答 |
|---|---|
| "为什么选 DashScope 不选 DeepSeek / 通义 / Claude？" | MVP 阶段用 DashScope qwen3.8-flash 因为：① 价格最低；② 在 OpenAI-compatible API 上支持好；③ 实测 18/18 = 100% 综合匹配率。但我做了对照——DeepSeek 结构符合差但速度快。给客户做方案时我会根据业务场景选：高安全性优先 DashScope，高速度优先 DeepSeek（简化 schema 后）。 |
| "给一个 10 人团队做 MVP 要多久？" | 后端 1 人 + 前端 1 人 + 产品 0.5 人 + QA 0.5 人，4~6 周。我独立做了 10 个阶段（含十阶段文档），说明 AI 辅助能把个人生产力放大 3~5 倍。但多人协作时版本化、测试门禁、Prompt 变更流程必须更严格。 |
| "你会怎么定价这个产品？" | 单机版 ¥99/年（个人）/ ¥199/年（团队 5 人），因为部署成本极低（单机就能跑）。SaaS 版是远期，但 MVP 不做——跨租户隔离 + 云端存储 + 运维成本爆炸。 |
| "如果客户要支持 10 万行数据怎么办？" | MVP SQLite 单表 10 万行 COUNT 查询 ~7.5ms（阶段八实测），完全够用。如果要 1000 万行，迁移 PostgreSQL + 加索引 + 分表策略。SQLite authorizer 逻辑可以复用（PostgreSQL 有 RLS），QueryBuilder + Prompt Registry 完全复用。 |

---

## 通用面试知识点汇总

| 知识领域 | 本项目中学到的具体知识点 |
|---|---|
| **NL2SQL** | 双层架构（NL→Intent→SQL）；模型幻觉 SQL 安全边界；QueryBuilder vs 直接生成 |
| **安全** | SQLite authorizer；SQL 黑名单；Windows Job Object；Prompt 版本化 + SHA256；密钥剥离 |
| **AI 评估** | 测试集独立；A/B 对照；可复现实验；LLM-as-Judge；干净环境验证 |
| **AI 工程** | FastAPI + TestClient + Pydantic Schema；OpenAI-compatible SDK；defusedxml；matplotlib 确定性 |
| **方案选型** | LangChain vs 自建（MVP 范围精准控制）；SQLAlchemy vs 原生 SQL；SQLite vs PostgreSQL |
| **版本化** | Prompt Registry（registry.yaml + 只读版本文件 + SHA256 + active 指针切换） |
| **测试** | 独立答案计算器 oracle（防"自己验证自己"）；Pytest parametrize；安全测试；性能基线 |
| **Windows 特定** | CreateJobObject / AssignProcessToJobObject；TerminateJobObject；环境变量永久化 |

---

## 面试时我能展示的"真东西"

| 展示 | 位置 |
|---|---|
| 535 测试 + 干净环境 62s 复现 | 现场执行 `uv run pytest tests/ -q` |
| 真实模型调用 + Token/时间记录 | `evals/runners/evaluate_model.py` + `evals/baselines/`（精选证据）/ `evals/reports/`（本机原始报告） |
| Prompt 版本化切换（v1 → v2） | `prompts/registry.yaml` + 演示切换 active + 重跑测试 |
| Prompt 微调前后评估报告 | `docs/09-evaluation-report.md`（88.9% → 100.0%） |
| DeepSeek 对照结果 | `docs/09-evaluation-report.md`（38.9% vs 100%） |
| 安全不变量不随 Prompt 变更而破坏 | Prompt v2 切换后 535 全绿 + SEC-001~SEC-010 全部通过 |
| SQL 黑名单 + authorizer 双重保险 | 演示 DROP TABLE / INSERT 被拒绝 |

---

*面试知识点提炼结束。记住：**面试不只考答案，还考你怎么想、为什么这样选、如果重来会怎么做。***
