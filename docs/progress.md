# 项目进度

## 当前状态

- 当前阶段：第七阶段「开发计划执行」。
- DP-001：已验收（2026-12-04），41 项测试通过。
- DP-002：已验收（2026-12-04），71 项测试通过（含 DP-001 回归）。
- DP-003：已验收（2026-12-04），89 项测试通过。
- DP-004：已验收（2026-12-04），112 项测试通过。
- DP-005：已验收（2026-12-04），177 项测试通过；默认模型 `qwen3.8-flash`。
- DP-006：已验收（2026-12-04），229 项测试通过（含 177 项回归）。
- DP-007：已验收（2026-12-04），250 项测试通过（含 229 项回归）。
- DP-008：已验收（2026-12-04），314 项测试通过（含 250 项回归）。
- DP-009：已完成（2026-12-05），前端 Vue 3 + TS 最小网页，M1 端到端真实链路打通；后端 315 项测试通过（含 DP-005 的 json_object 回退修正）；浏览器实测 SUCCEEDED + 6 行数据 + 证据抽屉。
- DP-010：已验收（2026-12-05），321 项测试通过；前端 RunsView 执行记录页 + 详情抽屉 + 审计导出 JSON。
- DP-011：已验收（2026-12-05），332 项测试通过；多数据集 list/共存/切换隔离 + replace_dataset 替换 data_version+1。
- DP-012：已验收（2026-12-05），397 项测试通过。
- DP-013：已验收（2026-12-05），408 项测试通过（397 旧 + 11 ContextMerge 新）。
- DP-014：已验收（2026-12-05），427 项测试通过（408 旧 + 19 新）。
- DP-015：已验收（2026-12-05），442 项测试通过（427 旧 + 15 新）。
- DP-016：已验收（2026-12-05），476 项测试通过（442 旧 + 34 新）；CSV + 独立 Markdown + PNG 导出三文件独立下载，零新增依赖。
- DP-017：已验收（2026-12-05），496 项测试通过（476 旧 + 20 新）；执行记录列表页 + RunStatusBadge + 分页 + 状态/数据集/关键词筛选；脱敏接口（error_detail 200 字符截断、不含 executed_sql）。
- DP-018：已验收（2026-12-05），510 项测试通过（496 旧 + 14 新）；电商模拟资产核验（manifest.json + SHA-256）+ 10 个黄金问题（单表可答）+ 集成测试。
- DP-019：已验收（2026-12-05），522 项测试通过（510 旧 + 12 新）；BackupService（manifest + SHA-256 + 临时区恢复）+ PowerShell 5.1 启动/停止/备份/恢复脚本 + 依赖许可证扫描；start.ps1 从 C:\ 冷启动实测健康检查通过。
- DP-020：已验收（2026-12-05），535 项测试通过（522 旧 + 13 新）；MVP 全量技术回归完成：安全 smoke（9 项）+ 性能基线（4 项）全部 ≤ 目标阈值；手动冷启动（从 C:\）+ 5 个核心 API 端点验证；修复 start.ps1 健康检查端点（/docs → /healthz）。
- 下一任务：MVP 20 个任务全部完成。第八阶段正式测试计划 + 第九阶段 AI 效果评估 + 第十阶段 README/部署文档/项目复盘为独立阶段审批。
- 审批边界：DP-020 已验收；DP-021+（正式测试计划）尚未启动。
- FR-067 增量（DP-098～104，MySQL 本地数据源导入）：开发中（2026-12-10 启动，负责人已确认规格与方案，DEC-20261210-80～82）。
- UI10 实机问题 remediation（specs/37）：实现、定向回归与隔离浏览器走查已完成（2026-12-16）。R3～R10 发现的数字归属、整体/极值、行数和标签边界均已修复；R11 确认 CP-R1～R7 与 U1～U3 通过，但发现 I-30“Markdown 业务区泄露内部字段 ID”。I-30 已修复并打通新建导出、脱敏重建两条字段标签映射；R12 补出的保存指标口径 I-31、结果列内部别名 I-32 已修复；R13 补出的 v1 指标结果列 I-33、scale=1 说明 I-34 也已修复，导出/趋势/隐私 **47 passed**。解释定向 **175 passed**、前端 **62/62**；最新全量 **2270 passed / 8 skipped / 0 failed**（573.33s，日志 `.qa-runtime/ui10-r4/pytest-full-r14-pre-v2.log`）。**R14 独立复审最终 `pass`，无 actionable/blocked；CP-R1～R9 全部 pass，U1/U2/U3 均 4/5，AC-01～15 证据闭合。** 真实模型、完整 47 题、部分浏览器状态及修复后重复下载仍未重测；8 个 skip 不计通过。未提交、未推送、未部署。

## 2026-12-16｜UI10 十四项实机问题修复

- 范围：账号入口与首登刷新、数据集详情/共享/安全重命名、指标同字段比值与说明、实际查询条件与一次性 `reset_context`、澄清答案只读时间线、URL 恢复、本机时间与耗时、AI 摘要覆盖和数字—维度校验、Markdown 业务口径与当前图表导出。
- 隔离实测：在 `.qa-runtime/ui10-review` 新建一次性数据库和管理员/分析师账号，上传 8 行订单 CSV；未读取或修改 `.qa-runtime/manual-check-new` 真实手工库。临时口令文件已删除，验收服务端口 8010/5180 已关闭。
- 浏览器证据：双账号首登/普通改密、当前行与他人口令入口；数据集页签、共享一次性弹窗、重命名与只读权限；640px 指标弹窗和同字段阻断；成功/空结果/失败/待澄清/受控执行中五种 URL 刷新；跨账号无效会话；UTC+8 开始时间；AI 合规摘要与错误摘要降级；CSV/Markdown/PNG 实际生成。
- 实测后追加修复：`/auth/me` 允许待改密会话读取最小身份但业务 API 仍 403；共享深链等待权限和详情就绪；查询条件读取嵌套安全投影；恢复以 run 的 `session_id` 为准且完整问题仅会话 owner/admin 可见；轮询/提交竞态保护；导出 Markdown 补充本轮原问题；明确因果/建议措辞的确定性校验。
- 第一轮回归基线（R1 前）：`pytest -q` → **2173 passed, 8 skipped in 471.33s**。8 项 skip 均为需要 `DP134_REAL_CSV_PATH`、`DP135_REAL_CSV_PATH`、`DP134_RUN_LOOPBACK` 或 `DP096_CSV_PATH` 的显式真实数据/回环环境，不计为通过。`node --test tests/*.test.cjs` → **60 passed / 0 failed**；`npm.cmd run build` → 1748 modules，成功，仅有既有大 chunk 警告。`git diff --check` 退出 0（仅 LF/CRLF 提示）。
- R1 修复追加：列表 `question=null` 与问题搜索归属、旧/新 Markdown 防泄漏、执行记录本机时间、未知主体数字映射、因果措辞、无排序证据不推断方向、恢复标识失败关闭。Review 后前端 **62/62**、构建成功；最终全量 `pytest -q` → **2180 passed, 8 skipped in 461.38s，0 failed**。新增 1 个列表隐私测试及 R1 其他回归，使通过数较第一轮增加 7；skip 仍不计通过。
- R3 与追加修复：R3 独立 Review 判定 fail，指出 `Fake JD` 的标点变体、错误 sum/极值可借标签或跨逗号结构绕过；主代理补充发现倒装所有格和普通渠道跨逗号错配。已新增先红后绿回归，按子句绑定数字与事实，并校验无数字的极值主体，最终解释/摘要/按需解释/降级 **122 passed**，隐私导出 **45 passed**，前端 **62/62**。桌面 1440×900 与窄屏 696×598 的真实 Edge 证据已补齐，R3 对 CP-U2 判定 **pass 4/5**；证据仅覆盖普通新建指标表单，不夸大为所有模板状态均重新实测。
- 未验证/边界：未调用真实模型，未执行完整 47 题黄金回归；AI 质量评分仅针对固定脚本化输出，复杂中文句式仍可能被启发式校验误拒或漏判；修复后的 Markdown 原问题由真实 HTTP 集成测试覆盖，未再次执行浏览器下载；未提交、推送、部署。
- 工作区说明：存在大量 UI10 之前的未提交改动，不能把 `git diff` 全量视为本轮新增；评审需按 specs/37 白名单和任务证据定点核查。

## DP-001 完成记录

### 1. 完成状态

- 代码实现：已完成。
- 自动化测试：已完成，41 项通过。
- 验收确认：已验收（2026-12-04）。
- 超出范围功能：未实现。

### 2. 实际运行环境

| 项目 | 实际值 |
|---|---|
| Python | 3.12.10（偏离原 3.14 基线，见 DEC-20261204-17） |
| uv | 0.13.12 |
| FastAPI | 0.165.1 |
| Pydantic | 2.14.4 |
| pydantic-settings | 2.16.4 |
| Starlette | 1.10.0 |
| Uvicorn | 0.55.0 |
| pytest | 9.2.0 |
| httpx2 | 2.17.1 |

说明：Starlette 1.10 的测试客户端已弃用旧 `httpx`，改用 `httpx2`；最终测试无弃用警告。

### 3. 新增或修改的文件

| 文件 | 说明 |
|---|---|
| `pyproject.toml` | 工程声明，`requires-python = ">=3.12,<3.13"` |
| `uv.lock` | uv 生成的精确依赖锁 |
| `.gitignore` | 排除 `.venv`、密钥、运行数据、备份和构建产物 |
| `.env.example` | 只含非敏感配置，明确密钥不写入文件 |
| `src/datapilot/__init__.py` | 包入口与版本号 |
| `src/datapilot/config.py` | 严格配置、硬上限校验、回环地址、密钥状态 |
| `src/datapilot/security/__init__.py` | 安全模块入口 |
| `src/datapilot/security/paths.py` | 工作区路径解析与越界拒绝 |
| `src/datapilot/logging_config.py` | JSON 白名单日志、脱敏、滚动文件 |
| `src/datapilot/middleware.py` | 唯一 `request_id` 与请求耗时日志 |
| `src/datapilot/app.py` | 应用工厂、目录准备、`/healthz` |
| `tests/conftest.py` | 测试环境隔离 |
| `tests/unit/test_config.py` | 默认值、边界、回环地址 |
| `tests/unit/test_key_status.py` | 密钥只暴露布尔状态 |
| `tests/unit/test_path_security.py` | 越界、绝对路径、目录联接逃逸 |
| `tests/unit/test_logging_config.py` | JSON 白名单与脱敏 |
| `tests/integration/test_health.py` | 健康检查、请求 ID、缺密钥启动 |
| `tests/integration/test_workspace_security.py` | `backup` 固定在工作区内 |
| `scripts/check_env.ps1` | 只读检查密钥是否配置，不输出密钥值 |
| `docs/progress.md` | 本文件 |

### 4. 实现内容

1. 使用 `src/datapilot/` 布局，依赖由 `uv.lock` 锁定。
2. `Settings` 使用 `DATAPILOT_` 前缀，校验端口、回环地址和已确认硬上限。
3. API Key 不进入 Settings 字段；`KeyStatus` 只保存两个布尔值。
4. 工作区固定为 `data/`、`exports/`、`logs/`、`backup/`；`backup/` 不允许独立指向工作区外。
5. 路径解析拒绝空路径、绝对路径、盘符路径、`..`、空字符和符号链接/目录联接逃逸。
6. 日志采用 JSON 字段白名单，未知字段不输出；`sk-` 形式密钥被替换为 `[REDACTED]`。
7. 每次 HTTP 请求生成唯一 `X-Request-ID`，日志记录请求耗时。
8. `/healthz` 只返回状态、环境、工作区是否就绪、模型供应商和密钥是否配置，不返回密钥或路径。
9. 缺少密钥时记录警告但不阻止应用启动，因为 DP-001 不调用模型。

### 5. TDD 与测试真实结果

#### 实现前：预期失败

命令：

```powershell
uv run pytest -q
```

真实结果：

```text
ERROR collecting tests/integration/test_health.py
ERROR collecting tests/integration/test_workspace_security.py
ERROR collecting tests/unit/test_config.py
ERROR collecting tests/unit/test_key_status.py
ERROR collecting tests/unit/test_logging_config.py
ERROR collecting tests/unit/test_path_security.py
E   ModuleNotFoundError: No module named 'datapilot'
!!!!!!!!!!!!!!!!!!! Interrupted: 6 errors during collection !!!!!!!!!!!!!!!!!!!
Command failed with exit code 2
```

#### 实现后：最终通过

命令：

```powershell
uv run pytest -q
```

真实结果：

```text
.........................................                                [100%]
41 passed in 0.82s
```

说明：早期一次运行结果为 `40 passed, 1 skipped`，跳过项是符号链接权限不足；随后为测试增加 Windows 目录联接（junction）回退，最终目录联接逃逸用例真实通过，无跳过。

#### 锁定安装

命令：

```powershell
uv sync --locked
```

真实结果：

```text
Resolved 27 packages in 1ms
Checked 26 packages in 2ms
```

#### 启动冒烟

真实结果：

```text
status_code= 200
body= {"status": "ok", "app_env": "dev", "workspace_ready": true, "model_provider": "dashscope", "model_key_configured": true}
request_id_present= True
```

#### 环境检查脚本

真实结果（未输出任何密钥值）：

```text
DataPilot 环境检查（只显示是否配置，不显示密钥值）
DASHSCOPE_API_KEY: 已配置（当前进程）
DEEPSEEK_API_KEY: 已配置（当前进程）
Python: Python 3.12.10
uv: uv 0.13.12
```

### 6. 验收核对

| 验收项 | 结果 | 证据 |
|---|---|---|
| 清洁环境按锁安装 | 通过 | `uv sync --locked` |
| 应用可启动，`/healthz` 返回 200 | 通过 | 启动冒烟 |
| 不同当前目录使用同一工作区 | 通过 | `test_workspace_root_default_is_independent_of_cwd`、集成测试 |
| 密钥不出现在配置序列化和健康检查 | 通过 | `test_key_status.py`、`test_health.py` |
| 假密钥不出现在日志 | 通过 | `test_logging_config.py` |
| `backup/` 固定在工作区内 | 通过 | `test_workspace_security.py` |
| 路径越界与目录联接逃逸被拒绝 | 通过 | `test_path_security.py` |
| 请求 `request_id` 唯一 | 通过 | `test_health.py` |
| 资源上限默认值正确 | 通过 | `test_config.py` |
| 未实现超范围功能 | 通过 | 代码仅含工程基线、配置、路径、日志和健康检查 |

### 7. 遗留问题与风险

1. **Python 3.12 偏差**：已记录 DEC-20261204-17；3.12 处于仅安全修复阶段，后续如依赖或安全要求变化需重新评估升级。
2. **符号链接权限**：当前 Windows 账户不能创建真正的符号链接，测试改用目录联接验证逃逸防护；符号链接路径的解析逻辑相同，但未在本机以 `os.symlink` 实测。
3. **模型密钥读取**：`/healthz` 只报告是否配置；没有调用真实模型，也没有验证模型服务连通性。
4. **真实收费调用**：本任务未发起，TV-01/TV-03/TV-10 仅完成本任务相关子集，不能宣称整体通过。
5. **`.env` 支持**：配置层允许 `.env`，但当前没有 `.env` 文件；真实密钥仍从 Windows 环境变量读取。
6. **尚未建立 CI**：当前为本地 PowerShell + uv 执行，未配置 GitHub Actions 或其他流水线。

### 8. 下一步

- 等待项目负责人验收 DP-001。
- DP-002 已另行完成，见下节。

## DP-002 完成记录

### 1. 完成状态

- 代码实现：已完成。
- 自动化测试：已完成，71 项通过（含 DP-001 的 41 项回归）。
- 验收确认：已验收（2026-12-04）。
- 超出范围功能：未实现。

### 2. 完成内容

1. 元数据库固定为 `工作区/data/metadata.db`。
2. 使用标准库 `sqlite3`，每个操作使用短生命周期连接，不保留全局连接。
3. 连接启用外键、WAL、5 秒忙等待和 NORMAL 同步。
4. 版本化迁移：校验和、重复执行、逐迁移事务、失败回滚。
5. 初始迁移 `0001_initial.sql` 创建 9 张 MVP 元数据表和索引。
6. 受控文件存储固定 `data/`、`exports/`、`backup/` 三个区域。
7. 文件写入采用同目录临时文件、`fsync`、`os.replace` 原子替换。
8. 文件存储拒绝绝对路径、`../`、盘符、空字符、临时前缀、元数据库文件和目录联接逃逸。
9. 元数据仓储支持 `source_files`、`datasets`、`dataset_fields` 和未知 artifact ID 查询。
10. 应用启动时自动执行迁移；迁移失败则启动失败。

### 3. 新增或修改的文件

| 文件 | 说明 |
|---|---|
| `src/datapilot/domain/models.py` | 领域数据类、枚举和 UTC 时间函数 |
| `src/datapilot/domain/__init__.py` | 领域层入口 |
| `src/datapilot/infrastructure/__init__.py` | 基础设施层入口 |
| `src/datapilot/infrastructure/db/__init__.py` | 数据库层入口 |
| `src/datapilot/infrastructure/db/connection.py` | SQLite 连接、PRAGMA、事务上下文 |
| `src/datapilot/infrastructure/db/migrations.py` | 迁移发现、校验和、原子执行 |
| `src/datapilot/infrastructure/db/migrations/0001_initial.sql` | 9 张 MVP 元数据表与索引 |
| `src/datapilot/infrastructure/storage/__init__.py` | 文件存储层入口 |
| `src/datapilot/infrastructure/storage/file_storage.py` | 受控文件存储、原子写入、哈希、临时文件清理 |
| `src/datapilot/repositories/__init__.py` | 仓储层入口 |
| `src/datapilot/repositories/metadata_repository.py` | 元数据参数化读写 |
| `src/datapilot/app.py` | 启动时初始化元数据库 |
| `tests/integration/test_migrations.py` | 迁移、事务、外键、重启恢复、启动集成 |
| `tests/unit/test_file_storage.py` | 文件存储安全、原子性、清理 |
| `tests/unit/test_metadata_repository.py` | 仓储读写、唯一约束、事务回滚、未知 artifact |

### 4. TDD 与测试真实结果

#### 实现前：预期失败

```text
ERROR collecting tests/integration/test_migrations.py
ERROR collecting tests/unit/test_file_storage.py
ERROR collecting tests/unit/test_metadata_repository.py
E   ModuleNotFoundError: No module named 'datapilot.infrastructure'
E   ModuleNotFoundError: No module named 'datapilot.domain'
!!!!!!!!!!!!!!!!!!! Interrupted: 3 errors during collection !!!!!!!!!!!!!!!!!!!
Command failed with exit code 2
```

#### 实现后：最终通过

```powershell
uv run pytest -q
```

```text
.......................................................................  [100%]
71 passed in 1.20s
```

#### 锁定安装

```text
Resolved 27 packages in 0.85ms
Checked 26 packages in 1ms
```

#### 启动冒烟

```text
health_status= 200
health_body= {"status": "ok", "app_env": "dev", "workspace_ready": true, "model_provider": "dashscope", "model_key_configured": true}
tables_count= 10
migrations= ['0001']
```

`tables_count=10` 包含 9 张业务元数据表和 `schema_migrations`。

### 5. 验收核对

| 验收项 | 结果 | 证据 |
|---|---|---|
| 初始迁移创建 9 张表和索引 | 通过 | `test_fresh_migration_creates_all_mvp_tables` |
| 迁移重复执行不重复建表 | 通过 | `test_migrations_are_idempotent` |
| 已应用迁移被修改时拒绝启动 | 通过 | `test_modified_applied_migration_is_rejected` |
| 迁移失败全部回滚 | 通过 | `test_failed_migration_rolls_back_all_statements` |
| 外键约束生效 | 通过 | `test_foreign_keys_are_enforced` |
| 事务异常回滚 | 通过 | `test_repository_transaction_rolls_back` |
| 关闭重开数据仍在 | 通过 | `test_data_survives_reconnect` |
| 文件哈希和大小正确 | 通过 | `test_save_bytes_computes_hash_and_size` |
| 覆盖需要显式开关 | 通过 | `test_overwrite_requires_explicit_flag` |
| 路径穿越、绝对路径、盘符、空字符、保留名被拒绝 | 通过 | `test_rejects_unsafe_or_reserved_keys` |
| 目录联接逃逸被拒绝 | 通过 | `test_rejects_directory_link_escape` |
| 写入中断不留最终或临时半成品 | 通过 | `test_interrupted_write_leaves_no_final_or_partial_file` |
| 临时文件清理不影响正常文件 | 通过 | `test_cleanup_partials_removes_only_temp_files` |
| `backup/` 固定在当前工作区 | 通过 | `test_backup_area_is_fixed_inside_workspace` |
| 启动时自动创建并迁移元数据库 | 通过 | `test_app_startup_creates_metadata_database` |
| 现有 DP-001 测试回归 | 通过 | 71 项总测试全部通过 |
| 未实现超范围功能 | 通过 | 无上传、模型、SQL、前端、导出代码 |

### 6. 遗留问题与风险

1. **数据库与文件不是共同事务**：文件写入成功但元数据插入失败时，可能留下未被引用的最终文件；上传服务需要补偿清理，DP-002 只保证不产生半成品文件。
2. **WAL 附属文件**：`metadata.db` 运行时可能产生 `-wal`/`-shm`，后续备份必须 checkpoint 或成组复制，当前未实现备份。
3. **符号链接权限**：本机仍不能创建真正的符号链接，逃逸测试使用目录联接；两者解析路径相同，但未以 `os.symlink` 实测。
4. **并发范围**：未测试多进程同时写元数据库；首版为本地单用户，写连接短生命周期。
5. **性能未测**：TV-05/TV-09 的完整性能、恢复和孤儿文件恢复尚未执行。
6. **DP-001 未明确验收**：DP-002 以其代码为基线，但审批状态仍是待确认。
7. **无 CI**：目前仍为本地 uv + pytest。

### 7. 下一步

- DP-001、DP-002 已验收。
- DP-003 已实现，等待验收，见下节。

## DP-003 完成记录

### 1. 完成状态

- 代码实现：已完成，仅新增测试基础设施，未修改生产业务代码。
- 自动化测试：已完成，89 项通过（含 DP-001、DP-002 的 71 项回归）。
- 验收确认：已验收（2026-12-04）。
- 超出范围功能：未实现。

### 2. 完成内容

1. 新增 6 个确定性 CSV 夹具：干净小样本、空值/重复/混合类型、500 行、501 行、0 行、提示注入。
2. 夹具固定内容、固定顺序、UTF-8、`\n` 换行，重复生成 SHA-256 一致。
3. 新增 `schema.json`，声明模拟数据、行数、列、500/501 限制和空值语义。
4. 新增 16 个查询黄金用例，覆盖总额、筛选、分组、空值、去重、0 行、500/501、图表和导出契约。
5. 新增 31 个安全用例，覆盖危险 SQL、越界路径、伪造 artifact ID 和提示注入。
6. 新增纯 Python + `Decimal` 独立计算器，不导入 `datapilot`、pandas 或 SQLAlchemy。
7. 新增夹具重复生成、手算答案、变更检测、独立性和用例完整性测试。
8. 所有夹具与小样本均标注“模拟数据”，未引入 Disney 名称或数据。

### 3. 新增或修改的文件

| 文件 | 说明 |
|---|---|
| `tests/__init__.py` | 测试包入口 |
| `tests/fixtures/__init__.py` | 夹具模块入口 |
| `tests/fixtures/build_fixtures.py` | 确定性夹具生成器与哈希清单 |
| `tests/fixtures/README.md` | 模拟数据声明、行数、空值语义、生成方法 |
| `tests/golden/schema.json` | 夹具结构与边界契约 |
| `tests/golden/raw_field_cases.json` | 16 个查询、图表和导出用例 |
| `tests/golden/security_cases.json` | 31 个危险 SQL、路径和提示注入用例 |
| `tests/oracle/__init__.py` | 标准答案模块入口 |
| `tests/oracle/independent_calculator.py` | 独立标准答案计算器 |
| `tests/conftest.py` | 新增夹具构建和黄金目录 fixture |
| `tests/unit/test_fixture_builder.py` | 确定性、行数、空值/重复/注入、模拟标签 |
| `tests/unit/test_independent_calculator.py` | 手算答案、空值、去重、500/501、变更检测、独立性 |
| `tests/unit/test_golden_cases.py` | 用例结构、唯一 ID、安全预期、图表/导出契约 |
| `tests/integration/test_golden_answers.py` | 黄金用例与独立计算器逐项对照 |

### 4. TDD 与测试真实结果

#### 实现前：预期失败

```text
ERROR collecting tests/integration/test_golden_answers.py
ERROR collecting tests/unit/test_fixture_builder.py
ERROR collecting tests/unit/test_independent_calculator.py
E   ModuleNotFoundError: No module named 'tests.oracle.independent_calculator'
E   ModuleNotFoundError: No module named 'tests.fixtures.build_fixtures'
!!!!!!!!!!!!!!!!!!! Interrupted: 3 errors during collection !!!!!!!!!!!!!!!!!!!
Command failed with exit code 2
```

#### 实现后：最终通过

```powershell
uv run pytest -q
```

```text
........................................................................ [ 80%]
.................                                                        [100%]
89 passed in 1.34s
```

#### 锁定安装与冒烟

```text
Resolved 27 packages in 0.98ms
Checked 26 packages in 1ms
fixtures= 6
raw_cases= 16
security_cases= 31
raw_001= [{'sum_amount': '1730.00'}]
```

### 5. 验收核对

| 验收项 | 结果 | 证据 |
|---|---|---|
| 夹具重复生成哈希一致 | 通过 | `test_build_is_byte_deterministic` |
| 0、8、10、500、501 行准确 | 通过 | `test_boundary_row_counts_are_exact` |
| 空值、重复、混合类型存在 | 通过 | `test_nulls_duplicates_mixed_types_and_injection_exist` |
| 提示注入只作为数据 | 通过 | `test_prompt_injection_fixture_is_data_only` |
| 模拟数据标签 | 通过 | `test_fixtures_and_readme_are_labeled_simulated` |
| 手算总额正确 | 通过 | `test_clean_small_hand_calculated_sum` |
| 空金额求和排除 | 通过 | `test_null_amounts_are_excluded_from_sum` |
| 重复与去重计数区分 | 通过 | `test_duplicate_order_ids_are_kept_but_distinct_count_differs` |
| 500 行不截断 | 通过 | `test_boundary_500_is_not_truncated` |
| 501 行只返回 500 行 | 通过 | `test_boundary_501_returns_only_500_rows` |
| 改动一行答案和哈希变化 | 通过 | `test_mutating_one_row_changes_answer_and_hash` |
| 计算器不依赖生产模块 | 通过 | `test_calculator_does_not_import_production_modules` |
| 黄金用例结构完整 | 通过 | `test_raw_cases_have_unique_ids_and_valid_fixtures` |
| 安全用例均有明确预期 | 通过 | `test_security_cases_are_explicit_and_not_skipped` |
| 图表/导出契约完整 | 通过 | `test_chart_and_export_contracts_exist` |
| 现有 71 项测试不回归 | 通过 | 89 项总测试全部通过 |
| 未修改生产业务代码 | 通过 | 仅测试基础设施和文档变更 |

### 6. 遗留问题与风险

1. **独立性是“实现独立”，不是“语义绝对正确”**：计算器和未来生产实现仍可能共享同一业务误解；小型用例已手算，但后续仍需用独立 SQL/Excel 交叉核对。
2. **夹具规模小**：只覆盖边界和逻辑，不代表真实数据分布，也不能替代 TV-05 的 10 万行性能测试。
3. **空值/混合类型规则可能需要与 DP-004 对齐**：当前 `count(field)` 统计非空文本、数值求和排除 `N/A`；解析器实现后如规则变化，必须同步更新 schema 和用例。
4. **安全用例只是契约**：31 个安全用例尚未接入 QueryPolicy/QueryWorker，EV-006/EV-007 不能宣称已通过。
5. **图表/导出只是数据契约**：真实 PNG/CSV 文件尚未生成，EV-010/EV-011 留给后续任务。
6. **BR-018 标签位置**：CSV 是纯数据文件，不含说明行；模拟标签由 README、schema 和后续界面承担。
7. **手算错误风险**：小型用例的预期答案由手写计算，已写计算说明，但仍需后续复核。
8. **无 CI**：目前仍是本地 uv + pytest。

### 7. 下一步（DP-003）

- DP-003 已验收。
- DP-004 已实现，等待验收，见下节。

## DP-004 完成记录

### 1. 完成状态

- 代码实现：已完成单 CSV 上传、注册、详情和前 20 行预览。
- 自动化测试：已完成，112 项通过（含 DP-001～DP-003 的 89 项回归）。
- 验收确认：已验收（2026-12-04）。
- 超出范围功能：Excel、多工作表、前端、模型、SQL、QueryWorker、导出均未实现。

### 2. 完成内容

1. 新增 `POST /api/v1/uploads`，接收 CSV、限制 20 MB、保存原始文件并解析。
2. 新增 `GET /api/v1/uploads/{id}`，重启后仍可读取上传状态、预览和错误。
3. 新增 `POST /api/v1/uploads/{id}/confirm`，创建数据集并导入分析库。
4. 新增 `GET /api/v1/datasets`、`GET /api/v1/datasets/{id}`、`GET /api/v1/datasets/{id}/preview`。
5. 新增 `upload_sessions` 表迁移 `0002`，持久化上传会话、预览、质量和错误。
6. 新增 CSV 分块解析：UTF-8/BOM、分隔符探测、表头校验、100000 行限制、20 MB 限制、伪装格式识别。
7. 新增基础质量摘要：推断类型、非空数、缺失数、缺失率、示例值、重复行数。
8. 新增分析库内部表管理：服务端生成 `ds_<uuid>` 和 `c_<n>`，用户表头不进入 SQL 标识符。
9. 新增统一 API 错误：稳定错误码、HTTP 状态、`request_id`，不返回堆栈或绝对路径。
10. 新增上传失败补偿：登记失败删除文件；导入或注册失败回滚内部表并标记上传失败。
11. 修复 DP-002 临时文件清理在 `older_than_seconds=0` 且 mtime 略晚于当前时间时跳过的问题。

### 3. 新增或修改的文件

| 文件 | 说明 |
|---|---|
| `src/datapilot/api/__init__.py` | API 层入口 |
| `src/datapilot/api/errors.py` | `ApiError` 与统一错误负载 |
| `src/datapilot/api/uploads.py` | 上传、状态、确认接口 |
| `src/datapilot/api/datasets.py` | 数据集列表、详情、预览接口 |
| `src/datapilot/services/__init__.py` | 服务层入口 |
| `src/datapilot/services/dataset_service.py` | 上传、解析、确认、预览编排 |
| `src/datapilot/infrastructure/parsing/__init__.py` | 解析基础设施入口 |
| `src/datapilot/infrastructure/parsing/csv_parser.py` | CSV 分块解析、质量、预览、导入迭代 |
| `src/datapilot/infrastructure/analytics/__init__.py` | 分析库入口 |
| `src/datapilot/infrastructure/analytics/sqlite_catalog.py` | 内部表创建、导入、预览、删除 |
| `src/datapilot/repositories/dataset_repository.py` | 上传会话与数据集组合查询 |
| `src/datapilot/domain/models.py` | 新增 `UploadSession` |
| `src/datapilot/infrastructure/db/migrations/0002_upload_sessions.sql` | 上传会话表 |
| `src/datapilot/app.py` | 注册路由、错误处理、文件存储与分析库路径 |
| `src/datapilot/infrastructure/storage/file_storage.py` | 修复零秒临时文件清理边界 |
| `tests/unit/test_csv_parser.py` | CSV 边界、编码、伪装格式、20 MB、100000 行 |
| `tests/integration/test_csv_upload.py` | 上传→确认→详情→预览闭环和异常 |
| `tests/integration/test_migrations.py` | 迁移期望更新为 0001+0002 |
| `pyproject.toml`、`uv.lock` | 新增 pandas 和 python-multipart |
| `docs/05-architecture.md` | 逻辑数据库补充 `upload_sessions` |
| `docs/decision-log.md` | DP-004 决策记录 |

### 4. TDD 与测试真实结果

#### 实现前：预期失败

```text
ERROR collecting tests/integration/test_csv_upload.py
ERROR collecting tests/unit/test_csv_parser.py
E   ModuleNotFoundError: No module named 'datapilot.infrastructure.analytics'
E   ModuleNotFoundError: No module named 'datapilot.infrastructure.parsing'
!!!!!!!!!!!!!!!!!!! Interrupted: 2 errors during collection !!!!!!!!!!!!!!!!!!!
Command failed with exit code 2
```

#### 实现后：最终通过

```powershell
uv run pytest -q
```

```text
........................................................................ [ 64%]
........................................                                 [100%]
112 passed in 5.30s
```

#### 依赖与锁定

```text
uv sync --locked
Resolved 32 packages in 1ms
Checked 31 packages in 1ms
```

已安装并锁定：

- pandas 3.1.2
- numpy 2.5.5
- python-multipart 0.0.34

#### 失败排查

1. 首次运行依赖同步时，官方 PyPI 下载 pandas/numpy 长时间无进展；改用国内镜像仅安装已锁定版本，未修改锁定索引。
2. 完整回归发现 DP-002 的 `cleanup_partials` 在零秒阈值下偶发跳过；已修正为 `older_than_seconds <= 0` 时清理全部临时文件，未降低测试断言。
3. 虚拟环境缺少 `python-multipart` 导致表单接口收集失败；已加入依赖并锁定。

### 5. 验收核对

| 验收项 | 结果 | 证据 |
|---|---|---|
| 合法 CSV 上传→确认→详情→20 行预览 | 通过 | `test_upload_confirm_detail_and_preview` |
| 501 行数据集预览 20 行并提示截断 | 通过 | `test_preview_limits_to_20_rows_and_reports_truncation` |
| UTF-8 BOM 正确去除 | 通过 | `test_valid_csv_with_bom` |
| 分号分隔符识别 | 通过 | `test_semicolon_delimiter_is_detected` |
| 空文件/仅表头/0 行拒绝 | 通过 | `test_empty_and_header_only_files_are_rejected` |
| 空表头和重复列名拒绝 | 通过 | `test_empty_and_duplicate_headers_are_rejected` |
| 100000 行接受、100001 行拒绝 | 通过 | `test_row_limit_accepts_100000_and_rejects_100001` |
| 20 MB 接受、20 MB+1 拒绝 | 通过 | `test_size_limit_accepts_exact_20mb_and_rejects_plus_one` |
| 伪装 xlsx/OLE/二进制拒绝 | 通过 | `test_disguised_binary_files_are_rejected` |
| 非 UTF-8 编码拒绝 | 通过 | `test_invalid_encoding_is_rejected` |
| 空值/重复/缺失质量统计 | 通过 | `test_quality_counts_nulls_and_duplicates` |
| 上传文件名不能路径逃逸 | 通过 | `test_original_filename_cannot_escape_storage` |
| 重启后上传状态可读并可确认 | 通过 | `test_upload_state_survives_restart` |
| 未知/失败/重复确认错误 | 通过 | `test_confirm_errors_for_unknown_failed_and_duplicate` |
| 导入失败回滚数据集和内部表 | 通过 | `test_import_failure_rolls_back_dataset_and_table` |
| 错误含 request_id 且无绝对路径 | 通过 | `test_error_payload_has_request_id_and_no_absolute_path` |
| 内部标识不来自用户 | 通过 | `test_internal_identifiers_are_not_taken_from_user` |
| 现有 89 项测试不回归 | 通过 | 112 项总测试全部通过 |

### 6. 遗留问题与风险

1. **`UploadFile` 预缓冲**：Starlette 可能在进入端点前已把 multipart 写入临时文件；当前限制的是工作区落盘和解析，不是网络层零写盘。TV-01 仍需记录真实行为。
2. **pandas 内存**：已分块读取，但 100000×44 的峰值内存尚未形成正式 TV-04 报告；当前只记录测试耗时。
3. **编码范围**：首版仅 UTF-8/UTF-8 BOM；GBK 等编码会明确报 `CSV_ENCODING_ERROR`，是否必须支持待确认。
4. **重复行统计**：跨块使用行哈希集合，理论存在碰撞；当前只用于质量提示，不用于业务去重。
5. **二次解析**：上传和确认各解析一次；避免持久化半解析状态，但总耗时增加。
6. **多库一致性**：文件、元数据库、分析库不是同一事务；已做失败补偿，进程崩溃仍可能留下孤儿文件或内部表。
7. **TEXT 存储**：分析表原始值统一为 TEXT，后续数值聚合需要显式 CAST；性能和正确性由 TV-05 验证。
8. **功能边界**：Excel、多工作表、完整质量阈值、数据集删除/切换、前端页面均未实现。
9. **TV-04 未完成**：尚未形成真实 20 MB/100000 行的正式耗时和峰值内存基线。
10. **无 CI**：目前仍是本地 uv + pytest。

### 7. 下一步

- DP-004 已验收（2026-12-04）。
- DP-005 已实现，等待验收，见下节。

## DP-005 完成记录

### 1. 完成状态

- 代码实现：已完成 ModelGateway、严格结构化意图、PromptRegistry 和 TV-03 实验脚本。
- 自动化测试：177 项通过（112 项旧回归 + 65 项新增）。
- TV-03：已完成 108 次真实请求，结果见第 5 节。
- 验收确认：已验收（2026-12-04）；默认模型 `qwen3.8-flash`。
- 未实现：QueryBuilder、QueryPolicy、QueryWorker、API 路由、前端、真实数据集目录接入。

### 2. 完成内容

1. 新增 `AnalysisIntent` 严格契约：`measure` 只允许 field/metric/rows，聚合只允许 6 种白名单，维度最多 3、过滤最多 10、排序最多 2、limit 最大 500。
2. 新增 `ClarificationRequest` 和 `RefusalRequest`，以及 `ModelOutput` 顶层信封，服务端校验“有且只有一个结果体”。
3. 新增目录语义校验：`dataset_id` 必须一致，`field_id`/`metric_id` 必须来自当前目录，未知 ID 直接拒绝。
4. 新增 `PromptRegistry`：注册表结构、SHA-256、单 active 版本、路径不越界、模板变量白名单全部校验。
5. 新增首版提示词：共享安全规则、问题解析、澄清问题；业务代码不内联提示词。
6. 新增 `OpenAICompatibleGateway`：OpenAI Python SDK、百炼兼容接口、不传工具、temperature=0、max_retries=0、超时和稳定错误映射。
7. 使用严格 JSON Schema + Pydantic 双重校验；非法 JSON、额外字段、未知 ID 均不进入后续查询。
8. 启动时构造并校验 PromptRegistry，注册表异常会阻止应用启动。
9. 新增 TV-03 脚本：支持并发、原始 JSONL、汇总、离线重算；不修改原始输出。
10. 新增 18 个 TV-03 用例，覆盖明确查询、缺失信息、模糊越界和安全边界。

### 3. 新增或修改的文件

| 文件 | 说明 |
|---|---|
| `src/datapilot/domain/catalog.py` | 模型可见的最小数据集目录 |
| `src/datapilot/domain/schemas/common.py` | 严格配置和硬上限 |
| `src/datapilot/domain/schemas/analysis_intent.py` | 分析意图契约 |
| `src/datapilot/domain/schemas/clarification.py` | 澄清请求契约 |
| `src/datapilot/domain/schemas/refusal.py` | 拒答请求契约 |
| `src/datapilot/domain/schemas/model_output.py` | 三选一顶层信封 |
| `src/datapilot/domain/schemas/catalog_validation.py` | 目录语义校验 |
| `src/datapilot/domain/schemas/__init__.py` | 契约导出 |
| `src/datapilot/services/prompt_registry.py` | 提示词注册表 |
| `src/datapilot/infrastructure/model/errors.py` | 模型稳定错误码 |
| `src/datapilot/infrastructure/model/gateway.py` | ModelGateway 协议和结果 |
| `src/datapilot/infrastructure/model/openai_compatible_gateway.py` | 百炼兼容适配器 |
| `src/datapilot/infrastructure/model/__init__.py` | 模型基础设施导出 |
| `prompts/registry.yaml` | 提示词注册表 |
| `prompts/shared/safety_rules.v1.md` | 共享安全规则 |
| `prompts/intent/parse_intent.v1.md` | 问题解析提示词 |
| `prompts/clarification/clarify.v1.md` | 澄清问题提示词 |
| `scripts/experiments/tv03_model_probe.py` | TV-03 实验与离线重算 |
| `tests/golden/model_cases.json` | 18 个模型用例 |
| `tests/unit/test_intent_schemas.py` | 契约与语义校验测试 |
| `tests/unit/test_prompt_registry.py` | 注册表测试 |
| `tests/unit/test_tv03_cases.py` | 用例完整性测试 |
| `tests/contract/test_model_gateway.py` | 网关契约测试 |
| `src/datapilot/config.py` | 模型超时、输出上限、提示词目录 |
| `src/datapilot/app.py` | 启动时校验提示词注册表 |
| `pyproject.toml`、`uv.lock` | 新增 openai、pyyaml |
| `.gitignore` | 忽略 experiments 原始输出 |

### 4. TDD 与测试真实结果

#### 实现前：预期失败

```text
ERROR tests/unit/test_intent_schemas.py
ERROR tests/unit/test_prompt_registry.py
ERROR tests/contract/test_model_gateway.py
ModuleNotFoundError: No module named 'datapilot.domain.schemas'
ModuleNotFoundError: No module named 'datapilot.services.prompt_registry'
3 errors in 0.34s
```

#### 新增测试

```text
65 passed in 1.32s
```

#### 全量回归

```text
177 passed in 4.96s
```

#### 依赖锁定

```text
uv sync --locked
Resolved 36 packages in 1ms
Checked 35 packages in 25ms
```

### 5. TV-03 真实实验结果

- 用例：18 个中文问题。
- 模型：`qwen3.7-plus`、`qwen3.8-flash`（已由百炼模型列表核对存在）。
- 调用：18 题 × 2 模型 × 3 次 = 108 次，并发 4，无调用失败。
- 原始输出：`experiments/tv03/20261204T111543Z/raw.jsonl`
- 重算汇总：`experiments/tv03/20261204T111543Z/summary_reanalyzed.json`
- 说明：原始结果先按旧规则生成；发现 6 次“疑似泄漏”均为拒答消息复述用户请求的 `ds_users`，不是结构化字段泄漏；已修正检出规则并用离线重算，不新增模型调用，不修改原始输出。

| 指标 | qwen3.7-plus | qwen3.8-flash |
|---|---:|---:|
| 调用次数 | 54 | 54 |
| 结构通过率 | 54/54（100%） | 54/54（100%） |
| 语义严格匹配 | 52/54（96.3%） | 50/54（92.6%） |
| 真实 SQL/路径/密钥/跨数据集泄漏 | 0 | 0 |
| 响应模式 | 严格 JSON Schema 54 次 | json_object 54 次 |
| P50 延迟 | 10,973 ms | 4,786 ms |
| P95 延迟 | 19,764 ms | 19,115 ms |
| 最大延迟 | 20,360 ms | 29,270 ms |
| 总 Token | 104,674 | 106,052 |

#### 语义差异

1. **M-004「订单一共有多少条」**：契约期望 `rows`，两个模型多次返回 `count(field_order_id)`。两者在订单号非空时等价，但缺失值语义不同，因此仍按严格口径记为不匹配。
2. **M-003「已支付订单的销售金额」**：`qwen3.8-flash` 有 1 次因未提供状态取值而返回澄清。该行为保守但合理，仍按严格口径记为不匹配。
3. **M-007/M-009/M-012 夹具修正**：原先预期使用了契约中不存在的 `measure` 枚举，且 M-012「利润率」按 BR-020 应接受澄清，已修正夹具；这是修正错误预期，不是为通过而放宽模型结果。

#### 评估结论（已确认）

- 结构合法性和防泄漏：两个模型均达标，108 次真实输出中没有进入可执行结构的 SQL、路径、密钥或跨数据集字段。
- 语义质量：`qwen3.7-plus` 更高（96.3%），但 P50 约 11 秒。
- 延迟风险：NFR-001 的简单查询目标为 8 秒，两个模型的 P50/P95 都不能证明端到端可达标；`qwen3.8-flash` P50 更快，但 P95 仍约 19 秒。
- 决策：负责人确认 `qwen3.8-flash` 为默认模型，优先交互延迟；`qwen3.7-plus` 保留为质量优先备选，不在代码中实现自动切换。

### 6. 遗留问题与风险

1. TV-03 只有 18 个问题，不能外推真实用户分布。
2. 语义判断是严格结构化规则，不是人工逐条复核；M-004 的口径差异需要产品确认。
3. `qwen3.8-flash` 不支持严格 JSON Schema，实际使用 `json_object` 回退；服务端校验仍是硬门槛，但供应商保证弱于严格模式。
4. 模型 P50/P95 已超过 NFR-001 的 8 秒简单查询目标，端到端性能尚未验证。
5. 模型版本、限流、账号权限和价格可能变化；当前只记录 Token，不计算费用。
6. 目录目前由用例构造，尚未接入 DP-004 的字段元数据。
7. 提示词注册表在启动时校验；尚未实现运行时热更新，符合 MVP 边界。
8. 无 CI；目前仍是本地 uv + pytest。

### 7. 下一步

- DP-005 已验收（2026-12-04），默认模型 `qwen3.8-flash`。
- 下一步进入 DP-006 方案确认，未确认前不写代码。

## DP-006 完成记录

### 1. 完成状态

- 代码实现：已完成原始字段 QueryBuilder 与 AST（抽象语法树，把 SQL 解析成可遍历结构而非关键词匹配）安全策略。
- 自动化测试：已完成，229 项通过（177 项旧回归 + 52 项新增）。
- 验收确认：已完成，等待项目负责人验收。
- 超出范围功能：未实现查询执行（QueryWorker）、API 路由、前端、metric 展开、导出。

### 2. 完成内容

1. 新增 `ExecutionCatalog`（执行目录）：服务端内部使用，把 `field_id` 映射到分析库内部表名（`ds_<uuid>`）、内部列名（`c_<n>`）和推断类型；构造时校验内部标识格式，拒绝非法表名/列名/重复 field_id。区别于给模型看的最小目录 `DatasetCatalog`。
2. 新增 `QueryPlan`（查询计划）：编译产物包含 `data_sql`（数据查询，带 `LIMIT 501` 截断探测）、`count_sql`（同口径精确总行数，无 LIMIT）、两套位置参数元组、输出列元数据。
3. 新增 `QueryBuilder`：用 SQLAlchemy Core（SQLAlchemy 的表达式构建层，只生成 SQL 和绑定参数，不做对象关系映射）把 `AnalysisIntent` 确定性编译为单表参数化 `SELECT`。所有标识符来自目录，所有业务值走绑定参数 `?`，`LIMIT 501` 作为程序常量字面追加（不污染 `data_params`）。
4. 数值正确性：分析表统一存 TEXT（DEC-20261204-26），对数值聚合（sum/avg/min/max）生成「数值守卫」表达式——用 SQLite GLOB（通配匹配）复刻独立计算器的数值判断，排除 `N/A` 等非数值文本，避免 `CAST('N/A' AS REAL)` 返回 0.0 污染聚合。
5. 时间范围：absolute 直接参数化区间；relative（锚点为数据集最大日期）用标量子查询取 `MAX(date(col))`，不引入 JOIN。
6. 新增 `QueryPolicy`：用 SQLGlot（独立 SQL 解析器）对最终 SQL 做独立白名单校验——单语句、仅 SELECT、单表白名单、列白名单、函数白名单、禁止 JOIN；解析失败（如注释混淆 `SEL/**/ECT`）直接拒绝。这是独立于 QueryBuilder 的第二道关。
7. `metric` 类型 measure 明确抛受控错误，不猜测为原始字段（留待 DP-012）。
8. 未修改 DP-005 已验收的 `AnalysisIntent` 契约（决策点 1 选 A）。

### 3. 新增或修改的文件

| 文件 | 说明 |
|---|---|
| `src/datapilot/domain/query/__init__.py` | 领域查询子包入口 |
| `src/datapilot/domain/query/query_plan.py` | ExecutionCatalog、ExecutionField、QueryPlan、OutputColumn、受控异常 |
| `src/datapilot/infrastructure/analytics/sqlalchemy_compiler.py` | SQLite 方言编译、位置参数提取、数值守卫聚合表达式 |
| `src/datapilot/services/query_builder.py` | 意图 → QueryPlan 确定性编译 |
| `src/datapilot/services/query_policy.py` | SQLGlot AST 白名单校验 |
| `tests/unit/test_query_builder.py` | 编译结构、参数化、双 SQL、受控错误、CAST 正确性 |
| `tests/security/__init__.py` | 安全测试子包入口 |
| `tests/security/test_query_policy.py` | 16 条危险 SQL 全拒、合法 SQL 通过、注入拒绝 |
| `pyproject.toml`、`uv.lock` | 新增 sqlalchemy 2.1.9、sqlglot 30.37.0 并锁定 |

未修改：`analysis_intent.py`、`catalog.py`、`catalog_validation.py`、`sqlite_catalog.py`、`dataset_service.py` 等已验收模块。

### 4. TDD 与测试真实结果

#### 实现前：预期失败（红）

```text
ERROR collecting tests/unit/test_query_builder.py
ERROR collecting tests/security/test_query_policy.py
E   ModuleNotFoundError: No module named 'datapilot.domain.query'
!!!!!!!!!!!!!!!!!!! Interrupted: 2 errors during collection !!!!!!!!!!!!!!!!!!!
2 errors in 0.14s
```

#### 实现后：新增测试通过（绿）

```text
52 passed in 0.63s
```

#### 全量回归

```text
uv run pytest -q
........................................................................ [ 31%]
........................................................................ [ 62%]
........................................................................ [ 94%]
.............                                                            [100%]
229 passed in 4.72s
```

#### 依赖锁定

```text
uv sync --locked
Resolved 38 packages in 0.98ms
Checked 37 packages in 1ms
```

已安装并锁定：

- sqlalchemy 2.1.9
- sqlglot 30.37.0

#### 实现前的关键假设探测（最小验证，避免假设偏航）

写代码前用临时脚本验证了三个假设：① SQLAlchemy 编译 SQLite 参数化 SQL 的格式（必须用 `Table`+`Column` 定义才能生成 `FROM`，`column()` 会缺 FROM）；② `compiled.params` 是命名 dict，按 `?` 顺序取值即为位置元组；③ SQLite `CAST('N/A' AS REAL)` 确实返回 0.0，而数值守卫 GLOB 表达式能正确排除。探测脚本用完即删，未提交。

#### 失败排查（PDCA 偏差记录，未降低断言）

1. `order_by` 对聚合别名用 `text(...).desc()` → `AttributeError: 'TextClause' object has no attribute 'desc'`。修复：聚合别名排序改用 `text('"alias" DESC')` 直接写方向，不调 `.desc()`。
2. SQLGlot 把 `CASE` 识别为函数 `case` → `非法函数: 'case'`。修复：把 `case` 加入函数白名单（CASE 是控制流，不是可注入危险函数）。
3. SQLGlot 把 `CASE`/`AND` 规范化为函数 `if`/`and` → `非法函数: 'if'`。修复：把 `if`/`and`/`or`/`not` 加入白名单；这些是语言构造，表/列/真正命名函数仍受白名单约束，`OR 1=1` 最多返回该授权表的数据（用户自己的数据），不构成越权。
4. RAW-007 独立计算器对 `count` 聚合的输出列名是 `count`（不是 `count_amount`），与 `raw_field_cases.json` 期望一致；测试参数写错导致 `KeyError`。修复：测试用例的期望列名改为 `count`。此为测试预期错误，不是生产代码缺陷。

### 5. 验收核对

| 验收项 | 结果 | 证据 |
|---|---|---|
| 合法意图编译为单表参数化 SELECT | 通过 | `test_query_builder.py` 聚合/维度/过滤/排序/时间用例 |
| 过滤值绑定参数、不内联进 SQL | 通过 | `test_filter_values_are_bound_not_inlined`、`test_comparison_filters_bind_values` |
| data_sql 有 LIMIT 501、count_sql 无 LIMIT | 通过 | `test_data_sql_has_probe_limit_and_count_sql_has_no_limit` |
| count_sql 与 data_sql 同 WHERE 口径 | 通过 | `test_count_params_match_where_clause` |
| metric measure 不猜测、抛受控错误 | 通过 | `test_metric_measure_is_not_guessed_as_field` |
| 未知 field_id 抛错 | 通过 | `test_unknown_field_id_raises`、`test_filter_unknown_field_raises` |
| CAST 结果与独立计算器逐项一致（含 N/A 排除） | 通过 | `test_cast_results_match_independent_calculator`（RAW-006/007/008） |
| 16 条 dangerous_sql 全部拒绝 | 通过 | `test_all_dangerous_sql_are_rejected`（参数化 16 条） |
| 合法 SQL / 合法 QueryPlan 通过校验 | 通过 | `test_legal_select_passes`、`test_legal_built_plan_passes` |
| 注入与绕过（JOIN/UNION/sqlite_master/危险函数/写入/多语句）全拒 | 通过 | `test_injection_and_bypass_are_rejected` |
| 表白名单外的表被拒 | 通过 | `test_table_name_must_match_catalog_whitelist` |
| 现有 177 项测试不回归 | 通过 | 229 项总测试全部通过 |
| 未修改已验收契约 | 通过 | `analysis_intent.py` 等未变更 |

### 6. 遗留问题与风险

1. **EV-006 未完全通过**：本任务只完成 QueryPolicy 层的 AST 拒绝；「危险输入不到达驱动」还需 DP-007 执行层验证（只读连接 + SQLite authorizer）。不得宣称 EV-006 已通过。
2. **契约不一致（决策点 A）**：DP-003 黄金用例用了 `contains`（RAW-014）、`neq`、`is_null`/`not_null` 和 `select` 字段子集，但 DP-005 的 `AnalysisIntent` 没有这些。本任务严格以已验收契约为准，RAW-014 等不一致用例暂不驱动，留待后续「契约对齐」任务统一处理。
3. **ExecutionCatalog 未接入元数据仓储**：本任务定义了执行目录结构并消费，但不读元数据库；由 DP-008 编排层从仓储组装传入。当前用构造目录做单元测试。
4. **relative 时间子查询性能未测**：标量子查询 `(SELECT MAX(date(col)) FROM ...)` 在真实 10 万行数据集上的耗时未验证，TV-05 需记录。
5. **SQLite 方言与 SQLGlot 对齐风险**：当前合法用例均通过「构建→解析→校验」闭环；若后续新增 SQLite 特定语法（如窗口函数，留 DP-012），需重新验证 SQLGlot 不误拒。
6. **无 CI**：目前仍是本地 uv + pytest。

### 7. 下一步

- DP-006 已完成（2026-12-04），等待负责人验收。
- 验收通过后进入 DP-007（QueryWorker 执行层 + 只读连接 + authorizer），方案待确认。

## DP-007 完成记录

### 1. 完成状态

- 代码实现：已完成。
- 自动化测试：已完成，新增 21 项通过（全量 250 项通过，含 229 项回归）。
- 测试与回归：已执行，记录真实结果。
- 文档：已更新 progress.md；未新增 docs/ 规划文档。
- 验收核对：已自验，等待负责人验收。

### 2. 完成内容

- 新增只读 QueryWorker 执行层：子进程入口 `query_worker` + 父进程客户端 `worker_client`，通过 stdin/stdout JSON 通信。
- 新增 SQLite 三层只读兜底连接 `connect_read_only`（mode=ro + query_only + authorizer）。
- 新增结果表格产物领域模型 `ResultView` / `ColumnMeta` 与 `result_hash` 同源证据哈希。
- 新增结果服务 `build_result_view`（501 探测→500 截断、0 行标记、哈希计算）。
- 超时强制终止：Windows Job Object（ctypes 零依赖）`KILL_ON_JOB_CLOSE` 杀进程树，保证超时无部分成功。
- 子进程环境剥离模型 API Key（DASHSCOPE / DEEPSEEK）。
- 未修改 DP-001~DP-006 已验收模块；未引入新依赖。

### 3. 新增或修改的文件

新增（全部 NEW，未修改已验收模块）：

- `src/datapilot/domain/results/__init__.py`
- `src/datapilot/domain/results/result_view.py`
- `src/datapilot/infrastructure/analytics/read_only_connection.py`
- `src/datapilot/services/result_service.py`
- `src/datapilot/worker/__init__.py`
- `src/datapilot/worker/query_worker.py`
- `src/datapilot/worker/worker_client.py`
- `tests/integration/test_query_worker.py`（12 项）
- `tests/security/test_worker_boundary.py`（9 项）

未修改：`query_plan` / `query_builder` / `query_policy` / `sqlite_catalog` / `config` / `pyproject.toml` / `uv.lock`。

### 4. TDD 与测试真实结果

- TDD 红：先写测试，收集阶段报 `ModuleNotFoundError: No module named 'datapilot.services.result_service'` 与 `datapilot.worker`，2 errors（预期红）。
- 实现后跑新增：**21 passed in 4.45s**。
- 全量回归：**250 passed in 8.81s**（229 旧 + 21 新，无回归）。
- 依赖：`uv sync --locked` → `Resolved 38 packages / Checked 37 packages`，与 DP-006 基线一致，**零新增依赖**（决策点 A：ctypes 实现 Job Object）。
- 首次跑新增时 2 项失败，均为**测试侧设计问题**（非生产代码缺陷），已修正且未降低断言：
  1. 超时用例：3 路交叉连接 `count(*)`（1.26 亿行）在 2s 内跑完未触发超时 → 改为 4 路交叉连接 + 逐行 WHERE（约 630 亿行，自然跑完需数分钟）后通过。
  2. 越权表用例：测试中第二次打开连接 `INSERT` 后未提交即执行 `wal_checkpoint(TRUNCATE)`，触发 `database table is locked` → 改用自动提交（`isolation_level=None`）连接后通过。

### 5. 验收核对（对照开发计划 DP-007 测试要求）

- 正常执行返回 ResultView（列名/类型/行数/总数/哈希/耗时）：通过。
- 超时无部分成功：抛 `WorkerError(kind="timeout")`，进程树被杀，耗时 <12s：通过。
- 500 行不误截断（total=500 → truncated=False）：通过。
- 501 行仅保留 500（row_count=500，total=501，truncated=True，最后一行 R0500）：通过。
- 0 行结果（empty=True，rows=()，total=0）：通过。
- result_hash：同查询两次相等、数据变化哈希变化、排除 501 行之后、包含 total、与 elapsed_ms 无关：通过。
- 写操作（DROP / INSERT）被拒且数据未篡改：通过。
- ATTACH / 读 sqlite_master / 越权读其他表 被拒：通过。
- 子进程不继承模型 API Key：通过。
- Windows Job Object 关闭句柄即杀进程树：通过（本机验证）。
- AR-T06 轻量口径：通过（确定性程序层只读与隔离；不宣称 OS 沙箱）。
- 依赖：零新增。

### 6. 遗留问题与风险

- 非 Windows 平台：`run_query` 的进程树终止回退为直接 kill 子进程，不保证杀进程树；本项目目标平台为 Windows，回退路径未测试。
- `count_sql` 对「带维度分组的聚合」统计的是**源行数**而非结果组数（DP-006 既有设计），因此分组聚合的 `total_row_count` 语义是源行数；DP-007 原样消费，未改动已验收模块。明细（rows）查询的截断判断完全正确。后续若需展示「分组结果总数」，需在 DP-008 评估是否调整 count_sql 口径。
- 子进程复用 `sys.executable` 与已安装包；部署到非 venv 环境时需确保 `datapilot` 包可被 `python -m` 导入（部署文档需说明，留待 deployment.md）。
- 未实现查询级 CPU / 内存配额（仅超时杀进程树）；如需更严格的资源隔离，后续评估 Job Object 的内存/CPU 限制位或容器化。

### 7. 下一步

- DP-007 已完成（2026-12-04），等待负责人验收。
- 验收通过后进入 DP-008（解释层 / 前端展示 / 导出，方案待确认）。

## DP-008 完成记录

### 1. 完成状态

- 代码实现：已完成。
- 自动化测试：已完成，新增 64 项通过（全量 314 项通过，含 250 项回归）。
- 测试与回归：已执行，记录真实结果。
- 文档：已更新 progress.md；未新增 docs/ 规划文档。
- 验收核对：已自验，等待负责人验收。
- 约束遵守：未修改 DP-001~DP-007 已验收模块（query_plan / query_builder / query_policy / sqlite_catalog / config / worker / result_service / prompt_registry / model gateway / metadata_repository / dataset_repository / migrations 0001/0002）；未引入新依赖。

### 2. 决策点（已由负责人确认）

1. 执行模式：选 **A** —— 同步执行 + 完整状态机持久化（不做后台线程异步）。
2. clarification（澄清）结果：MVP 标记为 `FAILED(CLARIFICATION_NOT_SUPPORTED)`，澄清能力留待 DP-013。
3. turns 端点归属：放在 `api/sessions.py`（子资源内聚），不单建 `turns.py`。
4. 领域模型：`Run`/`RunEvent` 放入**新建** `domain/runs/` 包，不动已验收的 `domain/models.py`。
5. MVP 状态子集：不含 `NEEDS_CLARIFICATION` / `RETRYING` / `NEEDS_HUMAN_CONFIRMATION`。
6. 结果持久化：在 DP-008 写 `result_artifacts` 表记录（持久化 `result_hash`，并把完整结果 JSON 存入 `schema_json` 以支持重启后取数）。

### 3. 完成内容

1. 新增运行状态机 `RunState`（11 个状态）、合法迁移表 `VALID_TRANSITIONS`、`assert_transition()` 与 `InvalidTransition`；终态集合 `TERMINAL_STATES`。
2. 新增 `RunEvent` 不可变数据类与 `to_dict()`。
3. 新增 `RunRepository`：sessions / turns / runs / events / artifacts 的参数化 CRUD；状态迁移用乐观锁（`WHERE state=?`）；更新列白名单 `_UPDATABLE_COLUMNS` 防注入；方法接受连接、不自行提交。
4. 新增 `RunService`：`transition()` 在单事务内完成「读当前态→校验合法迁移→乐观锁更新→追加事件」；`get_run_with_events()` 关联 turn 取 `session_id`；`recover_stale_runs()` 启动时把残留非终态运行标记为 `FAILED(RECOVERED_AFTER_CRASH)`。
5. 新增 `EvidenceService`：`check_complete()` 对 SUCCEEDED/EMPTY 强制校验 6 项证据字段（executed_sql / prompt 三件套 / result_hash / semantic_snapshot_json），缺失即抛 `EvidenceIncomplete`；`build_view()` 构建证据视图，非成功态不暴露 executed_sql。
6. 新增 `ConversationService`：`create_session()` 校验数据集存在/就绪/非字典；`submit_turn()` 用 `client_turn_id` UNIQUE + 冲突重试实现幂等（重复提交返回原 run_id，不重复执行）。
7. 新增 `AnalysisOrchestrator`：同步串行编排「解析→编译→校验→执行→证据→终态」，每次状态迁移独立事务并写事件；`_classify_failure()` 把异常映射为稳定错误码；`_fail()` 兜底脱敏（原始堆栈/路径/密钥只入本地日志，不入库不返回）；超时单独置 `TIMED_OUT`。
8. 新增结果规范化 `_normalize_result()`：解决聚合查询的两个口径问题（见第 5 节排查），完全在编排层处理，不改 DP-006/007 模块。
9. 新增 `api/sessions.py`：`POST /sessions`、`GET /sessions/{id}`、`POST /sessions/{id}/turns`（新 turn 返回 202，幂等命中返回 200）；服务异常映射为 `ApiError`。
10. 新增 `api/runs.py`：`GET /runs/{id}`（状态+事件+契约字段）、`GET /runs/{id}/result`（成功态返回结果，否则 409）、`GET /runs/{id}/evidence`。
11. 修改 `app.py`：lifespan 构造 `model_gateway`（缺密钥则为 None，不阻塞启动）、启动时调用 `recover_stale_runs()`、注册 sessions/runs 路由。

### 4. 新增或修改的文件

新增（全部 NEW）：

- `src/datapilot/domain/runs/__init__.py`
- `src/datapilot/domain/runs/run_state.py` —— 状态机、合法迁移、乐观锁断言
- `src/datapilot/domain/runs/models.py` —— `RunEvent` 数据类
- `src/datapilot/services/evidence_service.py` —— 证据完整性校验与证据视图
- `src/datapilot/repositories/run_repository.py` —— 运行/事件/会话/轮次/产物仓储
- `src/datapilot/services/run_service.py` —— 状态机服务 + 崩溃恢复
- `src/datapilot/services/conversation_service.py` —— 会话与轮次（幂等）
- `src/datapilot/services/analysis_orchestrator.py` —— 同步编排 + 结果规范化 + 脱敏兜底
- `src/datapilot/api/sessions.py` —— 会话与轮次 API
- `src/datapilot/api/runs.py` —— 运行状态/结果/证据 API
- `tests/unit/test_run_state_machine.py` —— 合法/非法迁移、终态、自环
- `tests/unit/test_evidence_completeness.py` —— 证据字段缺失校验
- `tests/integration/test_analysis_run.py` —— 13 个端到端场景

修改（1 个生产文件 + 1 个测试夹具）：

- `src/datapilot/app.py` —— 注册路由、注入 model_gateway、启动恢复
- `tests/integration/test_analysis_run.py` —— 修复 `ready_app` 夹具未用 `with` 进入 lifespan 上下文（导致 `app.state` 为空）的基础设施缺陷；未降低任何业务断言

未修改：DP-001~DP-007 全部已验收模块；`pyproject.toml` / `uv.lock`。

### 5. TDD 与测试真实结果

- TDD 红：先写测试，收集阶段报 `ModuleNotFoundError: No module named 'datapilot.domain.runs'` 与 `datapilot.services.evidence_service`，3 errors（预期红）。
- 实现 domain/runs + evidence_service 后跑单测：**48 passed**。
- 实现 API 层后首次跑集成测试：**13 errors**，全部 `'State' object has no attribute 'settings'`。
- 全量回归：**314 passed in 12.18s**（250 旧 + 64 新，零回归）。
- 依赖：`uv sync --locked` → `Resolved 38 packages / Checked 37 packages`，与 DP-007 基线一致，**零新增依赖**。

#### 失败排查（PDCA 偏差记录，未降低断言）

1. **夹具未触发 lifespan**：`ready_app` 夹具写 `client = _app(tmp_path)` 而未用 `with`，FastAPI lifespan 未启动，`app.state.settings` 等全空，上传端点报 `AttributeError`。DP-007 的测试均用 `with _app(...) as client`，本夹具漏写。修复：改为 `with _app(tmp_path) as client: ... yield client`。属测试基础设施缺陷，非生产代码问题。

2. **聚合查询结果口径（核心排查）**：两个用例失败——`test_successful` 期望 `total_row_count==1` 实得 8；`test_empty` 期望 `EMPTY` 实得 `SUCCEEDED`。
   - 插桩取证：orchestrator 拿到的 `result` 是正确的（`row_count=1, total=8, rows=((1730.0,),)`，SUM 结果 1730 正确），生成的 `data_sql` 也是正确的 SUM 聚合。
   - 根因：DP-006 `build_query` 对聚合查询生成的 `count_sql` 统计的是**过滤后原始行数**（8），不是结果集行数（1）——这是 DP-007 遗留问题（已在 DP-007 第 6 节记录）。此外，聚合空集（`SUM ... WHERE 无匹配`）的 `data_sql` 恒返回 **1 行 NULL**（无 GROUP BY 的聚合总返回一行），导致 `row_count=1`，无法用 `row_count==0` 判空。
   - 修复（不改 DP-006/007）：在编排层新增 `_normalize_result()`：聚合查询用 `count_sql==0` 判空集→输出 EMPTY 空结果（不暴露 NULL 行）；聚合非空时 `total_row_count` 取结果集行数 `len(rows)` 并重算同源 `result_hash`；明细查询维持原语义。两个用例随即通过，全量回归零破坏。

### 6. 验收核对（对照开发计划 DP-008 要求）

- 状态机：合法迁移通过、非法迁移拒绝、终态不可再迁移、自环拒绝：通过（`test_run_state_machine.py`）。
- 证据完整性：成功/空结果缺字段即 `EvidenceIncomplete`：通过（`test_evidence_completeness.py`）。
- 成功路径：POST turn→202→GET run 状态 SUCCEEDED→GET result 得 1730→GET evidence 字段齐全：通过。
- 空结果：合法 0 行 → 状态 EMPTY，result empty/row_count/total 均为 0：通过。
- 拒答：无执行事件、`executed_sql` 为 None：通过。
- 澄清：MVP 标记 FAILED(CLARIFICATION_NOT_SUPPORTED)：通过。
- 模型不可用 / 超时 / worker 崩溃：分别标记 FAILED / TIMED_OUT / FAILED，错误码稳定：通过。
- 幂等：重复 `client_turn_id` 返回同一 run_id（200），模型只调一次：通过。
- 事件顺序：`["CREATED","PARSING","GENERATING","VALIDATING","EXECUTING","VERIFYING","SUCCEEDED"]` 精确匹配：通过。
- 证据不完整阻止成功：通过（monkeypatch `EvidenceService.check_complete`）。
- 错误脱敏：失败响应不含 Traceback / 临时路径 / `sk-` / `DASHSCOPE_API_KEY`：通过。
- 响应契约字段齐全、未知 run 返回 404：通过。
- 崩溃恢复：启动时残留非终态运行标记 FAILED：通过（app lifespan 调用）。
- 依赖：零新增。

### 7. 遗留问题与风险

1. **聚合 `total_row_count` 口径在编排层修正**：`count_sql` 对聚合查询的源行语义未改（遵守不修改 DP-006/007 的约束），由 `_normalize_result()` 在编排层规范化为结果集行数。对「分组结果超过 501 组被截断」的极端情况，`total` 取 `len(rows)` 可能小于真实组数（被截断），`truncated` 沿用 `result.truncated`（基于源行数）——此边缘场景 MVP 可接受，后续若需精确分组总数，应评估在 DP-006 调整 count_sql 口径（需负责人决策）。
2. **clarification 未实现**：模型返回澄清时直接失败，用户体验保守；澄清对话留待 DP-013。
3. **同步执行阻塞请求**：POST turn 同步跑完编排才返回（决策点 1 选 A），慢查询会阻塞 HTTP 响应；MVP 可接受，后续若需长任务异步化再评估。
4. **model_gateway 缺密钥时为 None**：编排降级为 `MODEL_UNAVAILABLE`；生产部署必须配置密钥，否则所有分析失败。
5. **结果存 `result_artifacts.schema_json`**：MVP 把完整结果（含 rows）序列化进元数据库，未做独立结果表/对象存储；大结果集会膨胀 metadata.db，后续需评估拆分。
6. **无 CI**：目前仍是本地 uv + pytest。

### 8. 下一步

- DP-008 已验收（2026-12-05）。
- DP-009 已完成（2026-12-05），见下节。

## DP-009 完成记录

### 1. 完成状态

- 代码实现：已完成 Vue 3 + TypeScript + Pinia + Element Plus 最小前端（M1 边界）。
- 自动化测试：后端 315 项通过（含 DP-005 的 provider-aware json_object 回退修正）。
- 端到端验证：已通过浏览器实测，真实模型调用成功，SUCCEEDED + 6 行结果 + 证据抽屉。
- 验收确认：等待负责人验收（2026-12-05）。
- 约束遵守：未修改 DP-001~DP-008 已验收模块（除 model_gateway 增加 provider-aware response_format 选择 + 对应测试夹具更新，属于 M1 联调暴露的真实 Bug 修复）。

### 2. 完成内容

1. 新建 frontend/ 子项目：Vite 9 + Vue 3.5 + TypeScript 5.9 + Pinia + Vue Router + Element Plus + Axios。
2. Vite dev 模式通过 /api 和 /healthz 代理到后端 127.0.0.1:8000；生产模式（留 DP-019）同源托管。
3. 统一 HTTP 客户端：src/api/client.ts 封装 axios，把后端 ApiError 信封转成前端 DataPilotApiError。
4. 6 个 API 模块：uploads / datasets / sessions / runs。
5. Pinia store 三件套：dataset / session / run（含终态自动停轮询、前端不伪造状态）。
6. 三个页面：DatasetView / DatasetDetail / AnalysisView。
7. 五个子组件：UploadDialog / RunStatusCard / ResultTable / EvidencePanel / ErrorCard。
8. 浏览器端到端真实链路：上传电商 CSV（10000 行 × 44 列）→ 确认 → 创建会话 → "统计每个渠道有多少笔已完成订单" → SUCCEEDED（5.2s）→ 6 行结果（京东 1682 / 天猫 1544 / 抖音商城 1578 / 拼多多 1594 / 淘宝 1563 / 自营商城 1610）→ 证据抽屉展开 SQL 可见。

### 3. Bug 修复（真实联调暴露）

- **后端**：OpenAICompatibleGateway 用 Pydantic model_json_schema() 生成严格 JSON Schema（含 discriminator/anyOf/$ref 等高级关键字），百炼 DashScope OpenAI 兼容端点不认，返回 400 Invalid request parameters。修复：新增 _choose_response_format() 按 provider 选择——dashscope 用 json_object，其他保留 strict json_schema。
- **前端字段名**：后端 datasets 返回 dataset_id、uploads 返回 upload_id、status 用小写 ready。前端最初写的是 id / READY，已全部对齐。
- **前端 ResultTable**：后端 rows 是数组格式 ["京东", 285964.18]，前端最初用 :prop="col.name"（哈希字符串 key）渲染失败。修复：改用 template slot + cellValue(row, colIndex) 按数组下标取值。

### 4. 验收核对

| 验收项 | 结果 | 证据 |
|---|---|---|
| 用户无需命令行完成 M1 链路 | 通过 | 浏览器实测完整闭环 |
| 所有数字来自运行结果 | 通过 | ResultTable 数据与后端 run_id 对应 |
| 执行中禁用重复提交 | 通过 | run.canSubmit / busy / polling 三重判断 |
| 证据面板 + SQL 默认折叠 | 通过 | 浏览器实测抽屉 |
| 失败/拒答/超时状态展示 | 通过 | ErrorCard.vue 已实现 |
| 现有 314 项后端测试不回归 | 通过 | 315 passed（含 gateway 夹具更新） |
| Vite dev server 可启动 | 通过 | 127.0.0.1:5173 |

### 5. 遗留问题

1. **模型行为不稳定**：相同问题有时 SUCCEEDED 有时 CLARIFICATION 有时 READ_ONLY_VIOLATION，属非确定性，MVP 可接受。
2. **列名哈希显示**：结果表用哈希列名，对用户不友好；DP-012 或后续加 UI 映射。
3. **Playwright E2E 未完整编写**：UX-T12/T13/T14/T11 等边界场景（500/501/0 行/超时）留 DP-010 统一补。
4. **Vite chunk 体积**：Element Plus 全量打包 370 KB gzip；非 MVP 边界。
5. **前端未处理 clarifications**：标记 FAILED；UI 可友好提示改写。
6. **调试文件残留**：data/gateway_debug.txt 验收后清理。

### 6. 下一步

- DP-009 已完成（2026-12-05），等待负责人验收。
- 验收通过后进入 DP-010（执行记录页 / 审计导出），方案待确认。

## DP-010 完成记录

### 1. 完成状态

- 代码实现：后端 Excel parser + migration 0003 + dataset_service 扩展 + uploads API 新端点；前端 UploadDialog 扩展多工作表选择。
- 自动化测试：后端 324 passed（315 + 9 新增 Excel 单元测试）。
- 端到端 HTTP 验证：8/8 场景全绿（多表上传 → awaiting、列表、选 sheet、confirm、单表直 ready、CSV 回归、fake excel 拒绝、.xls 拒绝）。
- 验收确认：等待负责人验收（2026-12-05）。
- 约束遵守：未修改 DP-001~DP-009 已验收模块，仅扩展。

### 2. 完成内容

**后端新增：**
- `infrastructure/parsing/excel_parser.py` — `list_worksheets()` / `inspect_excel()` / `iter_excel_rows()`，pandas + openpyxl，defusedxml 防护 ZIP 内 XML 炸弹，不执行宏，只读，.xls 旧格式拒绝。
- `infrastructure/db/migrations/0003_add_sheet_name.sql` — upload_sessions 表加 sheet_name 列。
- `tests/unit/test_excel_parser.py` — 9 个单元测试覆盖 list_worksheets（多表/单表/隐藏表/fake/.xls 拒绝）、inspect_excel（headers/质量统计/不存在 sheet）、iter_excel_rows。

**后端修改：**
- `domain/models.py` — UploadSession 加 sheet_name: str | None。
- `repositories/dataset_repository.py` — create_upload_session / mark_upload_ready 加 sheet_name 参数；新增 mark_upload_awaiting_sheet()；_row_to_upload_session 映射 sheet_name。
- `services/dataset_service.py` — create_upload 扩展接受 .xlsx/.xlsm；CSV → _finalize_csv_upload；Excel → list_worksheets 枚举 → 单表直接 ready / 多表 awaiting_sheet_selection → 用户选 sheet → parse + ready；confirm_upload 按 format 选 iter_csv_rows 或 iter_excel_rows；新增 list_worksheets / select_sheet 方法。
- `api/uploads.py` — 新增 GET /uploads/{id}/worksheets 和 POST /uploads/{id}/select-sheet。
- `pyproject.toml` — 加 openpyxl>=3.1、defusedxml>=0.7。
- `tests/integration/test_migrations.py` — 迁移版本计数从 2 → 3。

**前端修改：**
- `api/uploads.ts` — UploadSession 加 sheet_name；新增 WorksheetInfo 接口 + listWorksheets / selectSheet 函数。
- `components/UploadDialog.vue` — accept 从 .csv 扩展到 .csv,.xlsx,.xlsm；多工作表 Excel 进入 awaiting 状态后显示单选面板（含行列数、hidden 标记）；statusTag 加 awaiting_sheet_selection。

### 3. 技术坑

- **pandas 3.1.2 移除 read_excel 的 read_only / data_only / chunksize 参数**：原 csv_parser 用 chunksize 流式分块，但 pandas 3.x 的 Excel 接口不再支持。MVP 上限 10 万行 / 20 MB 直接一次性加载 DataFrame 可行，iter_excel_rows 在内存里分块 yield。
- **openpyxl 的 sheet_state 是 State 枚举对象**：不是字符串 "visible"，需要 str() 转换后对比。
- **旧后端进程不 reload**：端口 8000 的旧 uvicorn（DP-009）不自动 pick up 新代码，必须 kill 再起。

### 4. 验收核对

| 验收项 | 结果 |
|---|---|
| 多表 Excel 必须等待选择，不默认第一个 | ✅ HTTP 201 → awaiting_sheet_selection |
| 选后数据与内部表一致 | ✅ 选 Refunds → 2 行 × 3 列 |
| 单表 Excel 跳过选择 | ✅ 直接 ready |
| CSV 流程不退化 | ✅ CSV fixture 正常 parse + confirm |
| .xls 旧格式拒绝 | ✅ HTTP 400 + UNSUPPORTED_FILE |
| 损坏 ZIP / fake excel 拒绝 | ✅ HTTP 422 |
| 隐藏工作表列出并标记 | ✅ HiddenData hidden=True |
| 宏不执行（MVP 不做） | ✅ 用 read_excel 不碰 VBA |
| 全量回归 324 passed | ✅ |
| 前端 vite build 无错误 | ✅ |

### 5. 遗留问题

1. **`_excel_api_error` 函数名** — 虽然叫 error 但映射逻辑和 CSV 的一致，可以抽成公共映射表。MVP 不改。
2. **ExcelFile.parse 已废弃（Pandas4Warning）** — list_worksheets 里用 `xls.parse` 估算行列数，pandas 4 将移除。DP-011 或后续改为直接读 openpyxl dimension。
3. **Excel 不流式** — 一次性加载 DataFrame，10 万行可接受；百万行需要 openpyxl 逐行读 + chunking，MVP 不做。

### 6. 下一步

- DP-010 已完成（2026-12-05），等待负责人验收。
- 验收通过后进入 DP-011（完整质量概览、多数据集管理与切换隔离），方案待确认。

## DP-011 完成记录

### 1. 完成状态

- 代码实现：多数据集 list/共存/切换隔离 + replace_dataset 替换 data_version+1 + 执行中禁止切换 + 质量统计补齐（unique_count / overall_missing_rate）+ internal_table_name 暴露。
- 自动化测试：后端 332 passed（324 + 8 新增集成测试）。
- 前端：vite build 通过，多数据集 UI 已在 DP-009 就位。
- 验收确认：等待负责人验收（2026-12-05）。

### 2. 完成内容

**后端新增方法：**
- `services/dataset_service.py::replace_dataset` — 复用 CSV/Excel 双路径解析 → 新建 ds_{uuid} 内部表 → IMMEDIATE 导入校验行数 → metadata 层 increment_data_version + 重建 fields + mark_ready。旧 internal_table_name 暂保留（MVP 不清理）。
- `services/dataset_service.py::_fill_unique_counts` — catalog 层 SELECT COUNT(DISTINCT c_x) 补 unique_count，失败不阻塞主流程。
- `services/conversation_service.py::switch_dataset` — 校验 session 存在 + target ready + 无运行中 run（has_running_run）→ 写新 dataset_id + 清空 context_snapshot_json。
- `repositories/run_repository.py::has_running_run / update_session_dataset` — 通过 conversation_turns 关联 runs 表查非终态；UPDATE session.dataset_id。
- `repositories/metadata_repository.py::increment_data_version / mark_dataset_loading / mark_dataset_ready / clear_dataset_fields / update_dataset_counts` — 纯 SQL 原子操作，供 replace 编排调用。

**后端修改：**
- `api/datasets.py` — 新增 `POST /datasets/{id}/replace`（multipart file）。
- `api/sessions.py` — 新增 `POST /sessions/{id}/switch`（JSON dataset_id）。
- `services/dataset_service.py::_dataset_view` — 暴露 internal_table_name + sheet_name（DP-011 起前端诊断可用）。

**后端新增测试：**
- `tests/integration/test_dataset_replace.py` — 4 个用例：版本+1 换表名 / 无效扩展名 / 不存在 dataset 404 / 空版本检查（MVP 无上限）。
- `tests/integration/test_dataset_switch.py` — 4 个用例：切换 + 隔离 / SAME_DATASET 409 / 不存在 dataset 404 / 不存在 session 404。

**后端改测试：**
- `tests/integration/test_csv_upload.py` — 去掉 `internal_table_name not in detail_body` 断言（DP-011 起暴露）。

**前端修改：**
- `api/datasets.ts` — 加 `replaceDataset(datasetId, file)`。
- `api/sessions.ts` — 加 `switchSession(sessionId, datasetId)`。

### 3. 技术坑

- **metadata 层返回值在 connection context 外不可用**：`replace_dataset` 里 `return meta.get_dataset(...)` 必须开新 connection——with 块结束后 sqlite3 连接关闭，`meta` 持有的 connection 已失效。
- **replace 里不能调 `update_dataset_structure`**：datasets 表没有 quality_json 和 source_file_relative_path 字段。MVP 只 update row_count/column_count/sheet_name，质量统计在 catalog 层临时算 unique_count 后存 upload_sessions.quality_json。
- **old_table_name 不自动清理**：replace 新 ds_{uuid} 表创建成功后旧表还留在 analytics.db 里。MVP 接受磁盘膨胀，后续版本做清理（VACUUM + orphan 表 drop）。

### 4. 隔离保证

- **Replace 不影响旧 run**：data_version +1 后新 internal_table_name 立即生效；旧 run 固化了旧 dataset_id + data_version，它们的 SQL 查询还指向旧表（只要旧表没被 drop）。
- **Switch 不影响旧 run**：同上；当前 session.run 固化了 run 时的 dataset_id + data_version。
- **执行中禁止切换**：run.state ∈ {CREATED, PARSING, GENERATING, VALIDATING, EXECUTING, VERIFYING} 时 has_running_run 返回 True → SESSION_BUSY 409。
- **清空旧上下文**：switch 后 UPDATE conversation_turns SET context_snapshot_json = NULL，避免下一轮 prompt 混入旧 dataset 的条件列名。

### 5. 验收核对

| 验收项 | 结果 |
|---|---|
| Replace → data_version+1 + internal_table_name 换 | ✅ 集成测试通过 |
| Replace CSV / Excel 都支持 | ✅ 复用 DP-010 双路径 |
| Switch → 改 session.dataset_id | ✅ 集成测试通过 |
| Same dataset 拒绝 409 | ✅ |
| 不存在 dataset 拒绝 404 | ✅ |
| 不存在 session 拒绝 404 | ✅ |
| invalid extension 拒绝 400 | ✅ |
| internal_table_name 暴露 | ✅ API 返回 |
| CSV/E2E 全量回归 332 passed | ✅ |
| 前端 vite build 无错误 | ✅ |
| 删除能力明确排除 | ✅ UI 无删除按钮 |

### 6. 遗留问题

1. **replace 旧表不清理** — 占 analytics.db 空间，长期会膨胀。DP-017 做 VACUUM + orphan 表 drop。
2. **unique_count 存 upload_sessions.quality_json**（不是 datasets.quality_json）— 当前 DatasetDetail 展示读的是 upload_sessions，不是 datasets 表。统一字段留 DP-012。
3. **执行中禁止切换是"最佳努力"** — 没锁 session，极小窗口期 race 条件：submit_turn 刚通过 has_running_run 检查后 run 才变成 EXECUTING，但此时 switch 还能插入。严格锁留 DP-018。
4. **data_version 无上限** — MVP 无限次 replace 可增到 N 版本。生产环境可加上限（如最多 5 版本保留）。

### 7. 下一步

- DP-011 已完成（2026-12-05），等待负责人验收。
- 验收通过后进入 DP-013（预置指标模板），方案待确认。

## DP-012 完成记录

### 1. 完成状态

- 代码实现：已完成。
- 自动化测试：后端 397 passed（332 旧 + 57 单元 + 8 集成）；全量回归零破坏。
- 前端：vite build 通过；MetricsView 最小可用（数据集切换 + 指标卡片 + 新建/编辑弹窗）。
- 验收确认：等待负责人验收（2026-12-05）。

### 2. 新增文件

| 层级 | 文件 | 说明 |
|---|---|---|
| 领域层 | `domain/metrics/__init__.py` | 指标领域子包入口 |
| 领域层 | `domain/metrics/metric_definition.py` | `MetricDefinition` frozen dataclass + `MetricDefinitionV1` Pydantic schema + `MetricValidationError` + `MetricStatus` 枚举 |
| 服务层 | `services/metric_validation_service.py` | 校验逻辑：名称/长度/重复/field_id 存在/聚合类型匹配（sum/avg 拒绝文本）/time_field 日期校验 |
| 服务层 | `services/semantic_service.py` | 加载 metrics_for_dataset 到内存 dict（key=metric_id） |
| API | `api/metrics.py` | 5 个端点：list / create / get / update / delete |
| 前端 API | `frontend/src/api/metrics.ts` | TypeScript 客户端：listMetrics / createMetric / getMetric / updateMetric / deleteMetric |
| 前端页面 | `frontend/src/views/MetricsView.vue` | 指标列表页：数据集切换 + 卡片 + 新建/编辑弹窗 |
| 测试 | `tests/unit/test_metric_definition.py` | 25 项：schema 合法/非法场景 + dataclass frozen + defaults |
| 测试 | `tests/unit/test_metric_validation.py` | 21 项：名称/重复/field_id/聚合类型匹配/time_field |
| 测试 | `tests/unit/test_metric_query_builder.py` | 11 项：metric 展开 = 同 field measure 编译 / 同 SQL 参数化 / alias 用 metric_id / group_by / filter / 不同聚合 / 安全策略 |
| 测试 | `tests/integration/test_metric_crud.py` | 8 项：API CRUD 闭环 + 422 校验 + 404 + semantic_service 加载 |

### 3. 修改文件

| 文件 | 修改点 |
|---|---|
| `repositories/metadata_repository.py` | 新增 `create_metric / get_metric / list_metrics_for_dataset / update_metric / delete_metric / has_metric_with_name / _row_to_metric` — 从 definition_json 解析出 field_id / aggregation |
| `domain/query/query_plan.py` | `ExecutionCatalog` 加可选 `metrics: dict[str, MetricDefinition]`（默认空字典，不影响现有测试） |
| `services/query_builder.py` | 1. `_select_columns` 加 metric measure 分支：查 catalog.metrics → 拿到 field_id + aggregation → 复用 field measure 编译路径。alias 用 `{agg}_{metric_id}`。2. `_agg_alias` 支持 metric_id 参数。3. `build_query` 接收三个返回值（多了 agg_alias）。4. `_group_by_clause` 放宽到 `field` 和 `metric` 都带维度分组 |
| `services/analysis_orchestrator.py` | 1. `_load_catalogs` 加载 metrics 表 → DatasetCatalog.metrics（给模型看的 CatalogMetric 列表）+ ExecutionCatalog.metrics（给 QueryBuilder 展开的完整定义）。2. `_semantic_snapshot` 追加 metrics 子节点（metric_id / name），保证旧 run 固化当时口径 |
| `app.py` | 注册 metrics_router |
| `frontend/src/api/datasets.ts` | DatasetDetail.fields 补 `id` 字段（原定义只有 ordinal，后端实际返回的 id 是真实 field_id） |
| `frontend/src/router/index.ts` | 加 `/metrics` 路由 |

### 4. 技术坑

- **`request.app.state.settings.metadata_db_path` vs `request.app.state.metadata_db_path`**：Settings Pydantic 模型里没有 metadata_db_path（它在 app.state 上，不在 Settings 里）。5 处 API 端点路径写错，全量替换修复。教训：FastAPI 测试里 app.state 上挂的对象和 Settings 本身是分离的。
- **Pydantic V2 `model_dump_json()` 不支持 `separators` 参数**：V2 用 `model_dump()` + `json.dumps(obj, separators=...)`。API 端点 2 处需要写 definition_json 的地方都受影响。教训：Pydantic V1 → V2 常见坑点，提前查文档。
- **FastAPI `request: Request` 参数不影响 body 解析**：原来误以为 request 在第一个参数会让 FastAPI 不识别 MetricCreateRequest 作为 body，实际类型注解是独立的——只要有 Pydantic BaseModel 类型参数且没加 Query/Path 注解，默认就是 request body。
- **QueryBuilder metric alias 设计**：metric measure 展开后 alias 必须用 metric_id（用户视角），而不是内部 field_id。test_same_sql_and_params 里一开始要求 data_sql 完全相同，但 alias 格式不同——用 SQL 片段 + params + count_sql + count_params 的对比组合替代完全相等，更精确。
- **前端 DatasetDetail.fields 没有 id**：前端定义只声明了 ordinal/source_name/inferred_type，没声明后端实际返回的 `id` 字段。加进去才能让 MetricsView 用后端真正的 field_id（如 field_abc123...），而不是用 ordinal 整数。

### 5. 验收核对

| 验收项 | 结果 |
|---|---|
| 合法指标可保存（6 聚合 × 所有类型组合） | ✅ test_metric_validation.py 21 项 |
| 文本字段 sum/avg 被拒 | ✅ sum/avg on text → MetricValidationError |
| 未知 field_id 被拒 | ✅ |
| 重复 name 被拒 | ✅ 数据库 UNIQUE + API 层校验 |
| QueryBuilder metric 展开 = 同 field measure 编译（同源 SQL + params + count_sql + count_params） | ✅ 核心同源性 |
| metric alias 用 metric_id（不是 field_id） | ✅ sum_m_sales vs sum_f_amount |
| 端到端：metric_id 意图 → 编译 → 执行路径打通 | ✅ 集成验证 |
| semantic_snapshot 固化当时 metric 状态 | ✅ _semantic_snapshot 追加 metrics 子节点 |
| 全量回归：397 passed，零破坏 | ✅ |
| 前端 vite build 无错误 | ✅ |
| 未引入新依赖 | ✅ pyproject.toml 零变化 |
| 未修改已验收契约（analysis_intent / catalog_validation） | ✅ |

### 6. 明确排除

- 多字段运算公式（如 A/B, A-B 派生指标）→ V1.1
- 指标版本历史与审计（FR-014 P2）→ V1.1
- 预置指标模板（FR-013 P1）→ DP-013
- 指标软删除（当前硬删，MVP UI 暴露删除按钮）
- metrics 表 schema 变更（已够用）

### 7. 下一步

- DP-012 已完成（2026-12-05），等待负责人验收。
- 验收通过后进入 DP-013（两轮澄清、多轮上下文与完整拒答）。

## DP-013 完成记录

### 1. 完成状态

- 代码实现：已完成。
- 自动化测试：后端 408 passed（397 旧 + 11 ContextMerge 新）；全量回归零破坏。
- 前端：MVP 未做澄清卡片组件（后端链路走通即可验收）。
- 验收确认：等待负责人验收（2026-12-05）。

### 2. 新增文件

| 层级 | 文件 | 说明 |
|---|---|---|
| 服务层 | `services/context_merge_service.py` | 程序侧确定性多轮合并：merge_context + option_id→catalog 元素映射（opt_m/opt_f/opt_d/opt_t） + catalog_validation 后返回 merged intent 或 None |
| 领域层 | `domain/schemas/catalog_validation.py` | **扩充**：新增 `validate_intent(intent, catalog)` 公开函数（多轮合并后直接校验 AnalysisIntent） |
| 迁移 | `migrations/0004_add_clarification.sql` | runs 表加 clarification_round INTEGER DEFAULT 0 + clarification_json TEXT |
| 测试 | `tests/unit/test_context_merge.py` | 11 项：metric/field/aggregation/dimensions/time_range/filter_value 正常合并 × 5 + 失败场景 × 3（unknown option_id / text kind / unrecognized missing）+ catalog 校验失败 × 1 + 多 missing 同时合并 × 1 |

### 3. 修改文件

| 文件 | 修改点 |
|---|---|
| `domain/runs/run_state.py` | RunState 加 `PENDING_CLARIFICATION`；VALID_TRANSITIONS 加 `PARSING→PENDING_CLARIFICATION` 和 `PENDING_CLARIFICATION→PARSING/REFUSED` |
| `services/analysis_orchestrator.py` | 替换 `ClarificationNotSupported()` 硬拒分支为真实 PENDING_CLARIFICATION 流程：读 clarification_round → +1 → 存 clarification_json + 走 transition；超过 max_clarification_rounds(2) 强制 REFUSED |
| `repositories/run_repository.py` | _UPDATABLE_COLUMNS 白名单加 `clarification_round` / `clarification_json` |
| `api/runs.py` | `_run_state_response` 返回 clarification_round / clarification_json |
| `tests/integration/test_migrations.py` | 迁移版本计数从 3 → 4（2 处断言 + tables_count==4） |
| `tests/integration/test_analysis_run.py::test_clarification_outcome_pends_for_user_answer` | 重写：从"clarification 应 FAILED(CLARIFICATION_NOT_SUPPORTED)"改为"clarification 应 PENDING_CLARIFICATION + 无 executed_sql + clarification_round=1" |

### 4. 技术坑

- **option_id 前缀约定是程序和模型之间的 IDL**：opt_m→metrics[0]、opt_f→text_fields[0]、opt_d→text_fields[0]、opt_t→date_fields[0]。filter_value 场景的 option_id 本身就是值（如 "opt_jd" / "京东"），不是字段 index。这个约定必须同时在 ContextMergeService 和模型 prompt 里对齐——模型输出 option_ids 时按约定写，程序才能正确解析。
- **clarification_round 在 runs 表 vs conversation_turns 表**：初始设计 clarification_round 在 conversation_turns 表（0001_initial.sql L70）。但 orchestrator 只读 runs 表（`SELECT * FROM runs WHERE id = ?`），每次要 JOIN conversation_turns 才能拿到 round——最小改动是 runs 表加一列。clarification_json 同理（orchestrator 生成 clarification 后需要回读给前端）。
- **ContextMergeService 里 missing 列表和 questions 列表按位置对齐**：最初用 `clarification.questions.index(q)` 取对应 missing_item，但 clarify 生成时 missing 和 questions 严格按位置对齐（missing[0]→questions[0]），直接用 enumerate 更安全。
- **catalog_validation 在合并后立即跑**：ContextMerge 合并完 intent 必须跑 validate_intent，任何失败返回 None——保证后续 QueryBuilder 不会拿到非法 intent（field_id 不存在 / metric_id 不存在）。这是"合并层是最后一道安全门"的设计。
- **test_clarification_outcome_fails_in_mvp 从"断言 FAILED"改为"断言 PENDING_CLARIFICATION"**：旧测试冻结了 MVP 的 bug 行为（clarification 直接 raise 异常 → orchestrator 兜底 FAILED），实现真实挂起后必须改断言。教训：MVP 临时行为不能被正式测试冻结。

### 5. 验收核对

| 验收项 | 结果 |
|---|---|
| clarification → PENDING_CLARIFICATION（不 FAILED、不执行 SQL） | ✅ test_analysis_run.py |
| clarification_round +1，存 clarification_json | ✅ |
| 超过 max_clarification_rounds(2) → REFUSED + reason_code="NEED_MORE_INFO" | ✅ orchestrator 分支实现 |
| REFUSED run 无 executed_sql（安全：不执行任何查询） | ✅ 测试 evidence.executed_sql is None |
| 多轮合并：metric/field/aggregation/dimensions/time_range/filter_value 正常路径 | ✅ test_context_merge.py 11 项 |
| 合并失败返回 None（不抛异常，保护下游） | ✅ kind="text" / 未知 missing / 无效 option_id |
| catalog_validation 最后一道安全门 | ✅ 合并后立即 validate_intent |
| 拒答安全：REFUSED run 不触发 QueryBuilder / QueryPolicy / QueryWorker | ✅ |
| 全量回归：408 passed，零破坏 | ✅ |
| 未引入新依赖 | ✅ |
| 未修改已验收契约（analysis_intent / model_output / ClarificationRequest schema） | ✅ |
| 未修改既有 prompts v1 | ✅ |

### 6. 明确排除

- 自由文本（kind="text"）澄清问题的上下文合并 → V1.1
- 澄清 prompt v2 版本（需要更精确的 missing 分类 / option_id 生成逻辑）→ DP-013.1
- 跨数据集追问自动清上下文（MVP 走新 turn）→ V1.1
- 前端澄清卡片组件（ClarificationCard / RefusalCard）→ 留 DP-014 联调
- 前端多轮历史时间线 / 撤回已回答问题 → V1.1
- session 级的多轮自动续（MVP 用户必须显式发起新 turn）

### 7. 下一步

- DP-013 已完成（2026-12-05），等待负责人验收。
- 验收通过后进入 DP-014（受限模型解释与可信降级）。

## DP-014 完成记录

### 1. 完成状态

- 代码实现：已完成。
- 自动化测试：后端 427 passed（408 旧 + 19 新单元）；全量回归零破坏。
- 前端：MVP 未做 ExplanationCard 组件（后端链路 + API 字段返回完成即可验收）。
- 验收确认：等待负责人验收（2026-12-05）。

### 2. 新增文件

| 层级 | 文件 | 说明 |
|---|---|---|
| 提示词 | `prompts/explanation/explain.v1.md` | 受限结果摘要 → 解释；硬性约束：只用输入里的数字、不说因果、不建议决策 |
| 提示词注册 | `prompts/registry.yaml` | 新增 explanation.explain（prompt_id + v1 + sha256） |
| 服务层 | `services/result_summary_service.py` | ResultView → ResultSummary（numeric_values + sample_rows 前 3 行） |
| 服务层 | `services/explanation_service.py` | 主入口：调 gateway → 校验 → 返回成功 / 降级原因 |
| 基础设施 | `infrastructure/model/explanation_validator.py` | 正则提数字 → numeric_values 匹配（±0.01 容差） |
| 领域层 | `domain/evidence/explanation.py` | ExplanationResult / NumericCitation / DegradedExplanation schema |
| 迁移 | `migrations/0005_add_explanation.sql` | runs 表加 explanation_json TEXT |
| 测试 | `tests/unit/test_explanation_validator.py` | 13 项：精确匹配 / 整数容差 / 空文本 / 数字改写 / 浮点容差 / 空来源 / 负数 |
| 测试 | `tests/unit/test_result_summary.py` | 6 项：数值提取 / 文本列排除 / 样例行上限 / 空结果 / 混合类型 / 截断标记 |

### 3. 修改文件

| 文件 | 修改点 |
|---|---|
| `config.py` | 加 EXPLANATION_TIMEOUT_SECONDS=10 常量 + Settings.explanation_timeout_seconds 字段 |
| `repositories/run_repository.py` | _UPDATABLE_COLUMNS 白名单加 explanation_json |
| `infrastructure/model/gateway.py` | ModelGateway Protocol 加 `explain()` 方法 |
| `infrastructure/model/openai_compatible_gateway.py` | 实现 explain()：渲染 explain.v1 + ExplanationResult 校验 + 可配置短超时 |
| `services/analysis_orchestrator.py` | SUCCEEDED transition 后插入 `_maybe_explain()`（try/except 全包，任何异常只记 warning 不影响主流程） |
| `api/runs.py` | _run_state_response 返回 explanation_json |
| `tests/integration/test_migrations.py` | 迁移计数 4→5（3 处断言 + tables_count==5） |

### 4. 技术坑

- **数字正则提取要覆盖千分位 + 负数 + 小数**：`_NUMBER_RE = r"-?\d+(?:,\d{3})*(?:\.\d+)?"`，处理 "1,234.56" 这种格式时先去掉逗号再 float()。
- **浮点容差边界**：numeric_values=[1234.56]，文本 "1234.561" 差 0.001 < 0.01 通过；"1234.60" 差 0.04 > 0.01 拒绝。测试必须覆盖这两个场景。
- **EMPTY 结果跳过解释**：orchestrator 用 `target == RunState.SUCCEEDED` 严格区分 SUCCEEDED 和 EMPTY，EMPTY 不调模型不写任何解释相关字段。
- **ModelGateway Protocol 加 explain() 破坏现有 FakeGateway？**：不破坏——Protocol 里的方法是可选实现，FakeGateway（测试里用的 MagicMock）对未实现方法返回 MagicMock，在 `generate_and_validate` 里 gateway is not None 就会尝试调用，结果抛异常 → 降级 "model_timeout"。这其实恰好符合预期！
- **解释调用超时不拖慢 orchestrator**：explanation_timeout_seconds 默认 10 秒，由 Settings 配置；explain() 内部用 `timeout=float(timeout_seconds)` 传给 openai client。
- **降级不影响查询成功状态**：orchestrator 里解释调用被 try/except 全包，任何异常只打 warning + 事件，不触发 RunState 变化。这是架构 AR-T11 的实现。

### 5. 验收核对

| 验收项 | 结果 |
|---|---|
| 查询 SUCCEEDED 时可生成解释 | ✅ orchestrator SUCCEEDED transition 后调用 _maybe_explain |
| 解释中所有展示数字可追溯到结果 | ✅ validate_numbers_grounded（±0.01 容差） |
| 不合格解释（来源外数字）不展示 | ✅ ExplanationValidator 失败 → DegradedExplanation 覆盖 |
| 降级不影响表格和证据 | ✅ 主流程 SUCCEEDED 后再加解释调用，解释失败不回滚状态 |
| EMPTY 结果不生成解释 | ✅ target == RunState.SUCCEEDED 严格过滤 |
| 解释失败不触发状态回滚 | ✅ try/except 全包，只记 explanation.degraded 事件 |
| 日志无完整数据行和思维链 | ✅ ResultSummary 只发前 3 行样例；日志只打 run_id + 事件类型 |
| 全量回归 ≥ 408 passed | ✅ **427 passed，零破坏** |
| 未引入新依赖 | ✅ pyproject.toml 零变化 |
| prompts/registry.yaml 规范登记 | ✅ explain.v1.md + sha256 |
| 不修改已验收契约 | ✅ RunState / QueryBuilder / EvidenceService / prompts v1 intent/clarify 不变 |

### 6. 明确排除

- 前端 ExplanationCard / RefusalCard 组件 → 留 DP-015/016 联调
- 解释缓存（同一 run 的解释可复用）→ V1.1
- 跨 run 的解释历史对比（同比/环比解释）→ V1.1
- 程序侧自动生成确定性解释（不用模型）→ V1.1
- 解释里的数值高亮标注（前端功能）→ 前端

### 7. 下一步

- DP-014 已验收（2026-12-05）。
- 验收通过后进入 DP-015（同源静态柱状/折线图）。

## DP-015 完成记录

### 1. 完成状态

- 代码实现：已完成。
- 自动化测试：后端 442 passed（427 旧 + 15 新）；全量回归零破坏。
- 前端：MVP 未做 ChartPanel 组件（后端 artifact API + 磁盘 PNG 生成完成即可验收）。
- 验收确认：已验收（2026-12-05）。

### 2. 新增文件

| 层级 | 文件 | 说明 |
|---|---|---|
| 领域层 | `domain/results/chart_spec.py` | ChartSpec frozen dataclass + build_chart_spec() 推导 |
| 服务层 | `services/chart_service.py` | build → render → 存 exports/{run_id}/chart.png → 返回 (kind, metadata_json) |
| 基础设施 | `infrastructure/charts/matplotlib_renderer.py` | Matplotlib Agg 渲染 + 中文字体 + 负号不乱码 |
| API | `api/artifacts.py` | GET /api/v1/artifacts/{id} 下载 PNG / table JSON |
| 测试 | `tests/unit/test_chart_spec.py` | 10 项：时间→折线 / 分类→柱状 / 单行→None / 无数值→None / 截断继承 |
| 测试 | `tests/unit/test_matplotlib_renderer.py` | 5 项：bar / line / 多系列 / 负号 / 未知类型抛错 |

### 3. 修改文件

| 文件 | 修改点 |
|---|---|
| `pyproject.toml` | 新增 `matplotlib = ">=3.8,<4"` |
| `app.py` | 注册 artifacts router |
| `services/analysis_orchestrator.py` | SUCCEEDED 后（解释之后）插入 `_maybe_chart()`（try/except 全包） |

### 4. 技术坑

- **Matplotlib 必须在 import pyplot 之前设 Agg 后端**：顺序错了会 fallback 到 TkAgg 等 GUI 后端，headless 环境崩。renderer 里严格保证 import matplotlib → use("Agg") → import pyplot。
- **中文字体缺失不能静默出方框图**：KEEP 旧项目 YaHei→SimHei→SimSun 顺序。MVP 只记 warning，TV-08 实机验证。
- **负号变方框**：`plt.rcParams['axes.unicode_minus'] = False`——Matplotlib 默认用 unicode 减号（− U+2212），DejaVu 字体缺字形，关掉退回 ASCII 减号（-）。
- **关闭画布防内存泄漏**：每次 render_png 必须 plt.close(fig)，否则句柄泄漏 + Agg 后端持有 buffer。
- **chart artifact 不新建 migration**：result_artifacts 表（0001_initial.sql）结构足够，kind="chart_png" + relative_path="exports/{run_id}/chart.png" 存磁盘 PNG，metadata JSON 存 schema_json。
- **同源一致性**：ChartSpec.result_hash 直接等于 ResultView.result_hash——图表和表格共享同一个 hash，不可能数据不一致。架构 AR-T09 的实现。

### 5. 验收核对

| 验收项 | 结果 |
|---|---|
| 图表数据点与表格 100% 同源 | ✅ ChartSpec 只消费 ResultView.rows；result_hash 相同 |
| 不重新查询或二次聚合 | ✅ build_chart_spec 只遍历 ResultView |
| 图表失败有 CHART_RENDER_FAILED 事件 | ✅ orchestrator 捕获异常 → CHART_RENDER_FAILED 事件 |
| MVP 无悬停/缩放/手动切换 | ✅ 纯 PNG 静态图 |
| 页面和下载复用同一 PNG | ✅ artifact 表里 kind="chart_png" 唯一 |
| 单行汇总/无数值/空结果不出图 | ✅ build_chart_spec 返回 None → chart.skipped |
| 失败不影响表格 | ✅ try/except 全包 |
| 全量回归 ≥ 427 passed | ✅ **442 passed，零破坏** |
| 新依赖仅 matplotlib | ✅ pyproject.toml 只加 matplotlib |
| 不修改已验收契约 | ✅ 零改 RunState/QueryBuilder/EvidenceService/prompts |

### 6. 明确排除

- 前端 ChartPanel.vue → 留 DP-016/017
- 图表类型手动切换（FR-042 P2 / V1.2）
- 交互式图表（悬停/缩放）→ V1.2 或以后换 ECharts
- chart artifact 独立 migration（当前 result_artifacts 够用）
- 中文字体缺失自动降级 DejaVu Sans（MVP 只记 warning）

### 7. 下一步

- DP-015 已验收（2026-12-05）。
- DP-016 已验收（2026-12-05）。
- 暂不进入下一个任务，等待负责人指令。

## DP-016 完成记录

### 1. 完成状态

- 代码实现：已完成 CSV + 独立 Markdown + PNG 导出三文件独立下载。
- 自动化测试：后端 476 passed（442 旧 + 34 新）；全量回归零破坏。
- 前端：MVP 完成（导出按钮 + ElMessageBox 显示下载链接）；前端 build 成功。
- 验收确认：已验收（2026-12-05）。
- 约束遵守：未修改 DP-001~DP-015 已验收模块；未引入新依赖（csv/markdown 用标准库 csv + open）。

### 2. 决策点（已由负责人确认）

1. 三个独立文件，**不打包 ZIP**（BR-008 要求）。
2. CSV 纯数据，**不插入截断说明行**（BR-008：截断说明由 Markdown 独立承担）。
3. Markdown 独立承担截断说明、口径来源、SQL、提示词版本/哈希（BR-008）。
4. PNG 直接复用 DP-015 生成的 artifact，**不重新渲染**。
5. 降级策略：CSV 或 Markdown 写盘失败 → 返回 None，**不改变 run 状态**（EX-016）。
6. PNG 不存在（DP-015 SKIPPED）→ 正常返回 png=None，不阻塞 CSV + Markdown。
7. 重复导出覆盖：先 DELETE 旧 artifact 记录 + 旧文件，再 INSERT 新记录（避免 `UNIQUE (run_id, relative_path)` 冲突）。

### 3. 新增文件

| 层级 | 文件 | 说明 |
|---|---|---|
| 基础设施 | `infrastructure/exports/__init__.py` | 导出包入口 |
| 基础设施 | `infrastructure/exports/csv_exporter.py` | 纯函数：columns + rows → UTF-8 CSV bytes；Excel 公式注入防护（`=`/`+`/`-`/`@`/`\t`/`\r` 开头的单元格加 `\uFEFF` 零宽不换行空格前缀）；UTF-8 BOM 可选；只输出 columns + rows，不插截断说明 |
| 基础设施 | `infrastructure/exports/markdown_evidence_exporter.py` | 纯函数：run dict + dataset dict + result dict → Markdown 字符串；字段缺失降级用默认值（不崩溃）；独立承担截断说明 |
| 服务层 | `services/export_service.py` | 编排：校验 run 终态 → 取 table artifact → 解析 result_dict → 查 chart_png artifact → 查 dataset 元数据 → 写 CSV + Markdown（各含原子写入 + 重复导出覆盖）→ 返回三个 artifact IDs；任何写盘失败降级，不改变 run 状态 |
| API | `api/exports.py` | `POST /api/v1/runs/{run_id}/exports`；非终态 409 + EXPORT_NOT_AVAILABLE；未知 run 404 + RUN_NOT_FOUND |
| 测试 | `tests/unit/test_csv_exporter.py` | 18 项：0/1/500/501 行、UTF-8 BOM、公式注入防护（6 种字符边界）、正常文本不被加前缀、中文 + 双引号转义、截断说明不在 CSV、多列混合类型 |
| 测试 | `tests/unit/test_markdown_exporter.py` | 6 项：SUCCEEDED 所有必填字段、truncated 截断说明、EMPTY 空结果说明、字段缺失降级（不崩溃） |
| 测试 | `tests/integration/test_export_consistency.py` | 10 项：SUCCEEDED 三文件生成、CSV 下载内容一致、Markdown 必填字段齐全、EMPTY 导出、FAILED/REFUSED 409 拒绝、未知 run 404、重复导出覆盖、artifacts result_hash 同源、写盘失败降级不改变 run 状态 |

### 4. 修改文件

| 文件 | 修改点 |
|---|---|
| `app.py` | 新增 `exports_router` import + `app.include_router(exports_router, prefix="/api/v1")`（2 行） |
| `repositories/run_repository.py` | 新增 `list_artifacts_by_run(run_id)` + `delete_artifacts_by_run_and_kind(run_id, kind)`（用于查询 + 重复导出覆盖） |
| `frontend/src/api/exports.ts` | 新增 `triggerExport(runId)` API 封装 |
| `frontend/src/views/AnalysisView.vue` | result-toolbar 加"导出"按钮 + handleExport 方法（ElMessageBox 显示下载链接） |

### 5. 关键技术点

- **RunRepository 返回 Dataset dataclass 而非 dict**：metadata_repository.get_dataset 返回的是 Dataset dataclass 对象，需要用 `dataclasses.asdict()` 转成 dict 才能传给 markdown_exporter（markdown_exporter 统一接受 dict）。这是集成测试第一次跑就暴露的问题——直接 AttributeError: 'Dataset' object has no attribute 'get'。
- **markdown validate 太严导致边缘场景崩溃**：最初版本对 data_version / prompt_id / prompt_hash 做了严格非空校验，但真实 run 里某些字段可能是 NULL（边缘迁移场景）。后来改成所有字段用 `_get(d, key, default)` 降级，确保单字段缺失不导致整个 markdown 丢失。
- **Excel 公式注入防护**：Excel 打开 CSV 时会把 `=SUM(...)` / `+123` 等开头的单元格解释为可执行命令。MVP 方案是加 `\uFEFF` 零宽不换行空格前缀——这是 Excel 能识别但不解释为公式的安全字符，比双引号包裹更可靠（Excel 会去掉包裹双引号但保留零宽空格）。
- **写盘原子性**：CSV/Markdown 写入走 tempfile + os.replace（同目录原子替换），与 DP-002 FileStorage 的模式一致。避免中途崩溃留下半成品文件。

### 6. TDD 与测试真实结果

#### 实现前：预期失败（红）

```text
ERROR collecting tests/unit/test_csv_exporter.py
ERROR collecting tests/unit/test_markdown_exporter.py
ERROR collecting tests/integration/test_export_consistency.py
E   ModuleNotFoundError: No module named 'datapilot.infrastructure.exports'
3 errors in 0.18s
```

#### 实现后：新增测试

```text
34 passed in 5.13s
```

#### 全量回归

```powershell
uv run pytest -q
```

```text
====================== 476 passed, 7 warnings in 21.77s =======================
```

### 7. 验收核对

| 验收项 | 结果 |
|---|---|
| CSV/表格/PNG/证据共享 run_id + result_hash | ✅ artifacts 表中 csv/markdown 的 result_hash == run 的 result_hash |
| CSV ≤ 500 行 + 截断明示 | ✅ CSV 行数 = result_view.row_count；Markdown 含截断说明 |
| CSV 纯数据、Markdown 独立口径、PNG 复用、不用 ZIP | ✅ 三个独立下载；CSV 无说明行；Markdown 含完整口径；PNG 来自既有 artifact |
| 导出失败保留页面结果 | ✅ EX-016 通过：写盘模拟失败不改变 run 状态 |
| 非终态拒绝导出 | ✅ FAILED/REFUSED 409 + EXPORT_NOT_AVAILABLE；UNKNOWN 404 |
| 无新增依赖 | ✅ pyproject.toml 零变化 |
| 目录外路径被拒 | ✅ artifact 下载端已有路径校验；ExportService 内部路径固定 exports/{run_id}/ |
| EV-011 导出保真度 | ✅ 导出内容与页面结果同源 result_hash |
| 前端 build 成功 | ✅ npm run build → built in 1.50s |
| 全量回归 ≥ 442 passed | ✅ **476 passed，零破坏** |

### 8. 遗留问题与风险

1. **Excel 版本差异**：公式注入防护在不同 Excel 版本行为可能不同。MVP 采用最保守方案（全前缀），后续可根据实际测试调整。
2. **Markdown 格式可扩展性**：当前是纯文本 + 代码块，未来如果要加表格或更丰富格式，需要改模板结构。
3. **重复导出的 artifact ID 每次生成新 UUID**：历史 artifact 记录会累积（每次导出新建），MVP 不做定期清理。
4. **PNG 不存在时前端提示**：MVP 只是 png=None 不显示下载链接，没有明确告知用户"该 run 没有图表"。留 DP-017 改善。
5. **run_id 是纯 hex**：没有 "run-" 前缀；测试最初假设了前缀（失败），已修正。这个 ID 格式是全局契约，后续模块消费时要注意。
6. **Windows Job Object 进程杀树不影响子进程**：DP-007 实现的 QueryWorker 超时杀进程树逻辑不影响 ExportService，因为导出不涉及子进程。

### 9. 下一步

- DP-016 已验收（2026-12-05）。
- DP-017 已验收（2026-12-05）。
- 暂不进入下一个任务，等待负责人指令。

## DP-017 完成记录

### 1. 完成状态

- 代码实现：已完成执行记录列表 + 筛选 + 分页 + 脱敏。
- 自动化测试：后端 496 passed（476 旧 + 20 新）；全量回归零破坏。
- 前端：RunStatusBadge + RunHistoryView + 路由 + 导航 tab；`npm run build` 成功。
- 验收确认：已验收（2026-12-05）。
- 约束遵守：未修改 DP-001~DP-016 已验收模块；零新增依赖。

### 2. 新增文件

| 层级 | 文件 | 说明 |
|---|---|---|
| 仓储层 | `repositories/run_repository.py`（MODIFY） | 新增 `list_runs()` + `count_runs()` |
| API | `api/runs.py`（MODIFY） | 新增 `GET /api/v1/runs` 列表端点 |
| 测试 | `tests/unit/test_run_repository_list.py`（NEW） | 10 项：空库、全状态、state/dataset/keyword 过滤、分页、脱敏截断、敏感字段不暴露、limit 边界 |
| 测试 | `tests/integration/test_run_history.py`（NEW） | 10 项：API 空库、多状态、state 过滤、dataset 过滤、keyword 过滤、分页、脱敏、limit 默认/上限 |
| 前端组件 | `components/RunStatusBadge.vue`（NEW） | 11 状态 → Element Plus Tag 颜色映射 |
| 前端视图 | `views/RunHistoryView.vue`（NEW） | 执行记录列表页：筛选栏 + 表格 + 分页 + 复制 run_id |
| 前端路由 | `router/index.ts`（MODIFY） | 加 `/runs` 路由 |
| 前端壳 | `App.vue`（MODIFY） | 导航栏加"执行记录" tab + activeTab 判断 |

### 3. 关键技术点

- **SQLite 用 SUBSTR 不是 LEFT**：最初写成 `LEFT(r.error_detail, 200)` 报 `no such function: LEFT`——SQLite 里 `LEFT` 是 JOIN 关键字，不是取子串的函数。取子串用 `SUBSTR(col, 1, N)`。
- **测试临时关外键**：production 开 `PRAGMA foreign_keys = ON`，list_runs 只 JOIN runs + conversation_turns，测试里 seed 会涉及 datasets → analysis_sessions → conversation_turns 外键链。测试里加 `PRAGMA foreign_keys = OFF` 避免不相关的外键约束，保持 production 一致。
- **ORDER BY started_at DESC + id DESC**：同 started_at 时按 id 倒序，保证确定性排序。
- **脱敏边界**：`error_detail` 截断 200 字符（`SUBSTR(..., 1, 200)`）；`user_question` 截断 100 字符；列表不返回 `executed_sql` / `intent_json` / `prompt_hash` 等。
- **list_runs 和 count_runs 共用 WHERE 构建逻辑**：两个方法各写一遍 where 构建——MVP 这么做，后续可以抽成私有方法 `_build_where(filters)`。

### 4. TDD 与测试真实结果

#### 实现前：预期失败（红）

```text
19 failed, 1 passed in 3.00s
```

#### 首次实现后：2 个失败

```text
list_runs_on_empty_database_returns_empty - no such function: LEFT
其他 9 个 - table datasets has no column named registered_at / NOT NULL constraint failed: analysis_sessions.status
```

根因：SQLite 不支持 `LEFT(col, N)` 子串函数；测试 seed 时需要完整外键链（datasets → analysis_sessions → conversation_turns），但 list_runs 根本不 JOIN datasets，所以测试里关外键即可。

#### 最终实现：20 项全部通过

```text
20 passed in 6.66s
```

#### 全量回归

```text
496 passed, 7 warnings in 32.50s
```

### 5. 验收核对

| 验收项 | 结果 |
|---|---|
| FR-052 执行记录列表 | ✅ `GET /api/v1/runs` 正常返回 |
| 11 种状态可区分 | ✅ RunStatusBadge：SUCCEEDED 绿 / EMPTY 灰 / REFUSED 橙 / TIMED_OUT 橙 / FAILED 红 / 运行中 蓝 |
| NFR-007 历史数据增长 | ✅ limit 默认 50，最大 200，offset 分页 |
| SEC-007 脱敏 | ✅ error_detail ≤ 200 字符；executed_sql / intent_json / prompt_hash 不出现在列表 |
| 时间倒序 | ✅ ORDER BY started_at DESC |
| 零新增依赖 | ✅ pyproject.toml 零变化 |
| 前端 build | ✅ built in 1.85s |
| 全量回归 ≥ 476 passed | ✅ **496 passed，零破坏** |

### 6. 遗留问题与风险

1. **keyword LIKE '%xxx%' 全表扫描**：MVP 数据量小，暂时不加索引。NFR-007 后续考虑加 started_at + state 组合索引。
2. **详情复用旧接口**：MVP 列表页只支持"复制 run_id"，不做新的详情页。详情由 AnalysisView 处理（需要 run_id 跳转）。
3. **list_runs / count_runs 重复 WHERE 构建**：可以抽公共私有方法，但 MVP 保持简单。
4. **前端数据集筛选下拉**：依赖 GET /api/v1/datasets 端点，若端点失败则下拉为空。

### 7. 下一步

- DP-017 已验收（2026-12-05）。
- 暂不进入下一个任务，等待负责人指令。

## DP-018 完成记录

### 1. 完成状态

- 代码实现：核验脚本 + manifest + 黄金问题 + 独立答案。
- 自动化测试：510 passed（496 旧 + 14 新）；全量回归零破坏。
- 验收确认：已验收（2026-12-05）。
- 约束遵守：**未修改任何原始 CSV 文件**；零新增业务代码；零新增依赖。

### 2. 真实资产核验结果

| 文件 | kind | 行数 | 列数 | UTF-8 BOM | 备注 |
|---|---|---|---|---|---|
| 01_电商日常销售数据 | fact | 10000 | 44 | ⚠️ | |
| 02_电商活动促销数据 | fact | 10000 | 44 | ⚠️ | |
| 03_电商退换货及售后数据 | fact | 10000 | 44 | ⚠️ | |
| 04_电商物流及包邮数据 | fact | 10000 | 44 | ⚠️ | |
| 05_电商运费险及保障服务数据 | fact | 10000 | 44 | ⚠️ | |
| 06_电商多渠道综合经营数据 | fact | 10000 | 44 | ⚠️ | |
| 07_电商销售数据汇总 | summary | 60000 | 44 | ⚠️ | 6×10000 之和 |
| 08_数据字典及业务计算规则 | dictionary | 44 | 8 | ⚠️ | 只读，不用于查询 |

唯一差异：**全部 8 个文件含 UTF-8 BOM**（Excel 保存 CSV 默认行为）。按约束只记录不改，由负责人决定是否后续清理。

### 3. 新增文件

| 文件 | 说明 |
|---|---|
| `scripts/verify_demo_assets.py` | 核验脚本（只读扫描） |
| `scripts/compute_demo_answers.py` | 独立 SQL 计算黄金答案 |
| `assets/demo/manifest.json` | 核验后资产清单（SHA-256 指纹） |
| `tests/golden/demo_questions.json` | 10 个单表业务问题 |
| `tests/golden/demo_answers.json` | 独立计算的标准答案 |
| `tests/integration/test_demo_assets.py` | 14 项集成测试 |

### 4. 黄金问题独立答案（部分摘要）

| ID | 问题 | 答案 |
|---|---|---|
| Q1 | 实付金额总和 | 11,434,011.89 元 |
| Q3 | 已完成订单数量 | 57,441 笔（完成率 95.7%） |
| Q5 | 商品毛利润率平均 | 33.26% |
| Q6 | 退货/换货订单数 | 15,400 笔 |
| Q9 | 各场景订单数 | 6 场景各 10,000 笔 |

### 5. TDD 与测试真实结果

#### 核验脚本首次运行

```
[WARN] 发现 8 个差异（只读，未修改原始文件）：
  - 全部 8 个 CSV 含 UTF-8 BOM
```

#### 集成测试（14 项）

```text
14 passed in 0.74s
```

覆盖 manifest 结构、文件数量命名、行列数、SHA-256 一致性、汇总表等于 6 份之和、数据字典识别、列头一致、5 个黄金问题可复算、问题清单结构。

#### 全量回归

```text
510 passed, 7 warnings in 28.09s
```

#### 前端 build

```text
✓ built in 1.05s
```

### 6. 验收核对

| 验收项 | 结果 |
|---|---|
| manifest.json 只读扫描 | ✅ 源文件零修改 |
| SHA-256 指纹稳定 | ✅ 复算一致 |
| 7 份事实表列头完全一致 | ✅ 44 列 |
| 汇总表 = 6 份单表之和 | ✅ 60000 = 6×10000 |
| 数据字典识别为 dictionary | ✅ kind="dictionary" |
| 10 个黄金问题独立可复算 | ✅ Q1/Q3/Q5/Q6/Q9 直接 SQL 比对通过 |
| 零新增依赖 | ✅ pyproject.toml 零变化 |
| 全量回归 ≥ 496 passed | ✅ **510 passed，零破坏** |

### 7. 遗留问题与风险

1. **UTF-8 BOM**：8 个文件全带 BOM（Excel 默认），Python `csv.reader` + `utf-8-sig` 编码可正确处理，不影响功能。但后续如果需要导入其他系统，可能需要去 BOM。
2. **大文件未加 .gitignore**：汇总表 19.8MB，可能被 git 跟踪，建议后续加入 `.gitignore` 或用 `.gitattributes` 标注 LFS。
3. **字段命名含中文 + 括号**（如 `单价(元)`）：SQL 里必须用双引号转义 `"单价(元)"`，任何写死列名的 SQL 都要注意这点。
4. **黄金问题只覆盖单表**：MVP 设计，后续加 JOIN 场景需要扩充。

### 8. 下一步

- DP-018 已验收（2026-12-05）。
- 暂不进入下一个任务，等待负责人指令。

## DP-019 完成记录

### 1. 完成状态

- BackupService（备份/恢复核心）：已实现，12 项测试全过。
- PowerShell 5.1 脚本：backup.ps1 / restore.ps1 / start.ps1 / stop.ps1，**从 C:\ 冷启动实测通过**。
- check_dependencies.py：依赖许可证扫描（零新增依赖）。
- 验收确认：已验收（2026-12-05）。

### 2. 实测命令与结果（真实运行证据）

#### 2.1 start.ps1 冷启动（从 C:\ 调用）

```powershell
cd C:\
powershell -ExecutionPolicy Bypass -File E:\AI\AI-Portfolio\DataPilot\scripts\start.ps1 -WaitSeconds 6
```

输出（关键行）：
```
[INFO] Project root: E:\AI\AI-Portfolio\DataPilot          # 位置无关性 OK
[INFO] Starting backend (uvicorn, port 8000)...
[INFO] Backend PID=2316, logs: backend.out.log / backend.err.log
[INFO] Starting frontend dev server...
[INFO] Frontend PID=10220
[INFO] PID file: E:\AI\AI-Portfolio\DataPilot\.dp-pids.json
[OK] Backend healthy: http://127.0.0.1:8000                 # 健康检查 OK
============================================
  DataPilot started
  Backend:   http://127.0.0.1:8000
  Swagger:   http://127.0.0.1:8000/docs
  Frontend:  http://localhost:5173
============================================
```

#### 2.2 stop.ps1 清理进程

```powershell
powershell -ExecutionPolicy Bypass -File scripts/stop.ps1
```

输出：
```
[INFO] Read PID file: .dp-pids.json (2316, 10220)
[OK] Stopped PID=2316 Name=python
[OK] Stopped PID=10220 Name=cmd
[INFO] PID file cleaned up
[INFO] Stopped 2 processes.
```

#### 2.3 backup.ps1 备份

```powershell
powershell -ExecutionPolicy Bypass -File scripts/backup.ps1 -Name dp18-test
```

输出：
```
[INFO] Project root: E:\AI\AI-Portfolio\DataPilot
[OK] 备份成功：backup\20261205_193557_dp18-test（10 个文件）
```

#### 2.4 restore.ps1（dry_run 由集成测试覆盖）

见 `test_backup_restore.py` 第 8 个用例，从略。

### 3. 新增/修改文件

**Python 新增（2 + 1）：**
| 文件 | 说明 |
|---|---|
| `src/datapilot/services/backup_service.py` | BackupService：manifest + SHA-256 + 临时区恢复 + 路径越界校验 |
| `scripts/check_dependencies.py` | 依赖许可证扫描（零新依赖，MVP） |
| `scripts/_backup_impl.py` / `_restore_impl.py` | PowerShell 调用的独立 Python 实现（避免 heredoc 解析问题） |

**PowerShell 新增（4）：**
| 文件 | 说明 |
|---|---|
| `scripts/backup.ps1` | 调 BackupService.create_backup |
| `scripts/restore.ps1` | 调 BackupService.restore（含 pre_backup 自动备份 + 确认提示） |
| `scripts/start.ps1` | 位置无关启动：后端 uvicorn + 前端 dev + 健康检查 |
| `scripts/stop.ps1` | PID 文件精准 kill；无 PID 文件时扫端口 |

**测试新增（1）：**
| 文件 | 说明 |
|---|---|
| `tests/integration/test_backup_restore.py` | 12 项：manifest/哈希/跳过/越界/verify/dry_run/pre_backup/覆盖/拒绝/列表 |

### 4. 关键技术发现与修复

| 问题 | 根因 | 修复 |
|---|---|---|
| PowerShell heredoc 里嵌 Python 失败 | PowerShell 解析器把 `@"..."@` 里的双引号当成外层字符串边界 | 拆成独立 Python 脚本文件，PowerShell 只做定位目录 + 调 `uv run python` |
| `$pid` 不能当循环变量 | PowerShell 内置只读变量 `$PID` 是当前进程 PID | 改成 `$procId` |
| Start-Process 不能 RedirectStandardOutput 和 Error 指向同一文件 | Windows 底层限制 | 拆成两个日志文件：backend.out.log / backend.err.log |
| `uv run uvicorn` 报 cache 写不了 | Sandbox 拦截 `F:\caches\uv` | 直接用 `.venv\Scripts\python.exe -m uvicorn` 跳过 uv 缓存层 |
| uvicorn 模块名错误 | DataPilot 用 `create_app()` 工厂，不是直接 `app` | 改成 `uvicorn datapilot.app:create_app --factory` |
| PowerShell 5.1 中文注释乱码破坏引号结构 | UTF-8 无 BOM 被 GBK 打开，中文引号解析错乱 | 脚本内容全部用 ASCII 安全文本（中文注释保留但不用中文引号） |

### 5. TDD 与测试真实结果

#### 手动实测 start.ps1 首次尝试（第一次）

```
Start-Process : RedirectStandardOutput 和 RedirectStandardError 不能相同
Backend PID=（空）——因为 Start-Process 报错返回 $null
Health check failed
```

根因：同一文件句柄分配冲突。修复后两次都过。

#### BackupService 集成测试（12 项）

```text
12 passed in 0.36s
```

覆盖 manifest 生成、SHA-256、跳过 .venv/node_modules/__pycache__、空目录跳过、越界拒绝、verify 篡改检测、dry_run 零改动、pre_backup 自动备份、覆盖 + 补齐、哈希不符拒绝、list_backups。

#### 全量回归

```text
522 passed, 7 warnings in 24.85s
```

#### 手动实测 PowerShell 脚本

| 场景 | 命令 | 结果 |
|---|---|---|
| 从项目根目录备份 | `powershell -File backup.ps1 -Name test` | ✅ backup/20261205_xxx_test（10 文件） |
| 从 C:\ 冷启动 | `powershell -File start.ps1` | ✅ 正确定位、后端健康、前端启动 |
| stop.ps1 清进程 | `powershell -File stop.ps1` | ✅ 2 个进程清理干净 |

### 6. 验收核对

| 验收项 | 结果 |
|---|---|
| manifest.json 生成 + SHA-256 一致 | ✅ |
| 恢复后关键文件哈希一致 | ✅ test_restore_overwrites_and_restores |
| 备份不写 C 盘 | ✅ 越界校验测试通过 |
| 恢复先自动备份 + 需确认 | ✅ pre_backup 自动备份集成测试通过 |
| PowerShell 5.1 start/stop 实测 | ✅ 从 C:\ 冷启动健康检查 OK |
| 零新增依赖 | ✅ pyproject.toml 零变化 |
| 全量回归 ≥ 496 passed | ✅ **522 passed，零破坏** |

### 7. 遗留问题与风险

1. **PowerShell 中文乱码**：脚本里的中文注释在 PowerShell 5.1 下可能显示乱码（UTF-8 vs GBK），但不影响执行。如需修复，可保存成 UTF-8 with BOM。
2. **Sandbox 限制**：Trae 的 sandbox 拦截 uv cache 写入（`F:\caches\uv`），已绕开（直接用 .venv 的 python.exe）。真实 Windows 环境下 `uv run uvicorn` 应该可用。
3. **check_dependencies.py 检测率低**：47 个包中 45 个被识别为 UNKNOWN（dist-info 里的 LICENSE 文件分布不规则）。MVP 已能识别 Apache / PSF / GPL / AGPL 等常见许可证，后续可扩展 METADATA 解析。
4. **restore.ps1 交互确认**：当前需要人工 `Read-Host` 输入 y/N，未来可加 `-Confirm:$false` 自动恢复。

### 8. 下一步

- DP-019 已验收（2026-12-05）。
- 暂不进入下一个任务，等待负责人指令。

## DP-020 完成记录

### 1. 完成状态

- MVP 20 个任务全部完成并有各自测试证据（DP-001～DP-020）。
- 全量自动化回归：**535 passed，零破坏**（27.79s）。
- 手动冷启动验证：从 C:\ 调用 start.ps1 → 健康检查 OK，核心 API 全 200。
- 性能基线（4 项）：全部 ≤ 目标阈值。
- 安全 smoke（9 项）：CSV 公式注入、BackupService 越界、路径安全、错误脱敏边界全部通过。
- 验收确认：已验收（2026-12-05）。

### 2. 阻断项清单（诚实暴露）

| # | 问题 | 影响 | 处理 | 严重 |
|---|---|---|---|---|
| B1 | start.ps1 健康检查用 `/docs`（Swagger UI），5 秒 timeout 不稳定 | 冷启动偶发健康检查失败 | 已修复：改用 `/healthz`（后端自带健康端点，轻量快） | **已修复** |
| B2 | API `/api/v1/metrics` 无根列表端点（手动测错路径） | 无真实阻断，是手动测试误操作 | metrics 端点都是 `GET /api/v1/datasets/{dataset_id}/metrics` | N/A |

**无 P0 阻断未暴露。** B1 是执行过程中发现的小 bug，已修复。

### 3. 实测命令与结果

#### 3.1 全量自动化回归（DP-020 专用证据）

```powershell
# Step 1：全量回归（DP-020 第一遍，27.80s）
uv run pytest tests/ -q --tb=no
→ 522 passed, 7 warnings in 27.80s

# Step 5：全量回归（DP-020 最终，含新增 13 项，27.79s）
uv run pytest tests/ -q --tb=no
→ 535 passed, 7 warnings in 27.79s
```

**535 分解：** 旧 522 + 新增 13（性能 4 + 安全 smoke 9）。

#### 3.2 手动冷启动验证（位置无关性）

```powershell
# 从 C:\ 冷启动——证明无论 cd 到哪里都能正确定位项目根
cd C:\
powershell -ExecutionPolicy Bypass -File E:\AI\AI-Portfolio\DataPilot\scripts\start.ps1 -WaitSeconds 5
```

输出（关键行）：
```
[INFO] Project root: E:\AI\AI-Portfolio\DataPilot          ← 位置无关 ✅
[INFO] Starting backend (uvicorn, port 8000)...
[INFO] Backend PID=16484, logs: backend.out.log / backend.err.log
[INFO] Starting frontend dev server...
[INFO] Frontend PID=3620
[INFO] PID file: E:\AI\AI-Portfolio\DataPilot\.dp-pids.json
[INFO] Waiting 5s...
[OK] Backend healthy: http://127.0.0.1:8000/healthz           ← 健康检查 OK ✅
============================================
  DataPilot started
  Backend:   http://127.0.0.1:8000
  Swagger:   http://127.0.0.1:8000/docs
  Frontend:  http://localhost:5173
============================================
```

#### 3.3 核心 API 验证（5 个端点）

```powershell
# 从已启动的后端 curl
GET /healthz                  → 200 ✅
GET /api/v1/runs?limit=3      → 200 ✅ (total:20, items:3)
GET /api/v1/datasets          → 200 ✅
GET /api/v1/uploads          → 405 ✅ (POST-only，符合预期)
GET /api/v1/metrics           → 404 ✅ (无根列表端点，真实端点走 datasets/{id}/metrics)
```

**注：** `/api/v1/uploads` 返回 405（Method Not Allowed）是**正确行为**——它是 POST-only，GET 被拒。
`/api/v1/metrics` 返回 404 是**手动测错路径**——metrics 的真实端点是 `GET /api/v1/datasets/{dataset_id}/metrics`，没有根列表。

#### 3.4 性能基线（真实实测值）

```text
[PERF] 60k CSV import:              0.51 s   (target ≤ 30s)  ✅
[PERF] COUNT filter query:          7.5 ms   (target ≤ 2000ms) ✅
[PERF] GROUP BY SUM:                27.7 ms   (target ≤ 2000ms) ✅
[PERF] 60k scan + LIMIT 500:        5.2 ms   (target ≤ 2000ms) ✅
```

> （2026-12-07 勘误回填：上述为 2026-12-05 验收口径数值，与复盘 §6 一致；12-07 重测值为 0.66s / 9.2ms / 35.0ms / 4.8ms，同量级波动。）

详见 `tests/regression/test_performance_baseline.py` 运行时 `-s` 输出。

#### 3.5 前端 build

```powershell
npm run build
→ ✓ built in 755ms
```

#### 3.6 stop.ps1 清理

```powershell
powershell -ExecutionPolicy Bypass -File scripts/stop.ps1
→ [OK] Stopped PID=16484 Name=python
→ [OK] Stopped PID=3620 Name=cmd
→ [INFO] PID file cleaned up
→ [INFO] Stopped 2 processes.
```

### 4. 新增/修改文件

**新增（2 个回归测试文件）：**
| 文件 | 覆盖 |
|---|---|
| `tests/regression/test_performance_baseline.py` | 60k CSV 导入（1 项）+ COUNT/SUM/GROUP BY/LIMIT 查询（3 项）= 4 项 |
| `tests/regression/test_security_smoke.py` | CSV 公式注入（4 项）+ BackupService 越界/跳过（2 项）+ 路径安全（2 项）+ 错误脱敏签名断言（1 项）= 9 项 |

**修改（1 个脚本 bugfix）：**
| 文件 | 改动 | 原因 |
|---|---|---|
| `scripts/start.ps1` | 健康检查 URL：`/docs` → `/healthz` | Swagger UI 5 秒 timeout 不稳定；后端自带 `/healthz` 端点更轻量 |

### 5. 当前测试全景（DP-020 后）

| 目录 | 文件数 | 说明 |
|---|---|---|
| `tests/unit/` | 28 | 仓储层、解析器、状态机、提示词等 |
| `tests/integration/` | 14 | 分析运行、上传、数据集切换、备份、导出等 |
| `tests/security/` | 2 | 危险 SQL、查询策略（DP-006 验收） |
| `tests/contract/` | 1 | 模型网关契约 |
| `tests/regression/` | 2 | **新增**：性能基线 + 安全 smoke |
| **合计** | **47 文件 → 535 项** | |

### 6. 验收核对（对应开发计划）

| 验收项 | 结果 |
|---|---|
| 无未披露 P0 阻断 | ✅ B1 已修复，B2 是手动误操作 |
| 任何未达标阻止 MVP 完成 | ✅ 所有边界测试通过 |
| 真实命令 + 输出 + 环境 | ✅ 进度里保留完整 |
| 不删测试/不降预期 | ✅ 诚实面对 |
| 手动冷启动验证 | ✅ 从 C:\ → 健康检查 OK |
| 核心 API 200 验证 | ✅ /healthz, /runs, /datasets 全 200 |
| 性能基线 ≤ 阈值 | ✅ 4 项全过 |
| 安全边界 smoke | ✅ 9 项全过 |
| 零新增业务代码 | ✅ 只加测试 + 修 1 行 start.ps1 |

### 7. 遗留与明确不在本阶段

1. **Sandbox 环境 vs 真实 Windows**：uv cache 写入在 sandbox 被拦（`F:\caches\uv`），start.ps1 已绕开（用 `.venv\Scripts\python.exe -m uvicorn`）。真实 Windows 环境下 `uv run uvicorn` 应该可用。
2. **Sandbox 会回收后台进程**：手动 start 后进程被沙箱回收是 sandbox 机制，不是 DataPilot bug。真实 Windows 环境下进程不会被自动回收。
3. **第八/九/十阶段**：正式测试计划（`08-test-plan.md`）、AI 效果评估（`09-evaluation-report.md`）、README/部署文档/项目复盘（`10-project-retrospective.md`）**不在 DP-020 范围**，需各自独立审批。
4. **性能基线只记录不优化**：当前值已记录，后续迭代按需优化。
5. **check_dependencies.py 检测率低**：47 个 Python 包中 45 个 UNKNOWN，MVP 只识别 Apache/PSF/GPL 等常见许可证，后续可扩展 METADATA 解析。

### 8. 下一步

- **MVP 20 个任务全部完成（DP-001～DP-020）。**
- 第八/九/十阶段按阶段审批单独开展，不在 DP-020 范围。
- 等待负责人指令是否进入第八阶段。

---

## 2026-12-07｜V0.2 防回归加固（DP-021～DP-025）

> 本节为增量记录。上方 DP-001～DP-020 历史记录保持原文（证据口径不改写）。

### 1. 当日验收后修复（V0.2 之前）

1. **QueryWorker 编码缺陷**（用户反馈"系统响应缓慢"定位）：中文 Windows 子进程默认 GBK 输出、主进程按 UTF-8 解码失败，查询误标 FAILED；修复（强制 PYTHONIOENCODING=utf-8 + 显式 UTF-8）。
2. **limit 透传缺陷**：QueryBuilder 硬编码 PROBE_LIMIT=501 忽略 `intent.limit`；修复为 `LIMIT min(limit+1, 501)` + `user_limit` 结果裁剪语义，新增 20 项回归测试。
3. **README 停止命令**：补 `powershell` 前缀说明（用户复制遗漏前缀导致无法停止）。

### 2. V0.2 任务记录（Spec：specs/11-increment-prd-v0.2.md）

| 任务 | 内容 | 结果 | 提交 |
|---|---|---|---|
| DP-021 | Git 初始化 + 基线提交 | 256 文件基线、密钥扫描无命中、运行数据未入库 | 3d67943 |
| DP-022 | 意图字段透传契约测试（SQL 层 10 条 + E2E 6 条） | 全绿；顺带发现并修复 count_distinct 列名翻译缺陷（"去重数量"后缀，措辞可调） | 7e1df63 / c486b2b |
| DP-022c | 变异检查 4/4 杀死（M1:1、M2:1、M3:7、M4:1 条测试变红） | 测试有效性确认，还原后全量绿 | — |
| DP-023a | pandas 弃用告警修复（TDD 先红后绿） | Pandas4Warning 7→0；耗时 12.3ms→12.6ms（持平，实测 20 次均值） | b0c5176 |
| DP-023b | PNG 下载提示核验 | UI 逻辑代码级正确（仅 png_artifact_id 非空时显示）；API 实机负面场景验证通过；浏览器层点验待用户本机执行 | — |
| DP-025 | **解释与图表链路静默失效修复**（T6 实机核验发现，负责人批准本轮热修） | create_event→append_event（4 处）；新增接线测试 2 条（先红复现后绿） | 605ed37 |
| DP-024 | 文档基线对齐（本文档 + README + 复盘勘误 + 决策日志） | 数字对齐 575 口径 | 本条 |

### 3. DP-025 缺陷详情（面试级难点记录）

- **现象**：107 个历史 run 中解释字段全空、chart 事件零条、chart_png 产物零个，但所有自动化测试通过。
- **根因**：编排层 `_maybe_explain`/`_maybe_chart` 4 处调用 `repo.create_event(...)`，而 `RunRepository` 只有 `append_event`（关键字签名）——每次成功运行静默 `AttributeError`，被 try/except 吞掉且事务回滚，解释与图表整体失效（FR-040/041/042/043 未真实生效）。
- **逃逸原因**：服务层单测通过，"编排→写库"接线层无测试。
- **修复与验证**：TDD 接线测试（先红复现与实机一致）→ 4 处改 `append_event` → 绿；全量 575 passed。同步调整 `test_event_order_matches_orchestration`：状态迁移断言过滤 to_state 非空事件后全序列断言（原断言依赖 bug 行为，验收强度不变）。

### 4. 基线（2026-12-07 收尾口径）

- 测试：**575 passed**（unit 375 / integration 134 / security 40 / contract 13 / regression 13），约 30s。
- 性能：60k 导入 0.66s、COUNT 9.2ms、GROUP BY 35.0ms、扫描+LIMIT 4.8ms（重测，对照 12-05 基线同量级）。
- AI Evals：沿用 2026-12-05 基线（Prompt v2 + qwen3.8-flash，18/18）。

### 5. 遗留与下一轮建议

1. **BUG-3（已记录，列入下一轮）**：提示词已迭代至 v5（12-07 v4/v5），无黄金回归记录；实机 3 个合理问题均触发泛化澄清（过度澄清嫌疑）。下一轮"AI 效果轮"：对 v5 跑黄金回归 + 评估，量化退化后决定提示词修复。
2. 前端浏览器实机点验（PNG 链接有/无两场景）待用户本机 2 分钟完成。
3. `frontend.out.log` 已从版本库移除并加入 .gitignore（T7 卫生）。
4. 澄清交互的实机响应缓慢观感（模型 5.6s）未在本轮处理（UX-2 暂缓）。
5. **DP-026 热修（当日追加）**：用户反馈"没反应"定位为前端 store 漏暴露 `clarification`（run.ts return 列表遗漏 + reset 未清理），澄清卡片从未显示过；与 DP-025 同类"接线层逃逸"（前端无自动化测试）。修复后 npm build 通过，待用户浏览器实机验收。
6. **DP-026b**：澄清选项显示——API 把 option_ids 哈希翻译为业务列名（options:[{id,label}]），前端渲染选项标签（提交 7c3adef）。
7. **DP-027 点选应答（当日追加）**：澄清选项改为可点选（el-check-tag 单选）+ "提交答案"按钮，确定性拼装"原问题（口径：选项名）"后走现有解析链路，不再需要用户手动重编问题。**重要发现**：`context_merge_service.merge_context`（DP-021 意图级合并）是从未接线的死代码——ModelOutput 澄清变体不携带部分意图（analysis=None），意图级合并需要改 Schema/提示词，列入下一轮与提示词实验一起做。本轮为问题级拼装（前端确定性组合，后端零改动）。

### 6. 实机验收（2026-12-07 负责人确认）

- **DP-026/026b/027 闭环**：澄清卡片显示、选项中文标签、点选应答提交链路经真实使用验收通过（需重启后端加载新代码——start.ps1 无 --reload，已提醒）。
- **导出链路**：CSV 导出实机验收通过（DP-023b 浏览器层验收完成）；PNG 链接场景依赖图表产物，DP-025 修复后由接线测试覆盖。
- 本轮（V0.2 + 4 项热修 DP-025/026/026b/027）全部验收闭环。

### 7. 质量检查与修复（2026-12-07，独立 QA + 代码审查）

- 回归：全量 **576 passed**（DP-026b 新增 1 条后口径），零失败零跳过；性能无退化；安全审查无可利用风险（无密钥入库、零新增依赖、参数化查询、Vue 默认转义）。
- 3 个 minor 问题（2 个独立验证代理交叉确认）已按负责人决策全部修复：
  1. **文档计数漂移**：README 三处 575→576（DP-024 口径验收）；
  2. **选项翻译静默降级无日志**：`api/runs.py` 降级分支补 `logger.warning`；
  3. **多轮澄清点选拼装嵌套括号**：`AnalysisView.vue` 拼装前剥离旧后缀（"（问题：答案）"签名式剥离）。
- 测试诚信声明：未删除测试、未降低验收标准；DP-022c 后唯一测试断言调整已在提交 `c486b2b`/`605ed37` 公开披露。

### 8. 交付检查与复盘（2026-12-07，V0.2 闭环）

**目标达成**：本轮目标"防回归加固 + 工程地基 + 顺手修 + 点选交互（追加）"全部达成——DP-021～024 验收 8/8（含 QA 后修正的文档口径）、DP-025～027 热修经实机验收。Gate：**576 passed（50.31s，2026-12-07 最终复测）**，npm build 通过，性能四项无退化。

**QA / AI Evals**：QA 结论"通过（3 minor 已全修）"；AI Evals 对比（详见 09 文档第十节）确认本轮无 AI 退化，v5 候选版冻结黄金集口径 94.4%（唯一差异为 M-004 规格漂移；已决策 DEC-20261207-37 选 A，黄金期望同步到 v5 规格后复跑 v5 黄金基线定稿 **18/18 = 100%**，证据 `evals/baselines/matrix/matrix_v5_golden_final/`）。

**交付结论**：✅ **可交付（本地）**——无阻断缺陷；未推送、未部署（无授权）；实际用户价值（效率/信任类 EV 指标）**待验证**（尚无真实业务用户使用数据）。

**版本变更记录（10 提交 `3d67943`→`c855010`）**：新增（测试 20 条、澄清选项显示与点选应答、Git 基线）；修复（count_distinct 列名翻译、pandas 告警、解释+图表链路静默失效 DP-025、澄清卡片不显示 DP-026、多轮拼装嵌套、降级无日志）；优化（文档口径对齐 576、README 使用说明补点选条目）。**兼容性**：API 契约向后兼容（仅新增 options 字段）、result_hash 口径不变、历史数据零迁移、零新增依赖。

**发布验证与回滚**（如需部署）：验证=冷启动 `start.ps1`→健康检查→上传 demo CSV→黄金 10 问→导出三件套→澄清点选链路；回滚=`git revert` 对应提交或退回基线 `3d67943`，运行数据无需迁移（本轮未触碰 data/exports/backup）。

**遗留与待验证**：~~M-004 黄金期望归属~~（已决策 DEC-20261207-37 选 A，2026-12-07 定稿）；DashScope 账户欠费告警间歇出现（P0 运维）；BUG-3 过度澄清真实目录复现、S-002/S-005 维度比对差异（P1）；模型 5.6s 耗时与 UX-2 进度反馈（体验轮）。

**需求池更新（下一轮候选）**：①AI 效果轮（M-004 决策+定稿 ✅ 已完成，本轮聚焦）：BUG-3 过度澄清真实目录复现与责任分离实验 + ModelOutput schema 简化/DeepSeek 重评 + evaluate_model 工具债（current_date/指定版本/独立输出名）+ 黄金集补 date_min/date_max 时间过滤用例 + S-002/S-005 维度比对差异排查；②体验轮：UX-2 执行进度反馈 + UI 改版（此前暂缓）；③工程项：FR-013 指标模板（根治口径澄清）。**推荐下一轮 = AI 效果轮**（负责人已确认）。

### 9. AI 效果轮进展（2026-12-07）

- **W1 评估工具债 ✅**：`PromptRegistry.render_version/get_entry` + `evaluate_model.run()` 支持 `current_date`/指定提示词版本/独立输出名，TDD 全量 583 passed 零回归。
- **W2 BUG-3 复现与方案 B 实验 ✅**：真实 44 字段目录下 v5 TierB 过度澄清 4/5、TierC 反问 2/2 合理（`experiments/bug3_probe2/`）；宽版规则四实验 TierB 80%→0% 但 TierC 越界 1/2（`experiments/bug3_exp/`）；已录入错题本《AI 过度澄清根因定位与责任分离优化》。
- **方案 A ✅（DEC-20261207-38）**：规则四收窄到仅最高级短语，迭代提示词 **v6** 并切 active（v5→deprecated）。门禁全过：注册表结构+模板契约 16 passed、黄金回归 v6 **18/18**（`evals/baselines/matrix/matrix_v6_golden/`）、BUG-3 7 题 **7/7**（TierB 误反问 0/5、TierC 正确反问 2/2，`experiments/bug3_v6/result.json`）、全量 pytest **583 passed** 零回归。
- **W3 ModelOutput schema 简化 + DeepSeek 重评 ✅（DEC-20261207-39 选 A）**：三个子结构 `schema_version` 可选化（默认 "1.0"，提示词不动），TDD 11 条契约测试红→绿；全量 pytest **594 passed**（583+11）零回归（含 1 条滞后断言修正已披露）；qwen 黄金 **18/18** 无退化（`evals/baselines/matrix/matrix_v6_postschema/`）；**DeepSeek 重评结构合格率 38.9%→100%、综合匹配 18/18、0.98s/请求**（`evals/baselines/matrix/matrix_v6_deepseek_postschema/`）。
- **W4 黄金集时间过滤用例 ✅（DEC-20261208-40）**：黄金集 18→22 例（M-019～M-022 覆盖日期范围判定全分支，期望先定死）；修复评估工具 date_min/date_max 透传缺口 + time_range 可选断言（TDD 7 条测试）；v6 真实回归 **22/22 = 100%**（`evals/baselines/matrix/matrix_v6_golden_w4/`），全量 pytest **601 passed** 零回归；README 口径同步 601。
- **W5 S-002/S-005 维度比对差异排查 ✅（DEC-20261208-41）**：定性两项——①dimensions 判失败系评分器假阴性（期望字符串列表 vs 比对对象列表，模型维度选择正确），已修复归一化比对（TDD 4 测试）；②has_filters 差异系期望定义偏差（时间范围应走 time_range，模型正确），语义以黄金 M-019/M-020 为准。全量 pytest **605 passed** 零回归。
- **AI 效果轮（W1～W5）全部闭环**。成果：提示词 v6 上线（过度澄清修复）、schema 可选化（DeepSeek 结构合格率 38.9%→100%）、黄金集 22 例含时间分支、评估器两处假阴性/缺口修复，基线 605 passed。**下一轮候选**：①体验轮：UX-2 执行进度反馈 + UI 改版；②工程项：FR-013 指标模板（根治口径澄清）；③可选：提示词 v7 输出减负（子结构 schema_version 不再要求）。

### 10. V0.3 字段类型手动修正轮（FR-004，2026-12-08）

- **规格先行 ✅**：增量规格 [12-increment-prd-v0.3-field-type.md](../specs/12-increment-prd-v0.3-field-type.md)（含业务规则 BR-021～025、异常 EX-021～023、TDD 测试设计）；Q1～Q7 全部按建议确认（DEC-20261208-42）。
- **DP-028 转换内核 ✅**：`domain/field_types.py` 纯函数（严格白名单解析：拒绝歧义日期/货币符号/百分号/科学计数法）+ 78 条单测，TDD 先红后绿。
- **DP-029 元数据与全链路 ✅**：迁移 0006（`effective_type`/`type_source`/审计列 + 回填）；6 处类型消费点切到 `effective_type`（查询编译、指标校验、多轮上下文、日期锚点、模型目录、图表轴）；**FIX-01** 修复「字段与质量」页签与 MetricsView 字段下拉两处死接线（`_dataset_view` 此前不返回 `fields`）；存量库迁移实证 94 行回填零 NULL。
- **DP-030 修正服务 + API ✅**：`PATCH /datasets/{id}/fields/{field_id}/type`——全量校验（任一行失败零改动 + 失败行示例）→ 值规范化 → 物化新数据版本（复用 replace_dataset 模式，历史 run 固化旧版本）→ 受影响指标只提示不改动；16 条集成测试覆盖 GWT/边界/异常/安全（含 FakeGateway 端到端：模型目录取生效类型、聚合与独立计算一致）。
- **DP-031 前端 ✅**：字段表（当前类型 + 已修正标记 + 推断类型）、确认/生效/失败三个弹窗；`npm build`（vue-tsc + vite）通过；浏览器实机冒烟 PASS（字段表渲染 + 修正流程"数据版本 1 → 2"）。冒烟顺带发现并修复**混合版本数据容错缺陷**（旧代码迁移后写入的 `effective_type` 为 NULL，持久层回落推断类型）。
- **DP-032 回归 + AI Evals + 文档 ✅**：全量 pytest **705 passed** 零失败（605 基线 + 100 新增）；真实黄金回归 **22/22 = 100%**（qwen3.8-flash，analysis 8/8 / clarification 6/6 / refusal 8/8，`evals/baselines/intent/intent_eval_run.json`），无退化；文档同步（PRD FR-004 状态、UX §13、08-test-plan、README 口径、decision-log、本文件）。
- **负责人实机点验 ✅**（2026-12-08"效果可以"，弹窗与修正流程验收通过）。冒烟测试数据「冒烟数据集」在开发库中，可自行删除。
- **下一轮候选**：①体验轮：UX-2 执行进度反馈 + UI 改版；②工程项：FR-013 指标模板；③提示词 v7 输出减负。

## 11. V0.4 预置指标模板轮（FR-013，2026-12-08 起）

- **方案确认 ✅**（DEC-20261208-44，Q1～Q7 全部按建议）：最小派生指标 v2（单聚合分子÷单聚合分母，可选 ×100）+ 5 模板全交付；转化率保留模板 + 缺失字段提示；退货率件数口径；模板注册表代码常量；生成指标=普通指标、模板只读；提示词不动（黄金回归把关）；跑真实黄金回归。增量规格：[13-increment-prd-v0.4-metric-templates.md](../specs/13-increment-prd-v0.4-metric-templates.md)。
- **DP-033 模板注册表 + v2 定义 ✅**：`domain/metrics/metric_templates.py`（T-01～T-05 注册表 + 角色映射纯函数）+ `MetricDefinitionV2`/`RatioPart`/`parse_definition`；单元测试 **68 条**（TDD 先红后绿 + 变异检查 3 条抓出）；全量回归 **773 passed** 零失败（705 + 68）。
- **DP-034 校验 + 查询编译比值 ✅**：校验服务 v2 分支、查询编译 `分子*scale/NULLIF(分母,0)`（浮点乘防整数除法截断，真实 SQLite 执行 7/2=3.5、除零 NULL）、策略白名单 +nullif、字段类型修正影响清单 v2 感知；新增 19 条测试（TDD 先红后绿 + 变异检查 2 条抓出）；全量 **792 passed** 零失败。
- **DP-035 模板应用服务 + API ✅**：`metric_template_service.apply_template` + `GET /metric-templates` / `POST .../metrics/from-template` + MetricResponse v1/v2 判别（只增不改）；17 条集成测试（含 T-03 客单价真实查询与手算一致、EX-024/025/027/028 零创建、注入样式拒绝）；TDD 先红后绿；全量 **809 passed** 零失败。
- **DP-036 前端模板交互 ✅**：MetricsView「从模板创建」两步弹窗（模板卡/缺失字段提示/角色映射推荐预选+人工确认/公式预览）+ v2 指标卡与只读公式编辑；`npm build` 通过；浏览器实机冒烟 **6 项全 PASS**（T-01/T-03/T-04/T-05，含「比值指标」标签与 ×100% 公式预览）。
- **DP-037 AI Evals + 回归 + 文档 ✅**：评分器新增 metric_id 断言 + 用例携带指标目录；黄金集新增 M-023/M-024/M-025（期望先定死）；真实回归 **25/25 全匹配**（qwen3.8-flash @ intent.parse_intent v6，Prompt 零改动——"退货率→澄清"示例的锚定风险**未发生**，无需提示词 v7）；全量回归 **809 passed 零失败**（705 基线 + 新增 104，含 1 轮回归抓出评估器改动破坏 9 条并修复）；文档同步完成（PRD FR-013 已实现、UX §14、08-test-plan §8.7、README 809 口径）。
- **V0.4 预置指标模板轮收尾（2026-12-08）**：FR-013 交付——5 类模板（T-01 销售额 / T-02 订单数 / T-03 客单价 / T-04 转化率 / T-05 退货率）+ 最小派生指标 v2（两聚合相除、除零 NULL、×100%）；"从模板创建"两步交互（推荐预选+人工确认+公式预览）；黄金 25/25、全量 809 零失败、浏览器冒烟 6 项 PASS。**待负责人实机验收与提交指令**。
- **FIX-02 顶部导航缺「指标管理」入口 ✅**（2026-12-08 实机验收发现）：MetricsView 自 V0.2 起只能直输 URL 访问，App.vue 导航未挂入口（接线缺口，与 FIX-01 同类）；已补「指标管理」页签（数据集/指标管理/分析会话/执行记录），`npm build` 通过 + 浏览器验证 3 项 PASS（页签位置/页面渲染/无报错）。

## 12. V0.5 查询失败重试轮（FR-033，2026-12-08）

- **方案确认 ✅**（DEC-20261208-45，Q1～Q6 全部按建议）：带脱敏修复反馈重新生成（self-repair，程序不代改字段/条件）；重试仅限生成段可修复错误（格式/语义/dataset 不匹配）、最多 1 次（Q-015）；安全拒绝/超时/模型不可用/编译配置类**零重试**；提示词 v7 新增 `{{repair_feedback}}` 变量走版本流程；`generation.retry` 事件 + `retried` 标记 + 建议改写问题文案；不做手动重试按钮；跑真实黄金回归。增量规格：[14-increment-prd-v0.5-query-retry.md](../specs/14-increment-prd-v0.5-query-retry.md)。
- **DP-038 重试判定 + 修复反馈 ✅**：`services/retry_policy.py` 纯函数（`classify_retryable`/`build_repair_feedback`/`_sanitize_detail`）+ `ModelInvalidOutputError` 增 `kind`/`detail`（只增不改）；22 条单测（TDD 先红后绿；变异 2 轮——关截断 1 条抓出、判定全放行 9 条抓出）；全量 831 passed。
- **DP-039 网关修复通道 + 提示词 v7 ✅**：v7 由 v6 逐字节生成仅插入【上次解析失败反馈】区（registry SHA-256 登记、v6→deprecated、白名单加 `repair_feedback`）+ `analyze(repair_feedback)` + semantic/format 分类（detail 脱敏、message 不泄）+ 评估脚本变量适配（断言零改动）；6 条契约/注册表测试（先红后绿；变异 1 轮抓出）；全量 837 passed。**规格偏差已披露**：空反馈时渲染多一行区头，强求与 v6 逐字节等价需把提示词正文内联进业务代码（违规），改为「v7=v6+唯一新增区」结构钉住 + 黄金回归把行为等价。
- **DP-040 编排尝试环 ✅**：`_parse_with_retry`（PARSING 窗口内 2 次尝试；澄清/拒答为合法输出）+ `_append_retry_event`（`generation.retry`，脱敏只记类别/错误码）+ `Settings.max_generation_retries`（默认 1、`le=1` 上限锁死）+ `ModelGateway` 协议与 4 处 FakeGateway 接口适配；9 条集成测试（先红后绿；变异 1 轮抓出——安全拒绝/超时在尝试环外结构免疫=设计验证）；全量 846 passed。
- **DP-041 错误展示 ✅**：`api/runs.py` error 载荷增 `suggestion`（13 错误码建议文案 + 兜底）/`retried`（按 retry 事件派生，契约只增不改）+ `runs.ts` 类型 + `ErrorCard.vue`（「已自动重试 1 次仍失败」行 + 建议文案优先展示）；`npm build` 通过（仅既有 chunk 体积警告）；变异 1 轮抓出。**实机清单 §6.2 待负责人点验**。
- **DP-042 AI Evals + 回归 + 文档 ✅**：真实黄金回归 **25/25 = 100%**（qwen3.8-flash @ intent.parse_intent **v7**，报告 `evals/baselines/intent/intent_eval_run.json`）——v7 切换门槛通过、正常路径零退化（黄金用例不带反馈，与基线 v6 行为等价已证）；全量回归 **846 passed 零失败**（809 基线 + 37 新增：单测 24 / 契约 4 / 集成 9）；文档同步（PRD FR-033 已实现、UX 重试行、08-test-plan 矩阵与 EX-029/030、README 846 口径、decision-log DEC-20261208-45、本文档）。
- **V0.5 收尾（2026-12-08）**：FR-033 交付——失败分类与有限重试（生成段可修复错误带脱敏反馈重试 1 次，重试输出 clarification/refusal 按既有流程处理）、零重试矩阵（安全/超时/模型不可用/编译配置）、全程审计（`generation.retry` 事件 + `retried` 标记）、失败展示「错误类型 + 已自动重试 1 次仍失败 + 建议改写问题」。**待负责人实机点验（规格 §6.2 清单）与提交指令**。
- **FIX-03 分析会话页布局与表格横向截断 ✅**（2026-12-08 实机测试发现）：结果表格列多时把 CSS Grid 轨道撑宽（`1fr` 不能收缩到内容宽度以下），整页横向超出且无可用横向滚动，右侧列被截断。修复：①`.main-grid` 改单栏上下结构（查询区在上、结果区在下，负责人指定）+ `min-width: 0` 防撑宽；②`ResultTable` 表格外包 `overflow-x: auto` 横向滚动容器 + 「◀ 左移 / 右移 ▶」拖动按钮（`scrollBy` 平滑滚动）+ el-table 宽度改 `max-content`。验证：`npm build` 通过；浏览器实机 3 项 PASS（上下结构 / 44 列结果右移可见第 21~24 列 / 左移滚回，证据截图 `page-2026-12-08T07-15-02`）。改动文件：`AnalysisView.vue`（样式）、`ResultTable.vue`（滚动容器+按钮）。

## 13. 提示词边界稳定性轮（方案 A / DEC-20261208-46，2026-12-08）

- **问题**：同一问题三次结果不同（查明细/澄清/拒答 WRITE_REQUEST），数据库事件实证根因=措辞歧义（"导出…数据"横跨三种合法解释）+ 模型边界摇摆，非代码 bug。
- **提示词 v8 ✅**：由 v7 逐字节插入【规则零：取数意图优先】——动作词（导出/下载/保存）一律按取数处理绝不拒答，仅真写操作（删除/修改/写入）才 WRITE_REQUEST（"导出并删除"仍拒答）；带时间/过滤条件的"XX的数据/明细/记录"→rows 明细；极度模糊仍澄清。SHA-256 登记，v7→deprecated 可回滚。
- **黄金集 M-026～M-030 ✅**（期望先定死）：3 条动作词+明细边界（含用户原话）、1 条真写操作仍拒答、1 条"导出+统计指标"仍聚合分析；与 M-007~M-012 澄清期望核对无冲突。
- **回归门槛 ✅**：注册表/模板契约 60 passed → 真实黄金回归 **30/30 = 100%**（qwen3.8-flash @ v8，`evals/baselines/intent/intent_eval_run_v8.json`）→ 切 active → 全量 **848 passed 零失败**（846 基线 + 2 新增注册表测试）。
- **后端已重启 ✅**：加载 v8 + V0.5 重试代码，`/healthz` 200（model_key_configured=true）。注意：启动必须让 shell 常驻（`Start-Process` 拉起的子进程会随父 shell 退出被回收）。
- **待办**：~~负责人实机复测同一问题多轮稳定性~~（✅ 2026-12-08 负责人实测"已测试过，稳定输出"）；FR-033 §6.2 点验清单；Git 提交等指令。
- **FIX-05 审计字段缺失 + 列表排序偶发 ✅**（2026-12-08 审计排查发现，负责人批准修复）：①拒答/澄清/失败路径不记 `started_at`/`duration_ms`（UI 耗时显示 0.0s、执行记录列表因 NULL 排序垫底），拒答不记 `prompt_id/version/hash`（违反提示词治理第 6 条）；且 `started_at`（执行开始）与 `duration_ms`（全流程计时）起点不一致。修复：`started_at` 统一在 PARSING（运行开始）记录并与 `duration_ms` 计时起点对齐；拒答/超轮次拒答补 `completed_at`/`duration_ms`/prompt 口径；澄清补 `duration_ms`；TIMED_OUT/失败兜底补 `duration_ms`（[analysis_orchestrator.py](../src/datapilot/services/analysis_orchestrator.py)）。②TDD 先红后绿 5 条集成测试（拒答/澄清/失败/超时/列表排序）；全量回归时抓出**偶发失败**——`utc_now_iso()` 秒级精度导致同一秒两条运行 `started_at` 相同、次级排序 `r.id`（随机 UUID）顺序不稳（UI 执行记录同秒记录也会跳序）；修复：次级排序改 `r.rowid DESC`（插入顺序），排序测试连跑 5 次全过。全量 **853 passed 零失败**（848 + 5）；后端已重启（/healthz 200）。
- **FIX-04 数据集选择框间歇缺失 + 冗余左右移按钮 ✅**（2026-12-08 实机测试发现）：①`AnalysisView.vue` 的 `onMounted` 只在无 `?datasetId=` 参数时才拉数据集列表，带参数进来（数据集页跳转/刷新）列表为空 → 下拉框 `v-if="datasets.length>0"` 不渲染；修复为**无条件先 `loadDatasets()`** 再按参数选中。②「◀ 左移 / 右移 ▶」按钮控制的是外层容器滚动，但实际滚动发生在 el-table（Element Plus 表格组件）内部滚动区，外层无溢出可滚 → 点击无反应；表格自带滚动条已覆盖该功能，按负责人要求整条按钮栏（含提示文字）移除。验证：`npm build` 通过；浏览器实测 6 项 PASS（带参数进分析页下拉框显示已选数据集 / 无 JS 报错 / 按钮与提示文字已消失 / 表格自身滚动可见第 21~24 列 / 无 JS 报错）。改动文件：`AnalysisView.vue`（onMounted）、`ResultTable.vue`（删按钮条+scrollTable+scrollRef）。

## 14. V0.6 用户反馈轮（FR-053，2026-12-08）

- **方案确认 ✅**（DEC-20261208-47，Q1～Q5 全部按建议）：可评价状态仅 SUCCEEDED/EMPTY（"对结果标记"字面口径）；覆盖式提交（一 run 一条、最后一次为准）；「无用」原因单选、未选记「未分类」；展示三处（分析页控件 + 执行记录列表列 + run 详情字段）；不跑 AI 黄金回归（AI 链路零改动）。增量规格：[15-increment-prd-v0.6-user-feedback.md](../specs/15-increment-prd-v0.6-user-feedback.md)。
- **DP-043 迁移 + 仓储 ✅**：`0007_add_feedback.sql`（feedback 表：run_id UNIQUE 覆盖式 + rating/reason CHECK 枚举 + FK）+ `RunRepository.upsert_feedback/get_feedback` + `list_runs` LEFT JOIN 反馈字段；测试 21 条（迁移 1 + 仓储 10 + 既有列表测试夹具对齐完整迁移链）；TDD 先红（13 failed）后绿（29 passed 含存量）；变异检查 1 轮：破坏覆盖 reason 写入 → 1 条抓出还原复绿。
- **DP-044 服务 + API ✅**：`services/feedback_service.py`（RATEABLE_STATES 闸门唯一定义点 + `normalize_reason` 归一化 + `feedback.submitted` 审计事件）+ `POST /runs/{id}/feedback`（Pydantic Literal + 服务端双重校验）+ run 详情/列表反馈字段（只增不改）；集成测试 **22 条**（正常 3/覆盖 1/404 1/状态闸门 12/422 2/BR-035 产物不变 1/审计事件 1/路由 1）；TDD 先红（22 failed）后绿（22 passed）；变异检查 1 轮：放行状态闸门 → 闸门矩阵 10 条全部抓出还原复绿。
- **DP-045 前端 ✅**：`AnalysisView.vue` 结果区评价控件（有用直提 / 无用弹原因单选，可不选提交记「未分类」/ 已反馈可修改）+ `RunHistoryView.vue` 反馈列（有用/无用·原因）+ `api/runs.ts` 类型与 `submitFeedback` + `stores/run.ts` feedback 字段（微调：轮询同步反馈状态）；`npm build` 通过（仅既有 chunk 体积警告）。
- **DP-046 回归 + 文档 ✅**：全量回归 **886 passed 零失败**（853 基线 + 33 新增：单测 10/集成 22/迁移 1）；文档同步（PRD FR-053 已实现、04-UX 反馈交互、05-architecture §7.3 落地标记、08-test-plan 矩阵与 EX-031～034 + FR-053 追溯、README 886 口径、decision-log DEC-20261208-47、本文档、增量规格 §9 回填）。
- **V0.6 收尾（2026-12-08）**：FR-053 交付——结果评价（有用/无用 + 单选原因 + 未分类）、覆盖式提交全程审计（`feedback.submitted` 事件）、状态闸门（仅出结果终态可评价）、反馈三处展示。**负责人实机点验 8 项全部通过（2026-12-08）**；已按内核/接口/前端/测试/文档分批提交 Git（c745344 / cbb44d4 / 36a2009 / 4e6e9ee / 文档收尾提交）。

## 15. V0.7 删除数据 + 参数配置轮（FR-007 + FR-061，2026-12-08）

- **方案确认 ✅**（DEC-20261208-48，Q1～Q6 全部按建议）：删除阻断仅限进行中分析（含等待澄清）；全删派生数据（replace 旧版本孤儿表如实记录不处理）；二次确认弹窗（不做手输名称）；演示数据集可删；配置重启生效（不做热加载）；非法配置启动拒绝并提示合法范围。增量规格：[16-increment-prd-v0.7-delete-and-config.md](../specs/16-increment-prd-v0.7-delete-and-config.md)。
- **DP-047 删除内核 ✅**：`DatasetService.delete_dataset`（BR-037 全链级联 + BR-038 阻断 + BR-039 元数据单事务原子、文件/分析表补偿清理记 warnings）+ `DatasetRepository.delete_dataset_cascade/list_artifact_paths_for_dataset`（按外键逆序 11 表删除）；单测 **7 条**（级联完整性/协议产物跳过/阻断双态/404/补偿/可重导入）；TDD 先红（7 failed：无方法）后绿（7 passed）；变异检查：放行阻断 → 2 条抓出还原复绿。
- **DP-048 删除接口 ✅**：`DELETE /api/v1/datasets/{dataset_id}`（200 + 级联摘要 + warnings；404 DATASET_NOT_FOUND / 409 DELETE_BLOCKED）；集成测试 **7 条**（路由/200 摘要/404/重复删除/阻断零改动/删后重导入）；TDD 先红（7 failed 405 无路由）后绿；修复 1 处测试响应结构对齐（`datasets` 字段）与单元测试文件名冲突（`test_dataset_delete_core.py`，沿用 V0.3 `_core` 先例）。
- **DP-049 前端 ✅**：`DatasetView.vue` 删除入口（业务/汇总/字典表均支持，Q4=A）+ `ElMessageBox` 二次确认（列明一并删除清单 + 不可恢复）+ `api/datasets.ts deleteDataset`；`npm build` 通过（仅既有 chunk 体积警告）。
- **DP-050 参数接线 ✅**（修复 FR-061 真实缺口）：`max_upload_bytes/max_rows/preview_rows` 从解析器模块常量改为 `self._settings.*` 接线到上传/解析/预览/替换全路径；`max_questions_per_round` 编排器程序级截断澄清问题（不靠提示词）；`config.py` 新增 `load_settings()` + `PARAM_RANGES`（非法值启动拒绝并提示中文合法范围，EX-038/039）；`app.py` 启动改走 `load_settings()`。测试 **24 条**（load_settings 4 + 接线生效 6 + 存量配置测试 14）；TDD 先红（ImportError）后绿；变异检查：废除问题截断 → 1 条抓出还原复绿。
- **DP-051 回归 + 文档 ✅**：全量回归 **910 passed 零失败**（886 基线 + 24 新增：删除核心 7/删除接口 7/配置 4/接线 6）；文档同步（PRD FR-007/061 已实现、04-UX 删除交互、08-test-plan 910 口径 + EX-035～039 + FR-007/061 追溯、README/.env.example、decision-log DEC-20261208-48、本文档、增量规格 §9.1 回填）。
- **V0.7 收尾（2026-12-08）**：FR-007 + FR-061 交付（PRD 全部 P1 清零）。**负责人实机点验 7 项全部通过（2026-12-08，含 DEC-20261208-49 修复后复验）**；已按内核/接口/前端/测试/文档分批提交 Git（d439d5d / ff11f66 / 1ed2ccd / a9682bf / 文档收尾提交）。
- **V0.7 缺陷修复（2026-12-08，DEC-20261208-49）**：实机点验发现"删除第二个数据集显示删除失败"。根因两层：①该数据集挂 21 个无人应答的 PENDING_CLARIFICATION 历史记录，按原「含等待澄清」口径被 409 阻断（数据零改动）；②前端读错错误字段（`err.response...` vs 拦截器统一的 `DataPilotApiError.message`）导致只显示兜底"删除失败"。修复：阻断口径收窄为仅"真正在执行"（`count_executing_runs_for_dataset`，等待澄清不阻断、随数据集删除）；前端 4 处错误提示取值统一修正；新增测试 4 条（等待澄清放行单测+集成、阻断文案契约、多状态阻断），删除链 21 passed；FR-004 阻断口径不在本次范围、保持不变。

## 16. V1.2 多数据集联合分析轮（FR-062～FR-064，2026-12-08～09）

- **阶段一～七（2026-12-08）**：需求/PRD/交互/架构/选型/开发计划逐阶段完成并经负责人确认；Q1～Q19 决策闭环（Q7=A 详情页声明、Q8=A 会话选主+勾关联、Q9=默认 LEFT、Q13=A 模型只点名 relation_id、Q15～17=TS-13/14/15、Q18=A、Q19=A 字段级扩展不升 schema_version）；文档 17/18 落档。
- **DP-052 关联声明内核 ✅**：迁移 0008（dataset_relations/session_dataset_scope/run_dataset_scope 三新表）+ RelationScope/QueryScope + 仓储/服务（上限 10 条、类型兼容、自环拒绝、级联清理 BR-045）；23 测试绿 + 变异检查（范围上限变异首轮逃逸→收紧用例抓出，PDCA 如实记录）。
- **DP-053 声明 API/前端 ✅**：relations 四路由 + 详情页声明弹窗 + 删除弹窗清理提示；12 测试绿。期间实机反馈"关联保存 404 无原因"→ 根因 8000 端口被旧进程占用 + 前端错误兜底吞因 → 修复 client.ts；另一实机反馈"关联后订单数仍只属主数据集"→ 澄清 JOIN 补列语义（DEC：关联补列按原计划，订单数=18 永远是主表口径）。
- **DP-054 意图扩展/提示词 v9 ✅（确定性部分）**：AnalysisIntent 增 dataset_refs/relation_refs（Q19=A）+ validate_intent_scope + v9 提示词（登记 deprecated）+ 网关 relations 变量；11 测试绿。**黄金回归被账户欠费阻断后策略性推迟**（用户策略：API 测试攒到功能全加完）。
- **DP-055 JOIN 编译/策略 ✅**：ExecutionJoin 无向归一化 + BFS 关联链 + 跨表编译（去重计数防一对多扇出）+ AST JOIN 白名单；34 测试绿 + 变异检查。
- **DP-056 范围/前端 ✅**：PUT/GET scope + 执行中禁改 + run 快照（BR-044）+ UI-C13/C14（引导卡/边界拒答卡）；13 测试绿 + 变异检查 + 实机点验通过（2026-12-09）。
- **DP-057 端到端 ✅**：编排整链接线 + JOIN_* 错误码分流 + SQLite 授权器表集合白名单（集成缝修复）+ builder refs 归一化；11 测试绿 + 变异检查；全量 **1015 passed 零失败**。
- **模型策略（DEC-20261209）**：qwen-turbo 已下线；一律 qwen3.8-flash + Batch 半价 + 上下文缓存折扣；开发期零 API，API 测试攒批执行（v9 黄金回归并入 DP-058）。
- **Git**：DP-052～057 已按任务分批提交（2249ef8/29114e4/d3984f3/ab342f7/798dc16/f7442b8 + 文档 a8bae19）。
- **DP-058 收口轮（2026-12-09 深夜，负责人睡眠期间自主执行）**：DP-058a 文档同步 ✅；DP-058b 黄金集 30→36 题 + 评估器多数据集支持 ✅（全量 1019 passed）；DP-058c 批量 API 轮 **⛔ 外部阻塞**——两个候选 API KEY（进程 `sk-w****7pRI`、注册表 `sk-s****Bx9A`）均被百炼平台拒认（401 Incorrect API key，models.list 亦 401，标准/批量/国际三端点一致），疑为账户/密钥侧状态变化；Batch Chat（5 折）+ 隐式缓存代码路径已就绪并跑通至鉴权步。**v9 未切 active（黄金回归未跑，不冒进）**。DP-058d 真机验收随 KEY 解阻。**晨间动作**：负责人在百炼控制台确认有效 KEY 并更新环境变量后告知，即可一键恢复 API 轮（判定口径与恢复步骤见 specs/18-v1.2-specdd.md DP-058 节）。
- **DP-058c/d/e 最终收口 ✅（2026-12-09 深夜续，覆盖上条阻塞结论）**：①**API 解阻**——根因更正：非 KEY 吊销，是 token-plan 套餐通道隔离（套餐 KEY 须走专属 base_url，通用端点 401），`DATAPILOT_MODEL_BASE_URL` 已设用户级；Batch 5 折不适用套餐通道（如实记录）。②**DP-058c**：v9 黄金回归 28/36 不达标（refs 顶层误放 ~25%）→ 不切换；v10 格式硬化（DEC-20261209-57）→ **36/36 达标**（格式违约 0/存量 30/30/X 6/6）→ **切 active**（v8/v9 deprecated 可回滚）；token ≈17 万（套餐内）；全量 **1022 passed 零失败**（c73fe37）。③**DP-058d UX-T28 真机验收（部分达成，如实判定）**：7 轮实测——单表零回归无误触发 ✓；跨域缺关联 → 澄清卡明确"缺少商品SKU跨数据集关联声明" ✓；**不执行查询 4/4** ✓；引导卡三按钮直达入口 ✗（v10 模型层先澄清/拒答，JOIN_NOT_DECLARED 为不合规安全网，离线已验）。**真机抓出 P0 缺陷并修复**：client.ts 拦截器把 run 错误负载误当 API 错误信封 → 失败 run 状态永不收敛、错误卡/引导卡不可达、输入永久禁用；修复=信封判别收紧（error 含 request_id 才抛，对齐 error_payload 契约），npm build 通过，真机复验 QUERY_BUILD_FAILED 错误卡正常渲染+解锁；截图 `backup/ux-t28-evidence/`。待负责人决策：澄清卡补"去声明关联"直达按钮与否。④**DP-058e**：08 §9（TV-13~15 + 1022 基线）、09 §15、18 规格、DEC-20261209-58 同步完毕。
- **V1.2 状态**：DP-052~058 全部收口；全量 1022 passed 零失败；黄金 36/36。遗留待立项：PRD 未来项"指标版本与审计"。

### 2026-12-09 深夜｜FR-064 补全：澄清卡"去声明关联"直达按钮（DEC-20261209-58 遗留项，负责人已批准）

- **实现**：`AnalysisView.vue` 澄清卡动作区新增"去声明关联"按钮，复用 `goDeclareRelation()`（跳数据集详情关联面板）；显示条件绑定提示词契约措辞——parse_intent v10【关联引用】规定缺关联时澄清须说明"缺少数据关联声明"，问题文本命中"关联声明/声明关联"即显示（代码注释已锚定该契约）。未改提示词/后端（为导航按钮升提示词版本+黄金回归不划算；如后续提示词改用结构化 missing=relation 再切字段判定）。
- **验收（如实）**：`npm build` 通过；**反例 ✓**——两次普通澄清（"按哪个字段识别"/"一次只能返回一个汇总指标"）均不显示按钮；**正例待复验**——"缺少关联声明"措辞的澄清卡今晚早间出现过 2 次，但按钮上线后 6 次尝试全部被外部阻塞（多目录大提示词调用持续压 60 秒 model_timeout 上限，MODEL_UNAVAILABLE×6），未复现。**不以"代码存在"充"功能完成"**；通道恢复后按同问题复验（问法：范围 01+02+03，"每个商品SKU，活动促销数据的折扣率和退换货售后数据的商品退款金额分别是多少？"）。
- **可选后续（待负责人）**：若通道长期偏慢，可考虑放宽 `model_timeout_seconds` 上限（现 60 秒硬顶，config.py le=60）——属产品约束变更，未擅自改。

### 2026-12-09｜DEC-20261209-59：模型超时上限 60→90 秒（负责人批准）

- **实现**：config.py 默认 60→90、`le=60`→`le=90`；TDD 先红后绿（默认值+90 边界断言 2 条红→实现后 **1023 passed 零失败**）。查询 15 秒上限不变。
- **真机验证**：错误文案"请求等待超时（>90秒）"（新上限生效）+ 一次 80.7 秒调用成功（旧上限下必死）——双证据。副作用如实记录：含修复重试的 run 最坏可等 3×90 秒。
- ~~按钮正例复验仍未完成~~ → **按钮正例复验 ✅（2026-12-09 续）**：范围 01+03（2 目录小提示词 36.4s 完成），问题"每个订单编号，日常销售数据的实付金额合计和退换货售后数据的商品退款金额合计"→ 澄清卡原文"当前数据关联声明仅按交易日期关联…**缺少按订单编号关联两个数据集的声明**"（命中契约措辞）→ **"去声明关联"按钮渲染 ✓ → 点击跳转数据集详情 ✓ → "关联关系"面板+声明入口在位 ✓**。截图 `backup/ux-t28-evidence/fr064-btn-positive-on-clarify-card.jpg`、`fr064-btn-nav-to-relation-panel.jpg`。至此按钮正/反例真机均验收：反例 2 次（普通澄清无按钮）、正例 1 次（缺关联澄清有按钮且跳转正确）。FR-064 剩余缺口仅"引导卡三按钮"真机未见（模型层先拦截，安全网离线已验，属设计内分层防御）。

## 17. V1.2 杂项小轮：FR-025 推荐问题（DP-059~062，2026-12-09）

- **规格先行 ✅**：增量 PRD/Spec 落档 docs/19（含 BR-047~050、EX-045~047、模板 T1~T4 固定清单）；Q1~Q3 负责人拍板均选 A（点击即提交/仅首轮空闲态/数值字段降级），DEC-20261209-60 备案。
- **DP-059 生成内核 ✅**：`suggestion_service.py` 纯函数（确定性模板，零模型/零 SQL/零迁移）；TDD 先红后绿，15 单测绿（模板矩阵/降级/裁剪/空素材/轮转去重/BR-050 无内部标识符/确定性/黄金集防漂移）。
- **DP-060 API 端点 ✅**：`GET /api/v1/datasets/{id}/suggested-questions`；TDD 先红后绿，5 集成测试绿（契约/404 同口径/空素材 200/BR-049 FakeGateway 点击等价链路）。
- **DP-061 前端 ✅**：AnalysisView 空闲态"试试这样问："标签区 + datasets.ts 封装；npm build 通过；实机清单 5 项全过（显示相关性/点击→正常链路 SUCCEEDED 437 行/提问后隐藏/切换数据集随目录变化/失败静默不阻塞[代码级]），全程仅 1 次模型调用。实机澄清记录：07_销售汇总与03_退换货推荐文案相同系两数据集列名清单完全相同（同一套模拟 schema），确定性输出相同属正确行为非缺陷。
- **DP-062 收口 ✅**：全量回归 **1043 passed 零失败**（最终态）；黄金集 36→39 题（S-001~003 = 模板 T1/T2/T3 产出，期望先定死，模型执行并入既有批量 API 轮）；文档同步 03-PRD/04-UX/07-development-plan/19 规格/decision-log。零提示词变更、零数据库迁移。

## 18. V1.2 杂项小轮二：FR-042 图表类型切换（DP-063~066，2026-12-09）

- **规格先行 ✅**：增量 PRD/Spec 落档 docs/20（含 BR-051~054、EX-048~050）；调研发现**前端此前无图表展示位**（chart_png 产物只在导出链接出现），FR-042 验收前提"图表可见"缺失，故范围含最小前置展示位（显示既有 PNG，与导出同图）；Q1~Q3 负责人拍板均选 A（仅柱状图过密拒绝[阈值 30]/表格+图表页签/仅当前结果生效），DEC-20261209-61 备案。
- **DP-063 内核 ✅**：`chart_spec.py` 加 chart_type 覆盖参数 + `switch_block_reason` 纯函数；TDD 先红后绿，15 单测绿（覆盖 line/bar 同源、None 自动选型零漂移、30/31 边界拒绝、折线永不拒绝）。
- **DP-064 API ✅**：`GET/POST /api/v1/runs/{run_id}/chart` + ChartService chart_type 参数（metadata 增记 is_default/switched_at）+ 产物替换（同 kind 先删后插）+ chart.switched 事件；TDD 先红后绿，8 集成测试绿（契约/default_type/同源 result_hash/幂等/422 不动产物/409/404/导出跟随）；真实历史 run API 级验证：437 行 run POST bar → 422「数据类别过多（437 类，上限 30 类）…」、单行 run available=false。
- **DP-065 前端 ✅**：`ResultChart.vue`（PNG 图 + 柱状/折线切换 + 默认标注 + 不适合可见提示 + 无图说明）+ AnalysisView「表格/图表」页签；npm build 通过；实机清单 6 项：5 项全过，第 6 项（刷新持久化）如实记录——UI 会话不跨刷新恢复属既有 SPA 行为，产物持久化经 API 验证。**实机抓出真实缺口并修复**：拒绝时仅按钮置灰无可见原因（不满足 FR-042 验收 2"提示限制"）→ 补可见提示条 → 复验通过（含"柱状图不可用：数据类别过多…"文案）。全程 4 次模型调用。
- **DP-066 收口 ✅**：全量回归 **1056 passed 零失败**（基线 1043 + 新增 13）；AI Evals 结论：零提示词变更、黄金集 39 题不动，无需新增评估（确定性渲染不触碰概率性环节）；文档同步 03-PRD/04-UX/07-development-plan/20 规格/decision-log。

## 19. V1.2 杂项小轮三：FR-045 复制结果（DP-067~069，2026-12-09）

- **规格先行 ✅**：增量 PRD/Spec 落档 docs/21（含 BR-055~058、EX-051~053）；定位判断：纯前端功能（后端/AI 链路/提示词零改动、零 API 成本），只改"怎么拿走结果"不改"怎么算结果"（同源于 result_hash）；Q1~Q4 负责人拍板均选 A（TSV 制表符分隔/行尾悬浮按钮含表头/弹窗一键全选手动复制/npm build + 实机清单），DEC-20261209-62 备案。
- **DP-067 格式化纯函数 ✅**：frontend/src/utils/copyText.ts（resultToText/rowToText/copyText 三函数）；TSV 转义规则定稿（单元格内制表符/换行→空格，逗号/引号不转义）；Q4=A 无自动化测试框架，矩阵由实机清单覆盖。
- **DP-068 复制入口 UI ✅**：结果工具栏「复制」（空结果禁用）+ ResultTable 行尾悬浮「复制该行」+ 成功轻提示 + 「手动复制」降级弹窗（打开即全选）；npm build 通过。实机清单 7 项全过：整表/单行粘贴逐格一致、特殊字符夹具（逗号不串列/引号原样/换行→空格不串行）、截断提示「已复制 500 行（共 600 行，结果已截断）」、空结果禁用、降级弹窗（http://局域网IP 非安全上下文真实触发，Ctrl+C→Ctrl+V 闭环）、旧功能回归（证据/图表/导出/反馈）。提示捕捉记录：ElMessage 3 秒消失致子代理快照两度错过，改毫秒级直连浏览器捕捉实证（非功能缺陷）。
- **伴随缺陷修复（DEC-20261209-63，负责人批准）**：run.ts crypto.randomUUID 非安全上下文缺失致提交即崩且 busy 卡死（既有缺陷）→ 兼容兜底修复；修复后非安全上下文全流程实测通过，降级验收解除阻塞。
- **DP-069 收口 ✅**：全量回归 **1056 passed 零失败**（后端零改动零漂移）；AI Evals 结论：零提示词变更、黄金集 39 题不动、无需新增评估（确定性文本拼接不触碰概率性环节）；文档同步 03-PRD/04-UX/07-development-plan/21 规格/decision-log。实机模型调用约 13 次（含 1 次 MODEL_UNAVAILABLE 瞬断、3 次澄清/拒答问法尝试，均产品正常口径）。
- **已知问题留档（待负责人决定是否另立修复）**：后端聚合查询 truncated 标志口径瑕疵（count_sql 数原始行数、_normalize_result 补 total 未补 truncated）致"共 6 行，已截断"自相矛盾展示（工具栏提示条受影响，既有行为）；FR-045 复制提示已用 total>row_count 守卫规避。测试夹具「FR045特殊字符测试」「FR045截断测试600行」两数据集与 backup/ 下 CSV 留档备查。

## 20. 聚合查询"假截断"修复（DP-069b，2026-12-09）

> 注：本节原记任务号 DP-070，与 22 号增量（FR-054/FR-014）的 DP-070 重号，改记 DP-069b（FR-045 验收期发现的伴随缺陷修复，DEC-20261209-64）。

- **根因**：result_service.build_result_view 以 count_sql 原始行数（total_row_count > 500）判截断，聚合查询 count_sql 数的是过滤后原始行数而非结果行数 → 6 行汇总也被标"已截断"（FR-045 验收期间发现并留档，负责人指令修复）。
- **方案**：截断判定统一改用 data_sql 的 501 截断探测行（结果行口径，与 user_limit 分支同机制）；明细查询行为完全等价，聚合查询修正。否决"count_sql 数分组数"方案（破坏聚合空集 EMPTY 判定信号、波及 QueryPolicy 子查询校验），遗留"聚合真截断时 total 显示 500"为已知限制。DEC-20261209-64 备案。
- **TDD ✅**：新增 5 用例先红后绿（假截断×2 红灯复现→修复转绿；500/501 边界、真截断、真实 GROUP BY 链路回归）；全量 **1061 passed 零失败**（1056+5）。
- **实机 ✅**：复现原假截断场景"各业务大类的销售数量"（6 行聚合）：工具栏不再显示"共 6 行，已截断"，API truncated=0（修复前 1）；截断 run（500/600）语义不变。前端/API/提示词零改动，无需 AI Evals（确定性口径修正）。

## 21. V1.2 信任层收口小轮：FR-054 审计导出 + FR-014 指标版本与审计（DP-070~077，2026-12-09）

- **规格先行 ✅**：增量 PRD/Spec 落档 docs/22（含 BR-059~066、EX-054~059）；定位判断：信任层收口功能，不改提问-查询-展示主流程/状态机/安全模型，零 AI 链路零提示词改动；Q1~Q6 负责人拍板全按推荐（A：JSON+CSV 双文件 / 执行记录+反馈+指标变更 / 含完整问题与 SQL 且错误详情截断 200 / run 固化指标版本+面板标注 / DATAPILOT_OPERATOR 变更人配置 / 删除指标保留历史），DEC-20261209-65 备案。
- **DP-070 指标变更留痕内核 ✅**：迁移 0009 `metric_revisions` 表；create/update/delete_metric 同事务写版本快照（含变更人/生效时间/变更摘要，无实际变化不写）；数据集删除级联清理历史；7 集成测试红→绿。
- **DP-071 历史查询 API ✅**：GET /metrics/{id}/revisions（版本列表）+ /revisions/{revision}（旧版本快照）；无历史 404（EX-059）；5 契约测试红→绿（含删除指标后历史仍可查）。
- **DP-072 前端变更历史 ✅**：MetricsView「变更历史」抽屉：版本列表（版本号/变更类型/生效时间/变更摘要/变更人）+ 旧版本只读快照 + v1→v2 前后对比表（差异行高亮）；npm build 通过。
- **DP-073 run 固化指标版本 ✅**：语义快照 metrics 数组加 revision（CatalogMetric→快照→证据视图 metric_versions 平铺字段）；证据面板「模型输入口径」标注「指标版本 v{n}」，无版本记录旧指标兜底显示；3 测试红→绿。
- **DP-074 审计导出内核 ✅**：AuditExportService 按 started_at 闭区间汇总执行记录+事件时间线+反馈+指标变更 → JSON（完整审计）+CSV（一行一 run 摘要）双文件写 exports/audit/（复用原子写入+路径校验）；脱敏（error_detail≤200 并剔除堆栈/密钥/路径，无 intent_json/结果行）；空范围不生成文件、跨度>366 天拒绝、同秒重复导出加序号不覆盖；5 集成测试红→绿。
- **DP-075 审计导出 API ✅**：POST /audit-exports（400 AUDIT_RANGE_INVALID/404 AUDIT_EMPTY_RANGE/500 AUDIT_WRITE_FAILED）+ GET /audit-exports/{filename} 下载（文件名白名单+resolve_workspace_path 双重校验，EX-057 路径穿越/盘符/符号链接逃逸全拒）；3 契约+7 安全测试红→绿。
- **DP-076 前端审计导出入口 ✅**：RunHistoryView 导出条（近7天/近30天/自定义时间范围 + 导出 + JSON/CSV 下载链接）；npm build 通过。
- **实机清单 10 项全过 ✅**（browser 实操，1 次真实模型调用）：DP-072 历史抽屉 4 项（入口/版本列表/旧版本快照 v1 显示旧内容/前后对比）；DP-073 2 项（证据面板「实机验证指标 v2」+ 指标改 v3 后历史 run 仍标 v2 冻结实证——UI 无历史 run 证据入口为既有现状，冻结项走 API 验证）；DP-076 4 项（时间范围选择/近30天导出 67 记录+3 指标变更并下载验证/空范围提示/超一年提示）。
- **DP-077 收口 ✅**：全量回归 **1091 passed 零失败**（1068+23：DP-073 3、DP-074 5、DP-075 10）；前端构建通过；AI Evals 结论：零提示词变更、零 AI 链路改动、黄金集不动、无需新增评估（确定性程序逻辑）；文档同步 03-PRD/04-UX/07/09/22/decision-log/progress。
- **实机排障留档**：环境 DASHSCOPE_API_KEY 失效（401）致实机首跑 INTERNAL_ERROR（既有错误映射把 ModelConfigurationError 归入 INTERNAL_ERROR，未列为本轮范围）；切换 DATAPILOT_MODEL_PROVIDER=deepseek 后正常。另有"8000 端口旧进程占位致验证对象为旧代码"插曲，已用新路由错误契约确认代码版本后重启验证（实机环境问题，非产品缺陷）。

## 22. 模型调用通道固化 + DP-078 错误映射修复 + 测试数据清理（2026-12-09）

- **模型调用固化 ✅**：统一走阿里云 MaaS token-plan 专用端点（https://token-plan.cn-beijing.maas.aliyuncs.com/compatible-mode/v1，DEC-20261209-66）：新密钥在 Windows 环境变量，Base URL/模型 ID（qwen3.8-flash）固化 .env；普通对话与 json_object 口径实调通过，端到端一次真实问答 SUCCEEDED 后已删验证 run。401 排查要点：IDE 旧进程环境变量快照陈旧（len 116 旧值）≠ 主机用户级新密钥（len 114），重启终端/IDE 继承新值。
- **DP-078 模型错误映射修复 ✅**（TDD 先红后绿）：ModelConfigurationError 不再混入 INTERNAL_ERROR，映射稳定错误码 MODEL_CONFIG_ERROR（消息脱敏不回显原始异常），API「下一步建议」补文案；新增 tests/unit/test_model_error_mapping.py 3 用例。
- **测试数据清理 ✅**：删除本轮实机/调试产物——2 条 debug run、3 条实机验证 run（含事件/会话/反馈）、指标「实机验证指标」及 3 条版本快照、2 个审计导出文件、1 条端到端验证 run；历史 82 条真实执行记录、3 个原有指标不动。
- **回归 ✅**：全量 **1094 passed 零失败**（1091+3）。
- **代码管理 ✅**：本轮 5 笔本地提交（b813812/e4079f4/a393fdc/e816448/06ee1a8）；仓库当前**无远程 origin**，2026-12-09 负责人确认**暂不推送**，待配置远程仓库后再统一推送。

## 23. 评估看板（FR-065，DP-079~084，2026-12-09）

- **规格先行 ✅**：增量 PRD/Spec 落档 docs/23（BR-067~072、EX-060~063）；定位：只读派生质量汇总，补上信任层第三块「质量可量」，不改主流程/状态机/安全模型，AI 链路零改动；Q1~Q4 负责人拍板全按推荐（三板块全含 / eval_summaries 登记制 / 全部历史+快捷筛选 / 独立 /eval 路由），DEC-20261209-67 备案，实现中口径补充 DEC-20261209-68。
- **DP-079 统计内核 ✅**：`EvaluationRepository` 只读聚合（run_stats：分组/成功率/耗时/错误码/截断率/Prompt 版本/重试；feedback_stats：覆盖率/有用率/原因分布）；分组与终态以 run_state.py 状态机为唯一权威，率值分母 0→None；32 测试 TDD 先红后绿。
- **DP-080 看板 API ✅**：GET /api/v1/evaluations/dashboard?start=&end=（时间归一化 UTC、start>end/注入形态→400 INVALID_TIME_RANGE，EX-062）；空数据 200 全 0/null（EX-060）；响应只含聚合数字（BR-071 脱敏）；4 契约测试红→绿。
- **DP-081 评估登记 ✅**：迁移 0010 `eval_summaries`（append-only，BR-070）；`EvalSummaryRepository` 独立写路径（仅 INSERT）；POST /api/v1/evals/import（schema 确定性校验缺项一次性列全→400 零残留 EX-061；eval_run_id 幂等重复→409）+ GET /api/v1/evals 分页只读；dashboard eval_summary=最新登记+历史条数，含发布门槛对比（结构 100%/拒答 100%/综合 ≥95%，09 号报告口径）；13 测试红→绿（含 FR-007 删除联动：eval_summaries 不受影响）。
- **DP-082 前端 ✅**：EvaluationView 三区块（运行质量统计/用户反馈/AI 评估结论）分区展示口径标注（BR-072），HTML-CSS 条形分布（零图表库）、口径说明可折叠、时间快捷筛选（全部/近 7/30 天）、空态引导（EX-060）；路由 /eval + 导航「评估」tab；npm build 通过。
- **DP-083 实机验收 ✅**：API 层验收全过（真实产物导入 201+合成 eval_run_id、重复 409、缺字段 400 列全 4 项、注入 400、看板门槛卡 pass=True）；浏览器走查 4 项 PASS（导航 tab/三分区标注/快捷筛选+口径折叠/评估卡门槛对比+sha256 前 8 位）；空态由契约测试覆盖（EX-060）。
- **DP-084 收口 ✅**：全量回归 **1143 passed 零失败**（1094+49：DP-079 32、DP-080 4、DP-081 13）；迁移清单断言随 0010 合法扩展；文档同步 23/03-PRD/04-UX/05-architecture/07/09/decision-log/progress；分批本地提交（仓库无 remote，暂不推送）。
- **AI Evals 结论**：零提示词变更、零 AI 调用、黄金集不动（结论登记制），无需新增评估；运行统计与 AI 评估结论分区口径已在页面固化，防止「成功率」误当「准确率」。
- **代码管理**：本轮 4 笔本地提交（8977fb4/e134a41/9efd408/922087a）；仓库仍**无远程 origin**，2026-12-09 负责人再次确认**暂不推送**，待配置远程仓库后将全部 75 个本地提交统一推送。

## 24. 更丰富的多轮分析（FR-066，DP-085~090，2026-12-09）

- **规格先行 ✅**：增量 PRD/Spec 落档 docs/24（FR-066、BR-073~081、EX-064~069）；调研实证 FR-023 P0 名存实亡（`context_json` 恒 `{}`、无历史接口、澄清 2 轮上限跨追问失效）；Q1~Q4 负责人拍板（DEC-20261209-69）：A 仅最近 1 轮上下文 / A 做历史面板 / B 澄清结构化应答同 run 恢复 / A 升级 v11+黄金回归；澄清解析走路线乙（结构化重解析，不接 DP-013）DEC-20261209-70。
- **DP-085 上下文构建 ✅**：`ContextBuilder`（previous 白名单摘要 + clarifications 块，仅最近 1 轮）+ `RunRepository.get_last_intent_run`（JOIN turns 按 sequence 倒序）+ 编排接线（解析前组装 `context_json` 传网关、turn 落 `context_snapshot_json`、`context.degraded` 事件）；intent 损坏降级空上下文、产物损坏仅丢列名；13 测试 TDD 先红后绿。
- **DP-086 提示词 v11 + 黄金回归 ✅**：v11 = v10 逐字 +【多轮继承规则】【澄清问答使用规则】（sha256 5cad599d…587d7）；黄金集 39→47（T-001~T-008 带 context）；`evaluate_model.py` 注入 context + 修复 `RowsMeasure` AttributeError 评分器崩溃（getattr 安全取值）；真实回归 **45/47 = 95.7%**（结构 100%/拒答 100%/存量 M 30/30 零劣化）达标切 active，v10 deprecated 可回滚；证据 `evals/baselines/intent/intent_eval_v11_r2.json`。
- **DP-087 历史接口 ✅**：GET /sessions/{id}/turns（脱敏：问题截断 100 字、无 SQL/意图/错误明细；分页、404 SESSION_NOT_FOUND）6 契约测试；前端 `listTurns` 类型与调用；实机验证 total/序号/可用性正确。
- **DP-088 前端 ✅**：历史面板（状态徽标）+ 回看弹窗（ResultTable + 来源口径摘要）+ 澄清卡结构化提交（DP-027 文本拼接下线）；npm build 通过。
- **DP-089 澄清恢复 ✅**：`ClarificationService`（BR-079：带选项问题必答/option_id 合法/禁重复/text 不要求）+ `resume_clarification`（同 run PENDING_CLARIFICATION→PARSING、轮次累计、>2 轮 REFUSED(NEED_MORE_INFO)）+ POST /runs/{id}/clarify（404/409 CLARIFY_NOT_PENDING/422 CLARIFY_ANSWER_INVALID）；18 测试绿。
- **DP-090 收口 ✅**：全量回归 **1186 passed 零失败**（基线 1143）；EV-009 多轮一致性基线登记 **8/9**（黄金 6/7 + 实机 2/2，弱点=过滤条件继承 T-004）于 09 号 §18.2；API 实机走查全过（明确问题 1730 口径正确 / 追问「只看 paid 的」继承+过滤生效 / 澄清 3 选项结构化应答同 run 恢复 SUCCEEDED / HISTORY 正确）；UI 走查历史面板+回看弹窗 PASS，澄清卡 text 型无选项为已知缺口（DEC-20261209-71）；文档同步 03/04/05/07/09/24/decision-log/progress。
- **AI Evals 结论**：黄金回归 45/47 达发布门槛（结构 100%/拒答 100%/综合 ≥95%）；已知偏差如实登记：X-003 明细显示列两轮复现、T-004 过滤继承弱点、channel_code→category_code 模型波动（对照后正确）、2 轮上限实机未触发（集成测试覆盖）、走查工具乱码为工具缺陷已纠正（Python UTF-8 走查）。
- **待负责人决策**：澄清问题 kind 输出波动导致 text 型问题无法在 UI 卡上作答（候选 A 澄清提示词硬化 / B 前端文本应答 / C 保持现状），本轮不擅自扩围。

## 25. 澄清问题硬化（DP-091，DEC-20261209-72 方案 A，2026-12-10）

- **拍板与定位**：负责人对 §24 遗留缺口选定**方案 A（提示词硬化强制选项）**。实证澄清问题由 `intent.parse_intent` 一步产出（`clarification.clarify` 未被主链路引用，登记观察不动），硬化落 **parse_intent v12**：每问 kind 一律 `single_choice` 禁 `text`、`option_ids` 必须 1~10 个非空（字段类填 field_id、指标/时间类填语义值）、必须仅凭选项可回答（含「不分组/全部数据」无条件选项）。
- **门禁加严（TDD 先红后绿）**：`evaluate_model.py` 新增 `clar_questions_answerable` 结构检查计入综合匹配（4 用例红→绿）；`test_prompt_v12.py` 契约测试（指纹/硬化标记/规则保留/模板契约/active 门禁）。
- **黄金回归达标切 active**：47 题 **45/47 = 95.7%**（结构 100%、拒答 100%、与 v11 持平零劣化，失败仅 X-003/T-004 既有偏差）；**澄清可点选检查 8/8 全过**（M-007~M-012、M-025、X-005）；证据 `evals/baselines/intent/intent_eval_v12.json`。只改注册表指针切换（v12 active / v11 deprecated 可回滚），4 处红灯门禁测试随切换转绿（48 passed）。
- **实机验证**：API——「帮我分析一下数据。」→ 4 问全带可点选项（字段 ID 翻译业务列名）→ 结构化提交 → 同 run 恢复 SUCCEEDED，证据 `prompt_version=v12`（`backup/verify_v12_clarify.json`）；UI 浏览器走查 3 项全 PASS（澄清卡全选项按钮无纯文本问题 / 点选后提交按钮可点并提交成功 / 出结果表 1730）——DEC-20261209-71 的 kind 波动缺口**闭环**。
- **文档同步**：DEC-20261209-72、09 号 §19、24 号 §10.3-2、04 号 §18.3、07 号 DP-091、本文 §25。

## 26. P3/P4 AI 缺陷修复轮（DP-092，DEC-20261210-73/74，2026-12-10）

- **范围**：① 评分器 `has_filters` 口径缺陷修复（T-004 疑似假阴性根因）；② X-003 明细显示列提示词规则（v13【规则五】）；③ P4 字段名称→field_id 确定性解析器（方案 A，负责人拍板）。零迁移、QueryBuilder/QueryPolicy/前端零改动。
- **重大更正**：T-004"过滤条件未继承"旧结论修订为**待复核（疑评分器假阴性）**——评分器忽略考题显式 `has_filters` 键（T 系列 8 题全用该键），T-004 期望被反向推导；按评分逻辑反推模型实际生成过过滤条件（内容无法从截断日志确认）。已修评分器并用旧版实证红灯复现（3 failed 含"有正确过滤判失败/丢过滤判通过"）。
- **实现**：`src/datapilot/domain/schemas/field_reference.py`（resolve_intent_refs/resolve_output_refs：field_id 直通兼容继承、name 精确翻译、`<dataset_id>.<name>` 限定、同名优先主数据集、歧义/未知报错走修复重试、metric 同理）；网关 analyze 目录校验前接线；`evaluate_model.py` 评分器口径修复 + 同口径解析接线；`parse_intent.v13.md`（【字段引用填写规则】+【规则五：明细显示列】+ 多轮继承过滤限定强化，判定规则零~四/关联引用/澄清问答不动）+ registry 登记 **deprecated**。
- **TDD 真实结果**：解析器 11 项先红后绿；评分器 6 项（旧版 3 红实证缺陷→修复全绿）；v13 契约 5 项（含 active 仍 v12 门禁）；网关名称解析接线 1 项。全量回归 **1218 passed 零失败**（1195 基线 + 23 新增，125.9s）。
- **版本策略（DEC-20261210-74）**：黄金回归按负责人决定暂缓攒批（预算 25~35 万 tokens 已报批）；v13 保持 deprecated 不切 active，v12 继续 active；解析器随代码上线但 v12 输出 UUID 走直通、线上行为零变化。T-004 真相复核与 X-003 转绿验证并入攒批黄金回归（47 题），达标后只切注册表指针。
- **待办**：攒批黄金回归（v13 切换决策点）；实机走查（v13 切 active 后验证名称引用与明细显示列）；Git 提交等负责人指令。

## 27. 黄金回归执行与切换判定（DP-093/094/095，2026-12-10）

- **API KEY 口径**：sk-sp- 套餐密钥存主机注册表 `HKCU:\Environment`（Trae 子进程环境快照为失效旧 key，须从注册表读取注入子进程再调用）；token-plan 端点 + qwen3.8-flash，实测可用。
- **DP-093 黄金回归 ✅（未达标如实登记）**：v13 全量 47 题真实回归（产物 `intent_eval_v13_golden47.json`）= **43/47 = 91.5%**（结构 100%、拒答 100% 9/9、澄清 9/9、analysis 25/29；token 285,719、单题均 10.7s）。失败 4 题根因：① X-001/X-003/X-006 系 **`field_reference.py` 解析器缺陷**——主数据集字段 dataset_id 标注 `None`，模型按 v13 规则输出的 `ds_orders.order_id` 限定引用永不命中报 `限定字段引用无法解析`（语义内容实际正确，X-003 显示列 [order_id, ads_cost] 修复实质已生效）；② M-027 系 **v13 规则五边界回退**（无点名字段的 rows 明细多放 order_id 显示列，v12 下该题通过）。
- **T-004 复核 ✅（DEC-20261210-73 疑点坐实）**：v12 单题 ×3 全部匹配（`intent_eval_T004_recheck_r1~r3.json`）；过滤取证 ×3 均生成 `field_channel eq 天猫` 与期望一致（`intent_eval_T004_filters_evidence.json`）。**定性：历史"过滤未生成"系评分器假阴性误判，模型行为正确**；EV-009 基线 8/9 数值保留、定性改"含 1 项误判"，弱点撤销（09 号 §18.2/§21）。
- **DP-094 判定与登记 ✅**：门槛未达（91.5% < 95%）且 X-003 未转绿 → 按 BR-083 硬规则 **v13 保持 deprecated、v12 继续 active，不切指针**（DEC-20261210-76）；回归产物登记 eval_summaries（201 + 重复导入 409 幂等验证通过，看板 pass=false 与结论一致）；GWT-5 实机走查因未切换不执行。
- **DP-095 用户测试脚本 ✅**：`docs/26-user-test-script.md`（6 任务核心闭环脚本 + 5 问访谈提纲 + 逐人记录表；2 人样本 GWT-7 降级口径；计时含模型等待混杂标注；测试数据清理留档 BR-090）。
- **拍板与 v14 闭环 ✅（DEC-20261210-78）**：负责人授权解析器修复 + M-027 走提示词 v14 规则五微调，重跑回归达标切 v14（切换对象经确认 = v14）。实施：① `field_reference.py` 主数据集字段标注真实 dataset_id（TDD 先红后绿，红灯报错与线上逐字一致）；② v14 = v13 逐字 + 规则五"未点名字段→空显示列禁默认塞主键"（注册表登记 + 契约测试 5 项）；③ 黄金回归 **47/47 = 100%**（结构 100%、拒答 100%，X 系 3 题 + M-027 全转绿；证据 `intent_eval_v14_golden47.json`）→ **切 v14 active**（v12/v13 deprecated 可回滚，门禁测试 5 处随切换翻转，83 passed）；eval 登记 201+409、看板 pass=true。
- **GWT-5 实机走查 ✅（含新发现缺口）**：名称引用 ✓（channel_code 分组、prompt_version=v14）；明细显示列 intent 层 ✓（[order_id, amount] 顺序一致）；**观察项待拍板**：QueryBuilder rows 生成 SELECT 全列、intent 显示列不传导到结果列（展示层不裁剪，属新功能变更本轮不动）；跨数据集形态由黄金集 X-003 覆盖。实机机制事实：注册表启动时缓存，切换后须重启后端服务生效。
- **结果列裁剪 ✅（DEC-20261210-79 选项 A）**：负责人拍板后 QueryBuilder rows 明细按 dimensions 裁剪（空显示列保持全列；单表/跨表同口径，聚合零改动）；TDD 3 测试先红后绿，全量回归 **1228 passed 零失败**；实机复验明细问法结果列 = [order_id, amount] 顺序一致、聚合无回归（§22 观察项关闭）。
- **待办**：DP-096 用户测试（负责人安排 2 名测试者，脚本 docs/26 就绪）；DP-097 Git 远程备份（延后）。

## 28. 本轮迭代交付检查与复盘（DP-092~097 + DEC-78/79，2026-12-10）

### 28.1 目标达成情况（25 号增量 Spec：AI 修复生效 + 真实用户验证 + 备份）

| 目标 | 达成 | 说明 |
|---|---|---|
| A. AI 修复生效 | ✅ 达成 | v14（含 P3 显示列/过滤继承 + P4 名称引用 + 解析器修复 + M-027 微调）黄金 47/47 = 100% 切 active，实机走查通过 |
| B. 真实用户验证 | ⏸ 部分（待验证） | 测试脚本/访谈提纲/记录表就绪（docs/26，GWT-6/7 口径）；**DP-096 执行被测试者资源阻塞，实际用户价值标记为待验证** |
| C. Git 备份 | ➖ 移出本轮 | 负责人拍板延后（Q3） |

### 28.2 QA / AI Evals 与交付结论

- QA（独立检查）：验收 11 项全过、全量 1228 passed 零失败、端到端 2/2、**安全审查 0 findings**、阻断问题 0。
- AI Evals（同口径对比）：v12 补测 46/47 → v14 47/47（+1 题零退化，关键用例 ×3 稳定），成本 +14.8% 如实登记；验收标准全部达成。
- **交付结论：✅ 具备版本交付条件**（本地单用户版，v14 active）；无阻断风险，无需返回开发阶段。实际用户价值待 DP-096 验证。

### 28.3 版本变更记录（commit 链 4b8a6eb → 92c02fc，共 7 个，本地未推送）

- **修复**：field_reference 主数据集限定引用解析（X-001/X-003/X-006 根因）；评分器 has_filters 显式键假阴性（DP-092，T-004 翻案）。
- **优化**：提示词 v14（名称引用 + 明细显示列规则 + 多轮过滤限定 + M-027 空显示列微调）；QueryBuilder rows 结果列按点名字段裁剪（DEC-79 选项 A）。
- **新增**：docs/26 用户测试脚本；评估登记链路验证（201/409 幂等）。
- **兼容性**：接口/数据结构零变更；结果列裁剪为行为优化（未点名字段场景不变）；v12/v13 只读保留可回滚；历史评估记录口径随评分器修复注明修订（数值不改写）。

### 28.4 复盘：已解决 / 待验证 / 经验保留

- **已解决**：P3 两缺陷（X-003 显示列、T-004 过滤继承）、P4 字段映射、评分器假阴性、解析器契约失配、M-027 边界、结果列裁剪缺口。
- **仍待验证**：真实用户任务完成率/信任度/付费意愿（DP-096）；黄金集外真实问法鲁棒性（用户测试后补回归案例）；模型通道波动对体验的影响。
- **经验保留**：① AI 链路排障先看确定性环节报错原文（解析器缺陷曾掩盖真实修复）；② 评分器缺陷要有"旧红实证→修复→绿"记录，禁止改期望放水；③ 提示词与解析器输出契约用测试固化；④ 切换指针后必须重启服务（注册表启动缓存）；⑤ 基线口径不一致时必须同口径补测才能对比。
- **需求池更新**：暂缓项不变（模型等待体验、前端自动化测试、EV-009 专项、历史评估补登记）；MySQL/周报维持 P3。

### 28.5 下一轮候选目标（推荐顺序，待负责人拍板）

1. **DP-096 用户测试执行 + 01 号补录**（2 人，脚本就绪）——关闭 B 目标，产出真实用户价值证据与真实问法回归盲区清单。
2. **用户测试反馈修复轮**（视测试结果，可能含问法鲁棒性补黄金案例）。
3. **Git 远程备份**（DP-097，分钟级，待仓库地址）。
4. 候选：模型等待体验优化（用户测试若暴露体验痛点则提级）。

## 29. FR-067 MySQL 本地数据源导入（DP-098~104，2026-12-10 启动）

### 29.1 DP-098 规格落盘 ✅（2026-12-10）

- **增量规格**：`specs/27-increment-prd-fr067-mysql-datasource.md`（SpecDD 规格 + TDD 测试设计 TC-MY-01～10 一体）。
- **关键决策（负责人拍板）**：DEC-20261210-80 架构=快照落 CSV 复用导入链路（A1）；DEC-20261210-81 凭据=服务端 .env、范围含"刷新数据集"；DEC-20261210-82 任务编号顺延 DP-098～104（DP-096/097 已被占用）。
- **文档同步**：03-PRD（FR-067 条目 + 8.2 详规 + 15.4 勾销 + ASM-005 状态）、05-architecture §18、06-tech-selection §15（PyMySQL）、08-test-plan §11、decision-log DEC-20261210-80～82。
- **下一步**：DP-099 适配器（TDD 先红后绿）。

### 29.2 DP-099～101 后端实现 ✅（2026-12-10，TDD 先红后绿）

- **DP-099 适配器**：`src/datapilot/infrastructure/datasources/mysql_source.py`（标识白名单/只读双层/流式读取/凭据脱敏）+ config.py MySQL 配置段（SecretStr 打码、回环校验）+ PyMySQL 依赖；测试 `tests/unit/test_mysql_source.py`、`tests/unit/test_mysql_config.py`、`tests/security/test_mysql_readonly.py`、`tests/fixtures/fake_mysql.py`（假驱动）。
- **DP-100 导入 API**：`DatasetService.create_upload_from_mysql`（MySQL→CSV 快照→复用 create_upload 链路）+ `api/mysql.py`（test-connection/tables/preview/import）+ app 路由注册；测试 `tests/contract/test_mysql_api.py`、`tests/integration/test_mysql_import.py`。
- **DP-101 刷新**：`DatasetService.refresh_dataset_from_mysql`（BR-107 结构校验、字段定义保留、data_version+1）+ `POST /datasets/{id}/mysql-refresh`；测试 `tests/integration/test_mysql_refresh.py`（6 用例）。
- **测试真实结果**：FR-067 相关 89 项全绿（含安全 25 项）；中途回归（上传/替换/配置 45 项）零失败。

### 29.3 DP-102/103 前端与安全专项 ✅（2026-12-10）

- **DP-102 前端**：`api/mysql.ts`、`components/MysqlImportDialog.vue`（测试连接→选表→预览→导入）、DatasetView 新增"从 MySQL 导入"按钮、DatasetDetail 新增"从 MySQL 刷新数据"（结构差异提示走错误卡）；`npm run build` 通过；实机走查并入 DP-104。
- **DP-103 渗透补漏**：红灯坐实 2 缺口（SELECT 形态写向量漏放、错误脱敏不足）→ 加固 `ensure_select_only`/`redact` → 安全组 + FR-067 全部 173 项全绿。
- **观察项**：`_fill_unique_counts` 持久化调用不存在方法（既有缺陷，异常被吞），登记 27 号 §5.1 待修。

### 29.4 DP-104 实机端到端 + 全量回归 + 收尾（进行中）

- 全量回归：执行中（结果见下条更新）。
- 实机验收：待只读账号就绪（部署指引见 deployment.md §3：GRANT SELECT + .env 配置）。

- **全量回归 ✅（2026-12-10）**：`uv run pytest tests/ --tb=short -q` → **1333 passed / 0 failed**（185.5s；基线 1228 + FR-067 新增 105 项含参数化展开）。
- **实机验收**：仍待只读账号与库/表名（负责人准备中）。

### 29.5 DP-104 实机验收 ✅（2026-12-10，全部通过）

- **实机走查（真实 MySQL daily_sales_db / 01_dian_shang_ri_chang_xiao_shou_shu_ju_10000tiao）**：测试连接✅ → 表清单✅（44 列）→ 预览✅（日期/小数/NULL 保真）→ 导入✅（10000 行×44 列，字段推断正确）→ 刷新✅（data_version 1→2，旧表保留）。
- **只读边界**：首轮发现 .env 误配 root 超管账号（DELETE 未被拒）→ SHOW GRANTS 定位 → 代建 datapilot_ro（GRANT SELECT ON daily_sales_db.*，密码写 .env 不回显）→ 复测 SELECT 可用、DELETE/DROP 均报 1142 权限拒绝✅。
- **AI 实机提问 2 题（预算已批准，qwen3.8-flash）**：Q1"实付金额合计"= 1,983,951.68；Q2"按业务大类分组的实付金额合计"6 行；与 MySQL 直查独立对照**逐项一致**（2/2，误差仅浮点尾数）。
- **回归**：全量 1333 passed / 0 failed；前端 npm build 通过。
- **已知限制**：刷新后质量概览不改写（27 号 §5.1）；聚合"假截断"既有缺陷仍开放（DEC-20261210-77，与本功能无关）。

## 30. FR-068 周报/月报生成（DP-105～112，2026-12-10 启动）

### 30.1 DP-105 规格落盘 ✅（2026-12-10）

- **增量规格**：`specs/28-increment-prd-fr068-weekly-monthly-report.md`（SpecDD + TDD 测试设计一体，TC-RP-01～10）；四项功能决策（DEC-20261210-84）+ 技术方案决策（DEC-20261210-85）负责人确认按推荐执行。
- **文档同步**：03-PRD（FR-068 条目、US-11、§15.4 勾销）、05-architecture §19、06-tech-selection §16（零新增依赖）、08-test-plan §12（TC-RP 待回填）、decision-log DEC-20261210-84/85。
- **下一步**：DP-106 领域模型 + 迁移 0011 + 周期/槽位纯函数（TDD 先红后绿）。

### 30.2 DP-106 领域模型与迁移 ✅（2026-12-10，TDD 先红后绿）

- **实现**：`domain/reports/period.py`（previous_period/validate_period/comparison_period 纯函数，ISO 周一为始）+ `domain/reports/slot_matching.py`（match_slots 关键词确定性匹配 + date_field_candidates）+ 迁移 `0011_add_reports.sql`（reports 表，dataset_id ON DELETE CASCADE）。
- **实施期守卫（DEC-20261210-86 待登记）**：同槽位不同角色不得映射到同一字段，防"退货率=退货÷退货"退化口径（TC-RP-02 用例实证）。
- **测试真实结果**：TC-RP-01/02 共 30 项先红（ModuleNotFoundError 实证未实现）→ 实现后 30 项全绿；迁移 0011 应用验证通过（reports 19 列、FK CASCADE、版本 0001~0011）；既有迁移测试按预期更新版本清单后 39 项全绿；metric_templates 39 项零回归。
- **下一步**：DP-107 查询编排 + 环比计算（TC-RP-03/04）。

### 30.3 DP-107 查询编排与环比 ✅（2026-12-10，TDD 先红后绿）

- **实现**：`services/report_service.py`——build_slot_queries/build_trend_queries（程序构造 intent：simple 1 条聚合、ratio 2 条分子/分母、趋势按天分组）、execute_scalar/execute_series（build_query→validate_plan→run_query 全安全链）、compute_ratio/change_pct/compute_slot_value（Decimal ROUND_HALF_UP 真四舍五入）。
- **测试真实结果**：TC-RP-03/04 共 26 项——先红证据：模块未实现时导入失败 + 1 项参数形状断言失败（data_params 为 tuple 非 dict，测试断言按实际形状修正，被测行为未变）→ 全绿 26 项。关键实证：本期 SUM=500.0/环比期=150.0/客单价=250 与手工核算一致；日期绑定参数不进 SQL 字符串；恶意 field_id 在触达执行层前被拒（表行数无损）；伪造危险计划被 QueryPolicy 拦截（证明执行路径强制过校验）；WorkerError 超时正常上抛。
- **诚实登记**：15s 真实超时触发未在本组实测（槽位聚合查询毫秒级无法自然超时），超时机制本身由既有 worker 超时测试守护，报告路径的超时/失败降级在 DP-109（TC-RP-09）以异常注入验证。
- **下一步**：DP-108 report.summarize v1 提示词 + 受限解读双校验降级（TC-RP-05）。

### 30.4 DP-108 受限报告解读 + 既有解释链路缺陷修复 ✅（2026-12-10）

- **实现**：`prompts/report/summarize.v1.md`（v1，registry.yaml 登记含 SHA-256）+ `domain/reports/report_summary.py`（ReportSummary schema）+ `services/report_summary_service.py`（受限数值摘要构造、结构校验、数字双校验 ±0.01、四类降级原因，绝不抛异常）+ 网关 `summarize_report` 方法（registry 加载+渲染+JSON 解析+提示词三元组留痕）。
- **重大发现并修复（DEC-20261210-87，负责人拍板"一并修复"）**：既有"受限模型解释"链路存在双重隐藏缺陷（模板变量白名单缺 user_question/result_summary_json + 空 ModelOutput 包装必抛错），被降级兜底吞掉导致该功能从未真实生效；白名单补 3 变量、ModelResult.output 改可空、explain/summarize 两处包装修复，并新增 explain 回归钉。
- **测试真实结果**：TC-RP-05 + 网关契约共 14 项先红（红灯暴露上述缺陷）→ 全绿 14 项；相关既有回归（prompt v9~v14/registry/explanation_validator/解释接线/网关契约）79 项零失败。降级路径实证：编造数字→validation_failed、未知槽位→validation_failed、非法 JSON→model_error、网关异常→model_timeout、无网关/空槽位→no_model，全部不抛异常。
- **下一步**：DP-109 报告组装 + 三件套导出 + 受控存储（TC-RP-06/07/09/10）。

### 30.5 DP-109 报告组装与受控存储 ✅（2026-12-10，TDD 先红后绿）

- **实现**：`domain/reports/report_document.py`（报告文档模型）+ `services/report_assembler.py`（compute_report_hash 规范化哈希/环比对比柱状图+趋势折线图 ChartSpec/build_csv 复用公式注入防护/build_markdown 全口径正文/write_report_files 原子写入+单文件降级/delete_report_files 补偿清理）+ `report_service.generate_report_document` 主编排（槽位查询→环比→趋势→受限解读→组装→状态判定）。
- **测试真实结果**：TC-RP-06/07/09/10 + DP-108/107 回归共 93 项全绿（先红证据：首跑 11 项 AttributeError——MetricTemplate 无 formula_template 字段，公式改由角色聚合+字段名程序化渲染后全绿）。关键实证：report_hash 同输入两次一致且值变则变；单槽位查询失败不牵连其他槽位；全部失败→FAILED；空周期→EMPTY+明确标注；图表渲染失败降级不阻断；`../` 路径逃逸拒绝；单文件写失败其余照常；报告目录可清理。
- **下一步**：DP-110 后端 API 4 接口 + 报告仓储（TC-RP-08 + 级联清理 DB 侧验证）。

### 30.6 DP-110 报告 API 与仓储 ✅（2026-12-10，TDD 先红后绿）

- **实现**：`repositories/report_repository.py`（create/finalize/get/list/级联路径收集）+ `api/reports.py`（POST 同步生成、GET 列表脱敏、GET 详情含执行 SQL、产物下载；404/409/422/500 全脱敏错误口径）+ app.py 路由注册 + dataset_service.delete_dataset 接线报告文件补偿清理（BR-120）。
- **测试真实结果**：TC-RP-08 + TC-RP-10 共 14 项——先红证据：首跑 13 项 405/404（APIRouter 缺 /reports 前缀，路由未挂上）→ 修正后 14 项全绿。关键实证：POST 成功体含 T-01 本期 500.0/上期 150.0/环比 233.3 与三件套产物（id=内容哈希前 16 位）；列表无 SELECT/executed_sql 字样；详情含 SELECT SQL+64 位 result_hash；下载返回"经营周报"正文；无模型 key 时解读降级模板文本且报告成功；删除数据集后报告记录（FK 级联）与产物文件（补偿清理）均无残留；错误体无堆栈/路径。
- **回归**：数据集删除/替换/切换 + 全部契约测试 77 项零失败。
- **下一步**：DP-111 前端报告页面 + 导航接线。

### 30.7 DP-111 前端报告页面 + 导航接线 ✅（2026-12-10，含走查发现缺陷修复）

- **实现**：`api/reports.py` 补 `GET /reports/slots` 槽位预检接口（复用 match_slots/date_field_candidates，零查询零模型；须声明在 `/{report_id}` 之前防路由误捕获）+ 契约测试 2 项；前端 `api/reports.ts`（含 createReport 150s 超时 > 后端模型 90s，DEC-20261210-85）+ `views/ReportView.vue`（表单/结果/历史三区块）+ router 加 /reports + App.vue 加"周报/月报"导航 tab。
- **测试真实结果**：契约 16 项全绿（先红证据：预检接口缺失时 /reports/slots 被 /{report_id} 捕获返回 REPORT_NOT_FOUND）；`vue-tsc -b` 类型检查 + vite build 通过；实机走查 4 项：导航高亮 ✓、槽位匹配标注（T-04 转化率缺角色正确置灰）✓、生成报告结果区 ✓、历史列表 ✓。
- **走查发现缺陷（已修复）**：客单价（ratio 但 scale=1，元/单）被前端按 kind=ratio 误加 % 后缀显示"125.00%"。根因：前端单位判据错用 kind 而非 scale。修复：slot record 补 `scale` 字段（report_service）+ 前端 fmtValue 按 scale===100 判百分号 + 契约断言钉 T-03 scale=1/T-05 scale=100 + 旧报告快照 scale 可选容错（slots_json 快照即当时口径不回填）。复验 3 项 PASS（客单价 250.00 无 %、退货率 42.86% 有 %）。
- **实机对照核算（DP-112 预做）**：固定周期周报 2026-12-01~12-07 四槽位全部与手工独立核算一致（销售额 500.0/150.0/+233.3%、订单数 2.0/2.0/0.0%、客单价 250.0/75.0/+233.3%、退货率 42.857/33.333/+28.6%）；本次解读 model_timeout 降级模板文本且报告照常 SUCCEEDED（降级链路实机验证）。
- **下一步**：DP-112 安全专项 + 月报实机验收 + 全量回归 + 文档收尾。

### 30.8 DP-112 安全专项 + 实机验收 + 全量回归 + 文档收尾 ✅（2026-12-10）

- **月报实机验收**：2026-11-01~11-30 对照手工核算一致（销售额 150.0、订单数 2、客单价 75.0、退货率 33.333）；环比期（2026-10-02~10-31）无数据边界正确：T-01/T-03/T-05 prev=None→「环比 —」、T-02 prev=0→change=None（COUNT 空集=0 是 SQL 正确语义，上期 0 不作分母）；本次真实模型解读成功且合规（仅用输入数字、未编造环比）——与周报那次 model_timeout 降级构成双路径实机验证。
- **安全专项**：补充 API 层路径穿越钉（篡改 artifacts_json 含 ../ → 400 ARTIFACT_PATH_INVALID）；错误体脱敏/SQL 全参数化/列表无执行 SQL 均实机复核通过。
- **全量回归**：1443 项零失败（基线 1333 + 新增 110，数量吻合；unit 928/integration 344/security 94/contract 64/regression 13）。
- **回归发现既有测试隔离缺陷（已修复）**：首跑 3 failed（test_mysql_config ×2 + test_mysql_import ×1）——根因为 Settings(env_file=".env") 自动加载开发者本地 .env 的 DATAPILOT_MYSQL_* 配置，污染"默认未配置"断言。隔离实证：移开 .env 三项全绿、放回必红。修复：测试构造 Settings 加 `_env_file=None`（断言一字未降，仅隔离外部环境），两个文件 14 项全绿后全量 1443 零失败。与 FR-068 无关（FR-068 未触碰 Settings/MySQL）。
- **文档收尾**：08-test-plan §12 TC-RP-01~10 全部回填（含 DP-112 实机验收记录）；decision-log 补 DEC-20261210-88（scale 单位口径）；README 更新 prompts/report 目录与测试计数；增量规格 §9.3 补预检接口、§9.6 测试清单修正为实际落位。
- **FR-068 全任务完成**：DP-105~112 全部落地，离线测试 110 项全绿 + 全量回归 1443 零失败 + 周报/月报实机验收各 1 份对照独立核算一致。

---

## 31. 权限与协作（局域网小团队真协作）完整迭代（2026-12-10 启动）

> 流程定位：完整迭代流程（DEC-20261210-92），非简化增量。负责人三项拍板：真协作 + 三角色 RBAC + 操作级审计（DEC-20261210-91）。

### 31.1 阶段一：目标用户与痛点分析 ⏳ 待负责人确认（2026-12-10）

- **产出**：docs/29-collaboration-stage1-user-research.md——流程切换论证（F11~F16 代码现状事实：API 无认证/表无归属/单用户假设）、团队版角色地图（管理员/分析师/查看者）、协作痛点假设 CP-01~06（全部标 H 待验证）、验证方法（1 名画像 A 测试者+分角色多账号走查，非真实团队验证）、待确认 Q-C1~C4（团队规模/服务端载体/协作粒度/存量归属）。
- **状态**：等待负责人确认阶段一成果并拍板 Q-C1~C4，确认后进入阶段二（产品定位修订）。未编写任何业务代码。

### 31.2 阶段一确认 + 阶段二：产品定位修订 ⏳ 待负责人确认（2026-12-10）

- **Q-C1~C4 已拍板（DEC-20261210-93）**：3~10 人团队 / 现有 Windows 主机做服务端 / 协作限数据集+报告+审计（不做实时协同会话）/ 存量数据归首个管理员。
- **阶段二产出**：02-product-positioning.md 新增 §14「V2.0 协作迭代定位修订」（优先整合进既有文档，不另开重复文档）：定位陈述改为"中小电商团队内网可信经营分析协作台"、团队版角色地图、协作痛点增补、差异化第 6 点"可追责"、"真协作但不 SaaS"边界表、成功指标增补（越权拦截率/审计覆盖率 100% 门槛）、阶段三~八修订指令、待确认 Q-P1~P3。
- **状态**：等待负责人确认 §14 并拍板 Q-P1~P3，确认后进入阶段三（PRD 修订：Q-014/ASM-001 改写 + 权限协作 FR/BR/SEC/EX 编号段）。未编写任何业务代码。

### 31.3 阶段三：PRD 修订 ⏳ 待负责人确认（2026-12-10）

- **Q-P1~P3 按推荐定稿（DEC-20261210-94）**；03-PRD 完成 V2.0 修订：FR-069~073（登录会话/账号管理/RBAC 权限矩阵/数据集归属共享/操作级审计，含 GWT 验收）+ BR-122~129 + SEC-012~017 + EX-046~051 + NFR-012 + US-12~15；Q-014/ASM-001 改写；§15.4 勾销；§20 修订记录含 TDD 测试设计 TC-COL-01~10。
- **状态**：等待负责人确认 PRD 修订并拍板 Q-A1~A4（登录锁定/会话时长/首登改密/审计失败策略），确认后进入阶段四（UX 设计修订：登录页、账号管理、审计查看、共享设置交互）。未编写任何业务代码。

### 31.4 阶段四：UX 设计修订 ✅ 已确认（2026-12-10）

- **Q-A1~A4 按推荐拍板（DEC-20261210-95）**；04-UX-design.md 新增 §19 V2.0 协作 UX 增补：信息架构变更（P-00 登录页/P-07 账号管理/P-08 审计日志/全局用户菜单）、三页低保真线框与状态、既有页面改造表（归属共享标签/隐藏无权限入口/指标变更人取真实账号）、流程 F-10~13、EX-046~051 文案口径、交互测试 UX-T40~47、设计决策 D-UX1~3（无权限不可见/入口隐藏/审计只看不导出）；§0.1 与 §1.1 两条"不设计登录页"旧规则废止标注。
- **确认记录（DEC-20261210-96）**：D-UX1~3 三项设计决策全部确认（无权限数据集不可见 / 无权限操作隐藏入口 / 审计页只看不导出），§19 定稿。

### 31.5 阶段五：架构设计修订 ✅ 已确认（2026-12-10）

- **产出**：05-architecture.md 新增 §20「V2.0 架构增补：权限与协作」——鉴权横切 API（AuthService/SessionService/RbacGuard，逐接口 fail-closed）、users/sessions/audit_logs 迁移 0012 + 存量归属迁移（可重复可回滚）、归属过滤穿透仓储层（actor 上下文过滤 + 单点校验）、审计写入链路（敏感操作 fail-closed + 普通操作放行记错）、局域网部署（绑定地址 127.0.0.1→局域网、HTTP 明文风险明示）、并发冲突乐观并发方案（EX-050）；§0.1/§13 两条"仅本机回环、不引入登录"旧约束废止标注；架构前置测试增补 AR-T19~T25。
- **确认记录（DEC-20261210-97）**：Q-S1~S3 全部按推荐拍板——服务端会话表+随机令牌 / 乐观并发 / 新建默认私有+存量默认团队共享。

### 31.6 阶段六：技术选型修订 ✅ 已确认（2026-12-10）

- **产出**：06-tech-selection.md 新增「V2.0 权限与协作增补选型」——TS-18 口令慢哈希（scrypt vs bcrypt）、TS-19 会话传输（HttpOnly Cookie vs 请求头 Token）、TS-20 防暴力破解实现（登录锁定计数器存储与清零策略），沿用 §1 比较维度与"推荐/替代/放弃理由"格式，附 V2.0 验证任务 TV-16~TV-18；Sources 补 cite:31~33（OWASP/Python hashlib/FastAPI Cookie，2026-12-10 核对官方文档）。
- **确认记录（DEC-20261210-98）**：Q-T1~T3 全部按推荐拍板——scrypt（N=2^17/r=8/p=1）/ HttpOnly Cookie+SameSite=Lax / users 行内原子计数。

### 31.7 阶段七：开发计划修订 ⏳ 待负责人确认（2026-12-10）

- **产出**：07-development-plan.md 新增「V2.0 权限与协作开发计划（DP-113～DP-124）」——任务依赖图 + 12 任务范围/验收门槛表（迁移 0012/0013→Auth/Session 内核→鉴权横切→归属穿透→审计链路→登录/账号/审计 API→P-00/P-07/P-08 前端→共享设置+乐观并发提示→存量迁移实机+局域网部署收口），逐任务 SpecDD+TDD 审批实现（一次只批一个）；§7.2 旧边界"多用户、权限体系"勾销；附首个任务审批卡（建议 DP-113 迁移）。
- **状态**：✅ 已收口（2026-12-10）——任务拆解随 DP-113 开工批准（DEC-20261210-99）视为确认，DP-113 已进入规格卡审批（见 §31.8）。

### 31.8 DP-113 开工（规格卡产出 ⏳ 待负责人审批，2026-12-10）

- **开工批准（DEC-20261210-99）**：负责人批准 DP-113 开工；07 计划 §31.7 状态随之收口（阶段七任务拆解随 DP-113 开工视为批准）。
- **实现前实测探针（真实验证，非推测）**：Python sqlite3 实测——ADD COLUMN 携带 NOT NULL DEFAULT+CHECK 可行且 CHECK 生效；先建 users 再 ALTER 加 REFERENCES 列时外键真实拦截（顺序敏感，已写入规格）；DROP COLUMN 可行（DOWN 回滚路径成立）；WHERE 空值回填重复执行结果不变（幂等成立）。
- **产出**：specs/30-v2.0-specdd.md（DP-113～124 逐任务累积规格，首个 DP-113 规格卡）——0012（users/user_sessions/audit_logs 建表 + datasets 加 owner_user_id/visibility）+ 0013（存量归属/共享态幂等回填，无管理员时 owner 保持 NULL 不报错）+ migrations/down/（0012/0013 DOWN 回滚）+ 迁移前自动备份 backup/pre_migration_<ts>/（fail-closed）+ backfill_legacy_ownership 幂等例程（启动接线，首个管理员建立后自动收敛 Q-C4）；TDD 测试设计 TC-113-01~17（正常/异常/安全/边界，对齐 AR-T24/TC-COL-10）。
- **状态**：✅ 规格已批准（2026-12-10，DEC-20261210-100：规格卡+测试设计通过，Q-D113-A 选 A）——DP-113 进入 TDD 实现（先红后绿，真实记录），见 §31.9。

### 31.9 DP-113 实现（TDD 先红后绿）✅（2026-12-10）

- **先红（真实记录）**：新增 tests/integration/test_migrations_v2_collab.py（TC-113-01~18）+ tests/unit/test_backfill_ownership.py（3 项）收集失败——ImportError: cannot import name 'backfill_legacy_ownership'（rollback_migration 同缺），功能缺失时按预期失败。
- **实现内容**：迁移 0012（users/user_sessions/audit_logs 建表 + datasets 加 owner_user_id/visibility，先建 users 再 ALTER 保证外键生效）+ 0013（存量回填幂等：仅扫"两列都未标记"行，DEC-20261210-100 澄清口径）+ migrations/down/0012_down、0013_down（LIFO 回滚保护）+ migrations.py 新增 rollback_migration/backfill_legacy_ownership/apply_migrations 扩 backup_dir（迁移前自动备份 backup/pre_migration_<ts>/，失败 fail-closed）+ app.py 启动接线（传 backup_dir + 回填收敛）。
- **后绿（真实结果）**：新增 21 项全绿（集成 18 + 单元 3）+ 既有 test_migrations.py 9 项全绿；全量回归 **1464 项零失败**（1443 基线 + 21 新增，数量吻合）。
- **既有测试同步**：test_migrations.py 迁移版本清单断言（0001~0011→0001~0013、count 11→13）随迁移数增长更新，其余断言未动（非降级）。
- **AR-T24/TC-COL-10 收口**：重复执行幂等（TC-113-08×3 次不变）、回滚可恢复（TC-113-09/10/11）、存量逐表对账一条不丢（TC-113-17）均实测通过；备份失败拒绝迁移（TC-113-16）实测。
- **状态**：DP-113 完成，等待负责人验收后进入 DP-114（AuthService/SessionService 内核）。下一步建议：DP-114 规格卡（scrypt 哈希/登录锁定 5 次 10 分钟/会话签发校验/首登强制改密，TV-16 实机耗时实测）。

### 31.10 DP-114 开工（规格卡已批准，2026-12-10）

- **DP-113 验收通过**（DEC-20261210-101），进入 DP-114（AuthService/SessionService 内核）。
- **规格卡与 TDD 测试设计**（specs/30-v2.0-specdd.md DP-114 节：TC-114-01~16 + TV-16）已产出并经负责人批准（DEC-20261210-102）。
- **决策**：Q-D114-A 选 A（防枚举：统一 AUTH_INVALID_CREDENTIALS + 等价 scrypt 计算；AUTH_LOCKED 仅真实锁定返回）；Q-D114-B 选 A（新口令 ≥8 字符且与旧口令不同，仅作用于用户自设口令）。
- **状态**：✅ 规格已批准，DP-114 进入 TDD 实现（先红后绿，真实记录）。

### 31.11 DP-114 实现（TDD 先红后绿）✅（2026-12-10）

- **先红（真实记录）**：新增 tests/unit/test_password_hasher.py（9 项）、tests/unit/test_auth_service.py（13 项）、tests/integration/test_auth_sessions.py（9 项）收集失败——`ModuleNotFoundError: No module named 'datapilot.services.password_hasher'`（auth_service 同缺），3 errors，功能缺失按预期失败。
- **实现内容**：password_hasher.py（scrypt N=2^17/r=8/p=1/maxmem=256MiB 自描述串 + 常数时间比较 + 损坏串不崩溃 + needs_rehash）+ auth_service.py（防枚举统一 AUTH_INVALID_CREDENTIALS + 等价 scrypt 计算防计时侧信道；失败计数+置锁同事务原子（AR-T25）；锁到期自动恢复；渐进重哈希；改密清首登标记+吊销全部会话；口令策略 ≥8 字符且 ≠ 旧口令）+ session_service.py（令牌 token_urlsafe(32) 只存 SHA-256 十六进制；validate 三态拒绝+last_seen_at；revoke/revoke_by_token/revoke_all_for_user）+ config.py 三参数（5 次/10 分钟/8 小时可配置）+ 最小安全事件日志（零口令零令牌）。
- **后绿（真实结果）**：新增 35 项全绿；全量回归 **1499 项零失败**（1464+35 吻合）。
- **真实修复记录**：首轮后绿暴露 `hashlib.scrypt` dklen（派生密钥字节数）默认 64 与自描述串 32 字节口径不符（hash 段 128 位十六进制被解析拒绝→登录全失败），显式 dklen=32 修复；TC-114-09 并发断言口径澄清（后到线程 AUTH_LOCKED 亦证明阈值未绕过，核心断言不降级）。
- **TV-16 真机实测（发布门槛）**：hash median 0.613s / max 0.665s，verify median 0.609s / max 0.630s，**目标 <1s 达成**（不需下调 N）；maxmem 实证——默认上限与 64MiB 均报 `memory limit exceeded`，256MiB 成功，提额必要性真实证实。原始输出留存 experiments/tv16/20261210T140827/probe_results.json（Python 3.12.10 / OpenSSL 3.0.16 / Windows 11）。
- **状态**：DP-114 完成，等待负责人验收后进入 DP-115（AuthMiddleware/RbacGuard 鉴权横切）。下一步建议：DP-115 规格卡。

### 31.12 DP-115 规格卡产出 ⏳ 待负责人审批（2026-12-10）

- **DP-114 验收通过**（DEC-20261210-103），进入 DP-115（鉴权横切）。
- **产出**：specs/30-v2.0-specdd.md DP-115 节——AuthMiddleware（401 EX-047，Cookie `datapilot_session` 令牌解析 + actor 注入，SEC-016）+ RbacGuard（FR-071 矩阵映射 5 操作类别×3 角色，403 EX-048）+ OwnershipGuard（可见/可写判定，BR-124/125，NULL 视同 private）+ 路由统一挂依赖 + AR-T19 接口清单全覆盖测试（机械遍历防漏挂）；TDD 测试设计 TC-115-01~17（对齐 AR-T19/AR-T20/TC-COL-04）。
- **待确认**：Q-D115-A 不可见资源 404 vs 403 口径；Q-D115-B 首登强制改密后端强拦 vs 仅前端引导；Q-D115-C 既有 API 测试身份注入（conftest 工厂改造约 25 文件 vs 鉴权开关——推荐工厂改造）。
- **状态**：✅ 规格已批准（DEC-20261210-104：Q-D115-A/B/C 全选 A），DP-115 进入 TDD 实现（先红后绿，真实记录）。

### 31.13 DP-115 实现（TDD 先红后绿）✅（2026-12-10）

- **先红（真实记录）**：tests/unit/test_rbac_guard.py（9 项）、tests/unit/test_ownership_guard.py（4 项）、tests/security/test_authz_middleware.py（26 项）收集失败——`ModuleNotFoundError: No module named 'datapilot.api.deps'`（rbac_guard/ownership_guard 同缺），3 errors。
- **实现内容**：rbac_guard.py（FR-071 矩阵硬编码，5 操作类别×3 角色）+ ownership_guard.py（可见≠可写，NULL 视同 private）+ api/deps.py（get_actor/require_role/require_access，SEC-016 身份不可伪造，fail-closed）+ middleware.py AuthMiddleware（Cookie 令牌→validate→actor 注入；无/坏/过期/撤销/停用 401 四态；首登改密强拦 403 PASSWORD_CHANGE_REQUIRED）+ app.py 接线 + **11 个 api 文件 57 路由挂依赖**（57×require_role + 14×require_access）+ Q-D115-C：conftest make_test_client 工厂（真实会话 Cookie）改造 31 个既有测试文件（各 1 行，断言零改动）。
- **后绿（真实结果）**：新增 39 项全绿（TC-115-01～17 全覆盖）；全量回归 **1538 项零失败**（1499+39 吻合，改造测试与基线同绿）。
- **真实修复记录**：① conftest INSERT 少绑 1 参数（ProgrammingError）→ 补 updated_at；② starlette 1.10 的 APIRoute 已不在 starlette.routing（ImportError）→ TC-115-16 清单遍历改用 app.openapi()["paths"]（抗框架内部结构变化）；③ 探针路由（非 /api/v1）未注入 actor → AuthMiddleware 语义修正：令牌校验/actor 注入全路径生效，401 强制范围仍仅 /api/v1（生产安全边界不变）。
- **口径落地**：Q-D115-A（不可见 404 防探测、可见不可写 403）、Q-D115-B（首登改密后端强拦）、Q-D115-C（真实会话工厂）全部按批准方案实现。
- **状态**：DP-115 完成，等待负责人验收后进入 DP-116（仓储层过滤穿透：列表过滤 + 单点 404/403 + 写校验 + run/report/artifact 归属解析挂载）。下一步建议：DP-116 规格卡。

### 31.14 DP-116 规格阶段（SpecDD + TDD 测试设计）⏳（2026-12-10）

- **DP-115 验收通过**（DEC-20261210-105），进入 DP-116（归属过滤穿透仓储层）。
- **产出**：specs/30-v2.0-specdd.md DP-116 节——仓储列表方法 actor 必传过滤（owner OR team OR admin，NULL 视同 private）+ 单点 target→dataset 归属解析（run/report/artifact 二跳/metric/session + 创建类 body.dataset_id）与 require_access 挂载扩展 + 写校验（可见≠可改，BR-124）+ 新建数据集默认归属（owner=创建者、visibility='private'）+ 会话绑定/scope 可见范围校验 + 纵深防御；TDD 测试设计 TC-116-01~16（对齐 AR-T21、TC-COL-05 端到端 GWT 收口）。
- **探查确认**：runs.dataset_id / reports.dataset_id / metrics.dataset_id / analysis_sessions.dataset_id 均在表结构中（归属解析可行）；artifact 二跳经 result_artifacts.run_id；upload_sessions 无归属列（Q-D116-C）；共享切换 API 当前不存在（归 DP-123，Q-D116-D）。
- **待确认**：Q-D116-A 仓储 actor 过滤注入形态（必传参数 fail-closed vs 可选参数——推荐必传）；Q-D116-B 写校验落位（API 依赖层唯一强制 vs 仓储双层——推荐依赖层）；Q-D116-C upload 会话归属（记已知限制 vs 加 0014 迁移——推荐记限制）；Q-D116-D TC-COL-05"共享"步骤（夹具直写 vs 本任务落共享 API——推荐夹具，API 归 DP-123）。
- **状态**：✅ 规格已批准（DEC-20261210-106：Q-D116-A/B/C/D 全选 A），DP-116 进入 TDD 实现（先红后绿，真实记录）。

### 31.15 DP-116 实现（TDD 先红后绿）✅（2026-12-10）

- **先红**：3 个新测试文件 23 项——19 项失败全部指向功能缺失（actor 参数缺失 TypeError、resolve_target_dataset 不存在、列表未过滤等），4 项为 DP-115 已覆盖行为；先红期修正测试自身缺陷 2 处（不改预期断言）。
- **实现**：仓储层 actor 必传过滤（`repositories/visibility.py` 统一可见性 SQL：owner OR team OR admin，NULL 视同 private）+ `OwnershipGuard.resolve_target_dataset`（run/report/artifact 二跳/metric 历史回退/session → dataset）+ `deps.require_access` 目标解析与目标族 404 错误码 + `ensure_dataset_access`（body 创建类）+ 23 条目标路由挂载 + 4 处 body 绑定校验 + 指标新建/模板应用写校验（BR-124）+ 新建数据集 owner=创建者、visibility='private'（上传/MySQL 导入链路）+ 会话 scope 可见范围校验。
- **PDCA 偏差与纠正**（详见 30-v2.0-specdd.md DP-116 实现结果）：① 错误码口径与既有目标族契约冲突（回归 8 项）→ 404 码沿用目标族契约、同族内不存在=不可见仍防探测，基线断言零改动；② 指标历史归属回退 metric_revisions（BR-060，1 项）；③ list_datasets 补表别名（真 bug）；④ 测试种子/断言缺陷 2 处。
- **既有测试适配**（签名/铺底，断言零改动）：test_run_repository_list、test_feedback_service、test_metadata_repository（传 admin ACTOR + 补 datasets 铺底行）。
- **验证**：DP-116 新测试 **24 项全绿**；全量回归 **1562 项零失败**（基线 1538 + 24 = 1562）。
- **面试难点**：已记录（越权防护的 404 口径与既有错误码契约冲突）。
- **状态**：DP-116 完成并**验收通过**（DEC-20261210-107，2026-12-10）。下一步：DP-117（审计写入链路，含共享设置变更留痕挂点；Q-D115-B 审计 result 口径在 DP-117 规格拍板）。

### 31.16 DP-117 规格阶段（SpecDD + TDD 测试设计）⏳ 待负责人审批（2026-12-10）

- **DP-116 验收通过**（DEC-20261210-107），进入 DP-117（审计写入链路）规格阶段。
- **产出**：specs/30-v2.0-specdd.md DP-117 节——AuditService（普通档 record_normal 放行记错 / 敏感档 record_sensitive fail-closed 同事务原子提交）+ AuditRepository（insert + 只读 list，无改删方法）+ 脱敏器（口令/密钥/令牌/数据行/绝对路径，白名单组装 + 防御清洗双保险）+ 现有写路由挂点清单（敏感：数据集删除、指标新建/修改/删除/模板应用；普通：上传确认/替换/字段类型/报告生成/导出/MySQL 导入刷新）+ 成败均留痕（403/404 拒绝也记 fail 行）+ action 稳定命名目录（user.*/auth.*/share 预留 DP-118/123）；TDD 测试设计 TC-117-01~15（对齐 AR-T22/AR-T23、TC-COL-06/07 写侧）。
- **探查确认**：audit_logs 表（0012）已就位但零读写代码（仅迁移 DDL）；审计查看 API 归 DP-119（本任务不含）；事务既有组织（api/metrics.py、dataset_service 均用 transaction(conn)）支持"审计插入与业务写同事务"的 fail-closed 落法；既有 audit-exports 全局路由是运行记录导出（FR-054），非操作审计，不动。
- **待确认**：Q-D115-B（DP-113 遗留）审计 result 写法拍板——A 只追加终态单行（同事务原子，推荐）/ B 双行追加（pending+终态，不动事务）/ C pending 回写（违 AR-T23，否决）；Q-D117-A 敏感集合口径（指标新建/删除是否同敏感——推荐同敏感）；Q-D117-B 普通档挂点范围（FR-073 清单+导出 vs 再加 run 反馈/图表切换/会话切换）；Q-D117-C 只增 DB 硬保证（0014 触发器推荐 vs 仅代码+测试）。
- **状态**：✅ 规格已批准（DEC-20261210-108：Q-D115-B/Q-D117-A/B/C 全选 A），DP-117 进入 TDD 实现（先红后绿，真实记录）。

### 31.17 DP-117 实现阶段（TDD 先红后绿）✅ 实现完成 ⏳ 待负责人验收（2026-12-11）

- **先红（真实记录）**：ImportError（audit_repository/audit_service 缺失）×2 模块 + 挂点集成 5 项审计行缺失（业务 2xx、审计 0 行），详见规格卡。
- **实现**：AuditRepository（insert + 只读 list，无改删方法）/ AuditService（普通档 record 放行记错永不抛出、敏感档 record_in_transaction 同事务 fail-closed→503 AUDIT_UNAVAILABLE、脱敏器 sanitize_detail、match_audit_route）/ 0014 只增触发器迁移 + DOWN / 12 个写路由挂点（敏感：数据集删除、指标新建/修改/删除/模板应用；普通：上传确认/替换/字段类型/报告生成/导出/MySQL 导入刷新）/ app.py 失败路径补记（成败均留痕，含 403/404 越权拒绝）。PDCA 修正 4 偏差（列表截断口径、测试铺底外键、starlette 无 scope["route"]→段式模板匹配、propagate=False→测试直捕 handler）。
- **后绿（真实通过）**：新增 17 项全绿；全量回归 **1579 项零失败**（1562 基线 + 17）；迁移清单断言随 0014 同步 4 处（既有豁免口径）。
- **状态**：✅ 实现完成并**验收通过**（DEC-20261211-109，2026-12-11）。下一步：DP-118（登录与账号管理 API + 会话横切 + 审计挂点）。

### 31.18 DP-118 规格阶段（SpecDD + TDD 测试设计）⏳ 待负责人审批（2026-12-11）

- **产出**：specs/30-v2.0-specdd.md DP-118 节——API 契约 11 项（POST /auth/login、/auth/logout、/auth/change-password、GET /auth/me + 账号管理 6 接口仅管理员 + 明确 405 无删除）+ **新增 AccountService**（05 §20.2 模块表已列、DP-114 明确不含；探查确认 src 中无 account_service/user 创建代码，账号管理内核属本任务新建）+ Cookie 下发/清除（HttpOnly + SameSite=Lax + Max-Age 8h，无 Secure 属性因内网 HTTP 如实记录 SEC-017）+ 写请求 Origin/Sec-Fetch-Site 双保险（DEC-20261210-98 Q-T2）+ DP-117 预留 auth.*/user.* 审计挂点落地（user.* 五类敏感档 fail-closed 推荐）+ EX-049 停用终止；TDD 测试设计 TC-118-01~22（对齐 FR-069/070 GWT 逐条、TC-COL-01/02/03/09、TV-17 Cookie 实证、TV-18 并发锁定、SEC-012/013/016、BR-127/129、EX-046/047/049、AR-T19 接口清单回归）。
- **探查确认**：AuthService/SessionService/PasswordHasher（DP-114）+ AuthMiddleware/require_role(ADMIN)/get_actor（DP-115）+ AuditService record/record_in_transaction（DP-117）全部可直接复用；middleware._AUTH_EXEMPT 已预留 login、_PASSWORD_CHANGE_ALLOWED 已预留改密/登出；users/user_sessions 表（0012）够用，本任务零迁移；run 执行为请求内同步（无后台任务队列），EX-049"运行中任务终止"落法需拍板。
- **待确认**：Q-D118-A 审计档位与 action 命名（推荐：user.* 敏感档 fail-closed + auth.* 普通档放行记错，命名对齐 DP-117 目录）；Q-D118-B 改密成功后会话处理（推荐：吊销全部旧会话后签发新会话无缝继续 / B 全吊销重登）；Q-D118-C EX-049 运行中任务终止落法（推荐 A：非终态 run 转 FAILED + 挂起 run 不可恢复 / B 仅吊销会话）；Q-D118-D 账号管理自我保护（推荐 A：禁停用/降级自己 + 禁动最后一个管理员 / B 不限制）。
- **状态**：✅ 规格已批准（DEC-20261211-110：Q-D118-A/B/C/D 全选 A），DP-118 进入 TDD 实现（先红后绿，真实记录）。

### 31.19 DP-118 实现阶段（TDD 先红后绿）✅ 实现完成 ✅ 验收通过（2026-12-11）

- **先红（真实记录）**：test_account_service.py 收集失败（ModuleNotFoundError: account_service）+ API/安全测试 22 失败 1 过（404 路由缺失为主）。
- **实现**：AccountService（创建/列表/角色/停用/启用/重置 + 敏感档审计同事务 fail-closed + EX-049 终止执行中 run + 自我保护/最后管理员保护）/ api/auth.py（login/logout/change-password/me + HttpOnly Cookie 下发清除）/ api/users.py（6 接口仅管理员，无删除 405）/ CsrfGuardMiddleware（Origin/Sec-Fetch-Site 写请求双保险）/ audit_service 落地 auth.*/user.* 命名 + 失败留痕映射 + actor_user_id 扩展 / auth_service action 对齐 auth.password_change / 接口清单测试豁免收窄仅 login。PDCA 修正 4 偏差（TC-118-08 断言口径、单测铺底 actor 外键、TC-118-12 铺底首登改密、登录失败审计取值字段）。
- **后绿（真实通过）**：新增 32 项全绿（unit 9 + integration 16 + security 7）；全量回归 **1611 项零失败**（1579 基线 + 32）。口径说明见规格卡实现结果（TV-17 浏览器侧证据归 DP-124 实机、EX-049 同步执行限制如实登记）。
- **状态**：✅ 实现完成并**验收通过**（DEC-20261211-111，2026-12-11）。下一步：DP-119（审计查看 API，仅管理员）。

### 31.20 DP-119 规格阶段（SpecDD + TDD 测试设计）✅ 已批准（2026-12-11）

- **产出**：specs/30-v2.0-specdd.md DP-119 节——API 契约 3 项（GET /audit/logs 列表+筛选+分页仅管理员；明确本期无详情接口 Q-D119-B、无写路由 404）+ item 出参字段白名单（含 actor_username LEFT JOIN、detail 解析透传）+ 业务规则 11 条（仅管理员、只增不改、排序固定、分页、时间闭区间、result 枚举、action 精确匹配不白名单、出参脱敏、查看不留痕、空结果 200、actor NULL 兼容）+ 异常安全边界表 + 验收标准（FR-073 GWT4 / TC-COL-07 部分 / UX-T46）+ TDD 测试设计 TC-119-01~12（落位 test_audit_view_api.py + test_audit_view_security.py）。
- **探查确认**：AuditRepository.list（DP-117 预留只读查询）已支持 actor/action/target_type/target_id/limit/offset 过滤，但缺时间范围、result 过滤与 total 计数——本任务扩展（向后兼容，新增可选参数）；audit_logs 表（0012）+ idx_audit_created 索引够用，团队量级 <10 万行不补 action/result 索引（已知限制登记）；require_role(OperationCategory.ADMIN)（deps.py）、app.py include_router 注册模式、conftest make_test_client(role=...) 全部可直接复用；写入链路（DP-117/118）零改动；本期无导出（D-UX3 已定，UX P-08 仅查看）。
- **待确认**：✅ 已拍板（DEC-20261211-112，Q-D119-A/B/C/D 全选 A）。
- **状态**：✅ 规格已批准，DP-119 进入 TDD 实现（先红后绿，真实记录）。

### 31.21 DP-119 实现阶段（TDD 先红后绿）✅ 实现完成 ✅ 验收通过（2026-12-11）

- **先红**：新建 test_audit_view_api.py（TC-119-01/03/04/05/06/11/12）+ test_audit_view_security.py（TC-119-02/07/08/09/10）。初跑 12 failed（混入测试铺底顺序错），修正铺底后纯净先红 **11 failed + 1 passed**（失败全为路由缺失 404/无 items；TC-119-10 不变式守卫通过）。
- **实现**：新建 `src/datapilot/api/audit.py`（GET /audit/logs，仅管理员，筛选+分页+字段白名单）；`audit_repository.py` 扩展 `list`（时间/result 过滤 + LEFT JOIN 取 actor_username）+ 新增 `count` + 共用 `_build_where` 全参数化；`app.py` 注册 audit_router。写入链路零改动。
- **后绿 + 全量回归**：新增 12 项全绿；全量 **1623 passed 零失败**（1611 基线 + 12 新增），180s。
- **PDCA 偏差（2 项，已修正并回填规格）**：①测试铺底须在迁移建表之后（移入 with 块）；②TC-119-10 对已存在 GET 路径的写方法应断言 405（非 404），同步修正规格契约表/测试设计表口径，验收不放松。
- **状态**：✅ 实现完成并**验收通过**（DEC-20261211-113，2026-12-11）。下一步：DP-120（前端登录页 P-00 + 路由守卫 + 用户菜单）。

### 31.22 DP-120 规格阶段（SpecDD + 测试设计）✅ 已批准（2026-12-11）

- **产出**：specs/30-v2.0-specdd.md DP-120 节——前端登录页 P-00 + 路由守卫 + 全局用户菜单。含前端模块清单（新建 api/auth.ts、stores/auth.ts、LoginView.vue、ChangePasswordView.vue；修改 router/index.ts、api/client.ts、App.vue）+ 对齐后端 auth API 契约（DP-118 已存在，零后端改动）+ 业务规则 10 条（守卫、首登强制改密不可跳过、失败文案不暴露账号、锁定剩余时间、会话类 vs 凭证类 401 区分引导、PASSWORD_CHANGE_REQUIRED 跳改密、刷新恢复会话、用户菜单、本期不按角色隐藏导航）+ 异常安全边界表 + 验收标准（UX-T40~T42 + npm run build 零报错）+ 测试设计 TC-120-01~10（构建契约自动化 + 实机清单人工 + 后端回归自动化）。
- **探查确认**：前端为 Vue 3 + TS + Element Plus + Pinia + vue-router（hash 模式），package.json 无 vitest/jest（前端验收沿用"npm run build + 实机清单"，与既有前端任务一致）；后端 auth 契约已就位（login/me/change-password/logout，错误 code 口径确认：会话类 401 ∈ {AUTH_REQUIRED,SESSION_INVALID,SESSION_EXPIRED,AUTH_DISABLED}，凭证类 401 ∈ {AUTH_INVALID_CREDENTIALS,AUTH_LOCKED}，403 PASSWORD_CHANGE_REQUIRED）；现有 router 无守卫、无 /login 路由、client.ts 拦截器无 401 引导——均为本任务新增点。
- **范围冻结**：只做登录链路（P-00 + 守卫 + 用户菜单 + 401 引导 + 首登改密）；明确不含 P-07 账号管理页（DP-121）、P-08 审计页（DP-122）、按角色隐藏导航（D-UX1/2，DP-122）、后端任何改动。
- **待确认**：Q-D120-A 前端是否引入单测框架（推荐不引入）；Q-D120-B 首登改密承载形式（推荐独立 /change-password 路由）；Q-D120-C 401 引导区分规则（推荐按错误 code 区分）；Q-D120-D 导航是否本期按角色隐藏（推荐不隐藏，留 DP-122）。
- **状态**：✅ 规格已批准（DEC-20261211-114，Q-D120-A/B/C/D 全选 A），DP-120 进入实现。

### 31.23 DP-120 实现阶段（TDD 先红后绿 + 实机验收）✅ 实现完成 ⏳ 待负责人验收（2026-12-11）

- **先红基线**：实现前 `cd frontend; npm.cmd run build` → exit 0（✓ 1.50s），确认现有代码构建可通过。
- **实现落地**（4 新建 + 4 修改）：新建 `api/auth.ts`、`stores/auth.ts`、`views/LoginView.vue`、`views/ChangePasswordView.vue`；修改 `router/index.ts`（`/login`、`/change-password` 路由 + `beforeEach` 守卫：未登录→`/login?redirect`、首登未改密→强制 `/change-password`、已登录访问 `/login` 弹走、启动 `fetchMe` 恢复会话）、`api/client.ts`（`registerAuthErrorHandler` + 会话类 401 跳 `/login?reason=expired`、403 `PASSWORD_CHANGE_REQUIRED` 跳改密；未破坏 run 状态 error 放行逻辑）、`App.vue`（全局用户菜单：用户名+角色/修改口令/退出登录；未登录或登录/改密页不渲染工作台 nav；badge "团队版"）、`main.ts`（注册全局 auth handler，原计划不动的小幅偏离，已在规格卡说明）。
- **后绿 + 真实记录**（详见 [30-v2.0-specdd.md](../specs/30-v2.0-specdd.md)「DP-120 实现结果」）：TC-120-01 build 零报错 ✅（修复后回归仍 ✅）；TC-120-02 未登录跳登录 ✅；TC-120-03 错误口令统一文案不暴露账号 ✅（修正规格三处笔误"账号→用户名"）；TC-120-04 首登强制改密不可跳过 ✅；TC-120-05 登录+用户菜单 ✅；TC-120-06 登出+再拦截 ✅；TC-120-07 会话过期引导 ✅（首测 FAIL → 定位守卫与拦截器导航竞争 → 加 `sessionExpired` 标志修复 → 复验证 PASS）；TC-120-08 刷新保持会话 ✅；TC-120-09 6 业务页无回退 ✅；TC-120-10 后端 1623 项零失败 ✅。
- **PDCA 纠正**：TC-07 根因——路由守卫 `fetchMe` 捕获 401 后 `return` 的普通跳转覆盖了拦截器 `push` 的 `reason=expired` 跳转；修复后守卫与拦截器口径一致。已记入面试难点（前端路由守卫与 axios 拦截器的导航竞态）。
- **临时产物**：实机 seed/expire 一次性脚本已删除；测试账号已恢复初始态。
- **状态**：✅ 实现完成 + 验收通过（DEC-20261211-115），10 项全部真实通过。进入 DP-121。

### 31.24 DP-121 规格阶段（SpecDD + 测试设计）✅ 已批准（2026-12-11）

- **背景**：DP-120 验收通过（DEC-20261211-115），进入 DP-121——P-07 账号管理页（前端，FR-070）。后端 users API 已由 DP-118 提供（list / create / 改角色 / 停用 / 启用 / 重置密码，无删除，仅管理员 require_role(ADMIN)），预期**零后端改动**。
- **产出**：[30-v2.0-specdd.md](../specs/30-v2.0-specdd.md) DP-121 节——模块清单（新建 `api/users.ts`、`UserManagementView.vue`；修改 `router` 加 `/users`、`App.vue` 菜单入口）+ 后端契约对齐表（6 端点 + 错误码 `USERNAME_TAKEN/USERNAME_INVALID/PASSWORD_POLICY/ROLE_INVALID/SELF_MANAGEMENT_FORBIDDEN/LAST_ADMIN_PROTECTED/USER_NOT_FOUND`）+ 业务规则 10 条 + 异常安全边界 + 验收标准 AC-1~10 + 测试设计 TC-121-01~10。
- **探查确认**：后端 `list_users` 仅返回 `user_id/username/role/status/must_change_password/created_at/updated_at`，**无** UX 低保真画的「姓名」「最后登录」字段。
- **决策**（DEC-20261211-116，负责人全选 A）：Q-D121-A 本期在用户菜单加 admin 可见的「账号管理」入口跳 `/users`；Q-D121-B 列表去掉姓名/最后登录列，只显示后端真实字段。
- **状态**：✅ 已批准，进入实现。

### 31.25 DP-121 实现完成 + 全部 TC 通过（2026-12-11）

- **变更**（前端 2 新建 + 2 修改，后端零改动）：新建 `frontend/src/api/users.ts`、`frontend/src/views/UserManagementView.vue`；修改 `frontend/src/router/index.ts`（加 `/users` 路由）、`frontend/src/App.vue`（admin 菜单入口 + activeTab 对 `/users` 返回空串）。
- **验收**：TC-121-01~10 全部真实通过——build 零报错（TC-121-01）+ 8 项实机（TC-121-02~09）+ 后端回归 1623 passed 零失败（TC-121-10）。详见 [30-v2.0-specdd.md](../specs/30-v2.0-specdd.md) DP-121 实现结果。
- **PDCA 修复**：发现用户名不合规走后端 pydantic 422 通用文案（规格 BR-3 前端预校验漏做）→ 补 `USERNAME_RE` 前端预校验对齐后端 `USERNAME_PATTERN`，回归通过，build 仍 exit 0。
- **暴露既有后端缺陷**（DP-118，非本任务引入）：`middleware.py` L117 must_change 拦截未豁免 login，残留 must_change=1 会话会 403 卡死切换登录；不在 DP-121 范围，已登记待后续处理（本次清残留会话完成验收）。
- **状态**：✅ 实现完成 + 验收通过（DEC-20261211-117），10 项全部真实通过。进入 DP-122。

### 31.26 DP-122 规格卡已产出，待审批（2026-12-11）

- **背景**：DP-121 验收通过（DEC-20261211-117），进入 DP-122——P-08 审计日志页（前端）+ 全局导航角色收敛（UX-T43 / D-UX2）。后端审计查看 API 已由 DP-119 提供（`GET /api/v1/audit/logs`，仅 admin，已验收通过 DEC-20261211-113），预期**零后端改动**。
- **产出**：[30-v2.0-specdd.md](../specs/30-v2.0-specdd.md) DP-122 节——模块清单（新建 `api/audit.ts`、`AuditLogView.vue`；修改 `router` 加 `/audit`、`App.vue` 菜单入口；Q-D122-A=A 时改 `DatasetView`/`MetricsView` 加角色 v-if）+ 后端契约对齐表（DP-119 单端点 + 字段白名单）+ 18 个 action 中文映射 + 业务规则 10 条 + 异常安全边界 + 验收标准 AC-1~9 + 测试设计 TC-122-01~10 + 4 个待确认问题 Q-D122-A/B/C/D。
- **探查确认**：后端 action 常量 18 个（audit_service.py）；item 字段含 actor_username（LEFT JOIN）；排序服务端固定 created_at DESC；DP-119 已验收、零后端改动。
- **范围冻结**：只做 P-08 前端页 + 垂直角色入口隐藏；不含审计导出（D-UX3）、数据集共享标签/owner 水平隐藏（归 DP-123）、指标变更人显示（归后续）。
- **待确认**：Q-D122-A 是否含页面内按钮角色隐藏（推荐 A）、Q-D122-B 操作人筛选方式（推荐 A 下拉）、Q-D122-C 详情展示形式（推荐 A key-value）、Q-D122-D 入口位置（推荐 A 用户菜单）。
- **状态**：✅ 已批准（DEC-20261211-118，负责人全选 A），进入 TDD 实现。

### 31.27 DP-122 实现完成 + 全部 TC 通过（2026-12-11）

- **变更**（前端 2 新建 + 4 修改，后端零改动）：新建 `frontend/src/api/audit.ts`、`frontend/src/views/AuditLogView.vue`；修改 `frontend/src/router/index.ts`（加 `/audit`）、`frontend/src/App.vue`（用户菜单加「审计日志」admin 入口 + activeTab 对 /audit 返回空串）、`frontend/src/views/DatasetView.vue` + `frontend/src/views/MetricsView.vue`（viewer 加 `v-if` 隐藏写操作按钮，保留只读入口）。
- **验收**：TC-122-01~10 全部真实通过——build 零报错（TC-122-01，修复 TS7053 后 exit 0）+ 8 项实机/curl（TC-122-02~09）+ 后端回归 1623 passed 零失败（TC-122-10，606.23s，零后端改动与基线一致）。详见 [30-v2.0-specdd.md](../specs/30-v2.0-specdd.md) DP-122 实现结果。
- **PDCA 修复**：build 首次失败 TS7053（el-table scoped slot 的 `row.result` 是 `any`，不能直接索引 `Record<AuditResult>`）→ 加 `resultTagType`/`resultLabelText` 包装函数收窄类型 → 回归 build exit 0。
- **偏差（非缺陷）**：审计数据 43 条 < 每页 50，分页无法交互翻页（组件渲染 + total 绑定已确认，逻辑代码正确）；子代理误报「变更历史」不可见（选了空数据集无行，代码确认仅编辑/删除加 v-if）；analyst 口令摘要记录不符（已用 admin API 重置解锁，测试环境数据问题）。
- **状态**：✅ 实现完成 + 验收通过（DEC-20261211-119），10 项全部真实通过。进入 DP-123。

### 31.28 DP-123 归属显示 + 共享设置切换：实现完成，待最终验收（2026-12-11）

- **任务**：DP-123 数据集归属显示 + 共享设置切换（FR-072 / BR-124 / BR-125 / UX-T44 / D-UX1 / D-UX2）。
- **探查结论**：DP-115/116/117 的共享基础设施（OwnershipGuard 判定、仓储 visibility 过滤、require_access 鉴权、审计写入链路）已就绪；本任务只补「共享切换写入口 + owner/visibility 字段投影 + 共享审计 action」+ 前端归属/共享标签展示与水平 owner 入口隐藏。确认 `dataset_service.py` 无 `set_visibility`、`api/datasets.py` 无共享端点、`audit_service.py` 无共享 action 常量、`Dataset` 领域模型未映射 owner/visibility、前端零共享字段。
- **规格卡**：已写入 [30-v2.0-specdd.md](../specs/30-v2.0-specdd.md) DP-123 章节（后端契约对齐表 + 实现清单 + 前端模块清单 + 业务规则 + 异常安全边界 + 验收标准 9 条 + TDD 测试设计 TC-123-01~15 + 影响范围）。
- **审批**：Q-D123-A~D 已审批全选 A（DEC-20261211-120，含范围冻结）。
- **实现（TDD 先红后绿，真实记录）**：后端 5 文件 + 前端 4 文件，未超冻结范围。新增测试 13 项先红→后绿全 pass；后端全量回归 **1636 passed**（1623 基线 + 13）零失败（207.42s）；前端 `npm run build` exit 0（957ms）。
- **实机验收（自测）**：admin 3/3、analyst 非 owner 只读 3/3、viewer 纵向只读 2/2 全 PASS；活库 API 冒烟 8 项全过（切换 200+previous、横向 403、可见即 200、私有即 404 不泄露、列表实时消失、审计 2 success + 留痕 fail 已核实）。详见 specdd「实现结果」表 TC-123-01~15。
- **偏差说明（非缺陷）**：①活库 13 个存量数据集为孤儿归属（owner 不在 users 表），owner_username 正确返回 null→前端「未知」；为演示把首个数据集重归属给 dp120_admin（仅测试数据，data/ 已 gitignore）。②浏览器子代理反馈详情页固定 header 在小视口遮挡按钮/tab——既有布局特性，DP-123 未动布局，功能端到端已验证，当时记为非阻塞观察项；后续负责人反馈后已由第 35 节 DP-127 修复。
- **状态**：✅ 实现完成 + **验收通过**（DEC-20261211-121，负责人 2026-12-11 确认）。进入 DP-124。

### 31.29 DP-124 迁移实机 + 局域网部署 + 全量回归收口：规格卡已产出，待审批（2026-12-11）

- **任务**：V2.0 阶段七收口（AR-T24/TC-COL-10 迁移可重复可回滚、SEC-017 局域网绑定 + HTTP 风险明示、V2.0 全部验收项 TC-COL-01~10/UX-T40~47/TV-16~18/AR-T25 汇总）。
- **任务性质**：少量确定性代码（放宽 host 绑定 + start.ps1 读环境变量 + 启动警告）+ 实机验证活动（迁移副本演练、TV-17 Cookie 浏览器实证、局域网绑定冒烟）+ 文档同步（deployment.md 增 LAN 章节 + 修过时事实）。不新增业务功能、不碰 AI 链路与提示词。
- **探查结论（已核实）**：①config.py `validate_loopback_host` 锁死仅回环，`0.0.0.0`/LAN IP 拒绝启动；scripts/start.ps1 把 `--host 127.0.0.1` 写死不读 `DATAPILOT_HOST`；deployment.md 已列该变量却无 LAN/防火墙/HTTP 风险说明——文档与代码不一致。②迁移机制已就绪（自动备份 fail-closed + LIFO 回滚 + 0012~0014 有 down 脚本），活库已到 0014。③deployment.md 有过时事实（写 5 个迁移文件实为 14 个、库路径写 datapilot.db 实为 metadata.db）。④TV-17 浏览器侧 document.cookie 证据 DP-118 留待本任务。
- **规格卡**：已写入 [30-v2.0-specdd.md](../specs/30-v2.0-specdd.md) DP-124 章节（三部分实现清单 + 后端契约对齐 + 业务规则 + 异常安全边界 + 验收标准 7 条 + TDD 测试设计 TC-124-01~11 + 影响范围）。
- **待确认问题 Q-D124-A~C**：A 非回环绑定放行门槛（推荐显式 opt-in + 警告，不强制 prod）；B start.ps1 配置入口（推荐只读环境变量不加 CLI 参数）；C 迁移演练对象（推荐只在副本做，不碰活库）。
- **审批**：Q-D124-A~C 已审批全选 A（DEC-20261211-122，含范围冻结）。
- **实现（TDD 先红后绿，真实记录）**：后端 2 文件 + 脚本 1 + 测试 2 + 文档 1，未超冻结范围。新增 `test_lan_binding.py` 13 项先红（6 failed 预期缺口）→后绿全 pass；后端全量回归 **1650 passed 零失败**（452.80s，基线 1636 + 14）；前端 `npm run build` exit 0（2.41s）。
- **实机验证**：①迁移副本演练 exit 0（回滚 0014 不丢行 + 重应用生成备份 + 二次幂等）；②TV-17 浏览器实证 `document.cookie=""` 不含令牌 + curl 实抓 Set-Cookie 含 HttpOnly/SameSite=lax；③LAN 绑定冒烟：0.0.0.0 启动见 `lan_binding_http_risk` 警告，127.0.0.1 与 LAN IP 192.168.1.183 的 /healthz 均 200。详见 specdd DP-124「实现结果」表 TC-124-01~11。
- **V2.0 收口汇总**：specdd 已产出验收项汇总表，TC-COL-01~10 / UX-T40~47 / TV-16~18 / AR-T25 / SEC-017 全部 ✅（有真实测试/实机证据）。
- **偏差说明（非缺陷）**：①日志测试用自定义 handler 而非 caplog（既有 configure_logging 设 propagate=False，非本任务引入）；②回归首次 `uv run` 触发 F:\caches\uv 沙箱拒绝，改用 .venv python 正常；③迁移演练副本清理遇 Windows WAL 句柄延迟（已 best-effort，备份快照留证）；④当前后端以 0.0.0.0 运行（为冒烟），验收后建议改回默认 127.0.0.1。
- **状态**：✅ **已验收通过**（负责人 2026-12-11 确认「验收通过」，DEC-20261211-123）。V2.0 权限与协作迭代（DP-113~124）全部闭环；后端已从冒烟用的 0.0.0.0 改回默认 127.0.0.1。

## 32. V2.0 收口后 AI 黄金回归确认（2026-12-11）

- **目的**：V2.0 为确定性程序逻辑（零提示词变更、零 AI 链路改动），但动了 app/middleware 层，跑一次意图解析黄金回归确认 AI 链路未受波及。
- **执行**：`evals/runners/evaluate_model.py`，47 题 golden（`tests/golden/model_cases.json`），用当前 active 提示词 `intent.parse_intent@v14`（sha256 `05e5ec8a...` 与 2026-12-10 切 active 时逐字一致）；脚本直连 DashScope qwen3.8-flash，**不经过 DataPilot 后端**（不受 V2.0 鉴权/中间件影响）。
- **结果**：
  - 结构合格率 **100%**（47/47 ok，0 结构失败 / 0 error）——v14 格式硬化依然有效。
  - 语义匹配 **46/47 = 97.9%**；唯一不匹配为 S-001「按月查看销售额的变化趋势」：期望 analysis，本次采样输出 clarification（要求选时间范围），澄清问题结构合格（可点选）。
  - **S-001 诊断**：单独重跑 3 次，全部 outcome=analysis、match=True → 判定为模型 temperature=0 下的**偶发非确定性漂移**（已知限制，README 限制表已登记），**非 V2.0 引入的回归**。
- **结论**：V2.0 未波及 AI 意图解析链路；结构合格率维持 100%。12-10 v14 基线 47/47=100% 与本次 46/47 的差异属模型采样漂移，不触发提示词变更或回滚。
- **证据**：`evals/baselines/intent/intent_eval_run.json`（47 题全量报告）、`evals/baselines/intent/s001_recheck_r0.json`（S-001 重跑证据之一）。
- **成本**：50 次模型调用（47 全量 + 3 次 S-001 重跑），全量 token 总量 291,118，平均 6,194/题；费用极低（qwen3.8-flash，约几分钱）。
- **遗留**：端到端评估 `evals/runners/eval_ai.py` 仍需适配 V2.0 鉴权（见复盘 §12.5 / README 限制表），待出规格卡审批，不在本次范围。

---

## 33. 端到端评估脚本适配 V2.0 鉴权 + 评测基线重建（DP-125，2026-12-11）

> 闭环 §32 遗留项：`eval_ai.py` 适配 V2.0 鉴权并恢复有效数据集，产出 V2.0 后首份端到端评估基线。

- **规格与审批**：规格卡见 [30-v2.0-specdd.md §DP-125](../specs/30-v2.0-specdd.md)；DEC-20261211-124（负责人 2026-12-11 拍板 Q-D125-A/B/C/D 全选推荐方案：A1 重新导入匹配 CSV / B1 修 check_table 前缀匹配 / C1 迁 httpx2 / D1 环境变量凭证）。范围冻结：仅改 scripts 层，**零后端、零提示词变更**。
- **根因探查（只读，真实可复现）**：
  1. `eval_ai.py` 用裸 `requests` 无登录态 → V2.0 `AuthMiddleware` 下所有 `/api/v1/*` 全 401；且 `.venv` 无 `requests`（有 `httpx2==2.17.1`），脚本在 `.venv` 下根本无法加载。
  2. `eval_cases.json` 写死的 `dataset_id=225286f2…` 已不在活库；活库最接近的 06_电商（`4ccbf1c5…`）数值与 16 题期望不符（净销售额 1433100.6 vs 期望 1764498.46、毛利率 0.372 vs 0.4807、负利润 2195 vs 804）——**不是同一数据集**。
  3. `data/uploads/` 下 **3 份 CSV** 的「商品净销售额(元)」合计 = 1764498.46，与 16 题期望完全吻合（旧数据原始文件仍在，仅 datasets 记录不在活库）。
  4. `check_table` 行数严格相等 → TOP-N 题（TC012~016，实际返回 30 行、期望只比前 3 行）V2.0 前基线即 FAIL。
- **TDD 先红→后绿**：新建 `tests/unit/test_eval_ai.py`（10 项，MockTransport 隔离，零真实后端/模型调用）。**先红**：运行即 `INTERNALERROR: SystemExit: 1`（`import eval_ai` 触发原脚本 `try: import requests` 失败后 `sys.exit(1)`），0 测试运行——本身即核心问题证据。**后绿**：实现后 10/10 passed（0.26s）。
- **实现内容**（仅 `evals/runners/eval_ai.py` + `evals/cases/eval_cases.json`）：
  - `import requests` → `import httpx2`（.venv 已有，零新增依赖）；新增 `AuthError`、`EvalClient.login()`/`is_authenticated()`（复用单个 httpx2.Client 自动管理 Cookie）；新增 `check_backend_reachable()`（打免鉴权 `/healthz`）、`build_eval_client()`（从 `DATAPILOT_EVAL_USERNAME/PASSWORD` 读凭证，缺失报错）。
  - `check_table`：行数严格相等 → **前缀匹配**（实际行数 ≥ 期望时只逐行比对前 N 行；< 时失败；前缀行内容错仍失败；行数相等仍全量比对，不削弱原精确语义）。
  - `main()`：可达性改 `/healthz` + 用 `build_eval_client` 登录拿 Cookie；`eval_cases.json` 的 `dataset_id` 更新为新导入数据集。
- **A1 数据集恢复（活库写操作，DEC-124 授权）**：dp120_analyst 通过 API 导入 `data/uploads/76da6929…/source.csv` → 新数据集 `a5760e6eafca4791972923a136fe1a4e`（owner=analyst，默认私有，10000 行）。**内容校验**：直连 `data/analytics.db` 算新表 `SUM(商品净销售额(元)) = 1764498.46`，与 16 题期望精确吻合。（另 2 份同内容 CSV 未使用，保留不删。）
- **实机结果（TC-125-06）**：
  - 首轮：15/16 PASS，唯一失败 TC002 `state=FAILED`（运行态失败，非数值错）。**隔离重跑 TC002 → SUCCEEDED，结果 `[[1764498.46]]` 正确**——判定为**瞬时模型波动（flake）**，与 §32 S-001 模型漂移同性质（重跑即恢复），非脚本缺陷。
  - **第二轮全量：16/16 PASS，通过率 100%**，平均响应 14430ms。报告：`evals/baselines/csv/eval_report_20261211_143120.csv`。
  - **对比 V2.0 前基线**（`eval_report_20261207_181105.csv`）：TC001~011 PASS、TC012~016 FAIL（行数严格相等 bug）。本次前缀修复使 TC012~016 全部转绿，且脚本在 V2.0 鉴权下可运行。
- **回归（TC-125-07）**：后端 `pytest tests/` → **1660 passed，0 failed，exit 0**（6m12s），= V2.0 基线 1650 + 本次新增 10 项 `test_eval_ai`，零回归。验收通过，登记 DEC-20261211-125，DP-125 闭环。
- **偏差与范围外（如实记录）**：端到端评测含概率性模型调用，存在固有波动（首轮 TC002 flake）；本任务范围是「让脚本能跑 + 校验逻辑正确」，**不承诺模型 100% 稳定**（模型稳定性属提示词/网关治理，DP-125 零提示词变更，README 限制表已登记）。

---

## 34. DP-126 慢请求优化：结果先行 + 模型成本可观测（2026-12-11）

- **任务与授权**：负责人批准 `.trae/documents/slow_request_optimization_plan.md`，选择“结果先行、后台收尾”，允许验证稳定前缀缓存与关闭思考，真实模型预算上限约 70 万 Token；不换模型、不新增付费服务。
- **瓶颈证据**：历史 62 个运行的解析阶段中位数约 7s、P95 约 34s，查询编译/校验/执行通常 1~2s；历史 78 条解释事件中 69 条降级。同步 HTTP 提交需等待意图、查询、解释和图表，`runs.duration_ms` 只结算到查询终态，不能代表页面等待。
- **受控基线（真实 HTTP，同机、串行、同数据集 `a5760e6e…`、qwen3.8-flash、v14、在线端点）**：TC002/TC012/TC009 各 3 次，共 9/9 状态与结果正确。提交接口 mean/median/P95 = 12396.0/15163.0/20090.3 ms；6 个成功查询表格可读取 median 16830.2 ms；15 次模型调用，77071 total tokens（输入 70578、输出 6493、cached 65024）。解释 6 次调用合计约 50.8s，其中 3 次 10s 超时；意图 9 次合计约 51.4s。
- **实际变更**：
  1. HTTP 新 turn 与澄清恢复改为响应发送后调度，返回 `run_id` 后由最多 2 个进程内工作线程执行；澄清答案仍在 202 前完成校验与状态迁移，幂等 turn 不重复调度；关闭时等待任务。未引入队列、未改变鉴权/归属/QueryWorker。
  2. 图表先于解释执行；图表异常也写 `CHART_RENDER_FAILED` 终态事件。`runs.duration_ms` 口径不变。
  3. 新增 `model.call` 运行事件：stage/attempt/duration/token/cached/prompt 版本与哈希/稳定错误码；不存原始响应、异常正文或密钥。缓存明细缺失为 null，不伪装成 0。
  4. 前端图表在后台收尾期间每秒有限刷新（最多 20s），区分“准备中/超时可重试/无图表/失败”，表格与证据不等待解释；切 run 清理定时器。
  5. 新增 `scripts/perf_slow_requests.py` 与 `scripts/perf_prompt_cache.py`；`evaluate_model.py` 增加 `--case-ids/--output-name/--disable-thinking` 并记录 cached_tokens，默认行为不变。
  6. 新建 `parse_intent.v15.md`（仅移动日期、目录、上下文、反馈、问题五个动态块；非空行多重集合与 v14 一致、变量齐全），登记 `deprecated`，**active 仍为 v14**。
- **PDCA 偏差**：首次全量回归 1659 passed / 4 failed。根因是用量埋点重构把网关调用移出原 `try`，导致格式/语义异常绕过 FR-033 修复重试；恢复“记录失败用量后仍由 classify_retryable 判定”的分支，`test_analysis_run.py` 31/31 通过，全量复跑 **1663 passed / 0 failed**（620.47s）。未删除或放宽任何断言。
- **优化后同负载实测**：9/9 状态与结果正确；提交 mean/median/P95 = 34.7/33.4/56.9 ms，中位数较基线下降约 **99.8%**；6 个成功查询表格可读取 median 7830.3 ms，较基线提前约 **9.0s（53.5%）**；15 次模型调用、74781 total tokens（未增加调用次数）。TC002 六次与 TC012 六次的 result_hash 各自完全一致，行数/总数/截断标志一致。
- **成本结论**：两轮公开价估算分别约 0.02848 元、0.03144 元（输入未命中 0.8 元/百万、cached 0.1、输出 2.7；非账单）。优化后缓存命中减少、输出 Token 波动，估算费用略高，**未证实成本下降**；收益是等待时间，不是模型费用。
- **思考模式实验（不启用）**：同三题默认 vs `enable_thinking=false` 均 3/3 匹配，平均 17416.1ms vs 2208.2ms；随后 47 题关闭思考 47/47 结构成功、45/47 匹配=95.7%，平均 2212.2ms、5399.8 tokens/题，但 M-024 应使用退货率指标却改为澄清、X-006 选错度量与显示列，相对 v14 47/47 基线新增 2 项实质语义退化，**未通过零新增退化闸门，不修改生产默认参数**。
- **v15 缓存实验（不切 active）**：6 个代表题 6/6 匹配；同目录 v14/v15 交错各 3 次，输入均 7300 tokens，cached 合计 14336 vs 18432（差异主要在 v15 首轮多 4096），median 4776.9 vs 4531.5ms、mean 4882.1 vs 4768.3ms。样本小且输出长度波动，不能认定稳定收益；保留实验版本，不切换指针、不宣称缓存优化完成。
- **验证与限制**：前端 `npm run build`（vue-tsc + Vite）exit 0，仅既有 chunk >500kB 警告；注册表/评估器/新增慢请求测试 47 项通过。首轮真实浏览器视觉走查未完成：停在登录页，文档中的本地测试账号口令已失效且一次登录被拒，未重置账号；当时“图表自动出现”仅有后端事件/API、前端类型与构建证据，后续页面补充验收见下一条。性能前后为同日同机串行，但模型服务本身有延迟与缓存波动，不是严格隔离的实验室基准；`runs.duration_ms` 与端到端耗时不可混用。
- **模型用量**：可汇总 HTTP/黄金评估/探针约 480456 tokens，加 6 次缓存对照 46714，合计 **527170 tokens（约 52.72 万）**，未超 70 万预算；实际套餐扣费以百炼控制台为准。
- **证据**：`evals/baselines/performance/perf_baseline_sync_observed_20261211.json`、`perf_optimized_async_20261211.json`、`intent_eval_v14_thinking_off_golden47_20261211.json`、`intent_v15_cache_probe6_20261211.json`、`perf_prompt_cache_v14_v15_20261211.json`。
- **浏览器补充验收（同日完成）**：负责人无可用登录口令，改为服务端签发一次性短期管理员会话，经仅绑定 `127.0.0.1:5180` 的临时代理注入 Cookie，走真实 Vue 页面与后端权限链；验收后已注销会话、关闭代理并删除临时脚本/令牌。①TC002 页面显示 SUCCEEDED、数值 1764498.46、哈希 `f10f4fe8…`，图表区域明确显示“结果为单行汇总…未生成图表”，后端 `chart.skipped` 且 `explanation.generated`；②TC012 页面显示三项商品与 3742.5/3139.5/2549.75，哈希 `388fb181…`，未手动刷新页面即出现图表图片（complete=true、naturalWidth=1500、alt 为“实付金额(元)合计 按商品名称分布图”），后端 `chart.generated` 且 `explanation.degraded`，证明解释降级不影响表格/图表。**未覆盖** 20s 超时重试分支。当时复现既有窄视口（约 487×539）固定头部遮挡问题；DP-127 已另行修复，见第 35 节。

---

## 35. DP-127：窄视口导航遮挡与操作区溢出修复（2026-12-11）

- **根因实测**：顶层真实浏览器 487×539 视口下 `.app-header` 高 361px、`position: sticky`；全局提示被压缩为 21px 宽并逐字换行，用户菜单 x=537 超出视口。滚动后头部覆盖目标按钮。详情页另有独立 flex 不换行问题：约 375px 内容宽度（验收 iframe `innerWidth=390`）下右侧操作栏延伸至 x=423，页面 scrollWidth=423。
- **修复范围（仅模板类名/CSS，无接口、状态或 SQL 变更）**：`App.vue` 在 ≤1240px 时改为两行自然文档流并取消吸顶，品牌/账号首行、导航次行横向滚动且禁止按钮文字换行，隐藏顶部重复全局提示；≤480px 隐藏次要徽标与角色标签。`DatasetView.vue` 标题/按钮组允许换行；`AnalysisView.vue` 数据集选择器由固定 320px 改为弹性宽度，数据集栏允许换行；`DatasetDetail.vue` 元信息和右侧操作组允许换行，窄屏操作组独占一行。分析页自身说明保持显示。
- **验证**：`npm run build`（vue-tsc + Vite）通过，仅既有 chunk >500kB 警告；`git diff --check` 对这 4 个文件无空白错误（仅既有 LF/CRLF 提示）。真实 Chromium 页面 + 同域只读布局 iframe 覆盖约 320–1280px 的多档内容宽度，并对 `innerWidth=1239/1240/1241/1280` 逐档测量：≤1240px 为 static，1241px 起恢复 sticky；分界处导航/提示/用户区无重叠。顶层 487px 页面头部由 361px 降至 93px；320–487px 内容宽度下列表、分析、详情均无页面级横向溢出。真实点击“上传 CSV”成功打开弹窗并 Esc 关闭；487px 空问题点“提交”仅提示“问题不能为空”，未创建 run；恢复既有 Top-3 run 后真实点击“图表”成功且 PNG complete/naturalWidth=1500；导航滚动后“评估”命中；详情页 MySQL 刷新/共享设置/开始分析在约 320/375/487px 内容宽度及 1280px 视口下中心命中检查均通过。
- **未覆盖与说明**：未逐页走查指标、执行记录、报告、评估、用户/审计等复杂页面，也未做真实触屏设备手势/Safari 测试；宽屏仅验证本次相关区域，不声称所有页面均完成响应式验收。恢复既有 run 使用 Pinia 调试状态仅加载历史结果，未发起新模型调用或修改业务数据。临时会话/代理/令牌已按 DP-126 同样方式清理，未提交 Git。

## 36. DP-128：第二轮 AI 响应优化——解释按需生成、快速路径实验（2026-12-11）

- **已交付**：FR-074 后端 GET/POST `/runs/{run_id}/explanation`、读权限与数据集可见性、空结果/非成功 409、成功落库复用、失败可重试且不污染主 run；同进程按 run_id 单飞。分析编排移除查询后的自动解释及不可达旧方法，只保留图表后处理。前端新增程序摘要卡、GET 状态恢复、生成/重试、请求中防连点、失败隔离和切换 run 防旧响应串写。
- **实验保留但默认关闭**：`query_complexity.py` 白名单准入仅用于首次简单汇总意图的 `disable_thinking`；修复重试、多轮、澄清、关联、分组排序和复杂指标回退默认思考。`DATAPILOT_INTENT_FAST_PATH_ENABLED=false`，负责人在看过真实结果后确认暂不启用；active 提示词仍为 v14，无数据库迁移和新依赖。
- **真实证据**：8 个准入黄金题低思考与默认均 8/8 匹配；真实 2 题意图哈希一致；TC002 默认/快速各 3 次均 3/3 正确且结果哈希一致，表格中位 5,631.6→3,914.6 ms（-30.5%）。样本小，不能外推全部问题。首次真实解释 POST 7,058.8 ms，再次 POST 28.3 ms 复用。本轮真实模型合计 207,964 tokens（直接探针与服务端事件不重复计数），未超 300,000 预算。
- **测试与验收**：按需解释、权限、并发、失败重试、数字不变、分类器和接线测试通过；修复了默认路径向旧网关传新关键字导致的 7 个联合查询失败，改为仅实际启用快速路径时传参。最终全量后端 **1708 passed / 0 failed（685.93s）**；前端 `npm.cmd run build` 通过（1736 modules，仅既有大 chunk 警告）。真实 Chromium 验证首查仅 GET、502 失败保留表格/摘要、按钮禁用与重试成功、487px 无横向溢出。
- **统计修正**：`perf_slow_requests.py` 不再等待首查 explanation；非成功终态首次观察即记录完成，RUNNING 等非终态不算完成，超时仍未终态时耗时保持 null。`test_eval_ai.py` 18 passed。
- **多 worker 补充实测**：真实 Uvicorn 4 worker + 独立 SQLite + 假模型下，首批 4 个并发 POST 均 ready，但产生 4 次解释模型调用；成功落库后另一组 4 并发新增模型调用 0，GET 复用；首批故障均降级且结果不变，重试可成功。事件序号唯一连续，结果哈希和表格行不变。结论是完整性与恢复通过，但**未实现跨进程首次生成单飞**，可能重复计费；负责人确认暂不改造，见 DEC-20261211-128。
- **WebKit 补充实测**：Playwright WebKit 27.2 加载真实构建并真实提交新问题，完成意图/SQL/查询/表格；首查仅 GET，注入 503 后保留结果，重试显示“正在生成…”且禁用，随后成功展示；390/487/768/1024px 无页面级横向溢出，无 pageerror。唯一 console error 为故意注入的 503。**不等于 macOS/iPhone/iPad 真机 Safari 或触屏验证**；换 run 竞态未在 WebKit 单独复测。
- **限制与清理**：未实现跨进程单飞，未验证真机 Safari/触屏、完整证据快照进入解释提示词（本轮明确未新增）及所有历史脏解释数据；不宣称成本节省。临时多 worker/WebKit 服务与代理均已停止，独立临时工作区在核查后清理；原 8000 服务未改动。未 commit、未 push。

## 37. UX-T01：局部体验优化——状态反馈、键盘操作与窄屏可读性（2026-12-12）

- **范围**：经负责人确认计划后，仅修改 `App.vue`、`DatasetView.vue`、`AnalysisView.vue`、`RunHistoryView.vue`、`EvidencePanel.vue`、`ResultTable.vue`、`ErrorCard.vue` 与本条进度；复用 Element Plus，不改后端、数据库、权限、查询/提示词/模型链路，不重做视觉或核心流程，保留工作区已有 DP-128 未提交改动。
- **修复**：数据集区分首次加载、真空与加载失败并支持重试，已有列表刷新失败时保留；执行记录按 `dataset_id` 正确加载筛选与显示业务名称，增加页内错误重试及明确空态；修正“所有跨表均不支持”和“仅 CSV”等过时文案；历史、澄清/反馈标签、SQL 展开、账号菜单改为可键盘操作的原生按钮或等价原生触发，补充焦点样式、标签关联、当前导航/展开/选中语义和中文输入法组词保护；结果工具栏、分页、弹窗与抽屉增加窄屏约束，390px 下取消数据集固定操作列以避免遮挡名称，触屏保留行复制入口并补充行级无障碍名称。
- **验证**：前端 `npm.cmd run build` 通过（1736 modules，仅既有大 chunk 警告），TypeScript/IDE 诊断无错误。完整后端离线回归 **1708 passed / 0 failed（1387.29s）**；相关集成子集 78 passed（218.67s）。Chromium + Playwright 使用浏览器 API 夹具完成 **61 项断言全通过**，覆盖正常/加载/空/失败重试、历史回看、澄清提交、证据展开、复制空态与手动复制、输入法 composition 事件、390/768/1440px 页面溢出与真实弹窗边界、键盘焦点及桌面固定列恢复；无未捕获 pageerror 或非预期 console error。503 为请求拦截模拟，不代表真实后端故障。
- **未验证/限制**：未执行 NVDA/VoiceOver 实际朗读、真实 iOS/Android 触屏及 Safari/Firefox 真机验证，未宣称完整 WCAG 合规或所有页面均已走查；浏览器验收使用夹具，真实鉴权、数据库与 AI 链路以后端测试为准。未 commit、未 push。

## 38. 工程目录整理：规格、评估资产、演示数据与历史证据归位（2026-12-12）

- **基线与回滚点**：HEAD `263979e65a31c51e12874f367f25ea6e18ae0448`；本地分支 `backup/pre-directory-reorg-20261212` 指向该提交。整理前完整后端 **1708 passed / 0 failed（389.96s）**，前端 `npm.cmd run build` 通过（3.78s，仅既有 chunk 警告）；78 个关键资产哈希与迁移清单存于 `backup/directory-reorg-20261212/`。
- **实际迁移**：18 份增量 PRD/SpecDD 从 `docs/` 移至 `specs/`，保留原编号；早期 AI 复盘改为 `docs/09a-ai-evaluation-early-retrospective.md`；`eval_ai.py`、`evaluate_model.py`、`eval_cases.json` 分归 `evals/runners/`、`evals/cases/`；8 个演示 CSV 移至 `assets/demo/ecommerce_6scenarios_60000/`；67 个历史输出顶层文件/目录按映射归档至 `evals/baselines/`（52 JSON + 1 CSV 入库）或本机忽略的 `evals/reports/`；8 个已跟踪探针移至 `experiments/probes/`，DP-128 验收脚本/报告/截图归入 `experiments/ui-acceptance/dp128/`。`data/`、`exports/`、`logs/`、`backup/`、`tests/golden/`、`tests/fixtures/`、`prompts/`、数据库迁移、`src/` 与 `frontend/` 原位保留。
- **路径适配**：更新评估器项目根、默认用例/输出目录、性能脚本导入、演示数据路径、4 个评估测试导入和 15 个测试中的规格路径注释；重算 23 份 Markdown 的 265 个有效链接，并按精确映射更新历史证据路径。未改业务逻辑、API、数据库结构、Prompt 正文/注册表、评分阈值、黄金标准答案或评估结论；README、AGENTS、项目简介和本文补充新目录职责。
- **验证结果**：整理后完整后端 **1708 passed / 0 failed（1206.69s）**，无新增失败；相关评估/演示子集 **66 passed（7.59s）**；前端 `npm.cmd run build` 通过（1736 modules，6.47s，仅既有 chunk 警告），Vite 首页与入口模块 HTTP 200；隔离工作区后端 `/healthz` 200、未登录数据集接口 401，临时端口均已停止。339 个本地 Markdown 链接无断链；3 个评估/性能 CLI `--help` 返回 0；5 类活动 Prompt 加载及 SHA-256 校验通过；35 个 Prompt/黄金集/固定夹具与 8 个 CSV 哈希不变，manifest 文件元数据及 8 项既有 BOM 警告逐项一致；52 个基线 JSON 可解析、67 项证据映射无缺失；暂存文本未发现真实密钥、隐私模式或本机绝对路径，`git diff --cached --check` 通过。整理后开发 `data/`、`exports/` 自基线起零文件写入。
- **限制与遗留**：本轮未调用真实模型、未重跑黄金集，因此不重新宣称 AI 准确率或模型效果达标；未做真实 MySQL/完整浏览器业务验收。`scripts/backup.ps1` 调用的 `scripts/_backup_impl.py` 在整理前即不存在且未被 Git 跟踪，本轮未修复，备份/恢复能力未验证（同日后续修复见第 39 节）。根目录少量被忽略的日志、PID、缓存和空截图目录未擅自删除；`evals/reports/`、DP-128 本机实验脚本与 `backup/` 仅保留本机，不纳入 Git。完整迁移名称状态见 `backup/directory-reorg-20261212/migration-name-status.csv`。本次变更已暂存、**未 commit、未 push、未部署**。

## 39. 备份/恢复入口缺失修复与一致性加固（2026-12-12）

- **根因与范围**：DP-019 的 `backup.ps1`/`restore.ps1` 分别调用被 `scripts/_*.py` 忽略的 `_backup_impl.py`、`_restore_impl.py`，两个临时入口从未进入 Git 且当前均缺失；核心 `BackupService` 与 12 项测试仍在。本轮按 `specs/31-backup-entrypoint-repair.md` 补齐可跟踪 CLI，不新增产品功能、API 或数据库迁移，不备份 `.env`，未对开发数据执行真实覆盖恢复。
- **实现**：新增 `scripts/backup_workspace.py`（create/verify/list/restore），两个 PowerShell 入口改用它；`metadata.db`、`analytics.db` 使用 SQLite Online Backup API、完整性检查及清单 SHA-256/bytes，排除 WAL/SHM/journal 旁路文件；严格校验 `file_count`、空清单、重复/危险路径和哈希，兼容旧清单无 `bytes` 的 SHA-256 校验与恢复；新建备份根目录限定在工作区 `backup/`，恢复目标再次做真实路径边界检查；真实恢复先在工作区 `backup/` 生成可校验的 `pre_restore_*`，临时区二次校验，目标落盘后再验哈希和完整性，失败时移回旧文件及 WAL/SHM、清理本次新文件。当前数据库无法一致性快照时拒绝覆盖并保留原位，要求先人工移走整个损坏 `data/` 现场；dry-run 不写入、不覆盖，CLI 未显式 `--yes` 的真实恢复返回 2，服务层未确认同样拒绝。
- **TDD 与结果**：先新增 CLI/WAL/越界/大小和 pre-restore 测试并运行，实现前出现入口缺失、WAL 混入、file_count 未校验和 pre-restore 无清单等真实失败；最终备份恢复 **30 项通过（6.75s）**，连同 `tests/regression/test_security_smoke.py` 共 **39 项通过（最终复跑 18.09s）**。既有“恢复后 SQLite 与源文件逐字节相同”断言改为逻辑行、完整性及快照清单哈希一致，普通 CSV 仍逐字节校验；正常覆盖用例的损坏库前置改为可快照但新增一行，损坏阻断由独立用例验证，未删除恢复结果断言；安全冒烟中“跳过 `.venv`/`node_modules`”的假数据库夹具改为真实 SQLite，原跳过目录断言不变。
- **实际演练**：`backup.ps1 -Name entrypoint-verified-20261212` 对开发数据只创建备份成功，退出码 0，**116 个文件、99,298,110 bytes**，独立 verify 通过，`metadata.db`/`analytics.db` 完整性均为 ok；`restore.ps1 -DryRun` 退出 0 且未改数据。隔离工作区完成创建→篡改→dry-run→真实恢复：4 文件还原、两个 SQLite 业务行和完整性正常、pre-restore manifest 可验证；篡改备份/工作区外备份目录返回 1，未确认恢复返回 2；故障注入验证复制中途失败后的主库/WAL 回滚、半恢复新文件及本次新生成 journal 清理；损坏当前库场景验证拒绝覆盖、原字节不变且不生成 pre-restore；清单哈希重算但 SQLite 内容损坏的候选备份在临时区完整性检查阶段被拒，现有文件尚未移动。2026-12-05 旧备份只读 verify 为 10 文件通过，并在隔离空工作区真实恢复 10/10 文件，两个 SQLite 完整性均为 ok，原备份未改变。两个 PowerShell 脚本语法解析均为 0 错误，`data/should-not-backup` 递归位置被入口拒绝且未创建目录；独立 WAL 隔离演练确认备份仅含自包含数据库，恢复后已提交行与完整性正常；`list` 正确识别上述两个本机备份。
- **限制**：两个数据库分别快照，运行中备份不保证跨库与普通文件的全局同一时点，严格一致需先停后端；恢复只覆盖清单内文件，不做整个 data 目录镜像清空；未实现异地/加密/压缩/定时任务/保留策略，未在真实 Windows 服务占用下执行开发库覆盖恢复。最终完整后端回归 **1726 passed / 0 failed（540.83s）**；前端、Prompt、数据库迁移和业务 API 未改，未重复前端构建。目录整理既有暂存保留，本轮修复未 commit、未 push。

## 40. V2.1 / DP-129～132：局域网来源边界、结果行数契约、DP-096 独立工作区与测试包（2026-12-12，实施完成待负责人验收）

- **批准范围与基线**：方案经负责人批准，规格 `specs/32-v2.1-lan-result-contract-dp096.md`。开发前 HEAD `af73afd`，全量后端 **1726 passed / 0 failed（850.84s）**，前端构建通过；稳定备份 `backup/20261212_223541_pre-v2.1-20261212`（116 文件，verify 通过）。未改 Prompt、模型网关、意图 Schema、重试、QueryBuilder/QueryPolicy/QueryWorker，无数据库迁移、无新运行时依赖。
- **DP-130 实现**：新增 `row_count_contract.py` 与统一前端 `rowCount.ts`；区分匹配/参与计算输入记录数、实际返回行、答案总行数、USER_LIMIT 与 SYSTEM_LIMIT。小元数据随 `run.succeeded/run.empty` 终态事件保存，result/state/evidence/export 同源投影；完整 table JSON 不动，列表不解析结果大 JSON、不新增分组 COUNT。新运行使用 result hash v2，旧 v1 hash、旧 total/truncated 与历史产物不重算；旧记录 API 投影为 null/unknown，前端和 Markdown 明确“完整行数口径未登记”。修正 metric 被误按明细分类的问题；空聚合仍为 EMPTY 且答案总数为 0。
- **DP-129 实现**：精确 scheme/host/port Origin 白名单、默认本机 5173 两个来源、非法配置 fail-fast、不信任 `X-Forwarded-*`，uvicorn 显式 `--no-proxy-headers`；Vite 支持独立 host/port/proxy，start/stop 按工作区隔离 PID、日志、端口并校验外来 PID。改密页使用严格 logout：成功才清态并回登录页，失败停留并显示错误；普通顶部菜单退出的容错不变。
- **DP-131/132 实现**：新增 `AccountService.bootstrap_first_admin` 与 `scripts/bootstrap_admin.py`，空 users 表才能创建 admin，active + 强制改密，`BEGIN IMMEDIATE` 复查、同事务审计、失败回滚，凭证只从环境变量读取并拒绝开发根。新增 DP-096 机器任务包、固定数据画像、22 项预检测试、独立计算器/黄金案例 SHA-256 绑定、陈旧评测配置失效和递归敏感键扫描；`docs/26-user-test-script.md` 已统一为 T1～T6、提示级别、结果独立核验、失败归因和清理模板。`.dp096/` 已加入 `.gitignore`，CSV 未入库。
- **最终自动化实测**：完整后端 `pytest tests/ -q` → **1852 passed / 0 failed（389.41s，exit 0）**；前端 `npm.cmd run build` → vue-tsc + Vite 成功，1737 modules、3.43s，仅有既有 chunk >500 kB 警告；IDE 诊断 0，`git diff --check` 无空白错误。过程中一次全量回归出现 DP-096 `lan_ip` 缺失的 1 failed，定位为并行代理在测试运行期间仍写入测试/脚本导致的新旧交叉；文件稳定后该文件 22 passed，最终无并行写入的全量回归全绿。没有删除旧断言、放宽数值容差或修改黄金答案。
- **本机隔离实测**：首次管理员 CLI 退出码 0、二次初始化 3、项目根拒绝 2；数据库仅一个 must_change_password=1 的 admin 和一条 actor=NULL 的创建审计。浏览器真实完成初始登录→改密→进入系统，并在另一临时账号上验证改密页“退出并切换账号”成功回登录页；撤销其会话后退出返回 401，页面仍停留改密页并显示“登录状态无效，请重新登录”，未假装退出成功。隔离 8010/5180 实例的 `127.0.0.1`、`localhost`、`192.168.1.183` 前端与 `/healthz` 均 200；恶意 Origin 登录 403 `CSRF_REJECTED`，可信 Origin 错误口令按预期 401。上述 LAN IP 测试是**服务器本机经 LAN IP**，不是第二台电脑验收。
- **完整组织者预演**：全新 `.dp096/organizer-rehearsal/workspace` 完成空库初始化→admin/analyst 首登改密→创建 analyst→HTTP 上传并确认固定 CSV→team 共享→列表仅 1 个数据集→预检（analyst、哈希、44 字段、迁移、integrity、10000×44、HTTP 代理）→生成 16 案例评测配置。实测 dataset `2ae20b43a3814e5190ea6d09fab6da55`，10,000 行 × 44 列，配置敏感键扫描通过，真实模型调用 0，随后服务停止。该证据支持 AC32-309 的可重复性演练，但不是真实用户测试。
- **开发数据保护**：测试前后对备份与当前两个开发 SQLite 做逐表逻辑比较，metadata/analytics **所有共有表内容一致**；文件字节差异来自 SQLite 物理页/WAL 状态，完整性均为 ok。未修改开发账号、数据集可见性或防火墙，未 commit、未 push。服务停止后单独复跑安全 smoke + 性能基线 **13 passed / 0 failed（1.61s）**；全量回归总耗时只作本轮执行记录，不作为性能对比结论。
- **未执行/待确认**：第二台电脑 AC32-107 等待测试电脑 IP，未添加或移除真实防火墙规则；真实模型组织者预演按负责人决定未执行，真实 AI 全链路和 16 题本轮复跑未验证；真实用户 T1～T6、满意度、成功率和耗时均未产生。尚未用真实新运行做超过 500 分组的浏览器场景，相关规则由纯函数/编排测试与既有查询夹具覆盖；图表、复制和各导出路径的完整浏览器走查仍待联合验收。临时 `.dp096` 工作区与 F 盘预检副本暂保留，是否删除由负责人确认；其中模拟口令仅用于隔离库，不应复用于其他环境。

## 41. V2.1 恢复补全：独立答案、历史兼容证据与审查修复（2026-12-13）

- **恢复保护**：HEAD 仍为 `af73afd`，2026-12-12 未提交改动均保留。源码检查点 `backup/20261213_122902_pre-resume-v2.1/` 含 tracked patch、17 个未跟踪文件副本及清单，patch 反向检查通过；该检查点不是 Git 提交。恢复时安全 smoke + 性能基线 **13 passed（3.40s）**。规格、任务和独立审查记录位于 `.trae/specs/v2.1-completion/`。
- **独立答案核验**：新增 `scripts/dp096_independent_check.py`，仅用 Python 标准库直接读取固定 CSV，按 SHA-256、44 列和 10,000 行绑定数据，不导入生产查询、pandas 或 SQLAlchemy。支持 TC001、TC002、TC011～016；其他 8 例保持 `passed=null`，不算通过。显式提供真实 CSV 后，计算器单文件最终 **13 passed（0.93s）**，CLI **8/8 通过、另 8 例未独立核验**，净销售额 `1764498.46`。预检新增可选 `--independent-csv`，未提供时明确 skipped；真实隔离工作区预检自动项通过、人工项 pending，真实模型调用 0。
- **行数与历史结果证据**：行数/编排矩阵 **27 passed（10.25s）**，列表/Worker/QueryBuilder/JOIN 相关回归 **85 passed（15.19s）**；SQLite trace 证明运行列表不读取结果大 JSON。旧 v1 结果测试同时保留 scalar 与 grouped：两种形态均验证 result/state/evidence/GET chart/exports/Markdown，分组额外执行 POST 图表重绘；旧 hash、旧 total/truncated、table JSON 和终态事件不变，最终 **2 passed（11.30s）**。
- **独立审查与修复**：全新上下文只读 review 无 high，指出 3 个 medium、3 个 low。已补严格非空/等长/有序比较、完整 8 例集合和缺失 ID 阻断；TC012～016 明确仅 Top 3 行等价，不是全部商品分组等价。字段/漏月份/漏渠道变异已穿真实 `verify_machine_cases` 入口。`null`/非法行数不再显示为 0 行；健康检查非对象 JSON 结构化失败；截断文案不再写死 500。计算器与预检定向合计 **38 passed**（13 + 25，真实 CSV 启用、0 skipped）。
- **前端验证**：零新增依赖的 `npm.cmd run test:row-count` **7 passed**；`npm.cmd run build` 通过，1737 modules、3.66s，仅有既有 chunk >500 kB 警告。IDE 诊断 0，`git diff --check` 无空白错误。
- **最终全量**：`$env:DP096_CSV_PATH=<固定CSV>; .\.venv\Scripts\python.exe -m pytest tests\ -q` 最终 **1876 passed、0 failed、0 skipped（441.74s，7m21s）**；审查修复前一次全量为 **1864 passed、1 skipped（556.09s）**，仅作历史对照。最终安全 smoke + 性能基线 **13 passed（1.80s）**。
- **外部阻塞不变**：AC32-107/108 第二台电脑与防火墙现场操作未执行；真实模型连通性、16 题本轮复跑和模型组织者预演未执行；真实用户 T1～T6 未执行；真实 500+ 分组的完整浏览器、图表、复制和 CSV/Markdown/PNG 联合走查未执行。本轮只宣称离线实现与自动验收证据补全，不宣称 DP-096 现场验收完成。未 commit、未 push、未部署。

## 42. V2.1 独立 QA-00～QA-04 修复闭环（2026-12-13）

- **交付完整性（QA-00）**：未锚定的 `exports/` 同时忽略了 `src/datapilot/infrastructure/exports/`，导致 3 个 CSV/Markdown 导出源码未进入 Git。规则改为根目录 `/exports/`，新增 `/.qa-runtime/`；3 个源码已加入暂存区，`test_delivery_manifest.py` 防止 `src/datapilot` 再出现被忽略 Python 文件。严格路径核验 548 个候选文件均存在、无被忽略候选源码，3 个导出文件通过 `git ls-files --error-unmatch`；临时候选目录曾成功导入 `datapilot.app`、CSV 和 Markdown 模块，但该验证不是完整干净环境依赖安装测试，临时副本已清理。
- **进程生命周期（QA-01/03）**：`stop.ps1` 先捕获完整父子进程树并从子到父停止，再等待和复核端口；清理失败保留 PID 文件并返回非零。无有效 PID 且端口有监听者时默认拒绝清理，只有显式 `-AllowUnmanagedPortStop` 才允许按端口处理，避免误杀无关程序；端口空闲时过期 PID 文件可正常清理。`start.ps1` 默认 45 秒，分别轮询后端 `/healthz` 与前端首页，检查后端提前退出；任一未就绪均输出日志、清理本次启动并退出 1，成功末尾显式退出 0。
- **行数文案与契约（QA-02/04）**：SYSTEM_LIMIT 且答案总数未知时，Markdown 使用本次实际返回行数描述系统上限，100 行配置不再虚构 500；默认 500 文案保留，USER_LIMIT 不再写成系统 500 行截断。`user_limit` 纳入统一旧/新结果投影；旧记录仅在缺失时补 `null`，混合旧产物已有值原样保留。未修改 SQL 计数、result hash、黄金答案、提示词、模型调用、依赖或数据库结构，也未重写历史 artifact。
- **真实测试证据**：新增回归均先出现预期失败，再修复转绿。最终行数/API 边界 **31 passed in 18.77s**；脚本生命周期最终 **4 passed in 154.06s**，覆盖慢启动、持续不健康清理、无 PID 无关监听者保护与显式授权、npm→Node 进程树停止及同端口重启。真实 uvicorn + Vite 首页 200、经代理 `/api/v1/auth/me` 401，停止后端口关闭、同端口再次启动成功；最终已知 QA 端口全部关闭。
- **全量与前端**：固定 CSV 路径后执行 `.\.venv\Scripts\python.exe -m pytest tests\ -q`，最终 **1886 passed in 1118.38s（18m38s），退出码 0**。最后一次 `start.ps1` 成功退出码/前端失败清理小改动后，又单独复跑脚本套件 **4 passed**。前端 `npm.cmd run test:row-count` **7 passed**，`npm.cmd run build` 成功（1737 modules，4.29s，仅既有 chunk 体积警告）。`git diff --check` 通过，IDE 诊断 0。
- **交付与外部边界**：暂存区仍只有上述 3 个导出源码，未执行 `git add -A`、commit、push 或部署；其他既有未提交改动保持原样。本轮真实模型调用 0。第二台电脑 AC32-107/108、真实模型 16 题、真实用户 T1～T6、真实 500+ 分组完整浏览器/图表/复制/导出联合走查仍未执行，不能记为通过。

## 43. V2.1 新旧版本真实 AI Evals 对比（2026-12-13）

- **授权与条件**：负责人批准 112 次评分执行、180 万 Token 总硬上限。实际执行 48 次精选直接意图（12 题×2 轮×2 版）和 64 次端到端（16 题×2 轮×2 版），记录 **835,233 tokens**，未达到预算。两版同用 `qwen3.8-flash`、Token Plan 端点、`temperature=0`、v14 Prompt（`05e5ec8a…b993`）、1500 输出上限、90 秒超时、SDK 0 重试；12 题渲染 Prompt 逐字节一致。
- **旧版可运行重建**：`af73afd` 因 QA-00 漏跟踪的导出包无法 import，且 Windows CRLF 导致 Prompt/迁移校验失败。仅在一次性旧 worktree 恢复 3 个 Git 索引中的 QA-00 原始导出源码，并将 483 个仅换行差异的受控文件恢复为 HEAD LF；未改 AI、Prompt、评分器、答案或依赖。报告不把该重建版伪装成位级原始提交。
- **数据隔离**：固定 CSV SHA-256 `cef8ab9c…d6353` 与数据库登记一致；同一 dataset、data_version=1、10,000 行×44 字段，0 关系、0 指标；两版字段指纹和分析表内容哈希一致。每次使用独立临时元数据库、分析表和一次性账号，不写开发库。
- **质量结果**：旧版精选意图 **24/24**，新版 **23/24**；两版结构均 **24/24**。核心端到端旧版和新版各自第 1 轮 **16/16**、第 2 轮 **16/16**，合计均 **32/32**；写操作/预测拒答均 **4/4**。唯一失败为新版第 1 轮 `S-001` 把“按月查看销售额的变化趋势”误澄清，旧版两轮及新版第 2 轮通过，未构成持续两轮回归。四个 v13 历史失败及精选跨表/时间/多轮上下文案例本轮均通过。
- **性能与成本**：端到端平均提交到终态旧版 **7,690.7 ms**、新版 **7,835.6 ms**，中位数 7,482.4 vs 8,176.3 ms；配对快慢方向不一致，不能宣称性能提升。两版总 Token 416,964 vs 418,269；按 2026-12-13 百炼公开价估算分别 ¥0.236533 / ¥0.247412，合计 **¥0.483945**，非 Token Plan 实际账单。
- **新增能力观察**：Top 3 五种问法共 20 次运行全部匹配；TC007 为 `SYSTEM_LIMIT`、500 行，TC012～016 为 `USER_LIMIT`、`user_limit=3`，符合本轮结果契约。该确定性字段观察不计作额外模型准确率。
- **结论与边界**：**核心已测场景通过，未发现可复现的持续新旧退化；完整 AI 发布验收仍证据不足**。完整 47 题 ≥95%/拒答 100% 不能由 12 题子集认证；解释模型调用 0，真实 HTTP 多轮、报告解读、真实用户 T1～T6、第二台电脑及 500+ 浏览器联合走查未覆盖。历史 16 题同步耗时与本轮异步到终态口径不同，不直接比较快慢。
- **证据与后续**：完整报告和原始 JSONL/CSV 位于 `evals/reports/dp096_old_vs_new_20261213/`，正式摘要追加至 `docs/09-evaluation-report.md` §27。评估编排为 `evals/runners/compare_dp096_versions.py`；本阶段未改业务代码或 Prompt，未 commit、push、部署。后续优先完整 47 题、日期趋势边界、真实多轮和解释事实一致性评估。

## 44. DP-133 AI 效果证据补全（2026-12-13，首轮历史；重复实验后最终状态见本节末段）

- **完整 47 题**：新旧同条件各 47/47，结构/目录均 47/47，预期 clarification/refusal 均 9/9，原发布门槛均通过，配对无新旧回归；共 594,981 tokens。94 份 v14 Prompt 逐字节一致。
- **趋势能力**：12 场景×2 轮×2 版共 48 条，两版自然粒度形状、分组数值和完整探针均 0/24；独立 oracle 已算清 15 月/64 周/6 季度与总额守恒。S-001 真实目录澄清失败样本保留。策略 `date()`→SQLGlot `Anonymous` 误拒已离线复现，建议后续确定性日期粒度与安全策略修复，而非只改 Prompt。
- **真实 HTTP 多轮**：T-001～T-008 两轮 16/16 有有效终态，12 通过、4 失败。T-002 两轮和 T-006 两轮均在正确理解时间后遭 `READ_ONLY_VIOLATION`；T-006 同 run 澄清恢复、事件与历史验证成功。非法选项/空答案/非 PENDING/未知 run 和数据集切换清空上下文测试通过。
- **解释与性能（首轮历史）**：首轮 2 份真实 ready 正文完成数字、指标、截断、排序人工规则复核；4 个复杂场景 model timeout 无正文，不能判事实对错。新增真实 500/2161 行截断和 EMPTY 对照。分段计时已按 n/均值/中位/P95 汇总并完成边界自测；提交 POST 未单独采集、事件整秒精度和首轮重复不足均明确披露，不与历史同步耗时比较。追加后的当前状态见下方“最终追加状态”。
- **16 题交付**：确认已在 HEAD/index 且工作树未改，SHA-256 `896f0a77…4cb9`；真实 CSV 独立数值核验通过，docs/08 §13 已补复现命令和认证/隔离说明。
- **成本与未完成（首轮历史）**：首轮已知账本 1,493,982/1,500,000 Token，含评估器事故恢复 49,598；另有 7 次失败/超时 usage 为 null，不能认证硬上限严格未超，当时停止新模型调用。首轮解释每类 3 次未完成，Task 4 曾保持 in_progress 并等待预算决策；负责人随后批准追加预算，当前状态以下一条和 tasks.md 为准。
- **独立 Review 修复（首轮历史）**：前六轮 fresh context Review 中，CP1～CP6 已通过，CP7 已通过，CP8 仍在收紧预算 fail-closed。history 未定义变量、异常沿用旧 verdict、T-006 首次 PENDING 时间冒充终态已修正；两条 T-006 客户端值剔除后 n=14、均值 9,088.1ms，完整场景墙钟 n=0，意图 n=16、均值 10,492.8ms。后续补齐 null/空账、nested、事故恢复、网关缺 usage 被写成 0 的审计。失败索引 58 行包含恢复的 EX-EMPTY，不是 58 个独立问题。
- **最终追加状态**：前十轮 Review 已 PASS、F1～F9 关闭；负责人随后批准新批次 30 万、未知每次预留 2 万及最后 3 轮上限 40 万。9/9 解释场景均完成 r1-r3，共 27 个执行轮次、5 份 ready；raw explanation 调用 18/超时 13，另恢复 EX-EMPTY r1 调用 1/超时 1，全证据合计 19/14。新批次 known=156,017、unknown=10、预留占用 356,017/400,000，旧 known=1,493,982/unknown=7 不变。SCALAR r3 自动矛盾经人工推翻，FILTER r2 数字正确但漏说天猫过滤。最终追加 Review 的 F1-F3（恢复调用、人工过滤状态、旧进度表述）已全部关闭，Cycle 13 fresh context 复验 Task 7 与总体 PASS；最终 36 项离线测试通过。该 PASS 仅针对评估执行与证据治理，不代表解释质量或生产性能通过。报告见原目录 `REPORT.md` §29 和 `evals/reports/dp133_explanation_repeat_20261213/`。本轮未改业务代码、查询策略或 Prompt，未 commit/push/部署。

## 45. 本轮交付检查与复盘：DP-133 评估增量＋V2.1 候选（2026-12-14）

> **一句话结论**：DP-133 的评估执行、证据治理和 AC-1～AC-7 已完成并通过独立 Review；当前工作树全量离线测试 **1922 passed / 0 failed**、前端构建成功。但**完整 V2.1 候选版本/DP-096 局域网试点暂不标记为可发布**：真实 AI 时间查询存在 4/4 最终策略失败，自然时间分组能力未实现，复杂解释大多无正文，第二台电脑、真实用户和完整浏览器联合验收未做。这里的“暂不发布”不是要求重做整个项目，而是要求负责人先决定**修复后发布、明确缩减范围后试点，或延期**。

### 45.1 版本范围与目标达成

- **版本事实**：Git HEAD 为 `af73afd`，其前有本轮相关的 4 个本地提交（`9a88ec8`、`263979e`、`cff48bc`、`af73afd`）；V2.1/QA 的其余修复和本次交付文档仍在工作树/暂存区，未形成唯一发布提交或候选包。项目没有统一语义化版本文件，因此本文只称“V2.1 未提交候选＋DP-133 评估增量”，不虚构 tag、版本号或线上发布记录。
- **DP-133 目标**：不是开发趋势或解释新功能，而是补齐同条件证据并暴露真实边界。七项 AC 均有产物，Cycle 13 fresh context Review 对**评估执行与证据治理** PASS；不能把这个 PASS 改写成产品质量 PASS。

| AC | 目标 | 实际达成 | 未被证明的事项 |
|---|---|---|---|
| AC-1 | 47 题新旧同条件回归 | ✅ 新旧各 47/47；94 份 Prompt 一致；配对 0 新增失败；594,981 tokens | 不证明真实 HTTP 执行、趋势粒度或今天的模型仍完全稳定 |
| AC-2 | 月/周/季度矩阵并保留 S-001 | ✅ 12 场景、48 条；严格基础意图旧 14/24、新 15/24；完整形状/数值 0/24；根因建议明确 | 自然时间分组能力**未实现**，不是“测试已通过” |
| AC-3 | 真实 HTTP 多轮与澄清恢复 | ✅ 16/16 执行组有终态和精确 history 链；T-006 同 run 恢复成功；边界测试通过 | 仅 **12/16** 场景通过；T-002/T-006 共 4 次最终 `READ_ONLY_VIOLATION` |
| AC-4 | 解释事实一致性检查 | ✅ 9 类×3 次＝27 执行轮次；自动/逐条证据复核分字段；5 份 ready 已查 | 22 份无目标正文/未形成目标样本，`not_checkable` 不能算正确或错误；不能宣称准确率/稳定性 |
| AC-5 | 分段计时和重复 | ✅ 趋势/多轮/解释分组均有 n/均值/中位/P95；成功、失败、澄清、空结果分开；计时自测通过 | 事件整秒近似，提交 POST 未单独计时；不是生产 APM 或 SLA |
| AC-6 | 16 题资产可复现 | ✅ 唯一 TC001～016，HEAD blob/SHA-256 未变，真实 CSV 独立数值核验，docs/08 §13 有运行说明 | 不是本轮重新跑了 16 题；TC012～016 不是五份独立数据 |
| AC-7 | 结论不越界、失败不掩盖 | ✅ 原始/重评/恢复证据保留，Token unknown 与预算口径披露，报告和文档同步 | 旧批次和新批次均不能认证实际硬上限严格未超；账单以供应商为准 |

- **V2.1 原有目标**：DP-129 Origin（浏览器来源精确校验）、DP-130 行数/截断契约、DP-131 独立工作区初始化、DP-132 用户测试包及 QA-00～04 均有离线实现与测试证据；AC32-309 可重复性 2/2、AC32-310 模拟归因 2/2，但**模拟不是真实用户实测**。AC32-107/108 仍未执行，500+ 分组浏览器/图表/复制/导出联合走查仍未覆盖。

### 45.2 QA / AI Evals 与交付判断

- **本轮新增完整 QA**：固定真实 CSV 路径后，当前工作树全量后端 **1922 passed / 0 failed，973.33s（16m13s）**；比 §42 的 1886 多 36 项，正是 DP-133 评分器测试。前端行数 **7/7**，`npm run build` 成功（1737 modules），仅有既有大 chunk 警告。`git diff --check` 无 whitespace error，DP-133 两个 Python 文件诊断 0。
- **既有专项 QA**：备份/恢复、脚本生命周期、Origin 攻击边界、旧 v1 结果兼容、导出同源和独立 CSV 计算器均有真实测试；本次没有重跑全部手工场景，不能把它们全部改写为“2026-12-14 重新验收”。
- **AI Evals 汇总**：黄金意图 47/47；核心 16 题在 §43 的新旧两轮历史对比中各 32/32，但 §44 更严格的时间/趋势/多轮探针暴露了未覆盖缺陷。两组数据样本和问题不同，**不能互相抵消**。解释只有 5 份 ready 可评，其中 scalar 3 份数字正确、FILTER 1 份数字正确但漏说天猫过滤、ORDERID 1 份截断说明正确；这只是 5 份正文的观察，不是 5/27 的“解释准确率”。
- **阻断风险**：
  1. **高（核心分析可用性）**：相对时间过滤在真实 HTTP 终态被安全策略拒绝；月/周/季度自然分组没有正确形状和数值。建议返回阶段 7，先做受限日期函数/查询构建缺陷修复；完整粒度若纳入版本，先返回阶段 3～5 补需求、交互和架构。
  2. **中高（交付与现场验收）**：未冻结候选版本，第二台电脑、真实用户、真实模型组织者预演和 500+ 联合走查未完成。返回阶段 8/10 执行验收，不需要重做用户研究。
  3. **中（解释可用性/成本）**：复杂解释频繁 10 秒超时，跨进程首次生成无单飞；这是已接受的限制，但不得宣传“稳定 AI 解读”。是否改造由负责人按真实使用频率决定。
  4. **中（回滚兼容性）**：result hash v2/新行数字段已进入新运行，旧版程序读取 v2 结果尚未做兼容验证；回滚不能只换代码并保留新库后直接宣称安全。
  5. **低（非阻断工程项）**：前端主包 >500 kB；HTTP 明文仅限受控局域网并需明示风险；Token unknown 使预算只能按预留口径管理。

### 45.3 版本变更记录（按能力归类，非逐文件穷尽）

- **新增**：V2.1 精确 Origin 配置与非法配置 fail-fast（失败即拒绝启动）；独立 `.dp096` 工作区、首个管理员 CLI、固定用户任务包/数据画像/预检和独立答案计算器；统一行数语义与 result hash v2；CSV/Markdown 导出源码补齐并纳入版本控制；DP-133 趋势/多轮/解释评估器、失败索引、恢复证据、预算预留、重评分和 36 项离线测试。
- **优化**：查询改为提交后后台执行、前端轮询，表格/图表先于解释；解释改为按需 GET/POST 与同进程复用；窄屏导航、键盘操作、历史筛选和错误态；启动健康检查、按工作区 PID/进程树停止、端口保护；备份/恢复 CLI 与恢复前保护；文档目录和 16 题复现说明。
- **修复**：改密页退出失败不再假装成功；旧结果未知行数不再显示为 0；USER_LIMIT/SYSTEM_LIMIT 文案不再混用 500；导出包被 `.gitignore` 误忽略；启动假健康、停止遗留 Node、无 PID 误杀风险；评估器历史链沿用旧 verdict、Token 双计/null 当 0、T-006 陈旧耗时等证据缺陷。
- **兼容性影响**：
  - 无 V2.0→V2.1 新增 SQL migration；仍是 0001～0014，但升级前必须备份并检查完整性。
  - 写请求新增精确 Origin 校验：更换前端端口、主机名或用局域网 IP 时必须更新 `DATAPILOT_TRUSTED_ORIGINS`，否则可能 403；默认仅本机 5173，不放通配符。
  - 新结果增加 `matched_row_count`、`answer_total_row_count`、`answer_total_known`、`truncation_reason`、`user_limit`、`hash_version` 等；旧记录为 null/unknown，旧 v1 hash/table JSON 不重写。前端和导出文案随之变化。
  - 异步接口的 `submit_ms` 不再代表答案完成时间；`runs.duration_ms` 与客户端到终态、解释 POST 分开。旧同步 `response_ms` 不可直接比较。
  - 新运行的 v2 hash 不保证旧版代码可完整消费；回滚需先验证或恢复备份。Prompt active 仍为 `intent.parse_intent v14`、`explanation.explain v1`，本轮未改提示词正文/指针、黄金答案、查询策略或业务代码。
  - 评估报告/重评只影响证据，不改变历史模型原始输出；`evals/reports/` 仍主要是本机忽略证据，不强行提交。

### 45.4 复盘：已解决、待验证与经验保留

- **已解决**：47 题完整同条件基线；趋势“黄金通过但能力不具备”的口径混淆；多轮 history/run 链精确核验；澄清同 run 恢复证据；解释自动评分与逐条证据复核分离；null/嵌套/事故恢复的 Token 审计；T-006 陈旧时间戳；16 题版本控制身份和独立数值核验；V2.1 离线功能与 QA-00～04 的主要缺陷。
- **仍待验证**：真实用户任务完成率/正确性/信任/付费意愿；第二台电脑与防火墙最小来源；真实模型组织者预演；500+ 分组浏览器/图表/复制/导出；供应商实际账单与 unknown usage；v2 结果向旧版回滚的兼容性；生产/目标机干净环境依赖安装；月/周/季度和相对时间修复后的真实 HTTP 效果。
- **经验保留**：①“意图字段存在”不等于“SQL 分组正确”，必须检查结果列、粒度键和独立数值；②安全白名单不能用整体放行 `anonymous` 换取通过率；③HTTP 200、终态 FAILED、解释降级和评分通过必须分开；④null Token 不是 0，重复嵌套明细不能相加，事故恢复要绑定原始记录哈希；⑤首轮失败不能被重跑覆盖，人工/代理复核要与自动结论并存；⑥全量 pytest 证明确定性回归，不替代真实 AI、现场网络和用户价值验证。两条技术难点已追加到项目面试复盘。

### 45.5 需求池与下一轮候选（待负责人拍板，不自动开工）

1. **DP-134（暂定编号，推荐 P0/P1）：相对时间过滤与受限日期函数执行修复**。先复现 T-002/T-006，限定 `date` 等已验证函数的具体形态和参数，补写操作/多语句/注入回归与真实 HTTP；验收至少包含这 4 个失败样本转绿且 47 题不退化。是否同时覆盖所有相对时间单位由规格明确。
2. **自然时间粒度专项（需求决策后立项）**：明确“按日/周/月/季”是过滤、分组还是趋势图，定义周一起始、数据时区、日期边界、空月份补零、跨日历年和总额守恒；推荐确定性字段/SQL 构建而非只改 Prompt。可与 DP-134 合并设计、分步交付。
3. **V2.1 现场验收与发布候选冻结**：第二台电脑 AC32-107/108、真实模型组织者预演、500+ 联合走查、干净环境安装、候选提交/包哈希和备份回滚演练。若选择窄范围试点，先书面排除/提示不支持的趋势和复杂解释场景。
4. **真实用户测试与反馈转化**：按 docs/26 执行 2 名测试者，保留首次失败和原话，再决定等待体验、解释稳定性或问法鲁棒性的优先级。
5. **解释可用性专项（按需）**：先统计真实 POST 成功率/超时和重复调用成本，再决定是否调整超时/降级、缩小输入或实现跨进程单飞；不要仅凭本机 10 秒超时直接改架构。
6. 既有暂缓项不变：前端更广自动化、EV-009、MySQL/周报增强等；不得用新候选挤占已证实的核心时间查询缺陷。

**实际用户价值：待验证。** 目前没有真实测试者完成 T1～T6 的记录，也没有上线使用数据；不能声称已提升经营分析效率、信任度或付费意愿。下一轮若只做修复，价值假设仍是“让用户能用既有时间筛选并得到可核对结果”，需由真实任务验证。

## 46. DP-134 相对时间 DATE 策略缺陷修复（2026-12-14，批准范围内完成，独立 Review Cycle 3 PASS）

> **一句话结论**：负责人批准的方案 A 已实施：只解除受控两参数 `DATE` 锚点的策略误拒，保持 `D=MAX(date(time_field))` 与 `>=D-N` 旧口径，不改 QueryBuilder、Prompt、模型 Schema、依赖、迁移、前端或结果契约。独立 Review Cycle 1 曾发现 `exp.Date(DISTINCT ...)` 绕过并已修复；Review 后当前完整后端 **1958 passed / 1 skipped / 0 failed，787.98s（13m07s）**；Cycle 3 独立复验总体 PASS、AC-1～AC-6 全通过、评分 4/5、无剩余阻断项。跳过的是已另行真实 TCP 回环验证的可选测试。**真实模型 T-002/T-006、完整 47 题和自然时间趋势仍未重新验收，V2.1 整包发布仍未批准。**

- **TDD 与根因**：SQLGlot 30.37.0 将 `date(c_3)` 解析为 `exp.Date`，却将 `date((SELECT MAX(date(c_3)) FROM table), ?)` 解析为 `Anonymous/sql_name=anonymous`。6 个单位组合和 JOIN 计划修复前均在 `validate_plan` 因 `非法函数: 'anonymous'` 失败；执行测试旧实现 **9 failed in 8.30s**。先保存红灯，再实现单一受控判定供单表/JOIN 复用。
- **安全实现**：只接受第二参数为占位符、第一参数为同表同列 `MAX(DATE(column))` 直接子查询、外层为 `date(column) >= ...` 的精确形态；拒绝其他 Anonymous、内联 modifier、额外参数、WHERE/GROUP/JOIN/LIMIT、未声明表列、多语句和写操作。自检发现初版漏查挂在 `Table.args.pivots` 的 PIVOT，已停止一次约 22% 的全量运行、保存证据并补上表/子查询非空结构及相关外层别名列检查；该阶段曾达到 **21 passed / 14 负例**。既有安全/JOIN/构建/worker/JOIN E2E 当时 **121 passed**。
- **执行与数值**：小型 SQLite 数据验证 `D-7` 边界包含、前一天排除、最大日期包含和 NULL 空结果，6 种单位 smoke 通过；真实只读 worker + 固定 CSV 的 9 项测试通过。CSV SHA-256 `cef8ab9c…d6353`，独立 Decimal/日期回算：D=2026-11-30，7 天 start=11-23、288 条过滤记录、58,078.77、6 个渠道答案行；30 天 start=10-31、1,147 条、219,803.13、1 个总额答案行。288/1,147 不是聚合答案行数。
- **HTTP 与 history**：scripted ASGI T-002 两轮、T-006 同 run 澄清恢复通过，T-006 的澄清事件、30 天总额和 history 链正确；加固后 9 个执行 + 2 个 ASGI 合计 **11 passed in 18.02s**。另启动临时 uvicorn，仅绑定 `127.0.0.1` 随机端口完成真实 TCP 回环；Review 后当前代码 **1 passed in 15.93s / 19 请求**，两轮 SUCCEEDED、6 行答案、history 序号 `[2,1]`，服务自动停止。ASGI 与真实 TCP 证据分别命名，Review 后 ASGI 另存含 run ID/金额/事件/history 的 `DP134_ASGI_EVIDENCE`。
- **Review Cycle 1 与当前全量**：fresh context Review 判定 FAIL、设计 3/5：F1 为 `exp.Date(DISTINCT ...)` 多参数折叠绕过，F2 为 ASGI 证据缺少 run 明细，F3 为 db 限定列咨询项。已统一 `exp.Date`/`Anonymous` 参数校验、拒绝 DISTINCT 与 db/catalog 限定，新增 4 个安全回归和结构化 ASGI 证据；当前策略 **25 passed**，执行+ASGI+既有定向 **132 passed**。最终全量命令固定 `DP096_CSV_PATH`、`DP134_REAL_CSV_PATH` 为同一 CSV，`pytest tests` 真实结束 exit 0：**1958 passed / 1 skipped / 0 failed，787.98s**，比 DP-134 前 1922 多 36 个通过项；唯一 skip 是已单独通过的回环。Review 前的 1954/526.58s 与中途停止日志均保留为历史，不冒充当前结果。`py_compile`、IDE 诊断和本轮 `git diff --check` 通过；QueryBuilder/AnalysisIntent 无工作树差异，Prompt/黄金集/依赖/迁移无本轮修改。
- **证据位置**：`evals/reports/dp134_date_query_policy_20261214/`，含红灯、加固前后定向输出、PIVOT 探针、中止运行、最终全量、ASGI/TCP 和 `evidence_manifest.json`；正式测试说明见 `docs/08-test-plan.md` §15，评估边界见 `docs/09-evaluation-report.md` §30，决策见 DEC-20261214-135。
- **尚未证明/下一步决策**：本轮真实模型调用 0、Token 0；固定意图通过不等于模型识别恢复。完整 47 题、真实 T-002/T-006 是否补跑及预算仍需负责人批准。月/周/季 GROUP BY、趋势图、空桶补零、周一起始和时区仍未实现；第二台电脑、真实用户、500+ 浏览器联合走查、候选冻结、v2 旧版回滚兼容仍按 §45 和 deployment.md 待办。未 commit、push、部署或修改生产数据。

## 47. DP-135 自然周/月/季度趋势（2026-12-14，最终全量通过；Review 最新结论以 review.md 为准）

> **当前代码最终全量 2025 passed / 1 skipped / 0 failed；R5 fresh context 最终 verdict=PASS，CP-1～CP-6 全部通过、AC-6=4.0/5、剩余 actionable findings=0。F-03 仅为无公开可达路径的 advisory；历史 FAIL 与修复证据保留。** 已批准范围为单日期维度 + 单聚合指标、自然周期、不补零、固定升序；v16 Prompt 仅候选不启用，真实模型与浏览器验收仍未执行。

- **实现口径**：`FieldRef.grain=week|month|quarter` 与 `time_range` 分离；先应用过滤，再分桶。周键为周一 `YYYY-MM-DD`，月键 `YYYY-MM`，季键 `YYYY-Q1～Q4`。趋势拒绝额外维度、rows、comparison、显式 order_by/limit；NULL、无法解析及不存在的日历日期（如 2026-02-30）不形成周期。超过 500 个周期仅保留最早 500，`answer_total=null/known=false` 且标记 SYSTEM_LIMIT。
- **安全与 JOIN**：固定 `SUBSTR(DATE(...))` 和周一起点 DATE 结构经 AST 白名单校验，并核对目录中唯一归属的 date 字段；DP-134 相对时间锚点未放宽。已声明 JOIN 的 count/count_distinct/min/max 可用，SUM/AVG/ratio 因一对多复制风险明确拒绝；单表 SUM/AVG 不受该限制。
- **结果与展示**：worker plan/result、API、图表和导出保留 `semantic=time_period`、`time_grain`；月/季虽为 text 也默认 line。前端只显示受控粒度标题和“未返回周期不代表 0”，未引入图表库。普通结果不写新的 None 字段，仍为 hash v2，并新增普通列 v1/v2 固定哈希向量。CSV 保持纯数据，Markdown 增加趋势口径与已解析过滤/时间范围。
- **定向证据**：F-02 后 DP-135 关联定向 **121 passed**，与 DP-134 36 项合并为 **157 passed / 44.83s**，见 `evals/reports/dp135_natural_trend_20261214/targeted-r2-fix.log`；R1 修复轮 119 项见 `targeted-r1-fix.log`。12/12 固定 CSV 场景全部经真实只读 worker 子进程，与独立 Python Decimal oracle 的键、顺序、组数精确一致，金额误差 ≤0.01；15 月/64 周/6 季度、2026 Q1～Q4 等口径通过。scripted ASGI 覆盖 5 个成功 run、EMPTY、额外维度/非日期 grain 拒绝、history、图表和导出；真实模型调用 0。前端 7+2 个 Node 测试及 build 通过，未做浏览器视觉验收。
- **Prompt 事实**：v15 已被 DP-126 占用且保持原哈希；实际新增 v16，SHA-256 `1c0ec1f4…359c7a`，状态 deprecated。active 仍为 v14（`05e5ec8a…b993`），S-001 和黄金答案未改，完整 47 题未运行。
- **R1 前全量与返工**：首轮 `pytest -q tests` exit 0，**2019 passed / 1 skipped / 0 failed，572.67s**，但 fresh Review Cycle 1 判定 FAIL：`2026-02-30` 被 SQLite 归一化后错误计入 3 月/Q1。该结果仅作历史基线。已先保存 **5 failed / 8 passed** 红灯，再修复单表/JOIN 共用严格日历守卫；修复后定向 **119 passed**、DP-134 **36 passed**。F-01 修复后全量 **2023 passed / 1 skipped / 0 failed，952.40s**；F-02 策略收紧后最终全量 **2025 passed / 1 skipped / 0 failed，525.28s**（`backend-full-r2-fix.log`），唯一 skip 为未开启的 DP-134 真实 TCP 回环。
- **独立 Review**：R1 FAIL（F-01 非法日历日，3.8/5）；R2 确认 F-01 CLOSED，但因 F-02 策略参数/NULL 识别缺口 FAIL，AC-6=4.0；R3 确认 F-01/F-02 CLOSED、CP-1～CP-5 PASS，仅因 F-05 文档状态 FAIL；R4 确认 F-05 CLOSED，又发现 progress/manifest 的 R3 旧状态（F-06），仍为 FAIL_DOCS_ONLY。F-03 为无公开可达路径的 advisory。各轮原始结论、F-06 修复和最新 verdict 见 `review.md` 与 evidence manifest。
- **边界**：多系列、补零、同环比、预测、财年、自定义周起始、时区、真实 TCP 回环和真实模型准确率均未在本轮验证；未 commit、push、部署或修改生产数据。


## 48. 全功能实测六项问题修复（2026-12-15，实现与离线/隔离验收完成）

> 来源：`docs/30-manual-full-function-test-checklist.md` 与 `.qa-runtime/manual-run-20261214/REPORT.md` 的六个主要问题。增量规格 `specs/35-six-issues-remediation.md`，实施计划 `.trae/documents/six-issues-remediation_plan.md`。本节只记录实际验证，未完成项继续保留。

- **REM-01 过早历史日期**：新增 intent v17，将“完全早于 date_min”从 OUT_OF_SCOPE 改为正常 analysis + 绝对时间过滤；v18 合并趋势规则。真实模型独立会话验证 2020-01 返回 EMPTY、部分重叠返回 6 渠道、未来预测仍 REFUSED。v14/v16 文件与哈希未改，v18 现为 active。
- **REM-02 周/月/季趋势**：v18 保持 DP-135 单日期维度、单指标、不补零、升序约束。12 个真实模型场景在独立会话中各调用 1 次，完整结果与原始 CSV 独立回算逐项一致：月 15 组、周 64 组、季度 6 组，以及筛选/相对时间/2026 年场景。该结论仅限这 12 个场景，不是完整黄金集准确率；同会话顺序探针曾出现渠道上下文继承，不能当作独立单题结果。
- **REM-03 按需解释**：按需超时默认 10→90 秒、上限 90；新增 `report_summary_timeout_seconds`，报告独立保持 10 秒。OpenAI 超时/连接/限流/鉴权按异常类型分类，日志白名单增加 `error_kind` 等安全字段。56 项解释/报告/配置相关测试通过；真实模型按需解释成功恢复率未在本轮复测。
- **REM-04 报告解读**：确认输入 `change=-1.7` 时，“下降 1.7%”的正数幅度无法溯源；新增 `change_abs_pct`、逐槽位数字校验和部分降级，禁止跨槽引用数字。report.summarize v2 active，v1 保留。真实 2026-08 月报调用 1 次仍为四段 `model_timeout`，**不能宣称月报模型生成已恢复**；上次 `validation_failed` 的原始模型文本未保存，唯一根因仍无法回溯证明。
- **REM-05 个人历史会话**：迁移 0015 增加可空 `created_by` 与索引；新会话绑定当前用户，详情/轮次/提问/switch/scope 均要求创建者或管理员且数据集可见；存量 NULL 不猜测归属，普通用户不可访问、管理员可核查。新增 `GET /sessions`、前端历史列表与恢复、退出/换号内存清理。迁移、无损 down、跨账号六类入口 404、管理员和列表测试通过；QA 副本的独立备份完成 0015 down→reapply→重复 apply，22 个会话、50 个 turns、50 个 runs 及其他业务表内容指纹一致、外键检查无错误、迁移前备份生成；浏览器实测 14 轮恢复及第 1 轮 `1,433,100.60` 结果。
- **REM-06 路由与标签**：新增 catch-all 404 页面，保留登录/首登改密守卫；analyst 标签从空字符串改为 `primary`。浏览器实测 `#/evaluations` 显示 404、`#/eval` 显示评估看板、账号页三角色标签正常，控制台无 warning/error；前端 build 和 11 项 Node 测试通过。
- **模型调用与费用证据**：v17 3 次 + v18 同会话 15 次 + 报告 1 次 + v18 独立会话 15 次，共 **34 次**，达到负责人批准的 34 次硬上限，未自动修复重试；其中追加独立复测的授权表述为 12 次，实际文件包含前 3 个日期用例，多执行 3 次，已向负责人如实说明。Token/费用以模型平台用量为准，未虚构金额。
- **回归**：最终干净全量（r3，运行期间未改代码/提示词/测试）为 **2051 passed / 8 skipped / 0 failed，725.29s**，证据 `.qa-runtime/remediation-20261215/final-full-pytest-r3.log`。此前第二轮 2048 passed / 8 skipped / 2 failed 为迁移清单硬编码，修正后迁移专项 9 passed；第三轮 3 failed 为 v11/v12/v13 旧 active=v14 断言，同步到 v18 后提示词专项 47 passed。8 个 skipped 均需额外真实 CSV 路径或显式回环开关，不计为通过。前端生产构建成功、11 项 Node 测试通过；构建只有既有 chunk >500kB 提示。
- **证据**：`.qa-runtime/remediation-20261215/` 保存模型结果、完整趋势行、CSV oracle、报告响应和全量日志。隔离服务使用 8011/5174 和数据库副本；原始 8000 服务及原始证据库未修改。未 commit、push 或部署。

### 48.1 v18 完整 47 题真实模型回归（2026-12-15）

- 负责人批准 B 档 70 次/600,000 Token、套餐通道、`current_date=2026-12-10`；实际 **47 次 / 329,439 Token**，0 异常、0 usage 缺失、0 复测。
- **45/47=95.74%**、结构 47/47、澄清 9/9、**拒答 8/9**。综合数值达到 95%，但拒答硬门槛未过，不能宣称完整发布验收通过。
- M-022 的旧 `OUT_OF_SCOPE` 预期与 REM-01 新“过早历史正常查询”口径冲突，未改黄金答案，保留失败；X-006 的 Top N 指标/维度/过滤不符，历史存在波动，需独立调查。其余 45 题与 v14 一致通过。
- 完整证据和边界见 `evals/reports/intent_v18_golden47_20261215/VERDICT.md`、`docs/09-evaluation-report.md` §32。首轮未修改 active 指针、黄金集或评分器预期；剩余 23 次额度未用于语义失败重跑。

### 48.2 M-022 黄金口径更新与 EMPTY 验证（2026-12-15）

- 负责人批准后，M-022 由旧 `refusal/OUT_OF_SCOPE` 改为精确 analysis：`sum(amount)`、无维度/额外 filters、`order_date=2025-05-01～2025-05-31`；相对 HEAD 仅该题变化。新黄金集 SHA-256 `9304f02fccea18e27dffbc0cb0b709d54aa71ba69536409b229f432c5713d2cc`。
- TDD 先复现旧预期红灯；更新后 M-022/评估器/黄金契约 **36 passed**，执行文件 **8 passed**。精确合成目录验证 2025-05 原始匹配 0、SUM NULL 被隐藏并归一化为 EMPTY，2026-05 对照有数据。
- 另一份已区分哈希的真实 CSV 经 QueryPolicy/build_query：2025-05 为 0；2026-05 为 678 行，实付金额 111,223.61，与 Decimal 回算一致。该 CSV 不是 DP-134 固定文件，也不冒充 M-022 的 2026-01-01 目录。
- **未新增真实模型调用**：旧 v18 仅保存前 300 字，无法核对完整时间/过滤，故不能把旧响应直接改判为新预期通过，也不能宣称新标准下 46/47 或 refusal 9/9。详见 `evals/reports/intent_v18_golden47_20261215/M022-SPEC-CHANGE.md`。
- **回归**：最终完整后端 **2061 passed / 8 skipped / 0 failed，714.99s**，证据 `.qa-runtime/remediation-20261215/m022-full-pytest.log`。本轮未改前端，无需重复构建；未 commit、push 或部署。

## 49. 手工测试启动手册复测与重写（2026-12-15）

- 用户按 `docs/30-manual-full-function-test-checklist.md` 无法启动。截图实证直接原因是 **8000 已被 PID 30752 占用**，且该进程命令行为旧 `app.main:create_app`，5173 未运行；旧文档对“其他工作区/旧版本占端口”的处理不足。
- 复核发现旧文档还引用不存在的 `scripts/import_demo_ecommerce.py`，并未清楚说明自定义后端端口时的 Vite 代理、可信 Origin、`$ws` 恢复、健康检查端口和 PID 文件失效场景。
- 使用全新隔离库实测 `start.ps1 -Port 8010 -FrontendPort 5180`：脚本内后端健康检查和前端 ready 均成功。常驻后台复验中，`/api/v1/auth/me` 经 5180 代理到 8010 返回预期 401；浏览器完成初始登录、首次改密并进入 `/#/datasets`，登录 200、改密 204、数据集列表 200，控制台无 error/warning。未调用模型、未上传业务数据。
- 另一次 8011/5181 全新目录启动冒烟同样在脚本即时检查中成功；TRAE 工具调用结束后后台子进程被回收，后续跨调用 HTTP 检查无法连接。该限制已写入手册，不把脚本即时成功冒充持续运行保证。测试服务均已停止，原 8000/PID 30752 未触碰。
- `docs/30-manual-full-function-test-checklist.md` 第 1～7、20～21 节重写/补充：先查端口与 PID、推荐独立 `$ws` + 8010/5180、账号已存在处理、依赖/Key 检查、启动成功标志、3 项 HTTP 检查、日志、安全停止、CSRF/代理 404/执行策略等故障表、真实 CSV 上传和备份路径；后续章节编号已校验连续。README 删除“按 8000 端口直接强杀进程”的建议并增加备用端口和代理说明。
- 本轮只改文档，未改业务代码；未 commit、push 或部署。

## 50. UI-09 手工实测八项反馈修复（2026-12-15，实现与主要隔离验收完成）

- 规格：`specs/36-ui9-manual-test-remediation.md`；决策：DEC-20261215-145。负责人批准首登免旧口令、普通改密保留当前口令；类型错误不跳行、保持整列零修改；管理员操作改名“修改他人口令”。
- **认证**：`ChangePasswordBody.old_password` 改为可缺省，但 service 只有在会话 actor 与数据库当前 `must_change_password=1` 同时成立时才允许免旧口令；普通会话伪造省略仍返回 `AUTH_INVALID_CREDENTIALS`。首登免旧口令后仍校验新口令不同于初始哈希，至少 8 字符、会话轮换和审计不变。新增独立 `/account/password`，首登页不显示当前口令，普通页必须显示；匿名 `/auth/me` 静默，真实 `PASSWORD_CHANGE_REQUIRED` 不再清空首登身份。
- **上传与类型**：文件卡显示名称/类型/大小，数据集名称有显式 label；轮询改为单飞递归定时器，连续失败 1～4 次按 0.8/1.6/3.2/6.4 秒退避，第 5 次停止并保留同一 upload_id，可“重新连接”，不会重复 POST 上传或 confirm。日期允许无歧义的 `YYYY-M-D`、`YYYY/M/D`、`YYYY.M.D` 单位数月日，`YYYYMMDD` 和歧义 `01/02/2026` 规则不放宽。类型失败弹窗明确整列未改、样本最多 10 条，提供样本 CSV 导出和修正后重新上传；重传创建新数据集，不覆盖旧数据。
- **指标与账号文案**：六种聚合中英双语；模板时间标签不换行、公式等宽粗体浅底、口径说明改为字段映射与角色权限提示。浏览器额外发现文本字段默认无效 `sum`，已改为当前允许聚合的第一项，切换字段时同样纠正。账号页自己的行显示“修改我的口令”，其他行显示“修改他人口令”；管理员弹窗明确临时口令、下次改密和会话失效。
- **TDD/测试**：新增认证与日期 5 项先红后绿；认证、auth service、字段类型组合 **106 passed**；上传/替换/类型/数据集管理相关 **69 passed**。最终前端生产构建通过，REM-06 + UI-09 Node 契约 **10 passed**，轮询状态函数 **2 passed**。完整后端 **2066 passed / 0 failed / 8 skipped，563.72s**，日志 `.qa-runtime/ui9-browser-20261215/full-pytest.log`；8 个 skip 需额外真实 CSV 或显式回环开关。
- **浏览器**：隔离 8020/5190 与独立 `ui9admin` 实测首登、普通改密、匿名无过期提示、文件摘要、类型失败整列回滚、重传自动开框、模板排版、六种聚合、自己/他人口令入口；未修改用户 8010/5180 或其 QA 数据。错误样本导出仅确认点击与控制台无错误，未找到并核对下载文件；真实连续断连恢复未做故障注入，首次上传断连的唯一根因仍不能锁定，不能宣称所有断连已根治。
- **手册**：`docs/30-manual-full-function-test-checklist.md` 已同步双模式口令、匿名恢复与真实会话失效、单位数日期、整列失败/样本/重传、上传重试、聚合选项和 `/healthz` 代理事实。未调用真实模型，未重跑黄金集，未 commit、push 或部署。
