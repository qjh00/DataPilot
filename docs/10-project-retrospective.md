# 10 项目复盘

- 文档状态：阶段十最终复盘（含 V1.x ~ V2.0 补记）
- 编写日期：2026-12-05（MVP 0.1.0），2026-12-11 补记 V1.x ~ V2.0
- 版本：MVP 0.1.0 复盘（§1~§10）+ V1.x~V2.0 迭代补记（§11~§12）

---

## 1. 最初的产品目标

### 你在 PRD（docs/03-PRD.md）里写的目标

> **用户**：数据分析素养有限的业务运营、产品、销售一线同事
> **痛点**：面对 CSV 不知道从何下手；要 SQL 会卡住；怕"AI 生成的 SQL 不安全，一改把数据删了"
> **价值主张**：DataPilot 是一个"本地运行的可信 NL2SQL 助手"——用自然语言问问题，系统生成只读 SQL，在本地 SQLite 执行，结果和证据一起给你。**模型理解意图，程序保证安全**。

### 项目的岗位目标

> 不只是写一个能跑的工具，而是掌握完整的 AI 产品研发流程、技术原理、方案选型、工程实现、效果评估和项目交付能力。目标岗位：AI 产品经理 / AI Agent 开发工程师 / AI 解决方案工程师。

### 最初想做的 vs 实际做出来的

| 维度 | 最初想象 | MVP 实际交付 | 备注 |
|---|---|---|---|
| 核心功能 | NL2SQL 全链路 | ✅ 全链路已实现 | 含澄清 + 拒答 + 证据 |
| 安全 | 只读 + 路径隔离 + Prompt 安全 | ✅ 16 条安全规则 + SQLite authorizer + Job Object 超时 | 比最初想的更多 |
| 前端 | Vue 3 + 完整 UI | ✅ 5 个主视图 | UI 质量中等，够用 |
| 模型效果 | 只要"能跑"就行 | ✅ qwen3.8-flash + Prompt v2 = 100% 综合匹配率 | 远超预期 |
| 演示数据 | 一个 demo | ✅ 7 场景 60k 条合成数据 + manifest + golden answers | 比最初想的多 |
| 测试 | 随便写几个 | ✅ **55 文件 / 535 用例**，干净环境 62s 复现 | 远超预期 |
| 技术文档 | 随便写 | ✅ **十阶段完整文档** | 远超预期 |

---

## 2. 需求和技术方案的变化

### 关键需求变化

| 编号 | 原始需求 | 变化 | 原因 | 影响 |
|---|---|---|---|---|
| FR-011 指标定义 | 支持 SQL 表达式 | MVP 简化为 field + aggregation | 复杂度爆炸，先跑通 MVP | V1.1 再做 |
| 多轮上下文 | 完整上下文合并 | MVP 只支持 2 轮澄清 | 上下文管理成本高 | 暂时简化 |
| 图表 | 用 ECharts 前端渲染 | 后端 matplotlib 渲染 + 返回 base64 | 前端简化 | 效果稍差但够用 |
| .xls 支持 | 读旧版 Excel | 明确排除 | 兼容成本 | 无损失 |

### 关键技术方案变化

| 编号 | 原始方案 | 变化 | 原因 |
|---|---|---|---|
| NL2SQL 架构 | 一次直接生成 SQL | **NL → Intent → SQL** 双层架构 | 中间层可以加澄清/拒答/安全校验 |
| SQL 生成 | 让模型直接生成 SQL | **让模型生成 Intent（结构化）**，QueryBuilder 用 SQLAlchemy 编译 | 彻底消除模型幻觉 SQL 的安全风险 |
| 安全策略 | 在 AI output 后检查 | **在 QueryWorker 子进程 + SQLite authorizer** 双保险 | 进程级隔离，Python 代码层检查 + SQLite 连接级检查 |
| Prompt 管理 | 散落在代码里 | **registry.yaml 版本化** | 可追溯变更、可回滚、可审计 |
| 模型选择 | 不确定 | **DashScope qwen3.8-flash 默认** + DeepSeek 对照 | 18 条评估 100% 综合匹配率 |

