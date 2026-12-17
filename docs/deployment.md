# DataPilot 部署文档

- 版本：0.1.0（MVP 发布）
- 适用操作系统：Windows 10 / 11
- 最后更新：2026-12-17

---

## 0. 先选部署方式：个人换机、继续使用旧数据、局域网访问

| 目标 | 推荐做法 | 是否复制数据库 |
|---|---|---|
| 在另一台电脑重新体验，使用虚构测试数据 | 复制源码 → 安装依赖 → 新建隔离工作区 → 初始化管理员 | 否 |
| 把本机已有账号、数据集、历史记录迁到新电脑 | 先停止旧实例 → 创建并校验备份 → 新电脑恢复到**专用新工作区** | 是，但必须用一致性备份，不能复制正在写入的 `metadata.db` |
| 同一局域网内另一台电脑/平板访问本机 | 不复制项目；按 §9 只开放前端端口，后端仍留 `127.0.0.1` | 否 |

**安全边界**：不要把 `.env`、API Key、真实业务 CSV、`data/`、`.qa-runtime/`、`backup/`、`.venv/`、`node_modules/` 发到公开仓库或不可信网盘。换机复制只带得到授权的源码、`prompts/`、`assets/`、`tests/`、`scripts/`、`docs/`、`specs/` 和锁文件；密钥在新电脑重新设置。

### 0.1 最短路线：另一台 Windows 电脑全新安装

以下命令以 `D:\DataPilot` 作为示例项目目录。请先把 `Set-Location` 后的路径改成你本机实际解压/克隆目录（当前这台机器是 `E:\AI\AI-Portfolio\DataPilot`），进入项目根后，后续相对命令不变。

**第 1 步：安装运行环境**

安装 Python 3.12（3.12.10 已验证；要求 `>=3.12,<3.13`）、Node.js 22 LTS 或符合 `^20.19.0 || >=22.12.0` 的版本、Git 和 uv。安装后重新打开 PowerShell：

```powershell
python --version
node --version
npm.cmd --version
uv --version
```

如果 `npm` 被 PowerShell 执行策略拦截，使用 `npm.cmd`，不要为了运行项目直接关闭整个系统的脚本保护。

**第 2 步：取得源码并安装依赖**

```powershell
Set-Location "D:\DataPilot"  # 示例路径，请替换为本机实际项目根目录
uv sync
npm.cmd ci --prefix frontend
```

`uv sync` 创建后端 `.venv`；`npm ci` 按 `frontend/package-lock.json` 安装前端依赖。不要把旧电脑的 `.venv` 或 `node_modules` 直接复制过来。`.env` 不是启动必需文件；如需 MySQL 等本机配置，对照 `.env.example` 在新电脑重新填写，不要照搬旧机器的连接信息，也不要把密码写进示例文件。

如果暂时没有 Git 仓库，可从旧电脑复制**源码压缩包**，但必须排除 `.venv`、`frontend/node_modules`、`data`、`.qa-runtime`、`backup`、`logs`、`exports`、`.env` 和 `frontend/dist`。这些都能重新生成或属于本机运行数据。

**第 3 步：设置模型 Key（需要 AI 提问和 AI 解读时）**

在新电脑的 Windows 用户环境变量中设置，或在当前 PowerShell 窗口临时设置。不要把真实 Key 写进 `.env`、源码、截图或本文档：

```powershell
# 只在当前窗口生效；关闭窗口后需重新设置
$env:DATAPILOT_MODEL_PROVIDER = "dashscope"
$env:DASHSCOPE_API_KEY = "在新窗口中输入你的真实Key"
```

不设置 Key 也能启动、登录、上传 CSV、修正类型、建立关联和查看页面；AI 意图解析与 AI 解读不可用。若要永久保存，使用 Windows“编辑账户的环境变量”，不要使用 `setx` 把密钥留在命令历史中。

**第 4 步：创建全新隔离工作区和管理员**

```powershell
Set-Location "D:\DataPilot"  # 示例路径，请替换为本机实际项目根目录
$ws = ".qa-runtime\new-pc-20261217"
$backendPort = 8123
$frontendPort = 5280
$env:DATAPILOT_TRUSTED_ORIGINS = "http://127.0.0.1:$frontendPort,http://localhost:$frontendPort"

$env:DATAPILOT_BOOTSTRAP_ADMIN_USERNAME = "admin"
$env:DATAPILOT_BOOTSTRAP_ADMIN_PASSWORD = "现场设置的一次性强口令"
& ".\.venv\Scripts\python.exe" scripts\bootstrap_admin.py --workspace-root $ws
Remove-Item Env:DATAPILOT_BOOTSTRAP_ADMIN_USERNAME -ErrorAction SilentlyContinue
Remove-Item Env:DATAPILOT_BOOTSTRAP_ADMIN_PASSWORD -ErrorAction SilentlyContinue
```

看到 `"ok": true` 才表示初始化成功。该 CLI 只允许在用户表为空时创建首个管理员；已有用户时不会覆盖密码。`$ws` 应使用相对路径或明确的新目录，不要指向旧生产工作区。

**第 5 步：启动并验证**

```powershell
Set-Location "D:\DataPilot"  # 示例路径，请替换为本机实际项目根目录
$ws = ".qa-runtime\new-pc-20261217"
$backendPort = 8123
$frontendPort = 5280
$env:DATAPILOT_TRUSTED_ORIGINS = "http://127.0.0.1:$frontendPort,http://localhost:$frontendPort"
if ([string]::IsNullOrWhiteSpace($ws)) { throw "ws 不能为空" }
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\start.ps1 `
  -WorkspaceRoot $ws `
  -Port $backendPort `
  -FrontendPort $frontendPort `
  -WaitSeconds 60
```

看到 `Backend healthy`、`Frontend ready`、`DataPilot started` 后，浏览器打开：

```text
http://127.0.0.1:5280
```

使用初始化账号登录并立即改密。随后上传 `assets/manual-test/type_ok.csv` 做最小闭环。若只要发布预览，可先 `npm.cmd run build --prefix frontend`，再使用 `npm.cmd run preview --prefix frontend -- --host 127.0.0.1 --port 5280 --strictPort`；此时需另行启动后端并设置 `DATAPILOT_VITE_PROXY_TARGET`，不如一键脚本适合首次部署。

