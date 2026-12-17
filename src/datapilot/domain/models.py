"""领域数据模型。"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from enum import StrEnum


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class DatasetKind(StrEnum):
    BUSINESS = "business"
    SUMMARY = "summary"
    DICTIONARY = "dictionary"


class DatasetStatus(StrEnum):
    UPLOADED = "uploaded"
    PARSING = "parsing"
    READY = "ready"
    FAILED = "failed"


class ArtifactKind(StrEnum):
    TABLE = "table"
    CHART = "chart"
    CSV = "csv"
    PNG = "png"
    NOTES = "notes"


@dataclass(frozen=True, slots=True)
class SourceFile:
    id: str
    original_name: str
    stored_relative_path: str
    size_bytes: int
    mime_type: str
    sha256: str
    created_at: str


@dataclass(frozen=True, slots=True)
class Dataset:
    id: str
    source_file_id: str
    name: str
    kind: str
    sheet_name: str | None
    status: str
    row_count: int | None
    column_count: int | None
    internal_table_name: str | None
    data_version: int
    created_at: str
    updated_at: str
    # DP-123：归属与共享（列已存在于 0012/0013；带默认值不破坏既有构造点）。
    # owner_user_id 为创建者（FR-072）；visibility ∈ {private, team}，NULL 视同 private（失败安全）。
    owner_user_id: str | None = None
    visibility: str | None = None


@dataclass(frozen=True, slots=True)
class DatasetField:
    id: str
    dataset_id: str
    ordinal: int
    source_name: str
    internal_name: str
    inferred_type: str  # 最初推断类型（审计，永不改写）
    effective_type: str  # 当前生效类型；未手动修正时 = inferred_type
    missing_count: int
    non_null_count: int
    sample_values_json: str | None
    is_queryable: bool
    type_source: str = "inferred"  # inferred / manual
    original_inferred_type: str | None = None  # 手动修正前的推断类型
    type_updated_at: str | None = None  # 最近修正时间


@dataclass(frozen=True, slots=True)
class ResultArtifact:
    id: str
    run_id: str
    kind: str
    relative_path: str
    schema_json: str | None
    result_hash: str | None
    row_count: int | None
    total_row_count: int | None
    truncated: bool
    created_at: str


@dataclass(frozen=True, slots=True)
class UploadSession:
    id: str
    source_file_id: str
    status: str
    format: str
    encoding: str | None
    delimiter: str | None
    headers_json: str | None
    row_count: int | None
    column_count: int | None
    duplicate_row_count: int | None
    preview_json: str | None
    quality_json: str | None
    dataset_id: str | None
    error_code: str | None
    error_detail: str | None
    sheet_name: str | None
    created_at: str
    updated_at: str
