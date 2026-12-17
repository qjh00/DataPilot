"""DP-018：用独立 SQL 计算黄金问题的标准答案。

把 07_电商销售数据汇总_60000条.csv 导入 SQLite 内存数据库，
跑 10 条单表 SQL，输出 demo_answers.json 作为独立校验依据。
"""

from __future__ import annotations

import csv
import json
import sqlite3
import time
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
SUMMARY_CSV = ROOT / "assets" / "demo" / "ecommerce_6scenarios_60000" / "07_电商销售数据汇总_60000条.csv"
ANSWERS_OUT = ROOT / "tests" / "golden" / "demo_answers.json"

# 字段名里有中文 + 括号（如"实付金额(元)"），SQLite 用双引号转义
# 我们先读取 CSV 拿到准确列名，自动生成带引号的 SQL
SQL_TEMPLATES: list[dict[str, Any]] = [
    {
        "id": "Q1",
        "question": "实付金额总和",
        "type": "SUM",
        "sql_template": 'SELECT SUM("实付金额(元)") AS total FROM summary',
    },
    {
        "id": "Q2",
        "question": "各业务大类的实付金额分布",
        "type": "GROUP_BY_SUM",
        "sql_template": 'SELECT "业务大类", SUM("实付金额(元)") AS amount FROM summary GROUP BY "业务大类" ORDER BY amount DESC',
    },
    {
        "id": "Q3",
        "question": "订单状态为已完成的订单数量",
        "type": "COUNT_FILTER",
        "sql_template": 'SELECT COUNT(*) AS cnt FROM summary WHERE "订单状态" = "已完成"',
    },
    {
        "id": "Q4",
        "question": "各渠道的订单数量对比",
        "type": "GROUP_BY_COUNT",
        "sql_template": 'SELECT "渠道", COUNT(*) AS cnt FROM summary GROUP BY "渠道" ORDER BY cnt DESC',
    },
    {
        "id": "Q5",
        "question": "商品毛利润率平均值",
        "type": "AVG",
        "sql_template": 'SELECT AVG("商品毛利率") AS avg_rate FROM summary',
    },
    {
        "id": "Q6",
        "question": "发生过退货或换货的订单数量",
        "type": "COUNT_FILTER",
        "sql_template": 'SELECT COUNT(DISTINCT "订单编号") AS cnt FROM summary WHERE "是否退货" = "是" OR "是否换货" = "是"',
    },
    {
        "id": "Q7",
        "question": "各促销活动的实付金额对比",
        "type": "GROUP_BY_SUM",
        "sql_template": 'SELECT "促销活动", SUM("实付金额(元)") AS amount FROM summary GROUP BY "促销活动" ORDER BY amount DESC',
    },
    {
        "id": "Q8",
        "question": "各支付方式的实付金额对比",
        "type": "GROUP_BY_SUM",
        "sql_template": 'SELECT "支付方式", SUM("实付金额(元)") AS amount FROM summary GROUP BY "支付方式" ORDER BY amount DESC',
    },
    {
        "id": "Q9",
        "question": "各数据场景的订单数量",
        "type": "GROUP_BY_COUNT",
        "sql_template": 'SELECT "数据场景", COUNT(*) AS cnt FROM summary GROUP BY "数据场景" ORDER BY cnt DESC',
    },
    {
        "id": "Q10",
        "question": "商品品牌销售额 Top 10",
        "type": "GROUP_BY_SUM_LIMIT",
        "sql_template": 'SELECT "商品品牌", SUM("实付金额(元)") AS amount FROM summary GROUP BY "商品品牌" ORDER BY amount DESC LIMIT 10',
    },
]


def _load_csv_to_sqlite(csv_path: Path) -> tuple[sqlite3.Connection, list[str]]:
    """把 CSV 导入内存 SQLite，返回 conn + 列名列表。"""
    conn = sqlite3.connect(":memory:")
    conn.execute("PRAGMA synchronous = OFF")
    conn.execute("PRAGMA journal_mode = MEMORY")

    with csv_path.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.reader(f)
        columns = next(reader)
        col_defs = ", ".join(f'"{c}" TEXT' for c in columns)
        conn.execute(f"CREATE TABLE summary ({col_defs})")

        rows = []
        for row in reader:
            rows.append(row)
        conn.executemany(
            f"INSERT INTO summary ({', '.join(f'"{c}"' for c in columns)}) VALUES ({', '.join(['?'] * len(columns))})",
            rows,
        )
    conn.commit()
    return conn, columns


def _execute(conn: sqlite3.Connection, sql: str) -> list[dict[str, Any]]:
    cur = conn.execute(sql)
    cols = [d[0] for d in cur.description]
    return [dict(zip(cols, row)) for row in cur.fetchall()]


def main() -> int:
    if not SUMMARY_CSV.exists():
        print(f"[ERROR] 汇总表不存在：{SUMMARY_CSV}")
        return 1

    print(f"[INFO] 导入 CSV：{SUMMARY_CSV}")
    t0 = time.time()
    conn, columns = _load_csv_to_sqlite(SUMMARY_CSV)
    print(f"[INFO] 导入完成，列数={len(columns)}，耗时={time.time() - t0:.2f}s")

    conn.execute("PRAGMA table_info(summary)").fetchall()
    total = conn.execute("SELECT COUNT(*) FROM summary").fetchone()[0]
    print(f"[INFO] 总行数：{total}")

    answers: list[dict[str, Any]] = []
    for q in SQL_TEMPLATES:
        t1 = time.time()
        rows = _execute(conn, q["sql_template"])
        elapsed = time.time() - t1
        answers.append({
            "id": q["id"],
            "question": q["question"],
            "type": q["type"],
            "sql": q["sql_template"],
            "result": rows,
            "computed_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "elapsed_ms": round(elapsed * 1000, 1),
        })
        top = rows[:3] if rows else rows
        print(f"  {q['id']} {q['question']}: {len(rows)} 行，耗时 {elapsed * 1000:.0f}ms → {top}")

    ANSWERS_OUT.parent.mkdir(parents=True, exist_ok=True)
    ANSWERS_OUT.write_text(
        json.dumps({"generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                     "source_file": SUMMARY_CSV.name,
                     "row_count": total,
                     "answers": answers},
                   ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(f"\n[INFO] demo_answers.json 已保存：{ANSWERS_OUT}")
    return 0


if __name__ == "__main__":
    import sys
    sys.exit(main())