**第 6 步：停止与下次启动**

停止同一工作区的实例。**新开 PowerShell 窗口后必须重新给 `$ws` 赋值**，因为变量不会跨窗口保留；先检查它指向本次测试目录，再停止：

```powershell
Set-Location "D:\DataPilot"  # 示例路径，请替换为本机实际项目根目录
$ws = ".qa-runtime\new-pc-20261217"
if ([string]::IsNullOrWhiteSpace($ws)) { throw "请先明确设置 ws，禁止默认停止项目根实例" }
.\scripts\stop.ps1 -WorkspaceRoot $ws
```

下次继续使用时**不要再执行 bootstrap**。在新窗口重新执行第 4 步中的 `$ws`、`$backendPort`、`$frontendPort`、`DATAPILOT_TRUSTED_ORIGINS` 赋值（无需再设置管理员账号密码），再运行第 5 步启动命令。模型 Key 若只设置在已关闭的临时窗口，也要重新设置。

### 0.2 迁移旧电脑已有数据

1. 在旧电脑用相同工作区路径停止服务。先明确旧工作区的真实相对路径，例如 `.qa-runtime\manual-check`；不要照抄示例目录名：

```powershell
Set-Location "D:\DataPilot"  # 示例路径，请替换为本机实际项目根目录
$oldWs = ".qa-runtime\替换成你的旧工作区名"
if ([string]::IsNullOrWhiteSpace($oldWs)) { throw "oldWs 不能为空" }
.\scripts\stop.ps1 -WorkspaceRoot $oldWs
```

不要只关闭浏览器。若你不确定旧实例用哪个工作区，先查启动命令中的 `DATAPILOT_WORKSPACE_ROOT` 或 PID 文件归属，不能让空变量回退到项目根。

2. 创建并校验备份；`--backup-dir` 必须位于该工作区内：

```powershell
Set-Location "D:\DataPilot"  # 示例路径，请替换为本机实际项目根目录
$oldWs = ".qa-runtime\替换成你的旧工作区名"
if ([string]::IsNullOrWhiteSpace($oldWs)) { throw "oldWs 不能为空" }
& ".\.venv\Scripts\python.exe" scripts\backup_workspace.py `
  --workspace-root $oldWs create --name move-to-new-pc
& ".\.venv\Scripts\python.exe" scripts\backup_workspace.py `
  --workspace-root $oldWs verify "<上一步输出的backup_path>"
```

3. 把**已校验的备份目录**通过可信介质传到新电脑。不要复制整个 `.qa-runtime`，也不要复制 `-wal`/`-shm` 代替一致性备份。
4. 新电脑先安装同版本或更新的兼容源码与依赖，并确保新工作区没有需要保留的数据。先在新 PowerShell 窗口明确目标目录，再预检：

```powershell
Set-Location "D:\DataPilot"  # 示例路径，请替换为本机实际项目根目录
$newWs = ".qa-runtime\restore-from-old-pc"
if ([string]::IsNullOrWhiteSpace($newWs)) { throw "newWs 不能为空" }
& ".\.venv\Scripts\python.exe" scripts\backup_workspace.py `
  --workspace-root $newWs restore "<备份目录>" --dry-run
```

5. 确认目标确为专用新工作区后，才显式执行真实恢复：

```powershell
Set-Location "D:\DataPilot"  # 示例路径，请替换为本机实际项目根目录
$newWs = ".qa-runtime\restore-from-old-pc"
if ([string]::IsNullOrWhiteSpace($newWs)) { throw "newWs 不能为空" }
& ".\.venv\Scripts\python.exe" scripts\backup_workspace.py `
  --workspace-root $newWs restore "<备份目录>" --yes
```

真实恢复会先创建恢复前备份，仍有覆盖风险；未经确认不要对唯一副本执行。恢复后用同一 `$newWs` 启动，管理员密码和历史数据随备份迁移，模型 Key 不随备份迁移。

### 0.3 端口被占用时

只查你准备使用的端口和 PID，再查该 PID 的命令行归属：

```powershell
Get-NetTCPConnection -State Listen -LocalPort 8123,5280 -ErrorAction SilentlyContinue |
  Select-Object LocalPort,OwningProcess
Get-CimInstance Win32_Process -Filter "ProcessId=<实际PID>" |
  Select-Object ProcessId,Name,CommandLine | Format-List
```

- 其他项目：不要结束，换成 `8124/5281` 等空闲端口，并同步修改 `$backendPort`、`$frontendPort` 和 `DATAPILOT_TRUSTED_ORIGINS`。
- 本工作区旧实例且页面正常：直接复用，不要重复启动。
- 本工作区旧实例且确认要停止：用同一 `$ws` 执行 `stop.ps1`，或在原启动窗口按 `Ctrl+C`。
- 归属不明：不要结束，换端口。禁止 `Stop-Process -Name python/node -Force` 或 `taskkill /IM python.exe /F` 这类批量操作。

---

## 1. 环境依赖

| 组件 | 最低版本 | 推荐版本 | 说明 |
|---|---|---|---|
| Python | 3.12.0 | 3.12.10 | 3.13 暂不支持（某些依赖兼容性） |
| Node.js | `^20.19.0` 或 `>=22.12.0` | 22 LTS / 本机 26.13.1 已运行 | Vite 8 的实际要求；仅前端需要 |
| uv | 最新 | 最新 | 后端依赖管理 |
| npm | 随 Node | 随 Node | 前端依赖管理 |
| Windows | 10 22H2 / 11 23H2 | 同 | 目标平台 |

### Python 依赖清单

已锁定在 `uv.lock`，完整列表见 `pyproject.toml`。核心运行时：

```
fastapi>=0.115
uvicorn>=0.34
pydantic-settings>=2.7
python-dotenv>=1.0
pandas>=3.1.2
python-multipart>=0.0.34
openai>=3.63.0
pyyaml>=6.0.4
sqlalchemy>=2.1.9
sqlglot>=30.37.0
openpyxl>=3.1
defusedxml>=0.7
matplotlib>=3.8,<4
```

## 2. 模型服务

DataPilot 支持两类 OpenAI-compatible 模型服务：

### DashScope（阿里云百炼，推荐默认）