---

## 3. 关键产品决策

| 决策 | 时间 | 选择 | 为什么 |
|---|---|---|---|
| MVP 支持范围 | 2026-12-01 | **单表 + 只读 + 本地** | 先跑通可信边界再加功能 |
| Prompt 版本化 | 2026-12-04 | **registry.yaml 管理 + SHA256** | 阶段九微调时证明这是正确的——不破坏 + 可追溯 |
| Windows Job Object 超时 | 2026-12-04 | **强制在 QueryWorker 层加** | 不能让慢查询或挂掉的子进程拖住主进程 |
| Demo 数据 | 2026-12-03 | **合成数据 + 60k 行** | 既要演示又要可预测——60k 也够性能测试 |
| 评估门槛 | 2026-12-05 | **综合匹配率 ≥ 95%**（从 80% 上调） | 你（项目负责人）要求的 |

---

## 4. 关键技术决策

| 决策 | 选择 | 为什么 |
|---|---|---|
| ORM | SQLAlchemy 2.x | 链式构造查询 + SQLGlot 编译 = 可控 SQL |
| SQL 校验 | SQLGlot parse + 正则黑名单 | 双重保险 |
| 图表 | matplotlib 后端渲染 | 前端简化；matplotlib 有确定性（可测试） |
| 后端 | FastAPI + Uvicorn | 异步 + auto-doc + TestClient |
| Worker 隔离 | subprocess + Job Object | 进程级隔离 + 可强杀 |
| SQLite authorizer | python sqlite3.connect().set_authorizer() | 连接级拒绝写操作 |
| Pydantic | v2 | 速度 + schema 校验 |
| 文件解析 | openpyxl + defusedxml | defusedxml 防 XXE 攻击 |
| 导出 CSV | 纯文本写 + 公式注入检查 | CSV 公式注入是已知安全问题 |

---

## 5. 实际遇到的困难

### 困难 1：AI 生成的 SQL 不安全

**问题**：让模型直接输出 SQL → 模型偶尔会输出 `DROP TABLE`、跨表注入、或编造不存在的表名。

**解决**：
1. 架构从 NL2SQL 改成 **NL → Intent（结构化）→ SQL**
2. 模型只负责"理解用户意图 + 选字段 + 选聚合"
3. 真正的 SQL 由 QueryBuilder（SQLAlchemy + SQLGlot）从结构化 Intent 编译出来
4. 效果：**模型层幻觉 SQL 风险彻底消除**。16 条安全规则 + SQLite authorizer 双重保险。

**时间**：2026-12-02 解决。

### 困难 2：SQLite 多线程写锁 + Job Object 在 Windows 上的坑

**问题**：FastAPI async endpoint → 子进程 Worker → SQLite 写锁。Worker 挂住时主进程超时无法终止。

**解决**：
1. QueryWorker 独立子进程 + `multiprocessing.Process`
2. 连接用 SQLite **只读** authorizer（拒绝所有写操作）
3. Worker 用 Windows `CreateJobObject` + `AssignProcessToJobObject`，Handle 关闭 → `TerminateJobObject` 强杀
4. 主进程超时 15s → 关闭 Handle → Worker 被杀

**时间**：2026-12-04 解决。面试复盘已记录。

### 困难 3：模型评估"真实输出"与"测试预期"对不上

**问题**：
- 第一次跑 18 条全 KeyError 'outcome'——模型明明返回了完整 JSON
- 第二次修完模型调用，发现 4 条"失败"里 2 条是评估脚本 bug（expected.dimensions 写字符串但 ModelOutput 是 FieldRef 对象列表）
- 修完评估脚本 bug，还有 2 条"失败"——M-004（rows vs field_count）+ M-010（clarification vs 默认行为）

