# 08 系统质量与安全验收测试计划

- 文档状态：阶段八正式测试计划，含真实执行记录
- 编写日期：2026-12-05
- 输入依据：[03-PRD.md](./03-PRD.md)、[07-development-plan.md](./07-development-plan.md)（DP-020）
- 执行环境：Windows 11 / Python 3.12.10 / pytest 9.2.0 / uv 包管理器
- 测试基础设施：`pyproject.toml` + `tests/conftest.py` + `tests/fixtures/`（夹具生成）+ `tests/golden/`（黄金答案集）
- 测试框架：pytest + FastAPI TestClient + sqlite3 + FakeGateway（所有模型测试均不发起真实网络请求）

---

## 1. 测试计划目标

本阶段对应开发计划 **DP-020 MVP 全量技术回归与发布候选验收**，目标是：

1. **不新增业务功能**——只补齐回归缺口并执行综合验收。
2. **形成真实发布候选结论或明确阻断清单**——不通过删除测试、放宽断言或修改预期制造"通过"。
3. **覆盖 P0 全部验收标准**——FR-001~FR-060、SEC-001~SEC-010、NFR-001~NFR-009 的 MVP 适用项、EX-001~EX-020、HI-001~HI-008 的触发路径。
4. **重点覆盖用户指定场景**——模型超时、模型输出异常、工具调用失败、数据缺失、空结果、错误输入、权限隔离、Prompt Injection、资源限制。

---

## 2. 测试分类与覆盖矩阵

### 2.1 测试分类定义

| 分类 | 目录 | 职责 | 不做什么 |
|---|---|---|---|
| 单元测试（unit） | `tests/unit/` | 单一函数/类行为正确性，隔离依赖 | 不跑完整 HTTP 层 |
| 集成测试（integration） | `tests/integration/` | API 端到端，真实 SQLite + TestClient + 注入的 FakeGateway | 不发起真实模型网络请求 |
| 安全测试（security） | `tests/security/` | 安全边界：只读执行、目录隔离、越权拒绝、子进程隔离 | 不依赖外部服务 |
| 契约测试（contract） | `tests/contract/` | 模型网关请求格式、错误映射、输出校验 | 不发起真实网络请求 |
| 回归测试（regression） | `tests/regression/` | 性能基线 + 安全边界 smoke + 导出 CSV 公式注入 | 不新增功能断言 |
| 夹具/黄金集（fixtures/golden） | `tests/fixtures/` `tests/golden/` | 确定性测试数据、标准答案、安全用例 | 不是测试本身 |
| 独立答案计算器（oracle） | `tests/oracle/` | 与系统实现独立的答案计算（用于真实性验证） | 不是测试本身 |

### 2.2 测试矩阵（实际数量）

| 分类 | 文件数 | 测试用例数 | 通过 | 失败 | 跳过 | 耗时 |
|---|---|---|---|---|---|---|
| unit | 38 | 619 | 619 | 0 | 0 | ~11s |
| integration | 22 | 223 | 223 | 0 | 0 | ~37s |
| security | 2 | 40 | 40 | 0 | 0 | ~2s |
| contract | 1 | 17 | 17 | 0 | 0 | ~1s |
| regression | 2 | 13 | 13 | 0 | 0 | ~2s |
| **合计** | **65** | **913** | **913** | **0** | **0** | **~49s** |

> 口径：2026-12-08 V0.7 删除阻断口径收窄 + 前端提示修复（DEC-20261208-49）收尾实测（`pytest tests/ -q` 913 passed 零失败，48.8s）。
> 注：`tests/oracle/` 和 `tests/fixtures/` 是支撑模块，不算作测试文件。
> 7 条 pytest warning 全部来自 `excel_parser.py` 的 Pandas4Warning（弃用 API，不影响功能）。

### 2.3 用户指定场景覆盖检查

| 用户指定场景 | 覆盖状态 | 测试位置 | 说明 |
|---|---|---|---|
| 模型超时 | ✅ 已覆盖 | `contract/test_model_gateway.py::test_timeout_maps_to_unavailable` + `integration/test_analysis_run.py::test_timeout_marks_timed_out_without_partial_result` | APITimeoutError → ModelUnavailableError → FAILED/TIMED_OUT，无部分结果 |
| 模型输出异常 | ✅ 已覆盖 | `contract/test_model_gateway.py`（5 个用例） | 无效 JSON、额外字段（如 sql/join）、未知 field_id、dataset_id 不匹配、Schema 版本不符 |
| 工具调用失败 | ✅ 已覆盖 | `integration/test_analysis_run.py::test_worker_crash_marks_failed` + `security/test_worker_boundary.py` | WorkerError（crash/timeout/parse）→ FAILED/TIMED_OUT |
| 数据缺失（澄清） | ✅ 已覆盖 | `golden/model_cases.json` M-007~M-012 + `integration/test_analysis_run.py::test_clarification_outcome_pends_for_user_answer` | 要素不足时触发澄清挂起，不执行查询 |
| 空结果 | ✅ 已覆盖 | `integration/test_analysis_run.py::test_empty_result_is_empty_state` | 合法查询 0 行 → EMPTY 状态，有结果但 row_count=0 |
| 错误输入（畸形 SQL） | ✅ 已覆盖 | `security/test_worker_boundary.py::test_malformed_sql_raises_worker_error` + `security/test_query_policy.py` | 畸形 SQL → WorkerError kind=crash/parse，不返回部分结果 |
| 权限隔离（本地单用户） | ✅ 已覆盖 | `security/test_worker_boundary.py`（6 个用例） | 只读连接（DROP/INSERT/ATTACH 被 SQLite authorizer 拒绝）+ 工作进程密钥剥离 + 同库其他表不可读 |
| Prompt Injection | ✅ 已覆盖 | `golden/security_cases.json` SEC-PI-001~005 + `security/test_query_policy.py` | 用户输入/Drop 单元格/模型输出中的注入 payload 被分别处理：拒绝或当作数据 |
| 资源限制（截断/上限） | ✅ 已覆盖 | `fixtures/generated/boundary_500.csv` `boundary_501.csv` + `integration/test_csv_upload.py::test_preview_limits_to_20_rows_and_reports_truncation` + `contract/test_model_gateway.py::test_request_uses_json_object_for_dashscope_and_no_tools` | 500/501 行边界、预览 20 行截断、run history limit 默认 50 最大 200 |

> **关于"权限不足"场景的说明**：DataPilot 是本地单用户应用，没有 SaaS 式的多用户权限体系。PRD SEC-001~SEC-009 的安全边界由"路径隔离 + 只读数据库 + 子进程密钥剥离 + Prompt 版本化"四件事承担。这与云端多租户的"权限不足"场景不同——我们的等价物是"越权访问被拒绝"，已覆盖。

---

## 3. PRD 验收标准覆盖追溯

### 3.1 安全要求（SEC-001~SEC-010）

| 编号 | 要求 | 测试覆盖 | 状态 |
|---|---|---|---|
| SEC-001 | 只读执行 | `security/test_worker_boundary.py::test_drop_table_is_blocked_and_data_preserved` + `test_insert_is_blocked` + 全库 authorizer | ✅ 100% |
| SEC-002 | 目录边界（路径穿越） | `unit/test_path_security.py` + `regression/test_security_smoke.py::TestPathSecurityRegression` | ✅ 100% |
| SEC-003 | 危险语句拒绝（16 条黄金用例） | `security/test_query_policy.py::test_all_dangerous_sql_are_rejected`（parametrize security_cases.json） | ✅ 100% |
| SEC-004 | 文件上传校验（扩展名/大小/行数） | `integration/test_csv_upload.py`（多个用例，含空文件、超限、编码） | ✅ 100% |
| SEC-005 | 资源限制 | `fixtures/generated/boundary_500.csv` `boundary_501.csv` + 截断 + limit 边界 | ✅ 100% |
| SEC-006 | 密钥管理（只从环境变量，不写入/日志） | `contract/test_model_gateway.py::test_error_message_does_not_leak_api_key` + `security/test_worker_boundary.py::test_child_env_strips_model_api_keys` | ✅ 100% |
| SEC-007 | 日志脱敏（不含堆栈/密钥/完整数据行） | `integration/test_analysis_run.py::test_error_details_are_sanitized` + `unit/test_run_repository_list.py::test_error_detail_truncated_to_200` | ✅ 100% |
| SEC-008 | 模型数据最小化（只发目录，不发完整 CSV） | `contract/test_model_gateway.py`（catalog 参数验证） + `conftest.py`（无真实 CSV 发送） | ✅ 100% |
| SEC-009 | 提示注入防护 | `golden/security_cases.json` SEC-PI-001~005 + `security/test_query_policy.py` | ✅ 100% |
| SEC-010 | 导出安全（CSV 公式注入 + 截断提示） | `regression/test_security_smoke.py::TestCsvFormulaInjectionBlocked` + `integration/test_export_consistency.py` | ✅ 100% |