| 项目 | 值 |
|---|---|
| base_url | `https://dashscope.aliyuncs.com/compatible-mode/v1` |
| 默认模型 | `qwen3.8-flash` |
| API Key 环境变量 | `DASHSCOPE_API_KEY` |
| 注册地址 | https://bailian.console.aliyun.com/ |
| 费用参考 | qwen3.8-flash ≈ ¥0.0008/千 tokens |
| 评估表现 | MVP 默认模型，意图解析 18/18 = 100% 综合匹配率 |

### DeepSeek

| 项目 | 值 |
|---|---|
| base_url | `https://api.deepseek.com` |
| 默认模型 | `deepseek-chat` |
| API Key 环境变量 | `DEEPSEEK_API_KEY` |
| 注册地址 | https://platform.deepseek.com/ |
| 费用参考 | deepseek-chat ≈ ¥0.001/千 tokens |
| 评估表现 | 速度快 9×，但结构合格率 38.9%（ModelOutput schema 冗余问题，待简化 schema 后重评） |

### 模型服务选择

```powershell
# DashScope
$env:DATAPILOT_MODEL_PROVIDER = "dashscope"
$env:DASHSCOPE_API_KEY = "在此输入真实Key，不要提交或截图"

# DeepSeek
$env:DATAPILOT_MODEL_PROVIDER = "deepseek"
$env:DEEPSEEK_API_KEY = "在此输入真实Key，不要提交或截图"
```

## 3. 数据库

DataPilot 使用 **SQLite（本地文件）**：

| 项目 | 值 |
|---|---|
| 类型 | 文件型关系数据库 |
| 位置 | `<workspace_root>/data/metadata.db` |
| 自动创建 | 首次启动自动建库 |
| 迁移 | 当前 15 个 SQL migration 文件（`src/datapilot/infrastructure/db/migrations/`，0001~0015）；启动时按版本执行，不要手工重复运行 |
| Worker 连接 | 独立只读连接 + SQLite authorizer 安全策略 |
| 备份 | `scripts/backup.ps1`（创建/自检）+ `scripts/restore.ps1 -DryRun`（恢复预检）+ `scripts/restore.ps1`（确认后恢复）；实现入口为 `scripts/backup_workspace.py` |

**存储后端不支持**：PostgreSQL / MySQL / 分布式数据库（分析与元数据始终存 SQLite）。

### MySQL 本地数据源（FR-067，可选）

DataPilot 支持从**本地 MySQL 实例**用只读账号快照导入数据表（导入后分析仍在 SQLite 中执行，MySQL 仅在导入时被读取）。

**1. 创建只读账号**（在 MySQL 侧执行，账号仅有查询权限）：

```sql
-- 在 MySQL 中执行（用管理员账号登录后）
CREATE USER 'datapilot_ro'@'localhost' IDENTIFIED BY '你的强密码';
GRANT SELECT ON 你的库名.* TO 'datapilot_ro'@'localhost';
FLUSH PRIVILEGES;
```

验证只读（应报错拒绝）：

```sql
-- 用 datapilot_ro 登录后执行，预期 ERROR 1142/1792（权限拒绝/只读事务）
DELETE FROM 你的表 LIMIT 1;
```

**2. 在 `.env` 中配置**（勿提交到 Git）：

```
DATAPILOT_MYSQL_HOST=127.0.0.1
DATAPILOT_MYSQL_PORT=3306
DATAPILOT_MYSQL_USER=datapilot_ro
DATAPILOT_MYSQL_PASSWORD=你的强密码
DATAPILOT_MYSQL_DATABASE=你的库名
```

约束（无法关闭）：仅允许回环地址（本机连接）；程序层仅发 SELECT；导入上限 100000 行；密码不出现在日志与错误信息中。

## 4. 环境变量

### 必填

| 变量 | 说明 | 位置 |
|---|---|---|
| `DASHSCOPE_API_KEY` 或 `DEEPSEEK_API_KEY` | 仅 AI 意图解析/AI 解读需要；缺失时应用仍可启动并执行非 AI 功能 | 系统环境变量或启动前当前窗口，**禁止写入文件** |

### 可选

| 变量 | 默认值 | 说明 |
|---|---|---|
| `DATAPILOT_APP_ENV` | `dev` | `dev` / `prod` |
| `DATAPILOT_HOST` | `127.0.0.1` | 绑定地址：回环 `127.0.0.1`/`::1`/`localhost`，或 `0.0.0.0`/合法 IPv4（局域网暴露，见 §9 SEC-017）；不支持域名 |
| `DATAPILOT_PORT` | `8000` | 端口 |
| `DATAPILOT_TRUSTED_ORIGINS` | `http://localhost:5173,http://127.0.0.1:5173` | 写请求允许的精确浏览器来源（协议 + 主机 + 端口），英文逗号分隔；拒绝 `*`、路径、userinfo 和非法 URL。修改端口或通过局域网 IP 访问时必须加入实际前端 Origin；不读取 `X-Forwarded-*` |
| `DATAPILOT_LOG_LEVEL` | `INFO` | `DEBUG` / `INFO` / `WARNING` / `ERROR` |
| `DATAPILOT_MODEL_PROVIDER` | `dashscope` | `dashscope` / `deepseek` |
| `DATAPILOT_MODEL_ID` | Provider 默认 | 模型 ID |
| `DATAPILOT_MODEL_BASE_URL` | Provider 默认 | base_url |
| `DATAPILOT_MAX_UPLOAD_BYTES` | 20971520 (20MB) | 上传大小上限 |
| `DATAPILOT_MAX_ROWS` | 100000 | 上传行数上限 |
| `DATAPILOT_QUERY_TIMEOUT_SECONDS` | 15 | 查询超时 |
| `DATAPILOT_EXPLANATION_TIMEOUT_SECONDS` | 90（3～90） | 按需 AI 解读单次模型调用超时；失败仍保留程序摘要，不自动重试 |
| `DATAPILOT_REPORT_SUMMARY_TIMEOUT_SECONDS` | 10（3～30） | 报告 AI 解读独立超时；不随按需解释一起延长 |
| `DATAPILOT_MAX_RESULT_ROWS` | 500 | 结果行数上限 |
| `DATAPILOT_PREVIEW_ROWS` | 20 | 上传预览行数 |
| `DATAPILOT_MAX_CLARIFICATION_ROUNDS` | 2 | 澄清轮数上限 |
| `DATAPILOT_INTENT_FAST_PATH_ENABLED` | `false` | DP-128 实验开关：仅对白名单简单汇总的首次意图调用关闭思考；复杂题、修复重试和澄清恢复不受影响。保持 false，除非已完成目标题型质量回归并由负责人确认 |
| `DATAPILOT_MYSQL_HOST` | （空=未启用） | MySQL 数据源主机（仅回环地址，FR-067） |
| `DATAPILOT_MYSQL_PORT` | `3306` | MySQL 端口 |
| `DATAPILOT_MYSQL_USER` | （空） | MySQL 只读账号 |
| `DATAPILOT_MYSQL_PASSWORD` | （空） | MySQL 密码（SecretStr 打码，禁止提交 Git） |
| `DATAPILOT_MYSQL_DATABASE` | （空） | 默认数据库 |