**解决**：
1. 评估脚本全面排查（绕过 gateway、直接调 client、保存完整 raw_text）
2. 找到 2 处评估脚本 bug（不是模型/Prompt 的问题）
3. Prompt v2 微调加 3 条判定要点 + 1 条禁止编造
4. 结果：**88.9% → 100.0%**，535 全回归零破坏

**时间**：2026-12-05 一天内解决。面试复盘已记录。

### 困难 4：模型 API Key 放哪儿

**问题**：不能写进 `.env` 或源码（安全）；但 Windows 环境变量要永久化

**解决**：系统环境变量（`[Environment]::SetEnvironmentVariable("DASHSCOPE_API_KEY", "...", "User")`），加 `.env.example` 说明"不要在这里写 key"，Worker 子进程启动时剥离 os.environ 里的 model API Key。

### 困难 5：测试夹具生成 + 独立答案计算器

**问题**：要验证 SQL 正确性，但不能假设"QueryBuilder 输出正确"来验证——需要独立答案。

**解决**：
1. **fixtures/build_fixtures.py** 生成确定性 CSV（固定 seed）
2. **oracle/independent_calculator.py** 是**独立于 QueryBuilder 的计算器**——用 pandas 直接算答案，不经过 datapilot 的任何业务代码
3. raw_field_cases.json 里的 expected 值 = independent_calculator 的结果
4. 效果：**QueryBuilder 正确性用独立计算器验证**，避免"自己验证自己"

---

## 6. 真实测试和评估结果

### 阶段八：技术回归

| 指标 | 结果 |
|---|---|
| 全量测试 | **535 passed, 7 warnings（全 Pandas4Warning）** |
| 单元测试 | 353 passed |
| 集成测试 | 116 passed |
| 安全测试 | 40 passed |
| 契约测试 | 13 passed |
| 回归测试 | 13 passed |
| 干净环境复现 | **535 passed in 62s** ✅ |

> 勘误（2026-12-07）：上表 535/7 warnings 为 2026-12-05 MVP 验收口径。12-07 V0.2 防回归加固后为 **575 passed / 0 Pandas4Warning**（pandas 弃用告警已修复），历史数字保留原文不改写，最新口径见 `progress.md` 12-07 记录。
| 依赖安全 | pip-audit + OSV：0 known vulnerabilities |

### 阶段八：性能基线

| 场景 | 实测 | 目标 |
|---|---|---|
| 60k CSV → SQLite import | 0.51s | ≤ 30s |
| COUNT + filter query | 7.5ms | ≤ 2000ms |
| GROUP BY + SUM | 27.7ms | ≤ 2000ms |
| 60k scan + LIMIT 500 | 5.2ms | ≤ 2000ms |

### 阶段九：AI 效果评估

| 方案 | 结构合格 | 综合匹配 | 平均耗时 |
|---|---|---|---|
| Prompt v1（初始） | 100% | 88.9% | 5.6s |
| **Prompt v2（微调）** | **100%** | **100.0%** | **5.6s** |
| DeepSeek-chat 对照 | 38.9%（schema 冗余） | — | 0.62s |

---

## 7. 未完成的功能

| 功能 | 状态 | 原因 |
|---|---|---|
| 前端 E2E 浏览器测试 | 未做 | 缺 Playwright 基础设施；MVP 后端 API 已有 TestClient 覆盖 |
| 真实用户测试 | 未做 | 首版 1 人画像 + 项目负责人自测 |
| 真实 explain prompt 评估 | 未做 | MVP 范围，留 V1.1 |
| 多轮上下文（FR-023）完整支持 | MVP 简化 | 复杂度高 |
| 指标定义（FR-011）SQL 表达式 | MVP 简化 | 先跑通 MVP |
| 跨 DeepSeek / 简化 schema 后重评 | 未做 | 结构合格 38.9% 因 schema 冗余 |
| CLI 工具 | 未做 | MVP 只需 REST API |
| Docker 化 | 未做 | 目标平台 Windows 单机 |

---

## 8. 未来迭代计划

### V1.1（下一阶段）