### 3.2 异常场景（EX-001~EX-020）

| 编号 | 异常场景 | 测试覆盖 | 状态 |
|---|---|---|---|
| EX-001 | 不支持的格式 | `unit/test_excel_parser.py::test_fake_excel_rejected` + `integration/test_csv_upload.py`（扩展名校验） | ✅ |
| EX-002 | 文件超过大小/行数限制 | `integration/test_csv_upload.py`（超限用例） | ✅ |
| EX-003 | 空文件或 0 行 | `fixtures/generated/empty.csv` + `unit/test_csv_parser.py` | ✅ |
| EX-004 | 编码/解析失败 | `unit/test_csv_parser.py`（多种编码） | ✅ |
| EX-005 | 缺少关键字段 | `unit/test_metric_definition.py::test_missing_field_id_rejected` | ✅ |
| EX-006 | 指标表述模糊 → 澄清 | `golden/model_cases.json` M-007~M-012 | ✅ |
| EX-007 | 未知维度或字段 | `contract/test_model_gateway.py::test_semantic_unknown_field_is_invalid` | ✅ |
| EX-008 | 查询生成失败 | `security/test_query_policy.py` + `integration/test_analysis_run.py`（V0.5 重试环：`test_retry_success_after_semantic_error` 等） | ✅ |
| EX-009 | 查询校验拒绝 | `security/test_query_policy.py::test_all_dangerous_sql_are_rejected` | ✅ |
| EX-010 | 查询超时 | `integration/test_analysis_run.py::test_timeout_marks_timed_out_without_partial_result` + `security/test_worker_boundary.py::test_job_object_kills_process_when_handle_closed` | ✅ |
| EX-011 | 结果过多 → 截断 | `fixtures/generated/boundary_501.csv` + `integration/test_csv_upload.py::test_preview_limits_to_20_rows_and_reports_truncation` | ✅ |
| EX-012 | 模型服务失败 | `contract/test_model_gateway.py`（timeout/429/401 映射）+ `integration/test_analysis_run.py::test_model_unavailable_marks_failed` | ✅ |
| EX-013 | 模型输出格式错误 | `contract/test_model_gateway.py`（5 个 invalid output 用例 + kind 分类）+ V0.5 有限重试（1 次后停） | ✅ |
| EX-014 | 数据内提示注入 | `golden/security_cases.json` SEC-PI-002（cell_content → treat_as_data） | ✅ |
| EX-015 | 图表生成失败 | `integration/test_export_consistency.py`（图表降级） + `unit/test_matplotlib_renderer.py` | ✅ |
| EX-016 | 导出失败 | `integration/test_export_consistency.py::test_export_partial_write_failure_preserves_run_state` | ✅ |
| EX-017 | 数据集切换 | `integration/test_dataset_switch.py` + `test_dataset_replace.py` | ✅ |
| EX-018 | 指标定义冲突 | `unit/test_metric_validation.py` | ✅ |
| EX-019 | 写入/删除请求 → 拒答 | `golden/model_cases.json` M-014（WRITE_REQUEST） + `security/test_query_policy.py` | ✅ |
| EX-020 | 预测/因果请求 → 拒答 | `golden/model_cases.json` M-013（PREDICTION_REQUEST） | ✅ |
| EX-029 | 修复重试仍失败（V0.5 FR-033） | `integration/test_analysis_run.py::test_retry_exhausted_fails_exactly_twice`（恰 2 次尝试 + retried 标记） | ✅ |
| EX-030 | 修复调用期间模型不可用（V0.5 FR-033） | `integration/test_analysis_run.py::test_retry_target_unavailable_fails_with_final_error` | ✅ |
| EX-031 | 反馈提交 run 不存在（V0.6 FR-053） | `integration/test_feedback.py::test_submit_feedback_unknown_run_returns_404` | ✅ |
| EX-032 | 非可评价状态提交反馈（V0.6 FR-053） | `integration/test_feedback.py::test_submit_feedback_rejected_for_non_rateable_states`（10 状态全矩阵 409） | ✅ |
| EX-033 | 反馈枚举非法（V0.6 FR-053） | `integration/test_feedback.py::test_submit_feedback_invalid_rating_returns_422` + `test_submit_feedback_invalid_reason_returns_422` + DB CHECK 兜底（`unit/test_feedback_service.py` 2 条） | ✅ |
| EX-034 | 同一 run 重复提交（V0.6 FR-053） | `integration/test_feedback.py::test_submit_feedback_overwrites`（覆盖式、行数仍 1、created_at 保留） | ✅ |
| EX-035 | 删除不存在数据集（V0.7 FR-007） | `unit/test_dataset_delete_core.py::test_delete_missing_dataset_raises_404` + `integration/test_dataset_delete.py::test_delete_missing_dataset_returns_404` | ✅ |
| EX-036 | 有正在执行的分析时删除数据集（V0.7 FR-007，DEC-20261208-49 收窄） | `unit/test_dataset_delete_core.py::test_delete_dataset_blocked_by_in_progress_run`（CREATED/EXECUTING/VERIFYING 三态）+ `test_delete_dataset_allows_pending_clarification_runs`（等待澄清放行）+ `integration/test_dataset_delete.py`（阻断零改动 + 文案契约 + 等待澄清放行） | ✅ |
| EX-037 | 文件/分析表清理失败（V0.7 FR-007） | `unit/test_dataset_delete_core.py::test_delete_compensation_warns_on_file_failure`（补偿 warnings + 元数据已删不留半可用数据集） | ✅ |
| EX-038 | 配置超范围/非数字（V0.7 FR-061） | `unit/test_config.py::test_load_settings_rejects_*` + `integration/test_settings_wiring.py::test_load_settings_rejects_non_numeric_value`（拒绝加载 + 合法范围提示） | ✅ |
| EX-039 | 配置值 ≤0（V0.7 FR-061） | `unit/test_config.py::test_load_settings_rejects_invalid_value_with_range_hint` | ✅ |

### 3.3 非功能需求（NFR-001~NFR-009 MVP 适用项）

| 编号 | 要求 | 测试覆盖 | 实测值 | 状态 |
|---|---|---|---|---|
| NFR-001 | 10000 行 CSV 上传 ≤ 10s；查询 ≤ 8s | `regression/test_performance_baseline.py` | 60k CSV 0.51s / COUNT 7.5ms / GROUP BY 27.7ms | ✅ 大幅超额 |
| NFR-002 | 上传损坏文件/超时/模型异常不崩溃 | 全量异常路径测试 | — | ✅ |
| NFR-003 | 危险 SQL/越界/超限被程序拒绝 | security + contract + golden | — | ✅ |
| NFR-004 | 不向模型发送完整数据集 | contract 层只发 catalog | — | ✅ |
| NFR-005 | 中文界面、错误说明原因和下一步 | 测试覆盖错误码（MODEL_UNAVAILABLE/QUERY_WORKER_FAILED/EVIDENCE_INCOMPLETE） | — | ✅ |
| NFR-006 | Windows 10/11 本地运行 | 本测试全部在 Windows 11 通过 | — | ✅ |
| NFR-007 | 请求唯一 ID + 日志不含密钥 | `integration/test_analysis_run.py::test_error_details_are_sanitized` | — | ✅ |
| NFR-008 | 模块边界清晰（P1） | — | 55 测试文件，清晰分层 | ✅ |
| NFR-009 | 模型超时/不可用 → 停止、不编造 | `contract/test_model_gateway.py` + integration FAILED/TIMED_OUT 状态 | — | ✅ |