### 验证配置

```powershell
.\scripts\check_env.ps1
```

## 5. 安全配置

### 硬性安全机制（无法关闭）

| 机制 | 位置 | 说明 |
|---|---|---|
| Prompt 版本化 + SHA256 校验 | `prompts/registry.yaml` + `services/prompt_registry.py` | 每次调用记录版本和哈希 |
| SQL 安全检查（16 条） | `services/query_policy.py` | DROP/DELETE/UPDATE/INSERT/CREATE/ALTER/ATTACH/PRAGMA 写操作 等全部拒绝 |
| SQLite 只读 authorizer | `worker/query_worker.py` | 子进程连接拒绝所有写操作 |
| 工作目录隔离 | `security/paths.py` | 只允许访问 workspace_root 下的 data/exports 目录 |
| 模型密钥不进子进程 | `worker/query_worker.py` | os.environ 中剥离 model API Key 后再 fork |
| 模型只收到目录信息 | `services/analysis_orchestrator.py` | 目录 → JSON 只有 field_id/name/type；不发送数据行 |
| 日志脱敏 | `middleware.py` + API routes | 错误详情截断到 200 字，不泄漏堆栈/密钥 |
| Windows Job Object 超时终止 | `worker/query_worker.py` | 子进程超时 → TerminateJobObject |

### 可选安全加固

- 不推荐暴露到公网（MVP 设计为本地单用户）
- 生产环境设置 `DATAPILOT_APP_ENV=prod` + `DATAPILOT_LOG_LEVEL=WARNING`

## 6. 部署步骤

### 单机部署（推荐）

```powershell
# 1. 获取代码：有 Git 仓库时取消下一行注释并替换为实际地址；无仓库则解压源码。
# git clone "https://你的实际仓库地址.git"
Set-Location "D:\DataPilot"  # 示例路径，请替换为本机实际项目根目录

# 2. 后端
uv sync
# 设置 API Key：在 Windows“编辑账户的环境变量”中设置，不要把真实 Key 写入脚本。
# 仅当前窗口临时使用时：$env:DASHSCOPE_API_KEY = "你的真实Key"

# 3. 前端（按锁文件安装；已有 node_modules 时可跳过）
npm.cmd ci --prefix frontend

# 4. 一键启动前后端（同一个 PowerShell；脚本负责两个子进程）
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\start.ps1
# 看到 Backend healthy / Frontend ready / DataPilot started 表示成功
# 浏览器打开 http://127.0.0.1:5173

# 5. 停止默认工作区实例
.\scripts\stop.ps1
```

### 干净环境复现

2026-12-05 已验证：**新建临时 venv → 装依赖 → 535 passed in 62s** ✅

```powershell
# 干净环境验证命令
uv venv C:\Temp\datapilot_test --python 3.12
uv pip install --python C:\Temp\datapilot_test\Scripts\python.exe pytest httpx2
uv pip install --python C:\Temp\datapilot_test\Scripts\python.exe -e .
& C:\Temp\datapilot_test\Scripts\python.exe -m pytest tests/ -q
# → 535 passed in ~60s
```

### 数据备份、校验与恢复（2026-12-12 修复入口）

备份范围仅为 `data/`、项目根遗留 `uploads/`、`exports/`；**不包含 `.env`、源码、Prompt、日志、`backup/` 自身、缓存和虚拟环境**。`metadata.db`、`analytics.db` 使用 SQLite Online Backup API（在线一致性快照）并执行 `PRAGMA integrity_check`，清单记录每个文件的大小和 SHA-256；`-wal/-shm/-journal` 不会作为独立备份文件复制。

```powershell
# 创建备份：默认写入 backup/<时间戳>_<名称>/，创建后自动校验
.\scripts\backup.ps1 -Name pre-deploy

# 独立校验任意已有备份（只读取，不修改数据）
.\.venv\Scripts\python.exe scripts/backup_workspace.py verify backup/20261212_161430_entrypoint-verified-20261212

# 恢复预检：校验清单、大小和哈希；不生成 pre_restore，不覆盖数据
.\scripts\restore.ps1 -BackupDir backup/20261212_161430_entrypoint-verified-20261212 -DryRun

# 真实恢复：必须先停止后端；脚本会再次要求输入 y，并先创建可校验的 pre_restore_* 备份
.\scripts\stop.ps1
.\scripts\restore.ps1 -BackupDir backup/20261212_161430_entrypoint-verified-20261212

# 自动化场景可显式传 -Yes；它跳过 PowerShell 的 y 输入，但仍会执行恢复前备份
.\scripts\restore.ps1 -BackupDir backup/20261212_161430_entrypoint-verified-20261212 -Yes
```

注意事项：

