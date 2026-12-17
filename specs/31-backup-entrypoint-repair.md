# 31：备份/恢复入口缺失与一致性修复规格（2026-12-12）

## 1. 背景与范围

目录整理后发现 `scripts/backup.ps1` 调用的 `scripts/_backup_impl.py` 不存在，`restore.ps1` 调用的 `_restore_impl.py` 同样不存在；两者均被 `scripts/_*.py` 忽略规则排除，且从未进入 Git。`BackupService` 与 12 项既有集成测试仍存在。

本轮只修复工作区持久化数据的备份/恢复入口和直接相关的一致性、路径安全问题，不新增产品功能，不改变 API、数据库结构、业务逻辑、Prompt 或评估标准。

## 2. 需求与规则

| 编号 | 输入/输出与业务规则 | 异常与安全边界 | 验收标准 |
|---|---|---|---|
| BE-001 | `backup.ps1`/`restore.ps1` 调用已跟踪的 `scripts/backup_workspace.py`；CLI 支持 `create/verify/list/restore`，成功输出 JSON，失败返回非零 | 入口不存在、参数错误、服务返回 `ok=false` 均不得输出成功或返回 0 | 两个 PowerShell 脚本不再引用被忽略的 `_*_impl.py`；CLI 创建、校验、dry-run 可执行 |
| BE-002 | 备份范围保持 `data/`、根目录遗留 `uploads/`、`exports/`；`data/metadata.db` 与 `data/analytics.db` 使用 SQLite backup API 生成一致性快照，并执行 `PRAGMA integrity_check` | 数据库快照或完整性检查失败时，整次备份失败；不复制 `-wal/-shm/-journal` 作为独立数据库文件；其他持久化文件保持原路径与 SHA-256 | 打开 WAL 连接并有已提交数据时，备份库可读到该数据且 `integrity_check=ok`，清单无 sidecar 文件 |
| BE-003 | `manifest.json` 保持 version 1 兼容字段：`generated_at/workspace_root/file_count/files[]`；新备份每项含 `relative_path/sha256/bytes`；旧清单缺少 `bytes` 时按 SHA-256 兼容校验与恢复 | 空文件清单、文件复制后哈希不符、清单路径绝对化、含 `..`、盘符、反斜杠或超出 `data/uploads/exports` 均拒绝；存在 `bytes` 但类型错误或大小不符也拒绝 | 正常清单通过；篡改文件、缺失文件、越界路径和错误 `file_count` 不能通过校验；无 `bytes` 的真实旧备份可校验并恢复 |
| BE-004 | 恢复前对当前持久化数据创建带 manifest 的 `pre_restore_*` 备份；恢复前逐项校验，临时解压/复制目录位于工作区 `backup/` | 校验失败、当前数据无法一致快照、目标路径越界或复制失败时不得进入覆盖阶段；错误信息包含恢复前备份位置（若已生成） | 恢复产生的 pre-restore 目录可通过 `verify_backup`；dry-run 不改工作区；篡改备份拒绝恢复 |
| BE-005 | PowerShell 5.1 保持原有 `-Name`、`-BackupDir` 用法；恢复新增可选 `-DryRun`、`-Yes`，人工交互确认保持不变 | 未指定 `-Yes` 且非 dry-run 时仍需输入 `y`；自动化不得绕过人工确认，除非显式传 `-Yes` | 脚本语法解析通过；`-DryRun -Yes` 不覆盖数据；真实恢复测试只在隔离工作区执行 |

## 3. 非目标与操作约束

- 不备份 `.env`、密钥、Prompt、源码、日志、`backup/` 自身、缓存或虚拟环境；不实现云端/异地备份、加密、压缩、定时调度和保留策略。
- 不自动停止或启动后端。**真实覆盖恢复前必须停止后端**，避免 Windows 文件锁和写入中的数据库。
- 不直接对开发 `data/`、`exports/` 执行恢复演练；只允许只读真实备份或隔离工作区写入。
- 不删除既有备份目录和历史证据；失败时仅清理本轮自己创建的临时目录。
- `workspace_root` 可出现在本机 manifest 中；备份目录继续被 Git 忽略，不提交其中的数据库、上传文件或导出内容。

## 4. TDD 测试设计

新增 `tests/integration/test_backup_cli.py`，并保留 `test_backup_restore.py` 全部既有断言。

1. CLI 创建 → 返回 0、manifest 非空、verify 返回 0；越界备份目录返回非零。
2. CLI restore dry-run → 返回 0，已有文件内容不变，不要求 `--yes`。
3. 真实 SQLite WAL 连接下创建备份 → 已提交记录可读、完整性正常、无 WAL/SHM 条目。
4. 清单 `../`、绝对路径、不允许的顶级目录、错误文件数 → verify/restore 拒绝。
5. 恢复前自动备份目录存在、manifest 完整且 verify 通过。
6. 既有 12 项备份恢复测试继续通过。

先运行新测试确认因入口缺失/行为未实现而失败，再实现并复跑；不得删除或放宽既有测试。

### 4.1 安全行为澄清与用例拆分

BE-004 的“当前数据无法一致快照时不得进入覆盖阶段”优先于旧恢复 happy-path 测试中的损坏数据库前置构造。`test_restore_overwrites_and_restores` 保留全部恢复结果、清单哈希、完整性和业务行断言，仅把前置“写入 destroyed”改为可一致性快照但新增一行的数据库，用于验证正常覆盖；损坏当前库由独立测试验证拒绝覆盖、原字节不变且不产生 pre-restore。该调整不是降低断言或修改预期结果，而是把“正常覆盖”和“损坏阻断”拆成两个明确场景。损坏后的人工急救须先将整个 `data/` 移入 `backup/incident-*`，不能只复制而让坏库留在原位。

## 5. 验收与交付记录

- 记录真实测试命令、通过数、耗时和实际备份文件数/字节数。
- 在 `docs/deployment.md` 补充“停止服务、备份、校验、dry-run、恢复”的当前命令与限制。
- 在 `docs/progress.md` 追加缺陷根因、修改文件和验证证据；历史 DP-019 的“已验收”记录保留，并注明临时入口后来缺失、本轮修复。
- 不提交、不推送，除非负责人另行明确授权。

## 6. 实际验收记录（2026-12-12）

- 最终相关测试：`python -m pytest -q tests/integration/test_backup_cli.py tests/integration/test_backup_restore.py` → **30 passed in 6.75s**；加 `tests/regression/test_security_smoke.py` 后 **39 passed in 18.09s**（最终复跑；同组曾在 9.96s 通过）。
- 开发数据只创建并校验备份：`backup/20261212_161430_entrypoint-verified-20261212`，116 文件、99,298,110 bytes；两个 SQLite `integrity_check=ok`，无 WAL/SHM/journal 清单项；`restore.ps1 -DryRun` 退出 0，未覆盖开发数据。
- 2026-12-05 旧备份 `backup/20261205_193557_dp18-test`：verify 10 文件通过；在 `backup/backup-fix-verification/` 的隔离空工作区恢复 10/10 文件，两个 SQLite 完整性正常，原备份复验通过。
- PowerShell 5.1 语法解析 0 错误；`-BackupDir data/should-not-backup` 被拒绝且未创建目录。
- 完整后端回归：`.\.venv\Scripts\python.exe -m pytest -q` → **1726 passed in 540.83s（0:09:00）**，退出码 0。