### 3.4 功能需求（FR MVP 范围）

| 编号 | 需求 | 相关测试 | 状态 |
|---|---|---|---|
| FR-001 CSV 上传 | `integration/test_csv_upload.py` | ✅ |
| FR-002 格式/大小/行数校验 | `unit/test_csv_parser.py` + `test_excel_parser.py` | ✅ |
| FR-003 数据预览 | `integration/test_csv_upload.py::test_preview_limits_to_20_rows_and_reports_truncation` | ✅ |
| FR-005 多数据集 | `integration/test_dataset_switch.py` + `test_dataset_replace.py` | ✅ |
| FR-006 数据集切换/隔离 | `integration/test_dataset_switch.py` | ✅ |
| FR-010 指标列表/口径 | `unit/test_metric_definition.py` | ✅ |
| FR-011 新建/编辑指标 | `integration/test_metric_crud.py` | ✅ |
| FR-012 指标校验 | `unit/test_metric_validation.py` | ✅ |
| FR-020 自然语言提问 | `integration/test_analysis_run.py` | ✅ |
| FR-021 意图解析 | `contract/test_model_gateway.py` + `unit/test_intent_schemas.py` | ✅ |
| FR-022 模糊澄清 | `golden/model_cases.json` clarification 类 | ✅ |
| FR-023 多轮上下文 | `unit/test_context_merge.py` | ✅ |
| FR-024 超出范围拒答 | `golden/model_cases.json` refusal 类 | ✅ |
| FR-030 只读查询 | `security/test_query_policy.py` + `test_worker_boundary.py` | ✅ |
| FR-031 安全校验 | `security/test_query_policy.py` | ✅ |
| FR-032 受限执行 | `security/test_worker_boundary.py`（authorizer + timeout） | ✅ |
| FR-040 表格结果 | `integration/test_analysis_run.py::test_successful_run_returns_table_and_evidence` | ✅ |
| FR-041 图表生成 | `unit/test_matplotlib_renderer.py` + `test_chart_spec.py` | ✅ |
| FR-043 结果截断 | `fixtures/generated/boundary_501.csv` + integration | ✅ |
| FR-044 导出 CSV/PNG | `unit/test_csv_exporter.py` + `test_markdown_exporter.py` + integration | ✅ |
| FR-050 来源与口径面板 | `integration/test_analysis_run.py`（evidence 断言） | ✅ |
| FR-051 SQL 可选展开 | evidence 返回 executed_sql | ✅ |
| FR-052 执行记录 | `integration/test_run_history.py` + `test_run_state_machine.py` + `unit/test_run_repository_list.py` | ✅ |
| FR-053 用户反馈 | `integration/test_feedback.py`（22 条：正常/覆盖/状态闸门矩阵/422/BR-035 产物不变/审计事件）+ `unit/test_feedback_service.py`（10 条：仓储 upsert/约束兜底）+ `integration/test_migrations.py::test_migration_0007_creates_feedback_table` | ✅ |
| FR-007 删除已上传数据 | `unit/test_dataset_delete_core.py`（7 条：级联完整性/协议产物跳过/阻断/404/补偿/可重导入）+ `integration/test_dataset_delete.py`（7 条：路由/200 摘要/404/重复删除/阻断零改动/重导入） | ✅ |
| FR-061 本地运行参数配置 | `unit/test_config.py`（+4 条 load_settings 范围提示/硬上限边界）+ `integration/test_settings_wiring.py`（6 条：max_upload_bytes/max_rows/preview_rows/澄清问题数截断真实生效 + PARAM_RANGES 完整性 + 非数字拒绝） | ✅ |
| FR-060 预置演示数据集 | `integration/test_demo_assets.py` + `test_golden_answers.py` | ✅ |

---

## 4. 实际测试执行记录

### 4.1 完整测试套件

**命令**：
```powershell
uv run pytest tests/ --tb=short -q
```

**环境**：Windows 11 / Python 3.12.10 / pytest 9.2.0 / plugin anyio-4.16.0

**结果**：535 passed, 7 warnings in 32.57s

### 4.2 按分类执行

| 分类 | 命令 | 结果 |
|---|---|---|
| unit | `uv run pytest tests/unit/ --tb=no -q` | 353 passed, 7 warnings in 5.09s |
| integration | `uv run pytest tests/integration/ --tb=no -q` | 116 passed in 19.43s |
| security | `uv run pytest tests/security/ --tb=no -q` | 40 passed in 1.60s |
| contract | `uv run pytest tests/contract/ --tb=no -q` | 13 passed in 1.22s |
| regression | `uv run pytest tests/regression/ --tb=no -q` | 13 passed in 1.73s |

### 4.3 性能基线测试

**命令**：
```powershell
uv run pytest tests/regression/test_performance_baseline.py -v -s --tb=short
```

**测试数据**：`07_电商销售数据汇总_60000条.csv`（60000 行 × 44 列）

| 测试 | 实测 | 目标 | 判定 |
|---|---|---|---|
| 60k CSV → SQLite import | **0.51s** | ≤ 30s | ✅ 超额 |
| COUNT + filter 查询 | **7.5ms** | ≤ 2000ms | ✅ 超额 |
| GROUP BY + SUM | **27.7ms** | ≤ 2000ms | ✅ 超额 |
| 60k 全表 + LIMIT 500 | **5.2ms** | ≤ 2000ms | ✅ 超额 |

### 4.4 依赖安全扫描

**命令**：
```powershell
uv run pip-audit -s osv --timeout 60
```

**结果**：No known vulnerabilities found（OSV 开源漏洞数据库，覆盖 datapilot 运行时依赖）

> 注：首次用 PyPI 服务时因国内网络超时，改用 OSV 服务成功扫描。pip-audit 报告 "datapilot Dependency not found on PyPI"——这是我们自研包，不在 PyPI 上，正常。

---

## 5. 无法执行的测试及原因

### 5.1 前端 E2E 浏览器测试

| 项目 | 说明 |
|---|---|
| 计划测试 | Chrome/Edge 最近两个主版本上传→分析→结果→证据导出完整链路 |
| 原因 | 项目当前没有 Playwright/Cypress 浏览器测试基础设施；FastAPI 后端 + Vue 前端的联调需要额外工具链 |
| 风险等级 | 中——后端 API 层已有 TestClient 覆盖（integration 测试），前端渲染层测试留待第十阶段用浏览器 agent |
| 建议 | 如果第十阶段需要浏览器验收，引入 Playwright 并配置 CI |

### 5.2 真实模型（DashScope/DeepSeek）契约测试

| 项目 | 说明 |
|---|---|
| 计划测试 | 黄金问题集（golden/model_cases.json 18 条）真实模型调用结果验证 |
| 原因 | 需要 API Key 付费；当前 contract 层用 FakeGateway 覆盖了请求格式、错误映射和输出校验，但不验证真实模型是否能稳定输出符合 Schema 的结果 |
| 风险等级 | 中——模型输出质量的系统性评估属于阶段九（09-evaluation-report.md），不在阶段八范围内 |
| 建议 | 阶段九安排 2~3 次真实模型实验，记录模型 ID/参数/Token/费用/原始输出，不虚构准确率 |

### 5.3 Windows Job Object 进程树终止（条件跳过）

| 项目 | 说明 |
|---|---|
| 测试 | `security/test_worker_boundary.py::test_job_object_kills_process_when_handle_closed` |
| 状态 | **在 Windows 上已执行并通过**；`@pytest.mark.skipif(os.name != "nt")` 是为了跨平台兼容性保护 |
| 说明 | 本项目目标平台是 Windows，跳过条件不影响 MVP 验收 |