- 每个 SQLite 数据库分别获得一致性快照；如果备份期间仍有上传、删除、导出或跨库写入，**不保证多个数据库与普通文件处于同一瞬间**。需要严格一致的全局业务时点时，先停止后端再备份。
- 恢复只覆盖/补齐清单内的文件，不删除备份之后新增的其他数据文件；它不是“把整个 data 目录清空后镜像还原”。
- 恢复前备份失败、原备份哈希不符、清单路径越界或数据库完整性检查失败时会拒绝覆盖；候选数据库在临时恢复区先做完整性检查，通过后才移动现有文件。复制中途失败会尝试把已移走的旧文件及 WAL/SHM 移回；若 Windows 文件锁导致回滚不完整，错误会保留 `pre_backup_path`，必须人工处理，不能重启后直接写入。
- 新建备份的目录必须位于工作区 `backup/` 内；不要把备份放进正在备份的 `data/`、`uploads/` 或 `exports/`。恢复时可显式读取已复制到其他可信位置的备份，但恢复前备份和临时区仍写入工作区 `backup/`。备份含业务数据，仍需自行控制访问和异地副本安全；当前未实现加密、压缩、云端上传、定时任务和保留策略。
- 旧版 manifest 若无 `bytes` 字段，会继续按 SHA-256 校验；新备份强制记录并核对文件大小。若 `file_count` 与清单不一致、SHA-256 缺失/非法或路径越界，则拒绝恢复。`verify` 不执行 SQLite `integrity_check`，也不证明业务行符合预期；真实恢复会在临时区和落盘后检查 SQLite 完整性，关键业务数据仍应在隔离恢复后人工抽查。不要为了恢复而手工放宽清单，应保留原件并从其他可信副本恢复。

### Windows Task Scheduler 开机自启（可选）

后端可以做成常驻后台，用 `scripts/start.ps1 -Daemon`（需自行改造）。

## 7. 故障排查

### 后端无法启动

| 现象 | 排查 |
|---|---|
| `port already in use` | 按 §0.3 用 `Get-NetTCPConnection` 查 PID，再用 `Get-CimInstance Win32_Process` 查命令行归属；其他项目就换端口，本工作区旧实例用同一 `$ws` 执行 `stop.ps1`，归属不明不要结束 |
| `model_api_key is empty` | 设置 `DASHSCOPE_API_KEY` / `DEEPSEEK_API_KEY` |
| `model_id is empty` | 设置 `DATAPILOT_MODEL_ID` 或使用 Provider 默认 |
| ModuleNotFoundError | 确认激活了 `.venv`；`uv sync` 重新装依赖 |

### API 调用报错

| 现象 | 排查 |
|---|---|
| `ModelUnavailableError` | 检查 API Key 权限/余额；检查网络；换 `model_id` |
| `ModelInvalidOutputError` | 模型输出不符合 Schema；见 `prompts/intent/parse_intent.v2.md` |
| `QUERY_POLICY_DENIED` | 查询触发 16 条安全规则之一；查看 run 的 evidence |
| `WORKER_TIMEOUT` | 查询执行时间超过 `QUERY_TIMEOUT_SECONDS`（默认 15s） |

### 前端无法启动

| 现象 | 排查 |
|---|---|
| `Vite` 启动失败，日志含 `Found another Vite dev process ... Pass --bypass-lock` | Vite 8 默认阻止同一前端项目运行多个开发服务器，即使端口不同也会拦截。优先复用已有实例，或用**同一工作区**的 `stop.ps1` 停止自己的旧实例；确需同时运行两个隔离工作区且端口不同，可在 `frontend/` 手工执行 `npm.cmd run dev -- --strictPort --bypass-lock`，并显式设置 `DATAPILOT_VITE_PROXY_TARGET`，不要对归属不明进程使用 |
| `Vite` 启动失败（其他原因） | 确认 Node 满足 `^20.19.0 || >=22.12.0`；优先用 `npm.cmd ci --prefix frontend` 按锁文件重装，不要盲目删除目录 |
| 后端 404 | 后端在 `localhost:8000` 运行；`frontend/vite.config.ts` 里 proxy 指向正确 |

### 数据库损坏

```powershell
# 1. 立即停止后端，避免继续写入；不要删除 -wal/-shm 文件
.\scripts\stop.ps1

# 2. 若需要保留损坏现场，先创建事件目录，再把整个 data/ 移入其中。
#    不能只复制：损坏库仍在原位时，恢复前一致性快照会失败并阻止覆盖。
$Incident = "backup/incident-$(Get-Date -Format yyyyMMdd_HHmmss)"
New-Item -ItemType Directory -Force -Path $Incident | Out-Null
Move-Item -LiteralPath data -Destination "$Incident/data"

# 3. 先对可信备份做 dry-run，再按提示确认恢复。
#    事件目录中未包含在所选备份里的其他文件，需要事后人工核对、合并。
# 先把 "backup\替换为实际备份目录" 改成已校验的真实路径。
.\scripts\restore.ps1 -BackupDir "backup\替换为实际备份目录" -DryRun
.\scripts\restore.ps1 -BackupDir "backup\替换为实际备份目录"
```

## 8. 资源成本估算

### 单机 CPU 资源

| 组件 | 空闲 | 典型负载 | 峰值 |
|---|---|---|---|
| uvicorn | < 1% | 5-15% | 25% |
| Python 子进程 Worker | 0% | 5-20%（查询执行） | 30% |
| SQLite | < 1% | 2-5% | 10% |
| 内存占用 | ~80MB | ~200MB | ~400MB |

**硬件建议**：现代笔记本（4 核 + 8GB RAM）完全够用。
**不建议**：CPU < 2 核、内存 < 4GB 的老旧机器。

### LLM API 费用

| 模型 | 1 次分析调用 Token（估） | 单次费用（估） | 100 次分析费用 |
|---|---|---|---|
| qwen3.8-flash | ~2000 | ¥0.0016 | ¥0.16 |
| deepseek-chat | ~1400 | ¥0.0014 | ¥0.14 |

**MVP 评估实验费用**：18 条 × 2 次 = ~¥0.05（极低）。

### 磁盘空间

| 项目 | 大小（估） |
|---|---|
| Python venv | ~500MB |
| 依赖缓存 | ~200MB |
| 前端 node_modules | ~300MB |
| 演示数据（7 个 CSV + 60k 行） | ~10MB |
| SQLite DB（MVP 正常使用） | < 100MB |
| **合计** | **~1GB** |

## 9. 局域网部署（SEC-017，DP-124）

DataPilot 默认仅绑定回环地址 `127.0.0.1`（仅本机访问）。如需让局域网内其他设备访问，显式设置前端绑定地址（默认不暴露，secure by default）。

### 9.0 另一台电脑通过局域网访问：完整操作顺序

