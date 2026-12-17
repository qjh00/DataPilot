"""DP-018：核验并生成演示资产 manifest。

只读扫描现有目录，生成 manifest.json（文件名/行数/字段数/编码/SHA-256）。
**绝不修改原始 CSV 文件**——发现差异只报告，等待负责人决定。

用法：
    uv run python scripts/verify_demo_assets.py [--root <目录>] [--out <manifest.json 路径>]
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sys
import time
from pathlib import Path
from typing import Any


PROJECT_ROOT = Path(__file__).resolve().parents[1]
EXPECTED_PREFIXES = ("01_", "02_", "03_", "04_", "05_", "06_", "07_", "08_")
FACT_COUNT = 7           # 01~07 是业务事实表
DICT_INDEX = "08_"       # 08 是数据字典
EXPECTED_ROWS_FACT = 10000
EXPECTED_ROWS_SUMMARY = 60000
EXPECTED_COLUMNS_FACT = 44
EXPECTED_COLUMNS_DICT = 8


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _detect_encoding(path: Path) -> tuple[str, bool]:
    """返回 (encoding, has_bom)。默认 UTF-8，尝试 utf-8-sig。"""
    raw = path.read_bytes()[:8]
    if raw.startswith(b"\xef\xbb\xbf"):
        return "utf-8-sig", True
    # 尝试 utf-8
    try:
        raw.decode("utf-8")
        return "utf-8", False
    except UnicodeDecodeError:
        pass
    # 再尝试 gbk（常见中文）
    try:
        raw.decode("gbk")
        return "gbk", False
    except UnicodeDecodeError:
        pass
    return "unknown", False


def _scan_file(path: Path) -> dict[str, Any]:
    encoding, has_bom = _detect_encoding(path)
    rows: list[dict[str, Any]] = []
    columns: list[str] = []
    try:
        with path.open("r", encoding=encoding, newline="") as f:
            reader = csv.reader(f)
            header = next(reader)
            columns = [c.strip() for c in header]
            row_count = 0
            for _ in reader:
                row_count += 1
        actual_columns = len(columns)
        actual_rows = row_count
    except Exception as exc:  # noqa: BLE001
        return {
            "filename": path.name,
            "error": f"无法解析：{type(exc).__name__}: {exc}",
            "bytes": path.stat().st_size,
        }

    return {
        "filename": path.name,
        "bytes": path.stat().st_size,
        "encoding": encoding,
        "has_bom": has_bom,
        "rows": actual_rows,
        "columns": actual_columns,
        "columns_list": columns,
        "sha256": _sha256_file(path),
    }


def _expected_for(filename: str) -> dict[str, Any] | None:
    """返回该文件的预期元信息（用于差异对比）。"""
    if filename.startswith("08_"):
        return {"kind": "dictionary", "expected_rows": 44, "expected_columns": 8}
    if filename.startswith("07_"):
        return {"kind": "summary", "expected_rows": EXPECTED_ROWS_SUMMARY, "expected_columns": EXPECTED_COLUMNS_FACT}
    if filename.startswith("0") and filename[1].isdigit():
        return {"kind": "fact", "expected_rows": EXPECTED_ROWS_FACT, "expected_columns": EXPECTED_COLUMNS_FACT}
    return None


def verify(root_dir: Path) -> dict[str, Any]:
    """执行核验，返回 manifest + 差异列表。"""
    diffs: list[str] = []
    files: list[dict[str, Any]] = []

    # 1. 列出所有 CSV
    csvs = sorted(root_dir.glob("*.csv"))
    if not csvs:
        diffs.append(f"目录为空：{root_dir}")
        return {"files": [], "diffs": diffs}

    # 2. 文件数量
    if len(csvs) != 8:
        diffs.append(f"CSV 数量异常：期望 8，实际 {len(csvs)}")

    # 3. 命名前缀
    seen_prefixes = {f.name[:3] for f in csvs}
    expected_set = set(EXPECTED_PREFIXES)
    if seen_prefixes != expected_set:
        diffs.append(f"命名前缀异常：期望 {sorted(expected_set)}，实际 {sorted(seen_prefixes)}")

    # 4. 逐文件核验
    for csv_file in csvs:
        info = _scan_file(csv_file)
        expected = _expected_for(csv_file.name)

        if expected is None:
            diffs.append(f"未识别的文件：{csv_file.name}")
            continue

        info["kind"] = expected["kind"]
        info["expected_rows"] = expected["expected_rows"]
        info["expected_columns"] = expected["expected_columns"]

        if info.get("rows") != expected["expected_rows"]:
            diffs.append(
                f"{csv_file.name}: 行数 {info.get('rows')} ≠ 期望 {expected['expected_rows']}"
            )
        if info.get("columns") != expected["expected_columns"]:
            diffs.append(
                f"{csv_file.name}: 字段数 {info.get('columns')} ≠ 期望 {expected['expected_columns']}"
            )

        if info.get("has_bom"):
            diffs.append(f"{csv_file.name}: 包含 UTF-8 BOM（可能是 Excel 打开过）")

        files.append(info)

    # 5. 汇总表行数 ≈ 6 份事实表之和（50000）？允许小偏差
    summary = next((f for f in files if f["filename"].startswith("07_")), None)
    facts = [f for f in files if f["filename"].startswith(("01_", "02_", "03_", "04_", "05_", "06_"))]
    if summary and facts:
        fact_total = sum(f["rows"] for f in facts)
        if summary["rows"] != fact_total:
            diffs.append(
                f"汇总表 {summary['rows']} ≠ 6 份单表之和 {fact_total}（允许小偏差，可能是不同批次数据）"
            )

    # 6. 7 份事实表列头是否一致
    fact_headers = [tuple(f["columns_list"]) for f in facts]
    if fact_headers and len(set(fact_headers)) != 1:
        diffs.append("7 份事实表列头不完全一致")

    return {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "root_dir": str(root_dir.name),
        "file_count": len(files),
        "files": files,
        "diffs": diffs,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="DP-018 演示资产核验（只读，不改原始 CSV）")
    parser.add_argument("--root", type=Path,
                        default=Path(__file__).resolve().parents[1] / "assets" / "demo" / "ecommerce_6scenarios_60000")
    parser.add_argument("--out", type=Path,
                        default=Path(__file__).resolve().parents[1] / "assets" / "demo" / "manifest.json")
    args = parser.parse_args()

    root = args.root
    if not root.is_dir():
        print(f"[ERROR] 目录不存在：{root}", file=sys.stderr)
        return 1

    print(f"[INFO] 扫描目录：{root}")
    result = verify(root)
    try:
        result["root_dir"] = root.resolve().relative_to(PROJECT_ROOT).as_posix()
    except ValueError:
        # 自定义外部目录只记录名称，避免把本机绝对路径写入 manifest。
        pass

    if result["diffs"]:
        print(f"\n[WARN] 发现 {len(result['diffs'])} 个差异（只读，未修改原始文件）：")
        for d in result["diffs"]:
            print(f"  - {d}")
    else:
        print("[OK] 核验通过，无差异。")

    # 输出 manifest.json（只写到 out 路径，不修改原始 CSV）
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(
        json.dumps(result, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(f"[INFO] manifest.json 已保存：{args.out}")
    print(f"[INFO] 文件数：{result['file_count']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