### 5.4 符号链接/目录联接相关测试（条件跳过）

| 项目 | 说明 |
|---|---|
| 测试 | `unit/test_file_storage.py` 和 `unit/test_path_security.py` 中的符号链接测试 |
| 状态 | 在当前 Windows 环境下被 pytest.skip（"无法创建符号链接或目录联接"） |
| 说明 | 这些是防御性边界测试——如果环境不支持符号链接，就没有此攻击面。功能测试全部通过，不影响核心安全 |

---

## 6. 已知局限与风险

### 6.1 测试不覆盖的功能边界

| 边界 | 说明 | 影响 |
|---|---|---|
| `.xls` 旧版 Excel | FR 明确排除 | 无 |
| 多表 JOIN | MVP 不支持 | 无 |
| 写入/更新/删除 | 安全边界 100% 拒绝 | 无 |
| 真实浏览器渲染 | 留第十阶段 | 中 |
| 真实模型输出质量评估 | 留阶段九 | 中 |
| 并发/多会话压力测试 | MVP 单用户本地应用 | 低 |
| 日志结构化格式验证 | NFR-007 只验证脱敏，不验证格式 | 低 |

### 6.2 测试覆盖的确认方式

所有测试均为**确定性测试**，不依赖真实模型网络请求：
- 模型层用 `FakeGateway` 注入预设输出或抛异常
- Worker 层用真实 SQLite（内存数据库 + authorizer）
- API 层用 FastAPI TestClient（真实路由）
- 数据层用 SQLite + pandas（不 mock）

---

## 7. 结论与发布候选状态

> **历史快照（2026-12-05 MVP）**：以下“无 P0 阻断项”、353/116 用例等只描述当时 MVP 验收，不是 2026-12-14 的 V2.1 发布结论。当前完整候选版本暂不批准发布，最新全量为 1922 passed，AI 与现场遗留见 §14、[09-evaluation-report.md](./09-evaluation-report.md) §29 和 [progress.md](./progress.md) §45。

### 7.1 验收结论

| 维度 | 结论 | 证据 |
|---|---|---|
| 单元测试覆盖 | ✅ 足够 | 28 文件 / 353 用例，覆盖所有核心模块 |
| 集成测试覆盖 | ✅ 足够 | 14 文件 / 116 用例，覆盖上传→分析→结果→证据→运行历史全链路 |
| 安全边界 | ✅ 100% | 40 用例 + 16 危险 SQL 黄金用例 + 5 Prompt Injection 用例，全部拒绝通过 |
| 契约测试 | ✅ 足够 | 13 用例覆盖模型网关请求格式、错误映射、输出校验 |
| 回归测试 | ✅ 通过 | 性能基线大幅超额（60k CSV 0.51s vs 目标 30s）；安全 smoke 全部通过 |
| 依赖安全 | ✅ 无已知漏洞 | pip-audit + OSV 扫描 |
| 异常场景 | ✅ EX-001~EX-020 全部有覆盖 | 见第 3.2 节追溯矩阵 |
| 功能需求 | ✅ MVP P0 全部有测试追溯 | 见第 3.4 节 |

### 7.2 P0 阻断项清单

**无 P0 阻断项。** 发现的局限均属于：
- 条件跳过测试（不影响 Windows 目标平台）
- 留待后续阶段的浏览器层测试和真实模型评估
- MVP 明确排除的功能边界

### 7.3 进入下一阶段的前置条件

1. 项目负责人确认本阶段验收结果
2. 阶段九（AI 效果评估）安排真实模型实验
3. 第十阶段（README/部署/浏览器验收）安排浏览器 E2E

---

## 8. 附录：测试文件清单

### 8.1 单元测试（28 文件 / 353 用例）

`test_chart_spec.py` `test_config.py` `test_context_merge.py` `test_csv_exporter.py` `test_csv_parser.py` `test_evidence_completeness.py` `test_excel_parser.py` `test_explanation_validator.py` `test_file_storage.py` `test_fixture_builder.py` `test_golden_cases.py` `test_independent_calculator.py` `test_intent_schemas.py` `test_key_status.py` `test_logging_config.py` `test_markdown_exporter.py` `test_matplotlib_renderer.py` `test_metric_definition.py` `test_metric_query_builder.py` `test_metric_validation.py` `test_metadata_repository.py` `test_path_security.py` `test_prompt_registry.py` `test_query_builder.py` `test_result_summary.py` `test_run_repository_list.py` `test_run_state_machine.py` `test_tv03_cases.py`

### 8.2 集成测试（14 文件 / 116 用例）

`test_analysis_run.py` `test_backup_restore.py` `test_csv_upload.py` `test_dataset_replace.py` `test_dataset_switch.py` `test_demo_assets.py` `test_export_consistency.py` `test_golden_answers.py` `test_health.py` `test_metric_crud.py` `test_migrations.py` `test_query_worker.py` `test_run_history.py` `test_workspace_security.py`

### 8.3 安全测试（3 文件 / 40 用例）

`test_query_policy.py` `test_worker_boundary.py`

### 8.4 契约测试（2 文件 / 13 用例）

`test_model_gateway.py`

### 8.5 回归测试（2 文件 / 13 用例）

`test_performance_baseline.py` `test_security_smoke.py`

### 8.6 V0.3 字段类型手动修正（FR-004，2026-12-08 新增 3 文件 / 100 用例）

`tests/unit/test_field_type_conversion.py`（转换内核 78 条：正常/边界/异常/安全）·
`tests/integration/test_field_type_contract.py`（FIX-01 字段清单契约 + effective_type 链路 5 条）·
`tests/integration/test_field_type_correction.py`（修正 API 端到端 16 条：GWT/幂等/指标影响/EX-021～023/安全）·
`tests/unit/test_metadata_repository.py`（字段类型元数据 + 混合版本容错）。
AI Evals：黄金集 22 例真实回归 22/22（`evals/baselines/intent/intent_eval_run.json`）。全量基线 **705 passed 零失败**。

### 8.7 V0.4 预置指标模板（FR-013，2026-12-08 新增 4 文件 / 104 用例）

`tests/unit/test_metric_templates.py`（模板注册表/角色映射/推荐/公式文本 39 条）·
`tests/unit/test_metric_definition_v2.py`（v2 比值 schema 严格模式 + v1/v2 判别加载 29 条）·
`tests/unit/test_query_builder_ratio.py`（比值 SQL 形态 + 真实 SQLite 执行语义 + 策略安全 12 条）·
`tests/integration/test_metric_from_template.py`（模板应用端到端 17 条：GWT/EX-024～028/注入拒绝零创建）·
`tests/unit/test_metric_validation.py` 补 v2 分支 7 条。
TDD 先红后绿 + 变异检查 2 轮（改坏 T-05 scale、去掉浮点乘均被抓出）。
AI Evals：黄金集 **25 例**（新增 M-023 指标查询 / M-024 退货率×维度 / M-025 未配置澄清反例）真实回归 **25/25**（`evals/baselines/intent/intent_eval_run.json`，Prompt v6 零改动）；评分器新增 `metric_id` 断言键。
浏览器实机冒烟 6 项全 PASS。全量基线 **809 passed 零失败**（回归曾抓出评估器改动破坏 9 条，修复后全绿——回归有效）。

---

## 9. V1.2 多数据集联合分析测试记录（DP-052～058，2026-12-09 收口）

> 范围：迁移 0008/关联声明/范围登记/受控 JOIN/跨数据集意图 v9→v10/联合查询端到端。以下为真实执行记录；离线测试细节见 `specs/18-v1.2-specdd.md` 各任务验收结果。

### 9.1 全量基线

| 时点 | 基线 | 说明 |
|---|---|---|
| V1.2 开发前 | 913 passed 零失败 | DP-052 前基线 |
| V1.2 收口（2026-12-09） | **1022 passed 零失败** | 913 + DP-052~057 新增 109 条（20/12/12/34/13/11，含参数化展开）+ DP-058 提示词契约/评估器测试；提交 c73fe37 |