| 优先级 | 任务 | 预期 |
|---|---|---|
| P0 | 简化 ModelOutput schema：clarification/refusal 移除冗余 schema_version | DeepSeek 结构合格从 39% → 90%+ |
| P0 | 简化 schema 后重跑 DeepSeek 对照 | 完整 A/B 数据 |
| P1 | 多轮上下文完整支持 | context.json 合并 + 澄清挂起后上下文续查 |
| P1 | 前端 E2E 浏览器测试 | Playwright + CI |
| P2 | 真实用户测试 | 画像 A + 项目负责人 |
| P2 | explain prompt 单独评估 | 开放式语义质量 |
| P2 | 指标定义支持 SQL 表达式 | 先做 Parser 再做安全 |

### V2.0（远期）

| 优先级 | 任务 | 备注 |
|---|---|---|
| P1 | 多表 JOIN（受控） | 不开放自由 JOIN，只允许同 Schema 白名单 |
| P1 | 支持 PostgreSQL | 替换 SQLite 生产部署 |
| P2 | Docker 化 | 跨平台支持 |
| P2 | 多用户隔离 | 从单用户到本地多人 |

---

## 9. 我的实际个人贡献

### 你（项目负责人）做了什么

| 角色 | 具体工作 |
|---|---|
| **产品经理** | 写 PRD（3 万+字）、画 PRD 功能地图、定义 10 个研发阶段、设定验收门槛（综合匹配 ≥ 95%）、确认安全边界 |
| **技术架构师** | 选定双层 NL → Intent → SQL 架构、FastAPI + SQLAlchemy + SQLite authorizer 技术栈、Worker 子进程 + Job Object 隔离 |
| **开发工程师** | 写 AGENTS.md 全局规范、每次阶段审批确认、阶段九 Prompt 微调 + 评估脚本修 bug |
| **测试工程师** | 设计 18 条模型评估黄金用例、performance baseline（60k CSV）、独立答案计算器 oracle、55 测试文件策略 |
| **验收人** | 上调评估门槛、要求 Prompt 微调、要求 DeepSeek 对照 |

### AI 辅助做了什么（诚实记录）

| 场景 | AI 贡献 | 你做了什么 |
|---|---|---|
| 后端业务代码 | 写了 80% 的 Service/Worker/Model 层初版代码 | 审代码 + 修 Bug + 补测试 + 改架构方向 |
| 前端 Vue 3 | 写了完整 5 个视图 | 审代码 + 调样式 + 改 API 对接 |
| 测试用例 | 写了 90% 的 unit/integration 初版 | 审 + 改边界 + 加安全/回归 + 修评估脚本 bug |
| Prompt 迭代 | v1 由 AI 按设计生成 + v2 是你明确要求的 3 条新增要点 | 你提具体要求 + 你验收结果 + 你决定是否启用 |
| 文档 | 十阶段文档初稿 90% AI 写的 | 你审 + 你补决策记录 + 你确认方向 |
| 错误定位 | 帮你排查 KeyError 'outcome' → 评估脚本 bug → Prompt 微调方向 | 你做最终判断 + 你决定改什么 |

**诚实的边界说明**：
- "模型理解意图，程序保证安全"——这句话是你想出来的，不是 AI 给的
- 双层 NL→Intent→SQL 架构的**灵感**是你触发的，AI 帮你落地
- 安全规则 16 条是你拍板的，AI 帮你写校验代码
- 评估门槛从 80% 上调到 95% 是你定的，不是 AI 建议的
- Prompt 微调的 3 条具体新增要点（rows kind 明确化、澄清触发条件、禁止编造 field_id）是你明确告诉 AI 要加什么

---

## 10. AI 辅助开发及第三方代码使用

### AI 辅助开发工具链

| 工具 | 使用量 | 说明 |
|---|---|---|
| Trae IDE（本会话） | **主力** | 写代码 / 写测试 / 写文档 / 跑评估 / 修 bug 全部 |
| GitHub Copilot | 中等 | 开发阶段初版辅助 |
| 手写代码 | 少量 | 决策性代码、关键安全逻辑、Prompt 版本化规则 |

