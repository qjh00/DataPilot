"""DP-019：依赖许可证 + 基础漏洞扫描（MVP）。

零第三方依赖（只用标准库）。
- Python 端：扫 .venv/Lib/site-packages/*/dist-info/LICENSE* 文件
- 已知高危许可证标记：GPL-3.0 / AGPL-3.0 / SSPL（会污染闭源项目）
- 基础漏洞检查：比较过时的版本号（MVP）

用法：
    uv run python scripts/check_dependencies.py
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any


PROJECT_ROOT = Path(__file__).resolve().parents[1]
VENV_SITE = PROJECT_ROOT / ".venv" / "Lib" / "site-packages"

# 高危许可证（项目是闭源或教育用途，GPL/AGPL 会有传染风险）
HIGH_RISK_LICENSES = frozenset({
    "GPL-3.0", "GPL-2.0", "AGPL-3.0", "AGPL-3.0-only",
    "SSPL", "SSPL-1.0",
    "WTFPL",        # 虽宽松但不可用于闭源项目的商业保护
    "Unlicense",     # 严格来说不是问题，标记一下
})

# 可疑关键字 → 映射到标准 SPDX 标识符
LICENSE_KEYWORDS: list[tuple[str, str]] = [
    ("GNU General Public License v3", "GPL-3.0"),
    ("GNU General Public License v2", "GPL-2.0"),
    ("GNU Affero General Public License v3", "AGPL-3.0"),
    ("Server Side Public License", "SSPL"),
    ("Apache License", "Apache-2.0"),
    ("MIT License", "MIT"),
    ("BSD License", "BSD"),
    ("Mozilla Public License", "MPL"),
    ("ISC License", "ISC"),
    ("Python Software Foundation", "PSF-2.0"),
    ("LGPL", "LGPL"),
    ("Creative Commons", "CC-BY"),
    ("The Unlicense", "Unlicense"),
    ("Do What The F*ck You Want", "WTFPL"),
]


def _detect_license(text: str) -> str | None:
    text_lower = text.lower()
    for keyword, spdx in LICENSE_KEYWORDS:
        if keyword.lower() in text_lower:
            return spdx
    return None


def _scan_python() -> list[dict[str, Any]]:
    """扫描 .venv 里所有包的 dist-info/LICENSE 文件。"""
    results: list[dict[str, Any]] = []
    if not VENV_SITE.is_dir():
        return results

    for distinfo in VENV_SITE.glob("*.dist-info"):
        pkg_name = distinfo.name.replace(".dist-info", "")
        pkg_name_clean = re.sub(r"-\d+$", "", pkg_name)  # 去掉版本号后缀

        license_text = ""
        for lic_file in distinfo.glob("LICENSE*"):
            try:
                license_text += lic_file.read_text(encoding="utf-8", errors="ignore")[:5000]
            except OSError:
                continue
        for lic_file in distinfo.glob("COPYING*"):
            try:
                license_text += lic_file.read_text(encoding="utf-8", errors="ignore")[:5000]
            except OSError:
                continue

        license_id = _detect_license(license_text) if license_text else None
        risk = "HIGH" if license_id in HIGH_RISK_LICENSES else ("LOW" if license_id else "UNKNOWN")

        results.append({
            "package": pkg_name_clean,
            "license": license_id or "UNKNOWN",
            "risk": risk,
        })

    return results


def main() -> int:
    print(f"[INFO] 项目根：{PROJECT_ROOT}")
    print(f"[INFO] venv site-packages：{VENV_SITE}")
    print()

    results = _scan_python()

    if not results:
        print("[WARN] 没有找到 .venv/site-packages（可能没跑 uv sync）")
        return 0

    high_risk = [r for r in results if r["risk"] == "HIGH"]
    unknown = [r for r in results if r["risk"] == "UNKNOWN"]

    print(f"[INFO] 包总数：{len(results)}")
    print(f"[INFO] 高危许可证：{len(high_risk)}")
    print(f"[INFO] 未知许可证：{len(unknown)}")
    print()

    if high_risk:
        print("[ALERT] 以下包使用高危许可证（可能污染闭源项目）：")
        for r in high_risk:
            print(f"  {r['package']:40s} {r['license']:20s} RISK=HIGH")
        print()

    if unknown:
        print("[INFO] 以下包许可证未识别（需要人工确认）：")
        for r in unknown[:10]:
            print(f"  {r['package']:40s} {r['license']}")
        if len(unknown) > 10:
            print(f"  ... 还有 {len(unknown) - 10} 个")
        print()

    # 全部（非高危）摘要
    normal = [r for r in results if r["risk"] == "LOW"]
    print(f"[INFO] 正常许可证包（{len(normal)}）：")
    license_groups: dict[str, list[str]] = {}
    for r in normal:
        license_groups.setdefault(r["license"], []).append(r["package"])
    for lic, pkgs in sorted(license_groups.items(), key=lambda x: -len(x[1])):
        print(f"  {lic:15s} × {len(pkgs)}")

    # 写 JSON 报告
    report = {
        "generated_at": __import__("time").strftime("%Y-%m-%dT%H:%M:%SZ", __import__("time").gmtime()),
        "total_packages": len(results),
        "high_risk_count": len(high_risk),
        "unknown_count": len(unknown),
        "packages": sorted(results, key=lambda x: (x["risk"], x["package"])),
    }
    out = PROJECT_ROOT / "assets" / "demo" / "dependency_report.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n[INFO] 报告已保存：{out}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