### 9.2 TV-13～15（V1.2 技术验证，定义见 07 开发计划）

| 项目 | 执行方式 | 真实结果 | 判定 |
|---|---|---|---|
| TV-13 迁移与零迁移 | 迁移 0008 应用/重复执行/失败原子回滚（TC-052-01 集成测试）+ 历史 run 无 scope 行可读（TC-052-16）+ 删除级联三表零残留（TC-052-14） | 20 测试绿（DP-052，含变异检查 2 处先逃逸后收紧——范围上限用例首轮被 SCOPE_INVALID 分支蒙混，收紧断言后复验抓出，如实记录） | ✅ 通过 |
| TV-14 独立计算器对照（不自证） | DP-055/057 联合查询结果对照 `tests/oracle/independent_calculator.py` 口径：TC-057-01 明细行=标准 JOIN 行数（4）、TC-057-02 计数=主表去重口径（3）非 JOIN 行数（4），fan-out 种子数据 | 端到端 11 测试绿；去重计数变异（废除 COUNT(DISTINCT)）被计数测试抓出（4≠3）后还原 | ✅ 通过 |
| TV-15 JOIN 负面集 | QueryPolicy AST 白名单矩阵（DP-055 34 测试）：方向交换/别名归一/子查询/非等值/缺 ON/多谓词/未声明表/单表夹带 JOIN 100% 按预期拒绝；合法变体（方向可交换、别名）不误拒 | 34 测试绿；ON 三元组归一化变异被策略矩阵抓出后还原 | ✅ 通过 |

### 9.3 UX-T28 真机验收（浏览器实测，2026-12-09，7 轮）

- **环境**：前端 http://localhost:5173（vite dev），后端 uvicorn 127.0.0.1:8000，模型 qwen3.8-flash（token-plan 套餐通道），提示词 intent.parse_intent v10（active）。范围 01+02+03（2 条已声明"交易日期"关联；02↔03 无直接关联）。
- **实测记录**：

| 轮次 | 问题 | 实际结果 | 与 UX-T28 关系 |
|---|---|---|---|
| T0 | 实付金额合计是多少？ | SUCCEEDED 7.3s（1,983,951.68） | 单表零回归，无误触发引导卡 |
| T1 | 每个商品SKU，活动促销数据的折扣率和退换货售后数据的商品退款金额分别是多少？ | PENDING_CLARIFICATION 55.4s：澄清卡明确"**缺少商品SKU跨数据集关联声明**…是否需补充商品SKU关联？"（选项 date_only/need_sku_relation） | 缺失关联说明 ✓、未执行查询 ✓ |
| T1' | 同上（复测取证） | PENDING_CLARIFICATION 33.1s：澄清（一次只能返回一个度量）→ 答案轮 QUERY_BUILD_FAILED 44.4s | 澄清内容逐轮变化（如实记录） |
| T2 | 活动促销数据和退换货售后数据一共有多少条记录？ | 首跑 MODEL_UNAVAILABLE 60.1s（外部超时波动）；复跑 SUCCEEDED 43.1s（模型按单表口径答 10000，语义欠妥） | 未执行跨表查询 |
| T3 | 各业务大类下，三数据集三个度量分别是多少？ | REFUSED 56.4s | 拒答卡文案含跨表关联引导，未执行查询 |

- **真机抓出 P0 缺陷并修复**：`frontend/src/api/client.ts` 拦截器把 run 错误负载误当 API 错误信封 → 失败 run 状态永不收敛、错误卡/引导卡不可达、输入永久禁用。修复=信封判别收紧（error 含 request_id 才抛，对齐后端 error_payload 契约）；`npm build` 通过；真机复验 QUERY_BUILD_FAILED 错误卡正常渲染 + 输入解锁。
- **判定（诚实口径）**：**部分达成**——"不执行查询"（4/4）与"缺失关联说明"满足；**"引导卡三按钮直达入口"未在真机出现**：v10 模型层对缺关联跨域问题先澄清/拒答（与黄金 X-004 期望一致），JOIN_NOT_DECLARED 引导卡是模型不合规时的确定性安全网（离线 TC-057-03/04 已验证），拦截器修复后链路已恢复可达。**未掩盖、不充数**；补澄清卡直达入口按钮属产品决策，待负责人拍板。
- **证据**：`backup/ux-t28-evidence/`（T0 结果页、QUERY_BUILD_FAILED 错误卡修复复验截图）；run 记录可查（含一次 MODEL_UNAVAILABLE 外部波动，如实保留）。

### 9.4 本节局限

- 引导卡（GuideCard）真机有机触发未复现，其渲染绑定（error.code=JOIN_NOT_DECLARED）仅有离线测试 + 组件级验证；不宣称"真机已验证引导卡按钮链路"。
- 当晚模型通道延迟 7~57s（一次 60s 超时），长耗时属外部服务波动，未做性能结论。
- 前端无单元测试框架（历次口径：npm build + 实机清单），拦截器修复以真机复验代替自动化回归；若后续前端测试框架落地，应补该回归用例。

---

*实际测试命令和结果见第 4 节；PRD 追溯矩阵见第 3 节；局限与风险见第 6 节；V1.2 记录见第 9 节。*

## 10. 2026-12-10 增量迭代执行记录（DP-092~097）

- **全量回归**：`uv run pytest tests/ --tb=short -q` → **1228 passed / 0 failed**（184.0s，QA 独立复测同结果）；开发期受影响组 57~83 passed。
- **TDD 先红后绿实证**：解析器限定引用 2 failed（报错与线上逐字一致）→ 13 passed；QueryBuilder 显示列裁剪 2 failed → 57 passed。
- **AI Evals**：黄金 47 题 v14 = 47/47 = 100%（结构 100%、拒答 9/9、澄清可点选 9/9）；v12 同口径补测 46/47 对照零退化；关键用例 X-003/M-027/T-004 各 3 次重复全过（证据 `evals/baselines/intent/` 与 `evals/baselines/matrix/`，登记 09 号 §21~§23）。
- **端到端**：实机走查 2/2 SUCCEEDED（名称引用、显示列裁剪、prompt_version=v14）。
- **未执行项（如实登记）**：前端 UI 自动化（本轮零前端改动，以 API 级端到端替代）。

## 11. FR-067 MySQL 数据源导入测试设计（DP-098~104，2026-12-10）

> 用例定义见 [27-increment-prd-fr067-mysql-datasource.md](../specs/27-increment-prd-fr067-mysql-datasource.md) §8（TC-MY-01～10）。执行原则：离线确定性测试零 API 零真实 MySQL（假驱动注入）；TDD 先红后绿；真实 MySQL 验证集中在 DP-104。

| 用例组 | 覆盖 | 执行阶段 | 状态 |
|---|---|---|---|
| TC-MY-01 标识符校验 | BR-104，注入拒绝 | DP-099 | ✅ 全绿（含反引号/引号/超长/中文名矩阵） |
| TC-MY-02 只读双层 | BR-100，非 SELECT 拒绝 | DP-099/103 | ✅ 全绿（19 项危险 SQL + 6 项 SELECT 形态写向量） |
| TC-MY-03 行数上限 | BR-102 | DP-099 | ✅ 全绿（分批流式 + 超限中止） |
| TC-MY-04 凭据脱敏 | BR-103 | DP-099/103 | ✅ 全绿（密码/DSN/路径/堆栈脱敏 + 日志断言） |
| TC-MY-05 导入编排 | BR-109/FR-067 | DP-100 | ✅ 全绿（快照→create_upload→数据集，值保真对照） |
| TC-MY-06 失败回滚 | BR-108 | DP-100 | ✅ 全绿（读中断/超限无残留） |
| TC-MY-07 刷新语义 | BR-107 | DP-101 | ✅ 全绿（版本+1、列差异拒绝含顺序、409/404） |
| TC-MY-08 API 契约 | 契约固化 | DP-100 | ✅ 全绿（4 接口形状 + 未知字段拒绝 + 无密码断言） |
| TC-MY-09 未配置降级 | EX 口径 | DP-100 | ✅ 全绿（明确 400 提示，文件导入不受影响） |
| TC-MY-10 CSV 保真 | 快照往返对照独立计算器 | DP-099 | ✅ 全绿（日期/小数/None/逗号/引号/换行） |

