"""DP-007 领域模型：结果表格产物 ResultView。

ResultView 是查询执行后的不可变结果快照，供后续解释、图表、导出和证据使用。
- rows 最多保留 max_result_rows（默认 500）行；
- total_row_count 来自 count_sql 的精确总数；truncated 由 data_sql 的 501
  探测行判定（结果行口径），聚合查询的 count_sql 是过滤后原始行数，不参与判定；
- result_hash 是列元数据 + 保留行 + 总数 + 截断标记的 SHA-256，
  作为同源证据口径（同数据同查询哈希稳定，数据/总数变化哈希变化）。
"""
from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class ColumnMeta:
    """结果列元数据：顺序与 QueryPlan.output_columns 一致。"""

    name: str
    data_type: str  # real / integer / text / date
    semantic: str | None = None
    time_grain: str | None = None
    source_field_id: str | None = None

    def to_dict(self) -> dict:
        payload = {"name": self.name, "data_type": self.data_type}
        if self.semantic is not None:
            payload["semantic"] = self.semantic
        if self.time_grain is not None:
            payload["time_grain"] = self.time_grain
        if self.source_field_id is not None:
            payload["source_field_id"] = self.source_field_id
        return payload


@dataclass(frozen=True, slots=True)
class ResultView:
    columns: tuple[ColumnMeta, ...]
    rows: tuple[tuple, ...]  # 已截断到 max_result_rows
    row_count: int  # len(rows)，0~max_result_rows
    total_row_count: int  # count_sql 精确结果
    truncated: bool  # 501 探测行判定：len(fetched_rows) > max_result_rows
    empty: bool  # row_count == 0
    result_hash: str  # SHA-256，见 compute_result_hash
    elapsed_ms: int

    def to_dict(self) -> dict:
        return {
            "columns": [c.to_dict() for c in self.columns],
            "rows": [list(r) for r in self.rows],
            "row_count": self.row_count,
            "total_row_count": self.total_row_count,
            "truncated": self.truncated,
            "empty": self.empty,
            "result_hash": self.result_hash,
            "elapsed_ms": self.elapsed_ms,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "ResultView":
        columns = tuple(
            ColumnMeta(
                name=c["name"],
                data_type=c["data_type"],
                semantic=c.get("semantic"),
                time_grain=c.get("time_grain"),
                source_field_id=c.get("source_field_id"),
            )
            for c in data["columns"]
        )
        rows = tuple(tuple(r) for r in data["rows"])
        return cls(
            columns=columns,
            rows=rows,
            row_count=int(data["row_count"]),
            total_row_count=int(data["total_row_count"]),
            truncated=bool(data["truncated"]),
            empty=bool(data["empty"]),
            result_hash=str(data["result_hash"]),
            elapsed_ms=int(data["elapsed_ms"]),
        )


def _column_dicts(columns: Sequence[ColumnMeta | dict]) -> list[dict]:
    output: list[dict] = []
    for c in columns:
        if isinstance(c, ColumnMeta):
            output.append(c.to_dict())
            continue
        item = {"name": c["name"], "data_type": c["data_type"]}
        if c.get("semantic") is not None:
            item["semantic"] = c["semantic"]
        if c.get("time_grain") is not None:
            item["time_grain"] = c["time_grain"]
        if c.get("source_field_id") is not None:
            item["source_field_id"] = c["source_field_id"]
        output.append(item)
    return output


def compute_result_hash(
    columns: Sequence[ColumnMeta],
    rows: Sequence[Sequence],
    total_row_count: int,
    truncated: bool,
) -> str:
    """计算同源结果哈希。

    输入仅含：列元数据、保留行（已截断）、精确总数、截断标记。
    elapsed_ms 不参与哈希——同一数据多次执行耗时不同但哈希应稳定。
    规范化 JSON（sort_keys + 紧凑分隔符）后取 SHA-256，保证跨进程/跨语言一致。
    """
    payload = {
        "columns": _column_dicts(columns),
        "rows": [list(r) for r in rows],
        "total_row_count": total_row_count,
        "truncated": truncated,
    }
    canonical = json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def compute_result_hash_v2(
    columns: Sequence[ColumnMeta | dict],
    rows: Sequence[Sequence],
    total_row_count: int,
    truncated: bool,
    metadata: dict,
) -> str:
    """DP-130：包含明确行数语义的新运行哈希。

    仅新运行使用；旧运行仍调用 v1，禁止重算。耗时和探测行不进入哈希。
    """
    payload = {
        "columns": _column_dicts(columns),
        "rows": [list(r) for r in rows],
        "total_row_count": total_row_count,
        "truncated": truncated,
        "row_count_semantics_version": metadata["row_count_semantics_version"],
        "matched_row_count": metadata["matched_row_count"],
        "answer_total_row_count": metadata["answer_total_row_count"],
        "truncation_reason": metadata["truncation_reason"],
        "user_limit": metadata.get("user_limit"),
        "hash_version": 2,
    }
    canonical = json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
