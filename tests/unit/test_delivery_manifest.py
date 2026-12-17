"""QA-00：运行目录忽略规则不得排除交付源码。"""
from __future__ import annotations

import subprocess
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[2]


def test_no_python_source_under_src_is_git_ignored() -> None:
    """本地存在但 Git 将遗漏的源码必须显式失败。

    只检查 .py 源文件；__pycache__、.pyc 和运行数据不属于此测试范围。
    """
    result = subprocess.run(
        [
            "git",
            "ls-files",
            "--others",
            "--ignored",
            "--exclude-standard",
            "--",
            "src/datapilot",
        ],
        cwd=PROJECT_ROOT,
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    ignored_sources = [
        line for line in result.stdout.splitlines() if line.endswith(".py")
    ]
    assert ignored_sources == [], (
        "以下运行所需 Python 源码被 .gitignore 排除，干净检出会缺模块：\n"
        + "\n".join(ignored_sources)
    )