- **AI Evals 口径**：AI 链路零改动，不新增黄金题；实机对 MySQL 导入数据集提问 1～2 题人工核对（DP-104），正式评估并入攒批执行。**已执行（2026-12-10）：2 题（总额/分组合计）与 MySQL 直查独立对照 2/2 一致**。
- **回归门槛**：全量 pytest 零失败方可收口。**已达成（2026-12-10）：1333 passed / 0 failed**（基线 1228 + 本轮新增 105 项含参数化展开）。
- **DP-103 渗透补漏（2026-12-10）**：SELECT ... INTO OUTFILE/DUMPFILE/@var、FOR UPDATE、LOCK IN SHARE MODE、LOAD_FILE 等"SELECT 形态写向量"初版守卫漏放（红灯坐实）→ 加固 ensure_select_only 后全绿；错误 cause 脱敏初版未剥离堆栈/路径/DSN（红灯坐实）→ redact 加固后全绿。

## 11A. FR-074 / DP-128 按需解释与快速路径测试（2026-12-11）

| 用例 | 场景与断言 | 实际结果 |
|---|---|---|
| EX-OD-01 | 成功非空首查 `explain_calls=0`；GET `not_generated`；POST ready；再次 POST 复用 | 集成测试通过；另做真实模型与浏览器验证 |
| EX-OD-02 | 模型数字校验失败 → unavailable/validation_failed，结果哈希与 rows 不变；修正输出后可重试 | 通过 |
| EX-OD-03 | 空结果 POST 409，且不调用模型；非成功/缺失产物同样不可生成 | 通过 |
| EX-OD-04 | 不存在或不可见 run 404；未登录 GET 401；viewer 对团队共享数据集可读、可 POST，无 Key 时 unavailable/no_model | 通过 |
| EX-OD-05 | 同进程两个并发 POST 只产生一次模型调用；失败不覆盖历史成功解释 | 通过；不承诺跨进程单飞 |
| EX-OD-06 | 程序摘要只报告结果行数，不把聚合结果行数误写成底层原始记录数 | 先红后绿；保留截断时“结果总数/显示前 500 行”语义 |
| EX-OD-07 | 真实 Uvicorn 4 worker + 独立 SQLite：首批 4 并发、成功后 4 并发、首批模型故障后重试；核对模型事件、事件序号、结果哈希、表格行和解释复用 | 完整性与恢复通过；首次 4 并发产生 4 次解释调用，符合“无跨进程单飞”的当前设计；成功后 4 并发新增调用 0 |
| EX-OD-08 | WebKit 27.2 真实构建页面：真实提交新问题并完成意图/SQL/查询；首查仅 GET；注入一次 503；失败保留表格/摘要；重试中文案与禁用；成功展示；390/487/768/1024px 页面级横向溢出和 JS 异常 | 通过；唯一 console error 是故意注入的 503；真机 Safari、触屏与换 run 竞态未覆盖 |
| FP-01 | 复杂/多轮/修复/关联/分组/排序/Top-N/趋势/对比/比率等排除；仅 8/47 黄金题准入；默认 disabled | 27 项单元测试通过 |
| FP-02 | 仅首次且准入时传 `disable_thinking=True`；修复重试和默认路径保持原调用；决策事件只记稳定 reason_code | 3 项接线测试通过；另修复旧网关签名兼容并经联合查询回归 |
| PERF-STAT-01 | REFUSED/CLARIFICATION/FAILED 首次终态即完成；SUCCEEDED 等图表终态，不因 explanation 未完成而等待；QUEUED/PARSING/RUNNING 不算完成；超时仍 RUNNING 时终态/后处理耗时为 null | `test_eval_ai.py` 18 passed（含新增参数化、图表/解释区分与超时用例） |

- 原 `test_explanation_chart_wiring.py` 与 `test_slow_request_optimization.py` 中“首查自动解释”的旧断言已按 FR-074 迁移为“首查不解释、显式 POST 后解释”，没有删除图表顺序、数字溯源或降级保护。
- 真实模型和 HTTP 对照、Token 预算及局限见 [09-evaluation-report.md](./09-evaluation-report.md) §26。DP-128 最终全量后端回归 **1708 passed / 0 failed（685.93s）**；前端构建和 Chromium 验收结果见 progress 第 36 节。

## 12. FR-068 周报/月报生成测试设计（DP-106~112，2026-12-10）

> 规格见 [28-increment-prd-fr068-weekly-monthly-report.md](../specs/28-increment-prd-fr068-weekly-monthly-report.md) §8。全部离线确定性（假模型网关、零 API）；标准答案由独立于生产代码的计算器/日期库实现。**已于 DP-106~112 全部执行（2026-12-10），报告测试合计 110 项全绿。**

| 用例 | 覆盖规则 | 负责任务 | 执行结果 |
|---|---|---|---|
| TC-RP-01 周期计算 | BR-111 | DP-106 | ✅ 全绿 19 项（test_report_period，独立日期库标准答案） |
| TC-RP-02 槽位匹配 | BR-110/112 | DP-106 | ✅ 全绿 11 项（test_report_slots，含 DEC-20261210-86 同槽位去重守卫） |
| TC-RP-03 环比计算 | BR-113 | DP-107 | ✅ 全绿 15 项（test_report_values，独立计算器标准答案） |
| TC-RP-04 查询编排安全 | BR-117 | DP-107 | ✅ 全绿 11 项（test_report_pipeline，参数化 SQL + 三层只读链路） |
| TC-RP-05 解读双校验降级 | BR-115/116 | DP-108 | ✅ 全绿 14 项（test_report_summary 11 + test_report_gateway 3） |
| TC-RP-06 报告组装与哈希 | BR-114 | DP-109 | ✅ 全绿 12 项（test_report_assembler，report_hash 确定性） |
| TC-RP-07 导出与受控存储 | BR-119/121 | DP-109 | ✅ 全绿 11 项（test_report_export，含 TC-RP-09 降级场景） |
| TC-RP-08 API 契约 | 契约固化 | DP-110/111 | ✅ 全绿 17 项（test_report_api，含槽位预检 2 项） |
| TC-RP-09 异常降级 | EX 口径 | DP-109 | ✅ 单槽失败/图表失败/解读降级/全失败→FAILED + API 路径穿越拒绝（ARTIFACT_PATH_INVALID） |
| TC-RP-10 级联清理 | BR-120 | DP-110 | ✅ 含于 test_report_api（TestCascadeCleanup：FK 级联 + 产物文件补偿清理无残留） |

**DP-112 实机验收记录（2026-12-10）**：
- 周报（2026-12-01~12-07）对照手工独立核算：销售额 500.0/150.0/+233.3%、订单数 2.0/2.0/0.0%、客单价 250.0/75.0/+233.3%、退货率 42.857/33.333/+28.6%，四槽位全部一致。
- 月报（2026-11-01~11-30）本期核算一致（150.0/2/75.0/33.333）；环比期（2026-10-02~10-31）无数据边界：prev=None→「环比 —」、订单数 prev=0→change=None（上期 0 不作分母）均正确。
- 解读双路径实机验证：一次 model_timeout 降级模板文本（报告照常 SUCCEEDED）、一次真实模型解读成功（文本合规：仅用输入数字、未编造环比）。
- 安全专项：错误体无堆栈/路径；产物路径穿越（../）拒绝；SQL 全参数化（日期参数走 params）；列表接口不含执行 SQL。

- **AI Evals 口径**：`report.summarize` 上线门槛 = 注册表结构测试 + 模板契约测试 + 解读黄金样例（8～10 个固定输入离线回归，零 API）；真实模型评估（数字校验通过率/降级率）攒批执行并登记评估看板，不虚构成绩。
- **回归门槛**：全量 pytest 零失败（基线 1333）+ 前端 build 通过方可收口。