假设服务器（运行 DataPilot 的电脑）局域网 IP 为 `192.168.1.183`，允许访问的测试电脑 IP 为 `192.168.1.50`，本例使用前端 `5283`、后端 `8126`。**这些 IP 都是占位示例，必须用本机实际地址替换。**

1. **先在服务器本机按 §0.1 完成安装、初始化和本机登录验证。** 不要在服务尚未跑通时先改防火墙。
2. **查服务器实际局域网 IP**：

```powershell
Get-NetIPAddress -AddressFamily IPv4 |
  Where-Object { $_.IPAddress -notlike '127.*' -and $_.IPAddress -notlike '169.254.*' } |
  Select-Object InterfaceAlias,IPAddress,PrefixOrigin |
  Format-Table -AutoSize
```

选择当前可信 WLAN/以太网的地址；不要把虚拟机、VPN 或 `169.254` 地址发给测试电脑。IP 可能由 DHCP 改变，重启后需复查。

3. **只让前端监听局域网，后端仍监听回环**：

```powershell
Set-Location "D:\DataPilot"  # 示例路径，请替换为本机实际项目根目录
$ws = ".qa-runtime\lan-test"
$backendPort = 8126
$frontendPort = 5283
$lanIp = "192.168.1.183"
$env:DATAPILOT_TRUSTED_ORIGINS = "http://localhost:$frontendPort,http://127.0.0.1:$frontendPort,http://${lanIp}:$frontendPort"
.\scripts\start.ps1 -WorkspaceRoot $ws -Port $backendPort `
  -FrontendPort $frontendPort -FrontendHost 0.0.0.0 -WaitSeconds 60
```

如果 `$ws` 是全新目录，先按 §0.1 第 4 步初始化管理员；已有用户时不要重复初始化。`0.0.0.0` 表示监听本机所有 IPv4 网卡，不等于把后端也暴露到公网；这里只传给前端。

4. **先在服务器本机验证两个地址**：

```text
http://127.0.0.1:5283
http://192.168.1.183:5283
```

第二个地址也必须能登录，因为浏览器通过 LAN IP 访问时，Cookie 与写请求 Origin 不同于 `127.0.0.1`。若页面能开但登录/改密返回 `CSRF_REJECTED`，优先检查 `DATAPILOT_TRUSTED_ORIGINS` 是否**逐字包含实际地址和端口**，不要关闭 CSRF（跨站请求伪造防护）。

5. **添加最小范围防火墙规则**：以管理员身份打开 PowerShell，仅允许指定测试电脑访问 TCP 5283，配置文件先限定为 `Private`：

```powershell
New-NetFirewallRule -DisplayName "DataPilot LAN 5283 allow 192.168.1.50" `
  -Direction Inbound -Protocol TCP -LocalPort 5283 `
  -RemoteAddress 192.168.1.50 -Action Allow -Profile Private
```

若网络被 Windows 识别为“公用网络”，需先确认它确实是可信家庭/办公网络，再将网络配置文件改为专用；不要为了访问直接关闭全部防火墙。若要允许多台固定测试设备，把 `-RemoteAddress` 改成逗号分隔的 IP 列表，不使用 `0.0.0.0/0`。

6. **在另一台电脑浏览器打开**：

```text
http://192.168.1.183:5283
```

用专用测试账号登录，验证数据集列表、一次 CSV 预览和一次写操作（例如修改字段类型或创建关联）。分析师/只读账号还应确认看不到“评估”入口。另一台电脑不需要安装 Python、Node 或 DataPilot，只需要浏览器和网络可达。

7. **测试结束移除规则并停止实例**：

```powershell
Set-Location "D:\DataPilot"  # 示例路径，请替换为本机实际项目根目录
# 即使刚以管理员身份新开窗口，也要重新赋值；不要假设 $ws 仍存在。
$ws = ".qa-runtime\lan-test"
if ([string]::IsNullOrWhiteSpace($ws)) { throw "ws 不能为空" }
Get-NetFirewallRule -DisplayName "DataPilot LAN 5283 allow 192.168.1.50" |
  Remove-NetFirewallRule
.\scripts\stop.ps1 -WorkspaceRoot $ws
```

**局域网验收清单（需现场填写，不能由本机自测代替）**：

| 检查项 | 结果/证据 |
|---|---|
| 服务器实际 IP 与测试电脑 IP | 待现场记录 |
| 第二台电脑能打开登录页 | 待实测 |
| 登录、首登改密和一次写操作成功 | 待实测 |
| 后端 8126 未对局域网开放 | 待从另一台电脑验证不可连接 |
| 非管理员评估入口隐藏、直访无数据 | 待实测 |
| 防火墙规则已按来源 IP 最小化并在结束后删除 | 待确认 |

常见故障：页面打不开 → 检查同一 Wi-Fi/网段、服务器 IP、前端是否 `0.0.0.0`、防火墙和公司 AP 客户端隔离；页面开但接口失败 → 检查 Vite 代理目标是否为 `127.0.0.1:8126`、后端是否健康；写操作 403/CSRF → 检查 Origin；端口冲突 → 按 §0.3 查归属并同步更换所有端口。HTTP 明文风险见 §9.4，不可用于公网或不可信网络。

### 9.1 推荐拓扑：只暴露前端，后端留在本机回环

V2.1 / DP-129 的最小暴露方案是：

```text
测试电脑 → http://<服务器局域网IP>:5180 → Vite 前端（0.0.0.0:5180）
                                              └─ 服务器本机代理 → 127.0.0.1:8010 后端
```

后端不需要对局域网开放，防火墙也不应放行 8010。所有 `/api` 与 `/healthz` 请求由 Vite 在服务器本机转发。

```powershell
Set-Location "D:\DataPilot"  # 示例路径，请替换为本机实际项目根目录