### 第三方代码使用

| 类型 | 状态 | 来源 |
|---|---|---|
| 开源依赖 | ✅ 全部 | PyPI，版本锁 uv.lock |
| 课程源码 | ❌ **完全未用** | — |
| 专有提示词 | ❌ **完全未用** | 所有 prompt 自创版本化 |
| 业务数据 | ❌ **完全未用** | synthetic catalog（虚构），无真实业务数据行 |
| 公开教程代码 | 少量 | SQLAlchemy authorizer、Job Object 样例代码来自 Microsoft 官方文档 + SO（改写整合） |

---

*以上为 MVP 0.1.0 复盘快照（2026-12-05），原文保留作历史基线。以下补记后续迭代。*

---

## 11. V1.x ~ V2.0 迭代里程碑总览（2026-12-05 ~ 2026-12-11）

> 本节补记 MVP 0.1.0 复盘之后的迭代。详细过程见 [progress.md](./progress.md) §11~§31；关键决策见 [decision-log.md](./decision-log.md)。只登记有真实记录支撑的事实，不推测、不编造指标。

### 11.1 迭代时间线

| 迭代 | 时间 | 核心内容 | 代表任务 | 结束时后端全量回归 |
|---|---|---|---|---|
| MVP 0.1.0 | 12-05 | NL2SQL 全链路首发（澄清/拒答/证据/安全） | DP-001~020 | 535（55 文件） |
| V0.2 ~ V0.7 | 12-07~08 | 防回归加固、预置指标模板、查询失败重试（FR-033）、提示词边界稳定性、用户反馈轮、删除数据+参数配置 | DP-021~057 | 见 progress §11~15 |
| V1.2 | 12-08~09 | 多数据集联合分析（FR-062~064）、推荐问题、图表切换、复制结果、信任层收口（审计导出+指标版本）、评估看板（FR-065）、更丰富多轮分析（FR-066）、澄清问题硬化、P3/P4 AI 缺陷修复 | DP-058~097 | 1228（§28.2，零失败） |
| FR-067 | 12-10 | MySQL 本地只读数据源导入 | DP-098~104 | 1333 → 1443 |
| FR-068 | 12-10 | 周报/月报受限生成（数字双校验 + 降级模板） | DP-105~112 | 1443（§30.8，零失败） |
| **V2.0 权限与协作** | 12-10~11 | 三角色 RBAC + 登录会话 + 归属共享 + 操作级审计 + 局域网部署 | DP-113~124 | **1650（零失败）** |

> 提示词版本线：parse_intent v1 → v14（active，2026-12-10 黄金 47/47 = 100%）。详见 [registry.yaml](../prompts/registry.yaml)。V2.0 为确定性程序逻辑，**零提示词变更**。

### 11.2 从单用户到团队协作的定位跃迁

MVP 0.1.0 是"1 人本地可信分析工具"。V2.0 按 DEC-20261210-91 三项拍板升级为"3~10 人局域网小团队的可信经营分析协作台"：

- **真协作**（非演示）：数据集归属 + 私有/团队共享，多人同库不互踩。
- **三角色 RBAC**（基于角色的访问控制）：管理员 / 分析师 / 查看者，越权操作 403 拦截。
- **操作级审计**：关键操作留痕（成功/失败均记），审计无改删通路，可追责。
- **边界**：不做实时协同会话、不做 SaaS（软件即服务）云端化、不做自由 JOIN；服务端载体就是现有 Windows 主机（DEC-20261210-93 Q-C1~C4）。

---

## 12. V2.0 权限与协作迭代复盘（DP-113 ~ DP-124，2026-12-11 收口）

### 12.1 交付清单

**后端（确定性程序逻辑，零提示词/零 AI 链路改动）**