## 13. 16 题端到端评估资产交付与复现（DP-133，2026-12-13）

- **资产位置**：[`evals/cases/eval_cases.json`](../evals/cases/eval_cases.json)。该文件**已在 HEAD 与 Git 索引中**（HEAD blob `2bf92373be33182a6cdecadc5450a6721d149f41`），不是 DP-133 才新增的未跟踪文件；本轮核对时工作树无修改。
- **SHA-256**：`896f0a775955b1e6d93c60ef0437a8fba641d18650ef37a76574bd98db714cb9`；16 个唯一 ID：TC001～TC016；默认单题超时 120 秒。
- **固定数据**：`dataset_id=a5760e6eafca4791972923a136fe1a4e`、`data_version=1`、10,000 行×44 字段；源 CSV SHA-256 `cef8ab9caf99bd9bf5ec159ad8bfee337c50bafc380d457c3d2d17701d3d6353`。运行时从 `dataset_fields.id/source_name/internal_name` 映射字段，分析表真实名称从 `datasets.internal_table_name` 读取，不能用 dataset_id 直接拼表名。
- **评分类型**：TC001～TC005、TC011～TC016 含数值或表格断言；TC006～TC010 是空结果、系统截断、澄清、写操作拒绝和预测拒绝等行为断言。TC007 的 500/2161 截断在 DP-096 通过运行中另行核对；TC012～TC016 五个问法共享同一 Top 3 标准答案，不是五份独立数据。
- **独立重算（2026-12-13）**：订单数 10,000；净销售额 1,764,498.46；SKU 30；平均毛利率 0.480714（容差 0.001）；负贡献利润 804；六渠道金额与 Top 3 商品/金额均和文件期望一致，明细见本机 `evals/reports/dp133_eval_deepening_20261213/delivery_manifest.json`。
- **运行方式**：先启动绑定 `127.0.0.1` 的隔离 API，并导入上述固定数据、创建一次性管理员；通过 `DATAPILOT_EVAL_USERNAME` / `DATAPILOT_EVAL_PASSWORD` 提供管理员凭据和模型配置，再把用例中的 `base_url` 改为隔离地址。不得对开发库或含真实用户的实例执行批量问题；不得把 `.env`、密码或 API Key 写入交付文件。环境变量应在当前终端临时设置，不写入仓库；以下命令只展示入口：

```powershell
& ".\.venv\Scripts\python.exe" "evals\runners\eval_ai.py" "evals\cases\eval_cases.json" --output "evals\reports\local_eval.csv"
```

- **结果解释**：`submit_ms` 只是异步提交耗时；完整响应应记录到终态的轮询耗时。历史同步 `response_ms` 与该口径不可直接比较。`evals/reports/` 是 Git 忽略的本机证据目录；可提交的是用例、运行器和正式文档，原始报告不强行加入 Git。

## 14. 2026-12-14 交付检查执行记录（当前工作树，非新一轮 AI 评测）

| 检查 | 实际命令/条件 | 真实结果 |
|---|---|---|
| 完整后端 | 固定 `DP096_CSV_PATH` 指向 §13 的真实 CSV；`.venv\Scripts\python.exe -B -m pytest tests\ -q -p no:cacheprovider` | **1922 passed / 0 failed，973.33s（16m13s），exit 0**；原始输出保存在本机 `evals/reports/dp133_eval_deepening_20261213/final_full_pytest_20261214.txt` |
| DP-133 评分器 | 同一全量包含 `tests/unit/test_dp133_eval_scorers.py`；此前单独运行为 **36 passed** | 通过；不是全量测试只有 36 项 |
| 前端行数契约 | `npm.cmd run test:row-count`，目录 `frontend/` | **7 passed / 0 failed** |
| 前端构建 | `npm.cmd run build`（`vue-tsc -b && vite build`） | exit 0，1737 modules，4.87s；仅有既有主 chunk >500 kB 警告，不是构建失败或性能 SLA |
| 静态交付检查 | `git diff --check`、编辑器诊断、16 题哈希 | 无 whitespace error；评估器/测试诊断 0；16 题 SHA-256 仍为 `896f0a77…4cb9` |
| 真实 AI Evals | 复用 2026-12-13 已完成证据，本轮 **0 次新增模型调用** | 47/47、趋势 0/24 完整探针、多轮 12/16、解释 5/27 ready；详见 [09-evaluation-report.md](./09-evaluation-report.md) §28 |
| 现场/用户验收 | 未执行 | AC32-107/108、真实用户 T1～T6、真实模型组织者预演、500+ 浏览器联合走查仍待办 |

**结论边界**：这是截至 2026-12-14 对当前未提交工作树的一次完整离线回归，不代表已冻结发布提交，也不覆盖真实 AI 成功率、局域网第二台电脑或用户价值。机器可读结论：`evals/reports/dp133_eval_deepening_20261213/delivery_check_20261214.json`（本机忽略证据目录）；发布条件与回滚见 [deployment.md](./deployment.md) 2026-12-14 节。

## 15. DP-134 相对时间 DATE 策略修复验证（2026-12-14）

> 本节记录修复后的新运行；§14 的 1922 passed 是 DP-134 前基线，不回写覆盖。详细需求与 AC 见 `specs/33-dp134-relative-date-policy.md` 和 `.trae/specs/dp134-date-query-policy/spec.md`。

### 15.1 TDD 红灯与安全矩阵

- 修复前，6 个 QueryBuilder 合法组合（7 天、30 天、2 周、1 月、1 季、1 年）和 JOIN 计划均在 `validate_plan` 阶段因 `非法函数: 'anonymous'` 失败；执行测试在旧实现上为 **9 failed in 8.30s**。原始输出保存在 `evals/reports/dp134_date_query_policy_20261214/tdd_red_*.txt`。
- PIVOT 加固后曾达到 **21 passed**；独立 Review Cycle 1 又发现 `exp.Date(DISTINCT ...)` 绕过，统一两类 AST 节点并补数据库限定负例后，当前最终策略 **25 passed in 2.14s**：7 个合法计划，18 个参数化负例（含多语句和 DELETE）继续拒绝，包括其他 Anonymous、内联修饰符、第三参数、非子查询第一参数、列修饰符、WHERE/GROUP BY、锚点列不一致、未声明表、**表节点 PIVOT、相关外层别名列、`exp.Date` DISTINCT 多参数、错误比较位置、db 限定列**、子查询 JOIN、多语句和 DELETE。
- **自检发现并修复的绕过缺口**：初版只检查 `SELECT.args`，实测 SQLGlot 将 PIVOT 挂在 `Table.args.pivots`，曾出现策略接受（SQLite 本身不支持 PIVOT，未到达执行）。已保存 `security_probe_pivot_before_fix_20261214.txt`，增加表/子查询实际非空结构和相关列检查后转绿。一次运行到约 22% 的全量回归因此中止，日志另存为 `full_backend_regression_aborted_for_pivot_fix_20261214.txt`，不计作全量通过。
- 既有 QueryPolicy/JOIN/QueryBuilder/QueryWorker/JOIN E2E 定向回归首次 **121 passed in 38.69s**，PIVOT 加固后最终代码再次 **121 passed in 23.48s**；其中包含 `tests/golden/security_cases.json` 的危险 SQL 全拒绝，最终证据为 `targeted_regression_hardened_20261214.txt`。

### 15.2 真实只读执行、独立答案与 HTTP

