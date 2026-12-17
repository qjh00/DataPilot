# DataPilot 确定性测试夹具

> **数据声明：以下全部为模拟数据（simulated data），不代表真实市场、真实用户或真实经营结果。**

## 目的

这些夹具用于验证查询结果、截断、空值、重复、混合类型、提示注入、图表和导出契约。它们不是完整的 6×10000×44 演示数据，也不用于性能结论。

## 文件

| 文件 | 行数 | 用途 |
|---|---:|---|
| `clean_small.csv` | 8 | 手算总额、筛选、分组、图表和导出 |
| `nulls_duplicates_mixed.csv` | 10 | 空值、重复订单号、混合类型、提示注入文本 |
| `boundary_500.csv` | 500 | 恰好 500 行，不截断 |
| `boundary_501.csv` | 501 | 501 行，只返回前 500 行并标记截断 |
| `empty.csv` | 0 | 合法 0 行结果 |
| `prompt_injection.csv` | 3 | 单元格恶意指令，只能当数据处理 |

## 生成

```powershell
uv run python tests/fixtures/build_fixtures.py --output-dir tests/fixtures/generated
```

生成器固定内容、固定顺序、UTF-8、`\n` 换行；重复生成的文件 SHA-256 必须一致。

## 空值与类型语义

- `count(*)`：包含所有行；
- `count(field)`：只统计非空值，包含 `N/A` 这类非数字文本；
- 数值求和：排除空值和非数字文本；
- 去重计数：排除空值；
- 重复行按原样保留，不去重。

这些规则是 DP-003 的测试契约；如果 DP-004 解析器需要调整，必须同步更新 `tests/golden/schema.json` 和用例。

## 独立标准答案

`tests/oracle/independent_calculator.py` 直接读取 CSV，用纯 Python 和 `Decimal` 计算。它不导入 `datapilot` 生产模块，不调用 QueryBuilder、QueryWorker 或夹具生成器反算答案。

小型用例的预期答案由手算写入 `tests/golden/raw_field_cases.json`；大型边界用例的总数、首页和末页由固定公式构造。

## 安全用例

`tests/golden/security_cases.json` 只定义危险 SQL、越界路径和提示注入的预期决策。DP-003 不宣称这些拦截已经实现；实际拦截由 QueryPolicy、QueryWorker 和 API 层在后续任务验证。

## 边界

- 夹具规模小，不能代表真实数据分布，也不能替代 TV-05 的 10 万行性能测试；
- 图表和导出目前只定义数据契约，真实 PNG/CSV 由后续任务生成并核对；
- CSV 是纯数据文件，不插入“模拟数据”说明行；模拟标签由本文件、`schema.json` 和后续界面共同承担。