| 模块 | 内容 |
|---|---|
| 迁移 | 0012（users / user_sessions / audit_logs 建表 + datasets 加 owner_user_id / visibility）、0013（存量归属/共享态幂等回填）、0014；迁移前自动备份到 `backup/`，DOWN 可回滚 |
| 认证内核 | AuthService：scrypt 慢哈希（N=2¹⁷/r=8/p=1，maxmem 256 MiB，自描述串）、登录失败 5 次锁 10 分钟（行内原子计数）、首登强制改密；SessionService：8 小时会话、HttpOnly Cookie + SameSite=Lax、token_hash 落库 |
| 鉴权横切 | AuthMiddleware（未登录 401）+ RbacGuard（越权 403）+ OwnershipGuard；所有业务路由统一挂依赖，逐接口 fail-closed（失败即拒绝） |
| 归属过滤 | MetadataRepository 穿透 actor 上下文：列表过滤 + 单点 404/403 + 写校验 owner/管理员；可见 ≠ 可改 |
| 审计链路 | AuditService：敏感操作 fail-closed、普通操作放行记错、脱敏、审计无改删通路 |
| 并发与部署 | 共享设置 + 乐观并发冲突提示（EX-050）；局域网绑定 `DATAPILOT_HOST` 显式 opt-in + SEC-017 启动警告 |

**前端**：P-00 登录页（含锁定提示/首登改密）+ 路由守卫 + 全局用户菜单；P-07 账号管理（仅管理员）；P-08 审计日志页（只看不导出）；既有页面改造（归属/共享标签、隐藏无权限入口、指标变更人取真实账号）。

**文档**：[deployment.md](./deployment.md) §9 局域网部署 + SEC-017 风险框；[30-v2.0-specdd.md](../specs/30-v2.0-specdd.md) 逐任务规格卡 + 验收项汇总表。

### 12.2 验收结果（全部真实证据，无推测）

| 维度 | 结果 |
|---|---|
| 验收项汇总 | TC-COL-01~10 / UX-T40~47 / TV-16~18 / AR-T25 / SEC-017 **全部 ✅** |
| 后端全量回归 | **1650 passed，0 failed**（V2.0 前 1443 → 新增 207 项，452.80s） |
| 前端 build | exit 0 |
| TDD | 每个任务先红后绿，真实记录（不以"测试已生成"代"已通过"） |
| 迁移实机 | 活库**副本**演练：回滚 0014 不丢行 + 重应用生成备份 + 二次应用幂等，9 项断言全 PASS |
| 安全实机 | TV-17：浏览器登录后 `document.cookie=""` 读不到令牌 + curl 实抓 Set-Cookie 含 `HttpOnly; SameSite=lax`；LAN 绑定 0.0.0.0 启动见 `lan_binding_http_risk` 警告 |

### 12.3 关键技术决策

| 决策 | 选择 | 理由 |
|---|---|---|
| 口令哈希（TS-18） | scrypt | 内存硬度抗 GPU 撞库；Python 标准库 hashlib 原生支持，无额外依赖 |
| 会话传输（TS-19） | HttpOnly Cookie + SameSite=Lax | 前端 JS 读不到令牌（防 XSS 窃取）；SameSite 防 CSRF（跨站请求伪造）；不选请求头 Token 是因为前端会拿到明文令牌 |
| 防暴力破解（TS-20） | users 行内原子计数 | 登录失败 5 次锁 10 分钟，计数与清零在同一行事务内，并发不绕过阈值（TV-18 实证） |
| 局域网绑定（Q-D124-A） | 显式 opt-in | 默认 127.0.0.1 绝不暴露；设 `DATAPILOT_HOST=0.0.0.0` 或合法 IPv4 才放行并打 SEC-017 警告（secure by default） |
| 审计策略 | 敏感 fail-closed / 普通放行记错 | 写操作、授权变更等记不上就拒绝执行；普通查询记失败不阻断主流程 |

### 12.4 踩坑与经验（已记入错题本，不重复展开）

