"""DP-018 集成测试：演示资产核验 + 黄金问题集。

覆盖：manifest 存在性、行列数、哈希、汇总表一致性、数据字典识别、
      黄金问题答案可复算。
"""

from __future__ import annotations

import csv
import hashlib
import json
import sqlite3
from pathlib import Path
from typing import Any

import pytest


PROJECT_ROOT = Path(__file__).resolve().parents[2]
ASSET_DIR = PROJECT_ROOT / "assets" / "demo" / "ecommerce_6scenarios_60000"
MANIFEST = PROJECT_ROOT / "assets" / "demo" / "manifest.json"
ANSWERS = PROJECT_ROOT / "tests" / "golden" / "demo_answers.json"
QUESTIONS = PROJECT_ROOT / "tests" / "golden" / "demo_questions.json"


def _load_manifest() -> dict[str, Any]:
    assert MANIFEST.exists(), f"manifest.json 不存在：{MANIFEST}"
    return json.loads(MANIFEST.read_text(encoding="utf-8"))


def _load_answers() -> dict[str, Any]:
    assert ANSWERS.exists(), f"demo_answers.json 不存在：{ANSWERS}"
    return json.loads(ANSWERS.read_text(encoding="utf-8"))


def _load_questions() -> dict[str, Any]:
    assert QUESTIONS.exists(), f"demo_questions.json 不存在：{QUESTIONS}"
    return json.loads(QUESTIONS.read_text(encoding="utf-8"))


# --------------------------------------------------------------------------
# 1. manifest 存在且结构正确
# --------------------------------------------------------------------------


def test_manifest_exists_and_has_fields():
    m = _load_manifest()
    assert "generated_at" in m
    assert "root_dir" in m
    assert "files" in m
    assert "diffs" in m
    assert m["file_count"] == len(m["files"])


# --------------------------------------------------------------------------
# 2. CSV 文件数量 + 命名前缀正确
# --------------------------------------------------------------------------


def test_csv_file_count_and_naming():
    csvs = sorted(ASSET_DIR.glob("*.csv"))
    assert len(csvs) == 8

    prefixes = {f.name[:3] for f in csvs}
    assert prefixes == {"01_", "02_", "03_", "04_", "05_", "06_", "07_", "08_"}


# --------------------------------------------------------------------------
# 3. manifest 里 7 份业务数据 + 1 份数据字典的行列数
# --------------------------------------------------------------------------


def test_manifest_row_and_column_counts():
    m = _load_manifest()
    fact_files = [f for f in m["files"] if f["kind"] in ("fact", "summary")]
    dict_files = [f for f in m["files"] if f["kind"] == "dictionary"]

    # 6 份事实表各 10000 行 × 44 列
    facts = [f for f in fact_files if f["filename"].startswith(("01_", "02_", "03_", "04_", "05_", "06_"))]
    for f in facts:
        assert f["rows"] == 10000, f"{f['filename']}: 行数 {f['rows']} ≠ 10000"
        assert f["columns"] == 44, f"{f['filename']}: 列数 {f['columns']} ≠ 44"

    # 汇总表 60000 行
    summary = next(f for f in fact_files if f["filename"].startswith("07_"))
    assert summary["rows"] == 60000
    assert summary["columns"] == 44

    # 数据字典 44 行 × 8 列
    assert len(dict_files) == 1
    d = dict_files[0]
    assert d["rows"] == 44
    assert d["columns"] == 8


# --------------------------------------------------------------------------
# 4. manifest 里 SHA-256 与实际文件一致
# --------------------------------------------------------------------------


def test_manifest_sha256_matches_actual():
    m = _load_manifest()
    for finfo in m["files"]:
        path = ASSET_DIR / finfo["filename"]
        assert path.exists(), f"文件缺失：{finfo['filename']}"
        h = hashlib.sha256()
        with path.open("rb") as f:
            for chunk in iter(lambda: f.read(65536), b""):
                h.update(chunk)
        actual = h.hexdigest()
        assert finfo["sha256"] == actual, f"{finfo['filename']}: SHA-256 不匹配"