# 仅在当前 PowerShell 进程设置；不要把真实口令写入 .env、脚本或命令历史。
$env:DATAPILOT_TRUSTED_ORIGINS = "http://localhost:5180,http://127.0.0.1:5180,http://192.168.1.183:5180"
.\scripts\start.ps1 -Port 8010 -FrontendPort 5180 -FrontendHost 0.0.0.0
```

- `DATAPILOT_TRUSTED_ORIGINS` 必须包含浏览器地址栏中的**协议、主机和实际端口**；`localhost`、`127.0.0.1` 与局域网 IP 不自动互信。
- 启动脚本不会自动修改防火墙，也不会自动把 LAN Origin 加入白名单。若登录或写操作返回 `CSRF_REJECTED`，先核对实际 Origin，不要关闭 CSRF。
- 停止同一实例时使用相同工作区；PID 和日志位于该工作区的 `runtime/`、`logs/`：

```powershell
# 仅当你确实要停止项目根的默认开发实例时使用；其他工作区必须传 -WorkspaceRoot。
.\scripts\stop.ps1
```

- 不设 `-FrontendHost` 时前端仍只监听 `127.0.0.1`。后端 `DATAPILOT_HOST` 默认为回环；只有明确需要后端直接暴露时才设置 `-BackendHost 0.0.0.0`，这不作为本轮推荐方案。
- 非默认端口通过 `start.ps1` 参数传给 Vite；`DATAPILOT_VITE_*` 只由脚本注入前端子进程，不应写入后端 `DATAPILOT_*` 配置。
- `start.ps1 -WaitSeconds 45` 中的 45 秒分别是后端和前端的最长就绪等待时间，脚本会持续轮询而不是只等待一次。超时或进程提前退出会返回非零并清理本次启动；只有看到 `Backend healthy`、`Frontend ready` 和 `DataPilot started` 才表示两端可用。
- `stop.ps1` 默认按工作区 PID 文件结束完整子进程树，并复核端口。若 PID 文件丢失或损坏且端口仍被占用，会拒绝默认清理，避免误杀无关程序；确认监听者确属废弃的 DataPilot 后，才可显式追加 `-AllowUnmanagedPortStop` 授权按端口清理。不要按 `node.exe` 或 `python.exe` 进程名批量结束。若端口本来就空闲，即使 PID 文件过期，停止也会成功并清理该文件。

### 9.2 DP-096 独立工作区与首个管理员

下面以项目内已被 Git 忽略的 `.dp096/workspace` 为例；也可使用其他明确的独立目录。初始化 CLI 只允许在 **users 表为空**时创建一个 `admin`，该账号固定为 active、首次登录必须改密；已有任何用户（包括停用用户）时返回冲突，不提供重置、强制覆盖或删除管理员功能。

```powershell
Set-Location "D:\DataPilot"  # 示例路径，请替换为本机实际项目根目录
$ws = Join-Path (Get-Location) ".dp096\workspace"

# 仅在当前终端临时设置；请使用现场生成的一次性强口令，不要写入 .env 或文档。
$env:DATAPILOT_BOOTSTRAP_ADMIN_USERNAME = "admin"
$env:DATAPILOT_BOOTSTRAP_ADMIN_PASSWORD = "<一次性强口令>"
& ".\.venv\Scripts\python.exe" scripts\bootstrap_admin.py --workspace-root $ws
Remove-Item Env:DATAPILOT_BOOTSTRAP_ADMIN_PASSWORD
Remove-Item Env:DATAPILOT_BOOTSTRAP_ADMIN_USERNAME
```

- 成功退出码为 `0`；参数/凭证错误为 `2`，已有用户为 `3`，数据库/迁移/审计错误为 `4`。
- 初始化会执行迁移并在同一事务中写入审计；慢口令哈希在事务外计算，事务内再次检查用户数。
- 脚本拒绝项目根、项目 `data/` 根和指向开发 `data/metadata.db` 的目标；不会打印口令、哈希、令牌或底层数据库异常。
- 随后用同一 `-WorkspaceRoot $ws` 启动后端/前端，登录并完成首登改密，再创建专用 `analyst`、导入固定 CSV、设置可见范围。`start.ps1` 的具体参数以 `Get-Help .\scripts\start.ps1` 为准。

```powershell
Set-Location "D:\DataPilot"  # 示例路径，请替换为本机实际项目根目录
$ws = Join-Path (Get-Location) ".dp096\workspace"
.\scripts\start.ps1 -WorkspaceRoot $ws -Port 8010 -FrontendPort 5180 -FrontendHost 0.0.0.0
```

停止时也必须传同一工作区，避免读取或停止开发实例。新开 PowerShell 窗口后先回到项目根并重新赋值：

```powershell
Set-Location "D:\DataPilot"  # 示例路径，请替换为本机实际项目根目录
$ws = Join-Path (Get-Location) ".dp096\workspace"
if ([string]::IsNullOrWhiteSpace($ws)) { throw "ws 不能为空" }
.\scripts\stop.ps1 -WorkspaceRoot $ws
```

工作区数据库、上传、导出和备份均留在该目录。需要备份时可停止服务后保留整个目录，或使用底层备份脚本（不是固定项目根的 `scripts/backup.ps1`）：

```powershell
Set-Location "D:\DataPilot"  # 示例路径，请替换为本机实际项目根目录
$ws = Join-Path (Get-Location) ".dp096\workspace"
& ".\.venv\Scripts\python.exe" scripts\backup_workspace.py --workspace-root $ws create --name pre-migration
```

### 9.3 Windows 防火墙：只允许指定测试电脑访问前端

等测试电脑 IP 确认后，再以管理员身份创建**单来源、单端口**规则。下面的 `192.168.1.50` 只是占位示例，必须替换为真实测试电脑 IP；`192.168.1.183` 是当前已核实的服务器 WLAN IP，测试当天仍需复核。

```powershell
# 示例：仅允许 192.168.1.50 访问 TCP 5180；不要对整个网段或公网开放。
New-NetFirewallRule -DisplayName "DataPilot DP096 Frontend 5180 (temporary)" `
  -Direction Inbound -Protocol TCP -LocalPort 5180 `
  -RemoteAddress 192.168.1.50 -Action Allow -Profile Private
```

测试结束后按显示名称和实际规则核对、移除：

```powershell
Get-NetFirewallRule -DisplayName "DataPilot DP096 Frontend 5180 (temporary)" |
  Remove-NetFirewallRule