1. **logging propagate=False 导致 pytest caplog 失效**：`configure_logging` 把 `datapilot` logger 设为不向上传播，pytest caplog（挂 root）抓不到子 logger 日志。解决：测试里直接给目标子 logger `addHandler` 一个内存 Handler 捕获，finally 里 removeHandler 防泄漏。→ 理解 Python logging 的 propagate 链路 + caplog 原理。
2. **`uv run pytest` 后台偶发沙箱拒绝**：后台环境访问 `F:\caches\uv` 被拒（os error 5），前台正常。解决：回归改用 `.venv\Scripts\python.exe -m pytest`，最稳。
3. **PowerShell 5 调 curl.exe 传含引号 JSON 被吃掉**：双引号被 PS 解析，body 变 `{}` 致 422。解决：`Set-Content` 写临时文件 + `--data-binary "@file"`。
4. **Windows SQLite 关闭后 WAL 句柄延迟释放**：副本 `unlink` 遇 WinError 32（文件被占用）。解决：清理 best-effort try/except，失败只警告不致 exit 非零。

### 12.5 仍待验证与后续（不在 V2.0 范围）

- **端到端 AI 评估 `evals/runners/eval_ai.py` 适配**：V2.0 加了 AuthMiddleware，脚本无登录逻辑会全 401；且 `eval_cases.json` 写死的 dataset_id 在当前活库不存在。需改脚本加登录 + 换活库存在的数据集并校对 16 题期望答案——属新开发任务，待出规格卡审批。
- **真实团队协作验证**：当前为分角色多账号走查（非真实团队协作），真实用户价值仍待验证（继承 DP-096 的待验证项）。
- **HTTPS 反向代理**：局域网部署当前为 HTTP 明文（SEC-017 已明示窃听风险），生产/不可信网络建议前置 HTTPS 反向代理（本期不实现，仅文档明示）。
- **V2.0 之后**：见 [07-development-plan.md](./07-development-plan.md) 后续排期与 PRD 需求池（P1/P2 项），由负责人拍板下一阶段。

---

*V2.0 权限与协作迭代（DP-113~124）于 2026-12-11 验收通过、全部闭环（DEC-20261211-123）。*

---

## 13. V2.1 候选与 DP-133 交付复盘（2026-12-14）

本轮不是新增业务功能迭代，而是**V2.1 离线交付补全＋AI 证据深化＋交付检查**。详细目标映射、变更兼容、QA 数字、发布条件、回滚边界和需求池见 [progress.md](./progress.md) §45，此处只保留复盘结论：

1. **做得好的地方**：16 题资产身份和真实 CSV 答案被独立核验；47 题使用同 Prompt、同数据完成新旧对照；趋势、多轮和解释不再用“意图字段存在/HTTP 200/执行次数齐全”冒充业务成功；Token 未知用量和评估器事故没有被隐藏；V2.1 导出漏文件、进程生命周期、旧结果行数等交付缺陷在发布前被发现。
2. **暴露的问题**：黄金 47/47 与核心 16 题历史通过，仍不足以覆盖真实时间过滤、自然粒度和多轮澄清后的执行；评估器自身的 history、计时、预算与证据恢复逻辑也需要多轮独立 Review 才收敛。说明“测试全绿”既取决于用例覆盖，也取决于评分器和证据链是否可信。
3. **当前判断**：DP-133 评估 Spec 的 AC-1～AC-7 与 Cycle 13 Review 已通过；当前工作树 **1922 backend tests passed**、前端 7 项与 build 通过。但完整候选版本**暂不批准发布**，原因是 4 次真实时间查询策略失败、自然时间分组 0/24 完整探针、复杂解释大多无正文，以及第二台电脑/真实用户/500+ 联合走查未完成。
4. **下一步原则**：先修已证实影响核心时间筛选的受限日期函数/查询构建问题，再由负责人决定完整趋势是纳入版本还是明确延期；现场验收、候选冻结和回滚兼容验证不能省。没有真实用户与上线数据，实际用户价值继续标记为**待验证**。