# --------------------------------------------------------------------------
# 5. 汇总表行数 == 6 份事实表之和
# --------------------------------------------------------------------------


def test_summary_table_equals_sum_of_fact_tables():
    m = _load_manifest()
    fact_rows = sum(
        f["rows"] for f in m["files"]
        if f["filename"].startswith(("01_", "02_", "03_", "04_", "05_", "06_"))
    )
    summary = next(f for f in m["files"] if f["filename"].startswith("07_"))
    # 允许汇总表行数等于 6 份之和（同一批数据）
    assert summary["rows"] == fact_rows, f"汇总表 {summary['rows']} ≠ 6 份事实表之和 {fact_rows}"


# --------------------------------------------------------------------------
# 6. 数据字典（08_）被识别为 dictionary kind
# --------------------------------------------------------------------------


def test_dictionary_file_is_marked():
    m = _load_manifest()
    d = next(f for f in m["files"] if f["filename"].startswith("08_"))
    assert d["kind"] == "dictionary"
    # 数据字典字段名：字段序号/字段名称/业务模块/数据类型/允许为空/取值范围或示例/字段含义/计算规则及业务约束
    col_headers = set(d.get("columns_list", []))
    assert "字段序号" in col_headers or "字段名称" in col_headers


# --------------------------------------------------------------------------
# 7. 7 份事实表列头完全一致
# --------------------------------------------------------------------------


def test_all_fact_tables_same_header():
    m = _load_manifest()
    fact_headers = [
        tuple(f["columns_list"])
        for f in m["files"]
        if f["filename"].startswith(("01_", "02_", "03_", "04_", "05_", "06_", "07_"))
    ]
    assert len(set(fact_headers)) == 1, "7 份业务数据表列头不完全一致"


# --------------------------------------------------------------------------
# 8. 黄金问题答案 JSON 结构正确
# --------------------------------------------------------------------------


def test_demo_answers_structure():
    a = _load_answers()
    assert "generated_at" in a
    assert "source_file" in a
    assert "row_count" in a
    assert a["row_count"] == 60000
    answers = a["answers"]
    assert len(answers) == 10
    ids = {x["id"] for x in answers}
    assert ids == {"Q1", "Q2", "Q3", "Q4", "Q5", "Q6", "Q7", "Q8", "Q9", "Q10"}


# --------------------------------------------------------------------------
# 9. 黄金问题可复算：选 Q1/Q3/Q5/Q6（单值问题）独立跑 SQL 比对
# --------------------------------------------------------------------------


