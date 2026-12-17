"""DP-007 查询工作进程入口：在独立子进程中执行只读查询。

通信协议（父→子，stdin，UTF-8 JSON）：
    {
      "db_path": "<分析库绝对路径>",
      "plan": { ...QueryPlan 字段... },
      "timeout_seconds": <int>,
      "max_result_rows": <int>
    }

成功：stdout 输出 ResultView.to_dict() 的 JSON，退出码 0。
失败：traceback 写到 stderr，退出码非 0；stdout 不输出任何结果，
确保父进程拿不到部分结果。

子进程不承担安全边界的「第一道关」（QueryPolicy 在编译阶段已校验），
但执行层用只读连接兜底：即便恶意计划到达这里，写/越权读也会被拒。
"""
from __future__ import annotations

import json
import sys
import time
import traceback
from pathlib import Path

from datapilot.domain.query.query_plan import OutputColumn
from datapilot.domain.results.result_view import ResultView
from datapilot.infrastructure.analytics.read_only_connection import connect_read_only
from datapilot.services.result_service import build_result_view


def _run(request: dict) -> ResultView:
    db_path = Path(request["db_path"])
    plan = request["plan"]
    max_result_rows = int(request["max_result_rows"])
    user_limit = request.get("user_limit")
    if user_limit is not None:
        user_limit = int(user_limit)
    # DP-057：联合查询授权主表 + 参与 JOIN 的关联表（各自仍受列级白名单约束）
    allowed_table = (
        plan["internal_table_name"],
        *(plan.get("join_tables") or ()),
    )

    output_columns = tuple(
        OutputColumn(
            name=col["name"],
            source_field_id=col.get("source_field_id"),
            aggregation=col.get("aggregation"),
            data_type=col["data_type"],
            semantic=col.get("semantic"),
            time_grain=col.get("time_grain"),
        )
        for col in plan["output_columns"]
    )

    start = time.perf_counter()
    # 只读连接：mode=ro + query_only + authorizer 三层兜底
    conn = connect_read_only(db_path, allowed_table)
    try:
        # 同一预算内先取精确总数，再取截断探测行
        total = conn.execute(
            plan["count_sql"], plan["count_params"]
        ).fetchone()[0]
        cursor = conn.execute(plan["data_sql"], plan["data_params"])
        data_rows = cursor.fetchall()  # 默认 row_factory → tuple 行
    finally:
        conn.close()
    elapsed_ms = int((time.perf_counter() - start) * 1000)

    return build_result_view(
        output_columns,
        data_rows,
        int(total),
        max_result_rows=max_result_rows,
        elapsed_ms=elapsed_ms,
        user_limit=user_limit,
    )


def main() -> None:
    try:
        raw = sys.stdin.buffer.read().decode("utf-8")
        request = json.loads(raw)
        result = _run(request)
        # 显式写 UTF-8 字节流，防止 Windows 中文系统默认 GBK 编码导致父进程解码失败
        sys.stdout.buffer.write(
            json.dumps(result.to_dict(), ensure_ascii=False).encode("utf-8")
        )
        sys.stdout.buffer.flush()
    except Exception:
        # 任何异常都不向 stdout 写结果，父进程将按非零退出码判定失败
        traceback.print_exc(file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