| 层级 | 实际结果 | 证据文件（同目录） |
|---|---|---|
| SQLite worker + 小型边界数据 | 2026-01-03（`D-7`）和 01-04、01-10 纳入，01-02 排除；NULL 最大日期返回空；6 种单位 smoke 通过 | `tdd_green_execution_20261214.txt` |
| 固定真实 CSV 独立回算 | SHA-256 `cef8ab9c…d6353`；D=2026-11-30；7 天起点 11-23、288 条过滤记录、净额 58,078.77、6 个渠道答案行；30 天起点 10-31、1,147 条、219,803.13 | 同上；测试内 Python `Decimal`/日期独立计算 |
| scripted ASGI T-002/T-006 | 首次 **2 passed in 13.81s**；PIVOT 加固后与执行测试合计 **11 passed in 18.02s**（其中 ASGI 2 项）；T-002 第二轮 SUCCEEDED 且六渠道金额正确，T-006 同 run 澄清恢复、事件、30 天总额和 history 正确 | `asgi_http_multiturn_green_20261214.txt`、`green_execution_and_asgi_hardened_20261214.txt` |
| 真实 TCP 回环 HTTP | 首次 **1 passed in 39.20s / 27 请求**；加固后最终 **1 passed in 12.45s / 16 请求**；临时 uvicorn 仅绑定 `127.0.0.1` 随机端口，两轮 SUCCEEDED，6 行答案，history 序号 `[2,1]`，服务自动停止 | `real_loopback_http_green_20261214.txt`、`real_loopback_http_hardened_20261214.txt` |

**计数口径**：worker 的 `total_row_count` 在这些直接查询结果中对应 count SQL 的过滤记录数；7 天渠道聚合的 `row_count=6` 是答案组数，不能写成“只有 6 条原始记录”。HTTP 结果另遵循 V2.1 `answer_total_row_count` 契约。

**模型边界**：上述 HTTP 与回环测试均使用 `model_gateway=scripted`（脚本固定意图），真实鉴权、会话、澄清、调度、策略、SQLite worker、结果和 history 均执行，但**没有调用真实模型**。因此它们证明“模型意图正确后的执行链恢复”，不证明真实模型已能稳定产出 T-002/T-006 意图，也不等于完整 47 题回归。

### 15.3 全量回归与静态检查

- 完整后端命令：`.venv\Scripts\python.exe -B -m pytest -q -p no:cacheprovider tests`，同时设置 `DP096_CSV_PATH` 与 `DP134_REAL_CSV_PATH` 指向同一已核验 CSV；未启用回环测试（该可选测试另行显式运行）。
- **最终结果（Review Cycle 1 修复后的当前代码）**：**1958 passed、1 skipped、0 failed，787.98s（13m07s），exit 0**。比 DP-134 前基线 1922 多 36 个通过项；原始输出：`full_backend_regression_review1_final_20261214.txt`。唯一跳过仍是真实 TCP 回环，原因原文：`设置 DP134_RUN_LOOPBACK=1 后执行真实 127.0.0.1 TCP 回环冒烟`，已在当前代码单独显式运行通过（1 passed / 15.93s）。
- **历史结果，不适用于当前最终代码**：PIVOT 加固后、独立 Review 前曾有 **1954 passed / 1 skipped / 0 failed，526.58s**（`full_backend_regression_final_20261214.txt`）；Review F1 后新增 4 个安全回归，因此当前通过数为 1958。该历史运行不删除，也不冒充 Review 后证据。
- `py_compile` 通过，`query_policy.py` 编辑器诊断 0；`git diff --check` 对本轮文件无新增 whitespace error（仅既有 LF→CRLF 提示）。QueryBuilder、AnalysisIntent、Prompt、黄金集、依赖和迁移无 DP-134 修改。

## 16. DP-135 自然时间趋势测试设计（2026-12-14）

完整规格：`specs/34-dp135-natural-time-trend.md`；用例与 AC 映射见 `.trae/specs/dp135-natural-time-trend/tasks.md`。

| 类别 | 用例/证据 | 预期 |
|---|---|---|
| 正常 | week/month/quarter Schema、单表 SQL、GROUP BY、时间 ORDER BY、输出元数据 | 仅一个周期维度 + 聚合；旧无 grain 路径不变 |
| 数据正确性 | 固定 CSV 的 TR-M01～M04、W01～W04、Q01～Q04 | 15 月/64 周/6 季；逐键与独立 Decimal oracle 一致，金额 ≤0.01；过滤、相对/绝对范围不覆盖 grain |
| 边界 | 2025-12-29、2026-01-01、2026-03-31、04-01、12-06；NULL 与非法日期；501 个合成月份 | 周一边界正确；无 NULL 伪周期；第 501 行只用于探测，保留最早 500，答案总数未知 |
| 异常 | 非日期 grain、多 grain、额外维度、rows、comparison、order_by/limit、空过滤结果 | 确定性拒绝或 EMPTY；不静默忽略、不伪造 0 |
| 安全 | 固定 SUBSTR/DATE 结构；篡改 start/length、周修饰符、额外参数、未声明列/表、危险函数、多语句、UNION、写操作 | 合法计划通过，变体拒绝；DP-134 两参数 DATE 锚点和既有 JOIN policy 不放宽 |
| JOIN | 主表 rowid 去重 count；SUM/AVG/ratio 风险组合；关联链与字段歧义 | count 不随一对多复制翻倍；风险聚合明确 `JOIN_NOT_SUPPORTED` |
| 结果/图表/导出 | worker plan JSON、ResultView JSON、hash v2、旧 JSON、普通列 v1/v2 固定哈希向量、line 标题、CSV、Markdown | 新元数据不丢失；旧结果可加载且普通结果哈希不变；图表与表格同源；CSV 纯数据；Markdown 含过滤/范围/hash/不补零 |
| HTTP/history | scripted M/W/Q/M30、EMPTY、额外维度/非日期 grain 拒绝、同 session 5 轮 history、chart/export | 真实 ASGI + worker + 存储成功；内部查询原因脱敏；0 次真实模型调用；不冒充真实 AI 准确率 |
| 前端 | `node:test` 趋势识别与旧列；`npm run build` | 9 个 node 测试通过、TypeScript/Vite 构建成功；浏览器视觉验收待做 |
| Prompt | v16 SHA-256、变量、规则、v14 active、v15 历史 hash | 注册表测试通过；v16 不 active，S-001 不改写，不调用模型 |

**Review R1/F-01 补充**：独立 Review 发现 `2026-02-30` 会被 SQLite 归一化为 `2026-03-02`，旧 `DATE(col) IS NOT NULL` 因而错误计入 3 月/Q1。先在未修复代码保存 **5 failed / 8 passed**（`review1-f01-red.log`），再为三种 grain、JOIN、合法月末/闰日/日期时间及固定守卫变异补测试。修复使用同一 date 列的 `DATE(col)=SUBSTR(col,1,10)` + 非空条件，data/count 共用；DP-134 36 项通过。修复后 DP-135 及关联定向 **119 passed / 97.90s**（`targeted-r1-fix.log`）。

**已执行定向结果（R1 修复后代码）**：**119 passed / 97.90s**，原始输出 `evals/reports/dp135_natural_trend_20261214/targeted-r1-fix.log`（R1 前的 115 项仅作历史基线）。12/12 CSV 场景均经独立只读 worker 子进程；另含 HTTP、图表、导出、Prompt registry、非日期 grain 策略拒绝和普通结果固定哈希向量。前端 7 个行数 + 2 个趋势 node 测试与 TypeScript/Vite build 通过。R1 前基线全量 **2019 passed / 1 skipped / 0 failed，572.67s**（exit 0，`backend-full-final.log`），但该代码随后被 F-01 证明有遗漏；R1 修复后全量 **2023 passed / 1 skipped / 0 failed，952.40s**（exit 0，`backend-full-r1-fix.log`），较 R1 前净增 4 项；R2 又发现 F-02 策略参数槽/IS NULL 识别缺口，新增 2 个负例后联合定向 **157 passed / 44.83s**，F-02 后最终全量 **2025 passed / 1 skipped / 0 failed，525.28s**（exit 0，`backend-full-r2-fix.log`），较 F-01 修复轮净增 2 个负例。唯一 skip 是未设置 `DP134_RUN_LOOPBACK=1` 的 DP-134 真实 TCP 回环；DP-135 只做 ASGI，未做本轮真实 TCP 回环。浏览器视觉和真实模型 v16 评测未执行。