def _load_csv_to_sqlite(csv_path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.execute("PRAGMA synchronous = OFF")
    conn.execute("PRAGMA journal_mode = MEMORY")
    with csv_path.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.reader(f)
        columns = next(reader)
        col_defs = ", ".join(f'"{c}" TEXT' for c in columns)
        conn.execute(f"CREATE TABLE summary ({col_defs})")
        rows = [tuple(r) for r in reader]
        conn.executemany(
            f"INSERT INTO summary ({', '.join(f'"{c}"' for c in columns)}) VALUES ({', '.join(['?'] * len(columns))})",
            rows,
        )
    conn.commit()
    return conn


@pytest.fixture(scope="module")
def sqlite_60k() -> sqlite3.Connection:
    return _load_csv_to_sqlite(ASSET_DIR / "07_电商销售数据汇总_60000条.csv")


def test_gold_answer_Q1_total_pay_amount(sqlite_60k: sqlite3.Connection):
    """Q1: 实付金额总和"""
    row = sqlite_60k.execute('SELECT SUM("实付金额(元)") FROM summary').fetchone()
    actual = float(row[0])
    # 从 demo_answers.json 拿黄金答案
    answers = _load_answers()["answers"]
    q1 = next(a for a in answers if a["id"] == "Q1")
    expected = float(q1["result"][0]["total"])
    assert abs(actual - expected) < 0.01, f"Q1 不匹配：SQLite={actual}, 黄金={expected}"


def test_gold_answer_Q3_completed_orders(sqlite_60k: sqlite3.Connection):
    """Q3: 已完成订单数量"""
    row = sqlite_60k.execute('SELECT COUNT(*) FROM summary WHERE "订单状态" = "已完成"').fetchone()
    actual = int(row[0])
    answers = _load_answers()["answers"]
    q3 = next(a for a in answers if a["id"] == "Q3")
    expected = int(q3["result"][0]["cnt"])
    assert actual == expected, f"Q3 不匹配：SQLite={actual}, 黄金={expected}"


def test_gold_answer_Q5_avg_margin(sqlite_60k: sqlite3.Connection):
    """Q5: 商品毛利润率平均值"""
    row = sqlite_60k.execute('SELECT AVG("商品毛利率") FROM summary').fetchone()
    actual = float(row[0])
    answers = _load_answers()["answers"]
    q5 = next(a for a in answers if a["id"] == "Q5")
    expected = float(q5["result"][0]["avg_rate"])
    assert abs(actual - expected) < 1e-6, f"Q5 不匹配：SQLite={actual}, 黄金={expected}"


def test_gold_answer_Q6_return_or_exchange_orders(sqlite_60k: sqlite3.Connection):
    """Q6: 退货或换货订单数（COUNT DISTINCT）"""
    row = sqlite_60k.execute(
        'SELECT COUNT(DISTINCT "订单编号") FROM summary WHERE "是否退货" = "是" OR "是否换货" = "是"'
    ).fetchone()
    actual = int(row[0])
    answers = _load_answers()["answers"]
    q6 = next(a for a in answers if a["id"] == "Q6")
    expected = int(q6["result"][0]["cnt"])
    assert actual == expected, f"Q6 不匹配：SQLite={actual}, 黄金={expected}"


def test_gold_answer_Q9_scene_counts(sqlite_60k: sqlite3.Connection):
    """Q9: 各数据场景的订单数量（应各 10000 条，共 6 场景）"""
    rows = sqlite_60k.execute(
        'SELECT "数据场景", COUNT(*) AS cnt FROM summary GROUP BY "数据场景" ORDER BY cnt DESC'
    ).fetchall()
    answers = _load_answers()["answers"]
    q9 = next(a for a in answers if a["id"] == "Q9")

    expected_rows = q9["result"]
    assert len(rows) == len(expected_rows) == 6
    for sqlite_row, exp_row in zip(rows, expected_rows):
        assert sqlite_row[0] == exp_row["数据场景"], f"Q9 场景名不匹配：{sqlite_row[0]} vs {exp_row['数据场景']}"
        assert int(sqlite_row[1]) == int(exp_row["cnt"]), f"Q9 {sqlite_row[0]} 数量不匹配"
        # 每个场景正好 10000 条
        assert int(sqlite_row[1]) == 10000, f"Q9 {sqlite_row[0]} 应该正好 10000 条"


# --------------------------------------------------------------------------
# 10. demo_questions.json 结构正确
# --------------------------------------------------------------------------


def test_demo_questions_structure():
    q = _load_questions()
    assert q["schema_version"] == "dp-018-v1"
    questions = q["questions"]
    assert len(questions) == 10
    ids = {x["id"] for x in questions}
    assert ids == {"Q1", "Q2", "Q3", "Q4", "Q5", "Q6", "Q7", "Q8", "Q9", "Q10"}
    # 每个问题有 text 和 coverage
    for qitem in questions:
        assert qitem["text"], f"{qitem['id']}: 无问题文本"
        assert qitem["coverage"], f"{qitem['id']}: 无覆盖说明"