```

不要关闭全局防火墙，不要添加 `0.0.0.0/0` 规则，也不要把后端 8010 暴露给局域网。第二台电脑的实际访问与规则移除需要现场证据；本机命令和自动化测试不能替代该验收。

### 9.4 ⚠️ SEC-017 安全风险明示（必读）

**DataPilot 本期使用 HTTP 明文传输，不提供 HTTPS。** 绑定到局域网后：

- 登录口令、会话令牌（Cookie）在局域网内**明文传输**，可被同网段嗅探（如 Wireshark）。
- **仅在可信局域网内使用**；不要绑定到公网或不可信网络。
- 建议通过 **HTTPS 反向代理**（Nginx / Caddy 等）终止 TLS 后再转发到 DataPilot；HTTPS 配置留后续版本评估。
- 服务端绑定局域网地址，**不暴露公网**（SEC-017）。

---

*部署文档结束。DataPilot MVP 设计为本地单用户运行，不面向公网大规模部署场景。*

## 2026-12-10 增量：v14 发布验证与回滚（DEC-20261210-78/79）

- **发布物**：`field_reference.py`（解析器）、`query_builder.py`（显示列裁剪）、`prompts/intent/parse_intent.v14.md` + `prompts/registry.yaml` 指针（v14 active）。本地单用户部署，无公网发布。
- **发布验证清单**：① `uv run pytest tests/ -q` 全绿（1228）；② 实机提问「按 channel_code 分组的实付金额合计」出结果且证据面板 prompt_version=v14；③ 明细问法结果列 = 点名字段。
- **回滚步骤（只改指针，不改代码）**：registry.yaml 中 `intent.parse_intent` v14 改 `status: deprecated`、v12 改 `status: active` → **重启后端服务**（注册表启动时加载缓存，不重启不生效）→ 复验证据面板 prompt_version=v12。代码级回滚（极少需要）：`git revert` 对应 commit 后重启。
- **数据兼容**：本轮零数据库结构变更；历史运行记录/评估登记（eval_summaries）不受影响。

## 2026-12-14：V2.1 候选发布暂缓与条件化回滚预案

**当前未获发布批准，也未执行部署。** DP-133 是评估资产与证据治理迭代，不能作为整包业务版本的发布批准。发布决策分两条路径，不能混用门槛：

- **完整 V2.1/DP-096 范围**：必须通过当前全量后端与前端构建；T-002/T-006 相对时间查询缺陷已完成 DP-134 SpecDD/TDD 及固定意图的 ASGI/真实 TCP 回环回归，但真实模型 T-002/T-006 与完整 47 题是否补跑仍需单独批准，不能用 scripted 证据替代。DP-135 自然周/月/季单指标趋势的程序链路及固定 CSV/worker 数值验收已完成，但 v16 Prompt 未启用、真实模型 grain 识别未验证、浏览器视觉与 500+ 周期联合走查未执行；发布说明必须保留这些边界。仍需完成第二台电脑 AC32-107/108、真实模型组织者预演和 500+ 分组浏览器/图表/复制/导出联合走查；形成唯一可追溯的发布提交或候选目录并核对无遗漏源码。真实用户价值另行验证，不作为代码发布的自动化门槛，但必须保留“待验证”标记。
- **窄范围受控试点（尚未获负责人批准）**：可以书面排除月/周/季度趋势、真实模型相对时间多轮问法和复杂 AI 解释，且用户入口/测试任务不得包含这些场景；但仍须完成候选包冻结、全量后端与前端构建、第二台电脑 AC32-107/108、基础提问/历史/导出冒烟、实际 Origin 与防火墙清理，以及已知限制告知。500+ 联合走查和真实模型组织者预演若也排除，必须在试点清单中明确“未覆盖”，不能宣称完整 DP-096 验收。任何未排除的核心任务若复现上述失败，应停止扩大试点并回到修复阶段。

**获批后的最小发布验证**：

1. 停止同一工作区服务并先做备份；确认发布包包含 `src/datapilot/infrastructure/exports/` 三个源码、当前锁文件、Prompt 注册表及全部迁移。V2.0→V2.1 未新增 SQL migration，但仍须备份并检查两个 SQLite 的 `integrity_check=ok`。
2. 在隔离工作区用发布候选启动，执行 `/healthz`、登录/首登改密、数据集上传或固定数据加载、一次普通查询、一次相对时间查询、历史结果回看、图表/导出和按需解释降级检查；确认实际 Origin 已加入 `DATAPILOT_TRUSTED_ORIGINS`。
3. 若属于局域网试点，只允许指定测试电脑访问前端端口，验证后按 [§9.3](#93-windows-防火墙只允许指定测试电脑访问前端) 移除临时规则；不得暴露后端端口或添加全网段规则。
4. 核对证据中的 Prompt 版本/哈希、结果 hash 版本、截断字段和错误码；保存发布提交/候选目录哈希、测试输出和现场记录。DP-135 不新增数据库 migration、依赖或应用运行环境变量；`DP135_REAL_CSV_PATH` 仅是可选集成测试读取固定 CSV 的路径，不是服务配置。v16 保持 deprecated、active 仍 v14，除非另行完成 Prompt 回归并由负责人批准切换。

**回滚边界与步骤（仅在获得授权后执行）**：

- 先停止服务并保留当前 `data/`、`logs/` 和发布清单；如需回到旧行为，优先恢复发布前完整备份，而不是只替换前端或删除新结果。`backup_workspace.py` 的恢复前校验与 pre-restore 备份流程见 [§3](#3-数据库) 和 [§6](#6-部署步骤)。
- 本轮没有修改 Prompt active 指针，因此**不需要也不应盲目回滚 v14**。只有后续发布确实切换过 Prompt，才按对应版本记录将指针改回并重启后端。
- V2.1 新运行会写入 result hash v2 及行数语义元数据；旧 v1 结果保持原样，但**旧版程序能否完整读取 v2 新结果尚未做向前/向后兼容验证**。因此“只回退代码、保留 v2 数据库”不是已验证方案；若必须保留新数据，应先在隔离副本验证目标旧版本的结果 GET、图表、历史和导出，否则使用发布前备份回到经过验证的数据状态。
- 代码回滚必须针对当时实际发布提交或候选包，经负责人授权后通过新的 revert/反向补丁流程实施；当前工作树含多轮未提交改动，禁止用 `git reset --hard`、`git checkout .` 或 `git clean` 一键回滚。
- 回滚后重启同一工作区服务，复验登录、普通查询、历史结果和导出；若曾设置临时防火墙规则，按实际规则名单独移除并留存证据。
